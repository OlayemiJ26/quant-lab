"""Monte Carlo and Crank-Nicolson against closed forms and QuantLib's engines."""

from __future__ import annotations

import math

import numpy as np
import pytest
import QuantLib as ql  # noqa: N813 (its usual name)

from qcore.models.black_scholes import BsInputs, Right, greeks, price
from qcore.models.heston import HestonParams
from qcore.models.heston import price as heston_price
from qcore.numerics import mc
from qcore.numerics.fd import black_scholes_fd
from qcore.numerics.mc import BarrierKind

TODAY = ql.Date(2, 1, 2027)
DAYS = 360  # twelve fixings 30 days apart
DC = ql.Actual365Fixed()
T = DAYS / 365
X = BsInputs(100.0, 100.0, T, 0.04, 0.013, 0.25)


def process() -> ql.BlackScholesMertonProcess:
    ql.Settings.instance().evaluationDate = TODAY
    return ql.BlackScholesMertonProcess(
        ql.QuoteHandle(ql.SimpleQuote(X.spot)),
        ql.YieldTermStructureHandle(ql.FlatForward(TODAY, X.div_yield, DC)),
        ql.YieldTermStructureHandle(ql.FlatForward(TODAY, X.rate, DC)),
        ql.BlackVolTermStructureHandle(ql.BlackConstantVol(TODAY, ql.NullCalendar(), X.vol, DC)),
    )


def payoff(right: Right, k: float = 100.0) -> ql.PlainVanillaPayoff:
    return ql.PlainVanillaPayoff(ql.Option.Call if right is Right.CALL else ql.Option.Put, k)


# ---- Monte Carlo -----------------------------------------------------------------------------


@pytest.mark.parametrize(("antithetic", "control"), [(False, False), (True, False), (True, True)])
def test_european_mc_within_three_standard_errors(antithetic: bool, control: bool) -> None:
    """Acceptance: within 3 standard errors of the closed form, for each variance reduction."""
    for right in (Right.CALL, Right.PUT):
        for seed in range(3):
            r = mc.european(right, X, 50_000, seed, antithetic, control)
            assert r.within(price(right, X)), (right, seed, r)


def test_error_shrinks_like_one_over_root_n() -> None:
    """Acceptance: four times the paths halves the standard error."""
    se = [mc.european(Right.CALL, X, n, 1, antithetic=False, control=False).std_error
          for n in (10_000, 40_000, 160_000)]  # fmt: skip
    assert se[0] / se[1] == pytest.approx(2.0, rel=0.06)
    assert se[1] / se[2] == pytest.approx(2.0, rel=0.06)
    # The actual error over many seeds follows the reported standard error.
    errs = [
        mc.european(Right.CALL, X, 10_000, s, False, False).price - price(Right.CALL, X)
        for s in range(200)
    ]
    assert np.std(errs) == pytest.approx(se[0], rel=0.15)


def test_control_variates_cut_the_variance() -> None:
    """Acceptance: the reduction is measured. The discounted stock price cuts a European's
    variance several times; the geometric Asian cuts an arithmetic Asian's by hundreds."""
    eu = mc.european(Right.CALL, X, 100_000, 3, antithetic=False, control=True)
    assert eu.variance_ratio is not None and eu.variance_ratio > 3
    asian = mc.arithmetic_asian(Right.CALL, X, 12, 100_000, 3, antithetic=False, control=True)
    assert asian.variance_ratio is not None and asian.variance_ratio > 100
    plain = mc.arithmetic_asian(Right.CALL, X, 12, 100_000, 3, antithetic=False, control=False)
    assert (plain.std_error / asian.std_error) ** 2 == pytest.approx(asian.variance_ratio, rel=0.1)


def asian_option(right: Right, kind: int) -> ql.DiscreteAveragingAsianOption:
    dates = [TODAY + 30 * i for i in range(1, 13)]
    return ql.DiscreteAveragingAsianOption(
        kind, dates, payoff(right), ql.EuropeanExercise(dates[-1])
    )


def test_geometric_asian_closed_form_matches_quantlib() -> None:
    for right in (Right.CALL, Right.PUT):
        opt = asian_option(right, ql.Average.Geometric)
        opt.setPricingEngine(ql.AnalyticDiscreteGeometricAveragePriceAsianEngine(process()))
        assert mc.geometric_asian(right, X, 12) == pytest.approx(opt.NPV(), abs=1e-10)


def test_arithmetic_asian_matches_quantlib_monte_carlo() -> None:
    for right in (Right.CALL, Right.PUT):
        ours = mc.arithmetic_asian(right, X, 12, 200_000, 11)
        opt = asian_option(right, ql.Average.Arithmetic)
        opt.setPricingEngine(
            ql.MCDiscreteArithmeticAPEngine(
                process(), "pseudorandom", antitheticVariate=True, controlVariate=True,
                requiredSamples=200_000, seed=42,
            )
        )  # fmt: skip
        combined = math.hypot(ours.std_error, opt.errorEstimate())
        assert abs(ours.price - opt.NPV()) < 3 * combined
        assert ours.std_error < 0.002  # a fifth of a cent on a 100 notional


