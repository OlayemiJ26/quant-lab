"""Tenors and payment schedules: the dates a swap or bond pays on.

A tenor such as "3M" or "10Y" is added to a start date by calendar months, with the day
clamped to the month's end (31 Jan + 1M = 28 or 29 Feb). The schedule is then built
backward from the maturity in whole periods, so any short "stub" period sits at the
start, which is the market default for swaps and bonds. Each date is moved to a business
day with the given convention; the unadjusted dates stay the anchors, so one holiday does
not shift the rest of the schedule.
"""

from __future__ import annotations

import calendar as _cal
import re
from dataclasses import dataclass
from datetime import date, timedelta

from qcore.data.calendars import BusinessDayConvention, Calendar

_TENOR = re.compile(r"^\s*(\d+)\s*([DWMY])\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Tenor:
    """A length of time in market shorthand: days, weeks, months or years."""

    n: int
    unit: str  # "D", "W", "M" or "Y"

    @classmethod
    def parse(cls, text: str) -> Tenor:
        """Read "1W", "18M", "2Y" and similar.

        >>> Tenor.parse("18m")
        Tenor(n=18, unit='M')
        """
        m = _TENOR.match(text)
        if not m:
            raise ValueError(f"not a tenor: {text!r}")
        return cls(int(m.group(1)), m.group(2).upper())

    @property
    def months(self) -> int | None:
        """Whole months, for M and Y tenors; None for days and weeks."""
        return self.n if self.unit == "M" else 12 * self.n if self.unit == "Y" else None

    @property
    def years(self) -> float:
        """Approximate length in years (days/365, weeks*7/365, months/12)."""
        if self.unit == "D":
            return self.n / 365.0
        if self.unit == "W":
            return 7 * self.n / 365.0
        return (self.months or 0) / 12.0

    def __str__(self) -> str:
        return f"{self.n}{self.unit}"


def is_month_end(day: date) -> bool:
    return day.day == _cal.monthrange(day.year, day.month)[1]


def add_months(day: date, months: int, end_of_month: bool = False) -> date:
    """``day`` plus ``months`` calendar months, the day clamped to the month's length.

    With ``end_of_month`` and ``day`` on its month's last day, the result is the last day
    of its month too: the rule for month-end bonds (30 Nov -> 31 May, not 30 May).
    """
    y, m = divmod(day.month - 1 + months, 12)
    year, month = day.year + y, m + 1
    last = _cal.monthrange(year, month)[1]
    if end_of_month and is_month_end(day):
        return date(year, month, last)
    return date(year, month, min(day.day, last))


def add_tenor(day: date, tenor: Tenor) -> date:
    """``day`` plus ``tenor``, unadjusted."""
    if tenor.unit == "D":
        return day + timedelta(days=tenor.n)
    if tenor.unit == "W":
        return day + timedelta(weeks=tenor.n)
    return add_months(day, tenor.months or 0)


def schedule(
    start: date,
    end: date,
    period_months: int,
    calendar: Calendar,
    convention: BusinessDayConvention = BusinessDayConvention.MODIFIED_FOLLOWING,
) -> list[date]:
    """Adjusted period dates from ``start`` to ``end``, generated backward from ``end``.

    Returns ``[start, d1, ..., end]``. If the length is not a whole number of periods, the
    first period is the short one. ``start`` and ``end`` are adjusted too.

    >>> from qcore.data.calendars import UK
    >>> schedule(date(2026, 1, 15), date(2027, 7, 15), 12, UK)
    [datetime.date(2026, 1, 15), datetime.date(2026, 7, 15), datetime.date(2027, 7, 15)]
    """
    if end <= start:
        raise ValueError("end must be after start")
    if period_months <= 0:
        raise ValueError("period_months must be positive")
    unadjusted = [end]
    k = 1
    while True:
        d = add_months(end, -period_months * k)
        if d <= start:
            break
        unadjusted.append(d)
        k += 1
    unadjusted.append(start)
    dates = [calendar.adjust(d, convention) for d in reversed(unadjusted)]
    # Two dates can collapse onto one business day when a stub is a few days long.
    out = [dates[0]]
    for d in dates[1:]:
        if d > out[-1]:
            out.append(d)
    return out
