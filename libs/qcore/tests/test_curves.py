"""Discount curve object and schedules."""

import math
from datetime import date

import numpy as np
import pytest

from qcore.curves import (
    Compounding,
    DiscountCurve,
    InvalidCurveError,
    Tenor,
    add_months,
    df_from_rate,
    rate_from_df,
    schedule,
)
from qcore.data.calendars import UK

REF = date(2025, 12, 1)


def flat(r: float, times=(0.5, 1, 2, 5, 10, 30)) -> DiscountCurve:
    return DiscountCurve(REF, list(times), [math.exp(-r * t) for t in times])


def test_flat_curve_is_flat_everywhere_including_past_the_last_pillar() -> None:
    c = flat(0.04)
    t = np.array([0.01, 0.3, 1.7, 7.0, 29.9, 45.0])
    assert np.allclose(c.df(t), np.exp(-0.04 * t), rtol=0, atol=1e-15)
    assert np.allclose(c.zero_rate(t), 0.04, atol=1e-13)
    assert np.allclose(c.instantaneous_forward(t), 0.04, atol=1e-13)


def test_log_linear_between_pillars_and_constant_forward_per_segment() -> None:
    c = DiscountCurve(REF, [1.0, 3.0], [0.96, 0.85])
    assert c.df(2.0) == pytest.approx(math.sqrt(0.96 * 0.85), abs=1e-15)
    f = math.log(0.96 / 0.85) / 2
    assert c.instantaneous_forward(1.0) == pytest.approx(f)
    assert c.instantaneous_forward(2.9) == pytest.approx(f)
    assert c.instantaneous_forward(5.0) == pytest.approx(f)  # extrapolated flat
    assert c.instantaneous_forward(0.5) == pytest.approx(-math.log(0.96))


def test_rate_conversions_round_trip() -> None:
    t = np.array([0.25, 1.0, 7.5])
    for comp in Compounding:
        df = df_from_rate(0.05, t, comp)
        assert np.allclose(rate_from_df(df, t, comp), 0.05, atol=1e-14)
    assert df_from_rate(0.05, 2.0, Compounding.SEMIANNUAL) == pytest.approx(1.025**-4)


def test_simple_forward_uses_the_given_accrual() -> None:
    c = flat(0.03)
    expected = (math.exp(0.03 * 0.25) - 1) / 0.25
    assert c.forward_rate(1.0, 1.25) == pytest.approx(expected)
    assert c.forward_rate(1.0, 1.25, accrual=0.2555) == pytest.approx(expected * 0.25 / 0.2555)


@pytest.mark.parametrize(
    ("times", "dfs"),
    [([], []), ([1, 1], [0.9, 0.8]), ([2, 1], [0.9, 0.8]), ([0, 1], [1, 0.9]), ([1], [0])],
)
def test_rejects_bad_pillars(times: list[float], dfs: list[float]) -> None:
    with pytest.raises(InvalidCurveError):
        DiscountCurve(REF, times, dfs)


def test_curve_is_immutable() -> None:
    c = flat(0.02)
    with pytest.raises(ValueError):
        c.dfs[0] = 1.0


def test_tenors_and_month_arithmetic() -> None:
    assert Tenor.parse("10y").months == 120
    assert Tenor.parse("2W").years == pytest.approx(14 / 365)
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)
    with pytest.raises(ValueError):
        Tenor.parse("5X")


def test_schedule_backward_with_short_front_stub_and_adjusted_dates() -> None:
    # 2026-08-01 and 2027-08-01 fall on weekends: moved to the next business day.
    got = schedule(date(2026, 3, 2), date(2028, 8, 1), 12, UK)
    assert got == [date(2026, 3, 2), date(2026, 8, 3), date(2027, 8, 2), date(2028, 8, 1)]


def test_schedule_counts_back_from_the_unadjusted_maturity() -> None:
    # 2030-12-01 is a Sunday. Counting back from it keeps whole years; counting back from
    # the adjusted 2030-12-02 would wrongly create a one-day first period.
    got = schedule(date(2025, 12, 1), date(2030, 12, 1), 12, UK)
    assert got[1] == date(2026, 12, 1)
    assert got[-1] == date(2030, 12, 2)
    assert len(got) == 6


def test_month_end_rule() -> None:
    assert add_months(date(2032, 11, 30), -6, end_of_month=True) == date(2032, 5, 31)
    assert add_months(date(2032, 11, 30), -6) == date(2032, 5, 30)
    assert add_months(date(2027, 1, 31), 1, end_of_month=True) == date(2027, 2, 28)
