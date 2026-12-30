"""US calendars, checked day by day against QuantLib's for 2000-2040."""

from datetime import date, timedelta

import pytest

from qcore.data.calendars import US_GOVT, US_SOFR, Calendar

ql = pytest.importorskip("QuantLib")


@pytest.mark.parametrize(
    ("ours", "market"),
    [(US_GOVT, "GovernmentBond"), (US_SOFR, "SOFR")],
)
def test_matches_quantlib_every_day(ours: Calendar, market: str) -> None:
    theirs = ql.UnitedStates(getattr(ql.UnitedStates, market))
    day, diffs = date(2000, 1, 1), []
    while day <= date(2040, 12, 31):
        if ours.is_business_day(day) != theirs.isBusinessDay(ql.Date(day.day, day.month, day.year)):
            diffs.append(day)
        day += timedelta(days=1)
    assert diffs == []


def test_rules_that_differ_from_uk_and_target() -> None:
    assert not US_GOVT.is_business_day(date(2026, 11, 26))  # Thanksgiving
    assert not US_GOVT.is_business_day(date(2027, 6, 18))  # Juneteenth, Saturday -> Friday
    assert US_GOVT.is_business_day(date(2021, 12, 31))  # New Year on Saturday: not moved
    assert US_GOVT.is_business_day(date(2026, 4, 3))  # Good Friday with a jobs report
    assert not US_SOFR.is_business_day(date(2026, 4, 3))  # but no SOFR that day
    assert not US_GOVT.is_business_day(date(2012, 10, 30))  # Hurricane Sandy
