"""Business-day calendars and date adjustment.

A calendar answers "is this market open on this date?" and moves dates that land on a
closed day. Holidays are generated from rules (fixed dates, nth weekdays, Easter) plus a
short list of one-off changes, so any year works without a hand-typed table.

Calendars here: TARGET (euro area: ECB rates), UK (London: SONIA, gilts) and CRYPTO
(open every day). US calendars arrive with the rates work in Phase 2.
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
CRYPTO = Calendar("CRYPTO", frozenset(), _no_holidays)
# Monday to Friday with no holidays. Used for US series until a US (SIFMA) calendar is added,
# so a US holiday can show as a day not yet published.
WEEKDAYS = Calendar("WEEKDAYS", frozenset({SAT, SUN}), _no_holidays)
