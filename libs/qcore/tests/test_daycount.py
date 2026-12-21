from datetime import date

import pytest

from qcore.data import DayCount, year_fraction

D = date
DC = DayCount


@pytest.mark.parametrize(
    "convention, expected",
    [
        (DC.ACT_360, 181 / 360),  # 1 Jan to 1 Jul 2025 is 181 actual days
        (DC.ACT_365F, 181 / 365),
        (DC.THIRTY_360, 180 / 360),  # six 30-day months
        (DC.THIRTY_E_360, 180 / 360),
        (DC.ACT_ACT_ISDA, 181 / 365),  # 2025 is not a leap year
    ],
)
def test_half_year(convention: DayCount, expected: float) -> None:
    assert year_fraction(D(2025, 1, 1), D(2025, 7, 1), convention) == pytest.approx(expected)


def test_thirty_360_variants_differ_on_the_31st() -> None:
    # 15 Jan -> 31 Mar. ISDA keeps day 31 because the start is not 30/31: 2*30 + 16 = 76.
    # Eurobond always caps 31 at 30: 2*30 + 15 = 75.
    assert year_fraction(D(2025, 1, 15), D(2025, 3, 31), DC.THIRTY_360) == pytest.approx(76 / 360)
    assert year_fraction(D(2025, 1, 15), D(2025, 3, 31), DC.THIRTY_E_360) == pytest.approx(75 / 360)


def test_thirty_360_month_end_to_month_end() -> None:
    # 31 Jan -> 31 Mar: both rules give two whole months.
    for dc in (DC.THIRTY_360, DC.THIRTY_E_360):
        assert year_fraction(D(2025, 1, 31), D(2025, 3, 31), dc) == pytest.approx(60 / 360)


def test_act_act_isda_splits_across_a_leap_year() -> None:
    # 1 Dec 2023 -> 1 Mar 2024: 31 days of 2023 over 365, 60 days of 2024 over 366.
    expected = 31 / 365 + 60 / 366
    assert year_fraction(D(2023, 12, 1), D(2024, 3, 1), DC.ACT_ACT_ISDA) == pytest.approx(expected)


@pytest.mark.parametrize("year", [2024, 2025])
def test_act_act_isda_whole_year_is_one(year: int) -> None:
    assert year_fraction(D(year, 1, 1), D(year + 1, 1, 1), DC.ACT_ACT_ISDA) == pytest.approx(1.0)


def test_act_365f_ignores_leap_years() -> None:
    # 2024 has 366 days, so a full year is slightly more than 1.0 under ACT/365F.
    assert year_fraction(D(2024, 1, 1), D(2025, 1, 1), DC.ACT_365F) == pytest.approx(366 / 365)


@pytest.mark.parametrize("convention", list(DC))
def test_reversed_dates_give_negative_fraction(convention: DayCount) -> None:
    forward = year_fraction(D(2025, 2, 10), D(2025, 11, 30), convention)
    assert year_fraction(D(2025, 11, 30), D(2025, 2, 10), convention) == pytest.approx(-forward)
    assert year_fraction(D(2025, 2, 10), D(2025, 2, 10), convention) == 0.0


def test_interest_example_one_million_at_sofr() -> None:
    # 1,000,000 USD for 91 days at 3.66% ACT/360 = 9,251.67 USD.
    interest = 1_000_000 * 0.0366 * year_fraction(D(2025, 1, 2), D(2025, 4, 3), DC.ACT_360)
    assert interest == pytest.approx(9_251.666_666, rel=1e-9)
