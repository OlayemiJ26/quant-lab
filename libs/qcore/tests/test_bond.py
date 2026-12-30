"""Treasury bond pricer against QuantLib and against its own derivatives."""

from datetime import date

import numpy as np
import pytest

from qcore.curves import DiscountCurve
from qcore.instruments import FixedRateBond

BONDS = [  # coupon, maturity, original term in years (for QuantLib's issue date)
    (0.0425, date(2034, 11, 15), 10),
    (0.04625, date(2035, 2, 15), 10),
    (0.04125, date(2032, 11, 30), 7),  # a month-end note: coupons on 31 May and 30 Nov
    (0.0475, date(2055, 5, 15), 30),
    (0.035, date(2027, 1, 31), 2),
]
TRADES = [date(2025, 12, 1), date(2026, 3, 13), date(2026, 5, 14)]


def ql_bond(ql, coupon: float, maturity: date, term: int):
    mat = ql.Date(maturity.day, maturity.month, maturity.year)
    issue = mat - ql.Period(term, ql.Years)
    eom = maturity.day >= 28
    sched = ql.Schedule(
        issue,
        mat,
        ql.Period(ql.Semiannual),
        ql.UnitedStates(ql.UnitedStates.GovernmentBond),
        ql.Unadjusted,
        ql.Unadjusted,
        ql.DateGeneration.Backward,
        eom,
    )
    dc = ql.ActualActual(ql.ActualActual.Bond, sched)
    # Unadjusted: yields use scheduled coupon dates, the street convention we implement.
    return ql.FixedRateBond(1, 100.0, sched, [coupon], dc, ql.Unadjusted), dc


@pytest.mark.parametrize(("coupon", "maturity", "term"), BONDS)
@pytest.mark.parametrize("trade", TRADES)
def test_matches_quantlib(coupon: float, maturity: date, term: int, trade: date) -> None:
    ql = pytest.importorskip("QuantLib")
    ql.Settings.instance().evaluationDate = ql.Date(trade.day, trade.month, trade.year)
    theirs, dc = ql_bond(ql, coupon, maturity, term)
    ours = FixedRateBond(maturity, coupon)
    settle = ours.settlement(trade)
    s = theirs.settlementDate()
    assert settle == date(s.year(), s.month(), s.dayOfMonth())
    assert ours.accrued(settle) == pytest.approx(theirs.accruedAmount(), abs=1e-10)
    for y in (0.031, 0.0425, 0.058):
        clean = theirs.cleanPrice(y, dc, ql.Compounded, ql.Semiannual)
        assert ours.clean_from_yield(y, settle) == pytest.approx(clean, abs=1e-8)
        assert ours.yield_from_clean(clean, settle) == pytest.approx(y, abs=1e-10)


def test_par_bond_on_a_coupon_date_prices_at_100() -> None:
    b = FixedRateBond(date(2035, 11, 15), 0.045)
    settle = date(2025, 11, 17)  # 15 Nov 2025 is a Saturday: the coupon period starts 15 Nov
    assert b.coupon_dates_around(date(2025, 11, 15))[0] == date(2025, 11, 15)
    assert b.clean_from_yield(0.045, date(2025, 11, 15)) == pytest.approx(100.0, abs=1e-10)
    assert b.accrued(settle) == pytest.approx(2.25 * 2 / 181, abs=1e-12)


def test_duration_and_convexity_match_finite_differences() -> None:
    b = FixedRateBond(date(2034, 11, 15), 0.0425)
    settle, y, h = date(2026, 3, 16), 0.045, 1e-5
    p = b.dirty_from_yield
    numeric_d = -(p(y + h, settle) - p(y - h, settle)) / (2 * h) / p(y, settle)
    numeric_c = (p(y + h, settle) - 2 * p(y, settle) + p(y - h, settle)) / h**2 / p(y, settle)
    assert b.modified_duration(y, settle) == pytest.approx(numeric_d, rel=1e-8)
    assert b.convexity(y, settle) == pytest.approx(numeric_c, rel=1e-5)
    assert b.dv01(y, settle) == pytest.approx(numeric_d * p(y, settle) * 1e-4, rel=1e-8)


def test_spread_to_curve_sign() -> None:
    b = FixedRateBond(date(2034, 11, 15), 0.0425)
    ref = date(2026, 3, 13)
    t = np.linspace(0.25, 30, 120)
    curve = DiscountCurve(ref, t, np.exp(-0.043 * t))
    settle = b.settlement(ref)
    fair = b.dirty_from_curve(curve, settle) - b.accrued(settle)
    assert b.spread_to_curve_bp(fair, curve, settle) == pytest.approx(0.0, abs=1e-8)
    assert b.spread_to_curve_bp(fair - 0.5, curve, settle) > 0  # cheaper price, higher yield