BARRIERS = [
    (BarrierKind.DOWN_OUT, 85.0), (BarrierKind.UP_OUT, 130.0),
    (BarrierKind.DOWN_IN, 85.0), (BarrierKind.UP_IN, 130.0),
]  # fmt: skip


def ql_barrier(kind: BarrierKind, level: float, right: Right) -> float:
    bt = {
        BarrierKind.DOWN_OUT: ql.Barrier.DownOut, BarrierKind.UP_OUT: ql.Barrier.UpOut,
        BarrierKind.DOWN_IN: ql.Barrier.DownIn, BarrierKind.UP_IN: ql.Barrier.UpIn,
    }[kind]  # fmt: skip
    opt = ql.BarrierOption(bt, level, 0.0, payoff(right), ql.EuropeanExercise(TODAY + DAYS))
    opt.setPricingEngine(ql.AnalyticBarrierEngine(process()))
    return float(opt.NPV())


@pytest.mark.parametrize(("kind", "level"), BARRIERS)
def test_barriers_match_quantlib_analytic(kind: BarrierKind, level: float) -> None:
    for right in (Right.CALL, Right.PUT):
        ref = ql_barrier(kind, level, right)
        assert mc.barrier(right, X, level, kind, n=100_000, seed=5).within(ref)
        fd = black_scholes_fd(right, X, barrier=level, barrier_kind=kind)
        assert fd.price == pytest.approx(ref, abs=1e-4)


def test_barrier_without_bridge_is_biased_towards_survival() -> None:
    ref = ql_barrier(BarrierKind.DOWN_OUT, 85.0, Right.CALL)
    coarse = mc.barrier(
        Right.CALL, X, 85.0, BarrierKind.DOWN_OUT, steps=12, n=200_000, bridge=False
    )
    bridged = mc.barrier(Right.CALL, X, 85.0, BarrierKind.DOWN_OUT, steps=12, n=200_000)
    assert coarse.price - ref > 5 * coarse.std_error
    assert bridged.within(ref)


def test_heston_mc_matches_the_analytic_price() -> None:
    p = HestonParams(0.028, 2.1, 0.035, 0.55, -0.68)
    ref = float(heston_price(Right.CALL, 100.0, 100.0, 1.0, 0.04, 0.013, p)[0])
    r = mc.heston_european(
        Right.CALL, 100.0, 100.0, 1.0, 0.04, 0.013, p, steps=200, n=200_000, seed=3
    )
    assert r.within(ref)


# ---- American options ------------------------------------------------------------------------


def ql_american(right: Right) -> float:
    opt = ql.VanillaOption(payoff(right), ql.AmericanExercise(TODAY, TODAY + DAYS))
    opt.setPricingEngine(ql.FdBlackScholesVanillaEngine(process(), 2000, 2000))
    return float(opt.NPV())


def test_american_fd_matches_quantlib() -> None:
    for right in (Right.CALL, Right.PUT):
        ref = ql_american(right)
        assert black_scholes_fd(right, X, american=True).price == pytest.approx(ref, abs=2e-4)
    put_premium = black_scholes_fd(Right.PUT, X, american=True).price - price(Right.PUT, X)
    assert put_premium > 0.2  # early exercise is worth something for a put with rates at 4%


def test_longstaff_schwartz_put() -> None:
    """A lower bound: at most a few cents below the FD price, not above it by more than noise."""
    ref = ql_american(Right.PUT)
    r = mc.american_lsm(Right.PUT, X, steps=50, n=100_000, seed=2)
    assert ref - 0.03 < r.price < ref + 3 * r.std_error


# ---- Finite differences ----------------------------------------------------------------------


def test_fd_european_price_greeks_and_order() -> None:
    for right in (Right.CALL, Right.PUT):
        fd = black_scholes_fd(right, X)
        g = greeks(right, X)
        assert fd.price == pytest.approx(g.price, abs=1e-4)
        assert fd.delta == pytest.approx(g.delta, abs=1e-4)
        assert fd.gamma == pytest.approx(g.gamma, abs=1e-4)
    # Second order in space: halving the step cuts the error by four.
    exact = price(Right.CALL, X)
    errs = [abs(black_scholes_fd(Right.CALL, X, space_steps=n, time_steps=n // 2).price - exact)
            for n in (200, 400, 800)]  # fmt: skip
    assert errs[0] / errs[1] == pytest.approx(4.0, rel=0.1)
    assert errs[1] / errs[2] == pytest.approx(4.0, rel=0.1)


def test_rannacher_steps_remove_the_gamma_ringing() -> None:
    """Plain Crank-Nicolson with big time steps rings at the strike; gamma goes wrong."""
    short = BsInputs(100.0, 100.0, 0.05, 0.04, 0.013, 0.25)
    exact = greeks(Right.CALL, short).gamma
    plain = black_scholes_fd(Right.CALL, short, time_steps=10, rannacher=0)
    damped = black_scholes_fd(Right.CALL, short, time_steps=10, rannacher=2)
    assert abs(plain.gamma - exact) > 10 * abs(damped.gamma - exact)
