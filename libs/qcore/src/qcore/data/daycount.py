"""Day-count conventions: how much of a year lies between two dates.

Interest = notional x rate x year_fraction(start, end). Markets disagree on how to count
that fraction, and the choice is part of every contract, so pricing must use the right one:

- ``ACT_360``: actual days / 360. SOFR, ESTR, most money markets.
- ``ACT_365F``: actual days / 365, even in leap years. SONIA, sterling money markets.
- ``THIRTY_360``: every month counts as 30 days (ISDA "30/360", US bond basis).
  Fixed legs of USD swaps.
- ``THIRTY_E_360``: the Eurobond variant (ISDA "30E/360"). Fixed legs of EUR swaps.
- ``ACT_ACT_ISDA``: actual days, split by calendar year, over 365 or 366.

ACT/ACT ICMA, used for bond coupons, needs the coupon schedule and arrives with bonds.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum


class DayCount(StrEnum):
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    THIRTY_360 = "30/360"
    THIRTY_E_360 = "30E/360"
    ACT_ACT_ISDA = "ACT/ACT ISDA"


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _thirty_360_days(start: date, end: date, eurobond: bool) -> int:
    d1, d2 = start.day, end.day
    if d1 == 31:
        d1 = 30
    if d2 == 31 and (eurobond or d1 == 30):
        d2 = 30
    return 360 * (end.year - start.year) + 30 * (end.month - start.month) + (d2 - d1)


def _act_act_isda(start: date, end: date) -> float:
    fraction = 0.0
    cursor = start
    while cursor < end:
        year_end = date(cursor.year + 1, 1, 1)
        stop = min(end, year_end)
        fraction += (stop - cursor).days / (366 if _is_leap(cursor.year) else 365)
        cursor = stop
    return fraction


def year_fraction(start: date, end: date, convention: DayCount) -> float:
    """Fraction of a year from ``start`` to ``end`` under ``convention``.

    Negative if ``end`` is before ``start``, and zero if they are the same day.

    Examples:
        >>> year_fraction(date(2025, 1, 1), date(2025, 7, 1), DayCount.ACT_360)
        0.5027777777777778
    """
    if end < start:
        return -year_fraction(end, start, convention)
    if convention is DayCount.ACT_360:
        return (end - start).days / 360
    if convention is DayCount.ACT_365F:
        return (end - start).days / 365
    if convention is DayCount.THIRTY_360:
        return _thirty_360_days(start, end, eurobond=False) / 360
    if convention is DayCount.THIRTY_E_360:
        return _thirty_360_days(start, end, eurobond=True) / 360
    return _act_act_isda(start, end)
