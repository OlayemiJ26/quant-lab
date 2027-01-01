"""Heston against QuantLib's analytic engine, the branch-cut problem, and calibration to the
synthetic surface with known parameters."""

from __future__ import annotations

import math
import warnings
from datetime import date

import numpy as np
import pytest
import QuantLib as ql  # noqa: N813 (its usual name)

from qcore.data.synthetic import SURFACE_EXPIRIES, synthetic_vol_surface
from qcore.models.black_scholes import Right
from qcore.models.heston import HestonParams, SurfaceQuote, calibrate, char_fn, price

TODAY = ql.Date(2, 1, 2027)
PARAMS = [
    HestonParams(0.028, 2.1, 0.035, 0.55, -0.68),  # the synthetic surface's shape
    HestonParams(0.09, 0.3, 0.12, 1.2, -0.9),  # slow reversion, high vol of variance
    HestonParams(0.01, 5.0, 0.02, 0.2, 0.3),  # fast reversion, positive correlation
    HestonParams(0.04, 0.5, 0.04, 1.0, -0.9),  # Feller badly broken
]


def ql_price(p: HestonParams, strike: float, days: int, right: Right) -> tuple[float, float]:
    ql.Settings.instance().evaluationDate = TODAY
    dc = ql.Actual365Fixed()
    proc = ql.HestonProcess(
        ql.YieldTermStructureHandle(ql.FlatForward(TODAY, 0.04, dc)),
        ql.YieldTermStructureHandle(ql.FlatForward(TODAY, 0.013, dc)),
        ql.QuoteHandle(ql.SimpleQuote(100.0)),
        p.v0, p.kappa, p.theta, p.sigma, p.rho,
    )  # fmt: skip
    engine = ql.AnalyticHestonEngine(ql.HestonModel(proc), 1e-13, 1_000_000)
    expiry = TODAY + days
    kind = ql.Option.Call if right is Right.CALL else ql.Option.Put
    opt = ql.VanillaOption(ql.PlainVanillaPayoff(kind, strike), ql.EuropeanExercise(expiry))
    opt.setPricingEngine(engine)
    return opt.NPV(), dc.yearFraction(TODAY, expiry)


@pytest.mark.parametrize("p", PARAMS)
def test_prices_match_quantlib(p: HestonParams) -> None:
    """Acceptance: within 1e-8 of QuantLib, one week to twenty years."""
    worst = 0.0
    for days in (7, 30, 182, 365, 1825, 3650, 7300):
        for right in (Right.CALL, Right.PUT):
            for k in (50.0, 80.0, 95.0, 100.0, 110.0, 150.0, 250.0):
                ref, t = ql_price(p, k, days, right)
                ours = float(price(right, 100.0, k, t, 0.04, 0.013, p)[0])
                worst = max(worst, abs(ours - ref))
    assert worst < 1e-8


def test_characteristic_function_basics() -> None:
    p = PARAMS[0]
    assert char_fn(0.0, 1.0, p) == pytest.approx(1.0, abs=1e-15)
    assert char_fn(-1j, 1.0, p) == pytest.approx(1.0, abs=1e-13)  # E[S_T / F] = 1
    # Zero vol of variance is close to Black-Scholes with the average variance.
    q = HestonParams(0.04, 1.0, 0.04, 1e-4, 0.0)
    assert char_fn(1.3, 2.0, q) == pytest.approx(
        np.exp(-0.5 * 0.04 * 2.0 * (1.3**2 + 1.3j)), abs=1e-6
    )


def test_original_form_breaks_at_long_expiries() -> None:
    """Heston's 1993 form crosses the complex log's branch cut; the trap form does not."""
    p = PARAMS[3]
    u = np.linspace(0.0, 40.0, 4001) - 0.5j
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        short = np.abs(char_fn(u, 0.5, p, stable=False) - char_fn(u, 0.5, p))
        long = np.abs(char_fn(u, 10.0, p, stable=False) - char_fn(u, 10.0, p))
    assert np.nanmax(short) < 1e-10
    assert np.nanmax(long) > 0.1
    ref, t = ql_price(p, 100.0, 3650, Right.CALL)
    assert float(price(Right.CALL, 100.0, 100.0, t, 0.04, 0.013, p)[0]) == pytest.approx(
        ref, abs=1e-8
    )


def test_put_call_parity() -> None:
    p = PARAMS[1]
    k = np.linspace(60, 160, 11)
    for t in (0.1, 1.0, 5.0):
        c = price(Right.CALL, 100.0, k, t, 0.04, 0.013, p)
        pu = price(Right.PUT, 100.0, k, t, 0.04, 0.013, p)
        assert c - pu == pytest.approx(
            100 * math.exp(-0.013 * t) - k * math.exp(-0.04 * t), abs=1e-10
        )


def quotes(noise: bool) -> tuple[list[SurfaceQuote], object]:
    s = synthetic_vol_surface(date(2026, 12, 31), noise=noise)
    return [SurfaceQuote(q.expiry, q.strike, q.mid_vol) for q in s.quotes], s


def test_surface_is_labelled_and_complete() -> None:
    _, s = quotes(True)
    assert s.synthetic and s.underlying == "SYN-IDX"
    assert {q.expiry for q in s.quotes} == set(SURFACE_EXPIRIES)
    assert len(s.quotes) >= 100
    assert all(q.bid_vol < q.mid_vol < q.ask_vol for q in s.quotes)
    assert synthetic_vol_surface(date(2026, 12, 31)) == s  # deterministic
    assert synthetic_vol_surface(date(2026, 12, 30)).spot != s.spot


def test_calibration_recovers_true_parameters_without_noise() -> None:
    """Acceptance: to 1e-4 on the noise-free surface."""
    qs, s = quotes(False)
    cal = calibrate(s.spot, s.rate, s.div_yield, qs)
    truth = (s.true_v0, s.true_kappa, s.true_theta, s.true_sigma, s.true_rho)
    assert cal.converged
    assert np.max(np.abs(cal.params.as_array() - np.array(truth))) < 1e-4
    assert cal.rmse_vol < 1e-8


def test_calibration_with_noise_fits_to_the_noise() -> None:
    qs, s = quotes(True)
    cal = calibrate(s.spot, s.rate, s.div_yield, qs)
    assert cal.converged
    assert 0.0008 < cal.rmse_vol < 0.0025  # the noise is 0.15 vol points
    assert abs(cal.params.rho - s.true_rho) < 0.05
    assert abs(cal.params.theta - s.true_theta) < 0.005
    assert set(cal.rmse_by_expiry) == set(SURFACE_EXPIRIES)


def test_svi_fits_the_synthetic_surface_without_arbitrage() -> None:
    """Acceptance: every expiry's SVI fit passes the butterfly check and the fitted smiles
    pass the calendar check over the quoted range of log-moneyness (beyond it, a short expiry's
    smile is extrapolation and is not checked)."""
    from qcore.models.svi import check_calendar, fit_svi

    _, s = quotes(True)
    smiles = []
    for t in SURFACE_EXPIRIES:
        qs = [q for q in s.quotes if q.expiry == t]
        fwd = s.spot * math.exp((s.rate - s.div_yield) * t)
        k = np.log(np.array([q.strike for q in qs]) / fwd)
        fit = fit_svi(k, np.array([q.mid_vol for q in qs]) ** 2 * t, t)
        assert fit.check.ok, t
        assert fit.rmse_vol < 0.003, t
        smiles.append((t, fit.params))
    assert check_calendar(smiles, np.linspace(-0.6, 0.4, 501)).ok
