"""SONIA swap pricer against QuantLib; DV01, key rates, carry and roll-down, flies."""

import math
from datetime import date

import numpy as np
import pytest

from qcore.curves import DiscountCurve, OISQuote, ParYieldQuote, Tenor, bootstrap
from qcore.data.calendars import UK
from qcore.instruments import FixedRateBond, OISSwap
from qcore.risk import (
    butterfly_bp,
    carry_roll_down,
    dv01,
    key_rate_dv01,
    par_duration,
    par_yield,
    spread_bp,
    zscore,
)

REF = date(2025, 12, 1)
SONIA = {
    "1M": 0.0395,
    "3M": 0.0388,
    "6M": 0.0379,
    "1Y": 0.0365,
    "2Y": 0.0352,
    "3Y": 0.0350,
    "5Y": 0.0356,
    "7Y": 0.0366,
    "10Y": 0.0381,
    "15Y": 0.0398,
    "20Y": 0.0404,
    "25Y": 0.0401,
}
QUOTES = [OISQuote(Tenor.parse(k), v, UK) for k, v in SONIA.items()]
CURVE = bootstrap(REF, QUOTES, "SONIA")


def test_swap_at_an_input_rate_is_worth_zero_and_par_rate_round_trips() -> None:
    s = OISSwap(Tenor.parse("5Y"), 0.0356, 10_000_000)
    assert s.par_rate(CURVE) == pytest.approx(0.0356, abs=1e-14)
    assert s.pv(CURVE) == pytest.approx(0.0, abs=1e-6)
    off = OISSwap(Tenor.parse("5Y"), 0.0380, 10_000_000)
    assert off.pv(CURVE) == pytest.approx(-10_000_000 * 0.0024 * off.annuity(CURVE), rel=1e-12)
    receiver = OISSwap(Tenor.parse("5Y"), 0.0380, 10_000_000, pay_fixed=False)
    assert receiver.pv(CURVE) == pytest.approx(-off.pv(CURVE))


def test_swap_matches_quantlib() -> None:
    ql = pytest.importorskip("QuantLib")
    ref = ql.Date(REF.day, REF.month, REF.year)
    ql.Settings.instance().evaluationDate = ref
    helpers = [
        ql.OISRateHelper(0, ql.Period(k), ql.QuoteHandle(ql.SimpleQuote(v)), ql.Sonia())
        for k, v in SONIA.items()
    ]
    curve = ql.PiecewiseLogLinearDiscount(ref, helpers, ql.Actual365Fixed())
    handle = ql.YieldTermStructureHandle(curve)
    for tenor, k in (("7Y", 0.0371), ("12Y", 0.039), ("4Y", 0.0345)):
        theirs = ql.MakeOIS(
            ql.Period(tenor),
            ql.Sonia(handle),
            k,
            ql.Period(0, ql.Days),
            nominal=10_000_000,
            discountingTermStructure=handle,
            settlementDays=0,
        )
        ours = OISSwap(Tenor.parse(tenor), k, 10_000_000, pay_fixed=True)
        assert ours.par_rate(CURVE) * 1e4 == pytest.approx(theirs.fairRate() * 1e4, abs=1e-6)
        assert ours.pv(CURVE) == pytest.approx(theirs.NPV(), abs=1e-4)  # currency units


def test_key_rates_add_up_to_parallel_dv01_for_a_swap() -> None:
    s = OISSwap(Tenor.parse("7Y"), 0.037, 10_000_000, pay_fixed=False)  # receive fixed
    total = dv01(s.pv, REF, QUOTES)
    keys = key_rate_dv01(s.pv, REF, QUOTES)
    assert total > 0  # receiving fixed gains when rates fall
    assert sum(keys) == pytest.approx(total, rel=0.01)
    assert max(range(len(keys)), key=lambda i: abs(keys[i])) == list(SONIA).index("7Y")
    assert total == pytest.approx(10_000_000 * s.annuity(CURVE) * 1e-4, rel=0.02)


def test_key_rates_add_up_for_a_treasury_on_the_par_curve() -> None:
    par = {
        0.5: 0.0398,
        1: 0.0385,
        2: 0.0372,
        3: 0.0368,
        5: 0.0375,
        7: 0.0389,
        10: 0.0408,
        20: 0.0465,
        30: 0.047,
    }
    quotes = [ParYieldQuote(t, y) for t, y in par.items()]
    bond = FixedRateBond(date(2032, 11, 15), 0.04)
    settle = bond.settlement(REF)

    def price(c: DiscountCurve) -> float:
        return bond.dirty_from_curve(c, settle)

    total = dv01(price, REF, quotes)
    assert sum(key_rate_dv01(price, REF, quotes)) == pytest.approx(total, rel=0.01)
    y = bond.yield_from_clean(price(bootstrap(REF, quotes)) - bond.accrued(settle), settle)
    assert total == pytest.approx(bond.dv01(y, settle), rel=0.03)  # curve vs yield DV01


def test_carry_and_roll_on_a_flat_curve_and_a_sloped_one() -> None:
    t = np.linspace(0.25, 30, 120)
    flat = DiscountCurve(REF, t, (1 + 0.04 / 2) ** (-2 * t))  # flat 4% semi-annual
    carry, roll = carry_roll_down(flat, 10, 0.5, funding_rate=0.03)  # 9.5y: no stub period
    assert roll == pytest.approx(0.0, abs=1e-9)
    assert carry == pytest.approx(0.01 * 0.5 / par_duration(0.04, 10) * 1e4, rel=1e-9)
    upward = DiscountCurve(REF, t, np.exp(-(0.03 + 0.001 * t) * t))
    assert carry_roll_down(upward, 10, 0.25, 0.03)[1] > 0  # rolling down a rising curve gains


def test_par_yield_round_trips_the_par_curve() -> None:
    quotes = [ParYieldQuote(t, y) for t, y in {1: 0.04, 2: 0.041, 5: 0.043, 10: 0.045}.items()]
    c = bootstrap(REF, quotes)
    assert par_yield(c, 5) == pytest.approx(0.043, abs=1e-12)


def test_spread_fly_and_zscore() -> None:
    assert spread_bp(0.0485, 0.0502) == pytest.approx(17.0)
    assert butterfly_bp(0.04, 0.045, 0.05) == pytest.approx(0.0)  # a straight line
    hist = list(np.linspace(-1, 1, 41))
    assert zscore(hist, 0.0) == pytest.approx(0.0)
    assert zscore(hist[:10], 0.0) is None
    assert zscore(hist, float(np.std(hist, ddof=1))) == pytest.approx(1.0)
    assert math.isfinite(par_duration(0.0, 5))
