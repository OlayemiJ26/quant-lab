"""Business-day calendars and date adjustment.

A calendar answers "is this market open on this date?" and moves dates that land on a
closed day. Holidays are generated from rules (fixed dates, nth weekdays, Easter) plus a
short list of one-off changes, so any year works without a hand-typed table.

Calendars here: TARGET (euro area: ECB rates), UK (London: SONIA, gilts), US_GOVT (the US
bond market, as SIFMA recommends: Treasuries), US_SOFR (days the New York Fed publishes
SOFR) and CRYPTO (open every day).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from functools import lru_cache

SAT, SUN = 5, 6  # date.weekday(): Monday is 0


def easter_sunday(year: int) -> date:
    """Western (Gregorian) Easter Sunday, by the Meeus/Jones/Butcher algorithm.

    Easter is the first Sunday after the ecclesiastical full moon on or after 21 March.
    The arithmetic below tracks the 19-year moon cycle (``a``), the Gregorian leap-year
    corrections (``b``-``i``) and the weekday (``l``).
    """
    if year < 1583:
        raise ValueError("the Gregorian Easter rule applies from 1583")
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741  (letters follow the published method)
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The n-th given weekday of a month (n=1 first, n=-1 last). Monday is 0."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    next_month = date(year + month // 12, month % 12 + 1, 1)
    last = next_month - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7 + 7 * (-n - 1))


def _target_holidays(year: int) -> frozenset[date]:
    """TARGET2/T2 closing days (in force since 2002)."""
    easter = easter_sunday(year)
    return frozenset(
        {
            date(year, 1, 1),
            easter - timedelta(days=2),  # Good Friday
            easter + timedelta(days=1),  # Easter Monday
            date(year, 5, 1),
            date(year, 12, 25),
            date(year, 12, 26),
        }
    )


# One-off UK changes: (holidays added, regular holidays removed), by year.
_UK_SPECIAL: dict[int, tuple[set[date], set[date]]] = {
    2012: ({date(2012, 6, 4), date(2012, 6, 5)}, {date(2012, 5, 28)}),  # Diamond Jubilee
    2020: ({date(2020, 5, 8)}, {date(2020, 5, 4)}),  # VE Day 75 moved early May
    2022: (
        {date(2022, 6, 2), date(2022, 6, 3), date(2022, 9, 19)},  # Jubilee; state funeral
        {date(2022, 5, 30)},
    ),
    2023: ({date(2023, 5, 8)}, set()),  # Coronation
}


def _substitute(day: date, taken: set[date]) -> date:
    """Move a weekend holiday to the next weekday not already a holiday."""
    while day.weekday() in (SAT, SUN) or day in taken:
        day += timedelta(days=1)
    return day


def _uk_holidays(year: int) -> frozenset[date]:
    """England and Wales bank holidays, with weekend substitution and one-off changes."""
    easter = easter_sunday(year)
    days: set[date] = {
        easter - timedelta(days=2),  # Good Friday
        easter + timedelta(days=1),  # Easter Monday
        nth_weekday(year, 5, 0, 1),  # Early May: first Monday
        nth_weekday(year, 5, 0, -1),  # Spring: last Monday
        nth_weekday(year, 8, 0, -1),  # Summer: last Monday
    }
    days.add(_substitute(date(year, 1, 1), days))
    days.add(_substitute(date(year, 12, 25), days))  # Christmas first, then Boxing Day
    days.add(_substitute(date(year, 12, 26), days))
    added, removed = _UK_SPECIAL.get(year, (set(), set()))
    return frozenset((days - removed) | added)


def _weekend_moved(day: date, saturday_to_friday: bool = True) -> date | None:
    """US rule for a fixed-date holiday that falls on a weekend.

    Sunday moves to Monday. Saturday usually moves to Friday; New Year's Day and Veterans
    Day are not moved back (SIFMA keeps that Friday open).
    """
    if day.weekday() == SUN:
        return day + timedelta(days=1)
    if day.weekday() == SAT:
        return day - timedelta(days=1) if saturday_to_friday else None
    return day


# Years when the bond market opens on Good Friday because the monthly jobs report is
# published that day (SIFMA recommends an early close instead). Past years, plus the future
# ones QuantLib lists; checked against QuantLib's calendar in the tests.
_US_GOVT_OPEN_GOOD_FRIDAY = frozenset({2007, 2010, 2012, 2015, 2021, 2023, 2026, 2034, 2037})
# One-off full closes: national days of mourning (Reagan, G. H. W. Bush) and Hurricane Sandy.
_US_GOVT_SPECIAL = frozenset({date(2004, 6, 11), date(2012, 10, 30), date(2018, 12, 5)})


def _us_govt_rules(year: int, good_friday: bool) -> frozenset[date]:
    days: set[date | None] = {
        _weekend_moved(date(year, 1, 1), saturday_to_friday=False),
        nth_weekday(year, 1, 0, 3),  # Martin Luther King Jr. Day: third Monday
        nth_weekday(year, 2, 0, 3),  # Washington's Birthday: third Monday
        nth_weekday(year, 5, 0, -1),  # Memorial Day: last Monday
        _weekend_moved(date(year, 7, 4)),
        nth_weekday(year, 9, 0, 1),  # Labor Day: first Monday
        nth_weekday(year, 10, 0, 2),  # Columbus Day: second Monday
        _weekend_moved(date(year, 11, 11), saturday_to_friday=False),  # Veterans Day
        nth_weekday(year, 11, 3, 4),  # Thanksgiving: fourth Thursday
        _weekend_moved(date(year, 12, 25)),
    }
    if year >= 2022:
        days.add(_weekend_moved(date(year, 6, 19)))  # Juneteenth, a holiday since 2022
    if good_friday:
        days.add(easter_sunday(year) - timedelta(days=2))
    days |= {d for d in _US_GOVT_SPECIAL if d.year == year}
    # New Year's Day of next year falling on a Saturday is not moved into this year.
    return frozenset(d for d in days if d is not None and d.year == year)


def _us_govt_holidays(year: int) -> frozenset[date]:
    """US government bond market (SIFMA full closes)."""
    return _us_govt_rules(year, good_friday=year not in _US_GOVT_OPEN_GOOD_FRIDAY)


def _us_sofr_holidays(year: int) -> frozenset[date]:
    """Days without a SOFR publication: the bond-market closes plus every Good Friday.

    SOFR is not published on Good Friday even when the bond market opens for part of it.
    """
    return _us_govt_rules(year, good_friday=True)


def _no_holidays(year: int) -> frozenset[date]:
    return frozenset()


@dataclass(frozen=True)
class Calendar:
    """A market's open days: not a weekend day and not a holiday."""

    name: str
    weekend: frozenset[int]
    holiday_rule: Callable[[int], frozenset[date]] = field(repr=False)

    def holidays(self, year: int) -> frozenset[date]:
        return _cached_holidays(self.holiday_rule, year)

    def is_business_day(self, day: date) -> bool:
        return day.weekday() not in self.weekend and day not in self.holidays(day.year)

    def add_business_days(self, day: date, n: int) -> date:
        """Step ``n`` business days forward (or back, if negative). ``n=0`` returns ``day``."""
        step = 1 if n >= 0 else -1
        remaining = abs(n)
        while remaining:
            day += timedelta(days=step)
            if self.is_business_day(day):
                remaining -= 1
        return day

    def business_days_between(self, start: date, end: date) -> int:
        """Business days in ``[start, end)``: start counted, end not."""
        if end < start:
            return -self.business_days_between(end, start)
        return sum(
            self.is_business_day(start + timedelta(days=i)) for i in range((end - start).days)
        )

    def adjust(self, day: date, convention: BusinessDayConvention) -> date:
        """Move ``day`` to a business day using ``convention``."""
        if convention is BusinessDayConvention.UNADJUSTED or self.is_business_day(day):
            return day
        if convention is BusinessDayConvention.PRECEDING:
            return self.add_business_days(day, -1)
        following = self.add_business_days(day, 1)
        if convention is BusinessDayConvention.MODIFIED_FOLLOWING and following.month != day.month:
            return self.add_business_days(day, -1)
        return following


@lru_cache(maxsize=512)
def _cached_holidays(rule: Callable[[int], frozenset[date]], year: int) -> frozenset[date]:
    return rule(year)


class BusinessDayConvention(StrEnum):
    """How to move a date that lands on a closed day (ISDA definitions)."""

    UNADJUSTED = "unadjusted"
    FOLLOWING = "following"  # next business day
    MODIFIED_FOLLOWING = "modified_following"  # next, unless that crosses into a new month
    PRECEDING = "preceding"  # previous business day


TARGET = Calendar("TARGET", frozenset({SAT, SUN}), _target_holidays)
UK = Calendar("UK", frozenset({SAT, SUN}), _uk_holidays)
US_GOVT = Calendar("US_GOVT", frozenset({SAT, SUN}), _us_govt_holidays)
US_SOFR = Calendar("US_SOFR", frozenset({SAT, SUN}), _us_sofr_holidays)
CRYPTO = Calendar("CRYPTO", frozenset(), _no_holidays)
# Monday to Friday with no holidays. Used for US series until a US (SIFMA) calendar is added,
# so a US holiday can show as a day not yet published.
WEEKDAYS = Calendar("WEEKDAYS", frozenset({SAT, SUN}), _no_holidays)
