from datetime import date

import pytest

from qcore.data.calendars import (
    CRYPTO,
    TARGET,
    UK,
    BusinessDayConvention,
    easter_sunday,
    nth_weekday,
)

BDC = BusinessDayConvention


@pytest.mark.parametrize(
    "year, expected",
    [
        (2008, date(2008, 3, 23)),  # earliest in decades
        (2019, date(2019, 4, 21)),
        (2024, date(2024, 3, 31)),
        (2025, date(2025, 4, 20)),
        (2026, date(2026, 4, 5)),
        (2038, date(2038, 4, 25)),  # latest possible date
    ],
)
def test_easter_sunday(year: int, expected: date) -> None:
    assert easter_sunday(year) == expected


def test_nth_weekday() -> None:
    assert nth_weekday(2025, 5, 0, 1) == date(2025, 5, 5)  # first Monday of May
    assert nth_weekday(2025, 5, 0, -1) == date(2025, 5, 26)  # last Monday of May
    assert nth_weekday(2025, 12, 0, -1) == date(2025, 12, 29)  # December rolls the year


def test_target_2025() -> None:
    assert TARGET.holidays(2025) == {
        date(2025, 1, 1),
        date(2025, 4, 18),
        date(2025, 4, 21),
        date(2025, 5, 1),
        date(2025, 12, 25),
        date(2025, 12, 26),
    }


@pytest.mark.parametrize(
    "year, expected",
    [  # gov.uk bank holidays, England and Wales
        (2025, ["01-01", "04-18", "04-21", "05-05", "05-26", "08-25", "12-25", "12-26"]),
        (2026, ["01-01", "04-03", "04-06", "05-04", "05-25", "08-31", "12-25", "12-28"]),
        (2027, ["01-01", "03-26", "03-29", "05-03", "05-31", "08-30", "12-27", "12-28"]),
        (
            2022,
            [
                "01-03",
                "04-15",
                "04-18",
                "05-02",
                "06-02",
                "06-03",
                "08-29",
                "09-19",
                "12-26",
                "12-27",
            ],
        ),
    ],
)
def test_uk_bank_holidays(year: int, expected: list[str]) -> None:
    assert sorted(UK.holidays(year)) == [date.fromisoformat(f"{year}-{d}") for d in expected]


def test_crypto_never_closes() -> None:
    assert CRYPTO.is_business_day(date(2025, 12, 25))
    assert CRYPTO.is_business_day(date(2025, 12, 27))  # a Saturday


def test_add_business_days_skips_weekend_and_holidays() -> None:
    # Wed 24 Dec 2025 + 1 UK business day: skip Christmas, Boxing Day, weekend.
    assert UK.add_business_days(date(2025, 12, 24), 1) == date(2025, 12, 29)
    assert UK.add_business_days(date(2025, 12, 29), -1) == date(2025, 12, 24)
    assert UK.add_business_days(date(2025, 12, 27), 0) == date(2025, 12, 27)


def test_business_days_between() -> None:
    # Mon 22 Dec to Mon 29 Dec 2025 in London: 22, 23, 24 open; 25, 26 holidays.
    assert UK.business_days_between(date(2025, 12, 22), date(2025, 12, 29)) == 3
    assert UK.business_days_between(date(2025, 12, 29), date(2025, 12, 22)) == -3


@pytest.mark.parametrize(
    "convention, expected",
    [
        (BDC.UNADJUSTED, date(2026, 1, 31)),
        (BDC.FOLLOWING, date(2026, 2, 2)),
        (BDC.MODIFIED_FOLLOWING, date(2026, 1, 30)),  # following would leave January
        (BDC.PRECEDING, date(2026, 1, 30)),
    ],
)
def test_adjust_month_end_saturday(convention: BusinessDayConvention, expected: date) -> None:
    assert TARGET.adjust(date(2026, 1, 31), convention) == expected  # Saturday


def test_modified_following_moves_forward_within_month() -> None:
    # Good Friday 3 Apr 2026: next business day (Tue 7 Apr) is still April.
    assert UK.adjust(date(2026, 4, 3), BDC.MODIFIED_FOLLOWING) == date(2026, 4, 7)


def test_business_day_is_never_moved() -> None:
    for convention in BDC:
        assert UK.adjust(date(2025, 12, 22), convention) == date(2025, 12, 22)
