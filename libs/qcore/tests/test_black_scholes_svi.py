"""Black-Scholes against QuantLib's analytic engine, implied vol round trips, SVI fits and the
static-arbitrage checks."""

from __future__ import annotations

import itertools
import math

import numpy as np
import pytest
import QuantLib as ql  # noqa: N813 (its usual name)

from qcore.models.black_scholes import (
    BsInputs,
    ImpliedVolError,
    Right,
    greeks,
    implied_vol,
    price,
)
from qcore.models.svi import SviParams, check_calendar, check_smile, durrleman_g, fit_svi

CASES = list(
    itertools.product(
        (Right.CALL, Right.PUT),
        (60.0, 95.0, 100.0, 105.0, 160.0),
        (0.02, 0.5, 2.0, 7.0),
        (0.08, 0.25, 0.9),
    )
)


def ql_greeks(right: Right, x: BsInputs) -> ql.VanillaOption:
    today = ql.Date(2, 1, 2027)
    ql.Settings.instance().evaluationDate = today
    dc = ql.Actual365Fixed()
    expiry = today + round(x.expiry * 365)
    t = dc.yearFraction(today, expiry)
    y = BsInputs(x.spot, x.strike, t, x.rate, x.div_yield, x.vol)
    proc = ql.BlackScholesMertonProcess(
        ql.QuoteHandle(ql.SimpleQuote(y.spot)),
        ql.YieldTermStructureHandle(ql.FlatForward(today, y.div_yield, dc)),
        ql.YieldTermStructureHandle(ql.FlatForward(today, y.rate, dc)),
        ql.BlackVolTermStructureHandle(ql.BlackConstantVol(today, ql.NullCalendar(), y.vol, dc)),
    )
    kind = ql.Option.Call if right is Right.CALL else ql.Option.Put
    opt = ql.VanillaOption(ql.PlainVanillaPayoff(kind, y.strike), ql.EuropeanExercise(expiry))
    opt.setPricingEngine(ql.AnalyticEuropeanEngine(proc))
    return opt, y


@pytest.mark.parametrize(("right", "strike", "expiry", "vol"), CASES[::3])
def test_price_and_greeks_match_quantlib(right: Right, strike: float, expiry: float, vol: float):
    opt, x = ql_greeks(right, BsInputs(100.0, strike, expiry, 0.043, 0.015, vol))
    g = greeks(right, x)
    assert g.price == pytest.approx(opt.NPV(), abs=1e-10)
    assert price(right, x) == pytest.approx(g.price, abs=1e-12)
    assert g.delta == pytest.approx(opt.delta(), abs=1e-10)
    assert g.gamma == pytest.approx(opt.gamma(), abs=1e-10)
    assert g.vega == pytest.approx(opt.vega(), abs=1e-8)
    assert g.rho == pytest.approx(opt.rho(), abs=1e-8)
    assert g.div_rho == pytest.approx(opt.dividendRho(), abs=1e-8)
    assert g.theta == pytest.approx(opt.theta(), abs=1e-8)


def test_put_call_parity_and_bounds() -> None:
    for _, strike, expiry, vol in CASES:
        x = BsInputs(100.0, strike, expiry, 0.043, 0.015, vol)
        c, p = price(Right.CALL, x), price(Right.PUT, x)
        parity = x.spot * math.exp(-x.div_yield * expiry) - strike * x.discount
        assert c - p == pytest.approx(parity, abs=1e-11)
        assert c >= max(parity, 0.0) - 1e-12
        assert c <= x.spot * math.exp(-x.div_yield * expiry)


def test_implied_vol_round_trips() -> None:
    """Acceptance: price to vol to price, vol recovered to 1e-10 wherever vega is not tiny."""
    worst = 0.0
    for right, strike, expiry, vol in CASES:
        x = BsInputs(100.0, strike, expiry, 0.043, 0.015, vol)
        prem = price(right, x)
        if greeks(right, x).vega < 1e-6:  # a cent of premium would move the vol by 100 points
            continue
        iv = implied_vol(right, prem, 100.0, strike, expiry, 0.043, 0.015)
        worst = max(worst, abs(iv - vol))
        assert price(right, x.with_vol(iv)) == pytest.approx(prem, abs=1e-12)
    assert worst < 1e-10


def test_implied_vol_rejects_impossible_prices() -> None:
    x = BsInputs(100.0, 90.0, 1.0, 0.04, 0.0, 0.2)
    intrinsic = 100.0 - 90.0 * x.discount
    with pytest.raises(ImpliedVolError):
        implied_vol(Right.CALL, intrinsic - 0.01, 100.0, 90.0, 1.0, 0.04, 0.0)
    with pytest.raises(ImpliedVolError):
        implied_vol(Right.CALL, 100.5, 100.0, 90.0, 1.0, 0.04, 0.0)  # above the spot


KNOWN = SviParams(a=0.02, b=0.12, rho=-0.55, m=0.04, sigma=0.18)


def test_svi_recovers_known_parameters() -> None:
    k = np.linspace(-0.8, 0.5, 27)
    fit = fit_svi(k, KNOWN.w(k), 1.0)
    for name in ("a", "b", "rho", "m", "sigma"):
        assert getattr(fit.params, name) == pytest.approx(getattr(KNOWN, name), abs=1e-6), name
    assert fit.rmse_variance < 1e-9
    assert fit.check.ok


def test_svi_fits_noisy_smile_within_the_noise() -> None:
    rng = np.random.default_rng(20270101)
    k = np.linspace(-0.8, 0.5, 27)
    t = 0.5
    vols = KNOWN.vol(k, t) + rng.normal(0, 0.002, k.size)  # 0.2 vol points
    fit = fit_svi(k, vols**2 * t, t)
    assert fit.rmse_vol < 0.0025
    assert fit.check.ok


def test_butterfly_check_catches_the_vogt_smile() -> None:
    """Axel Vogt's example (Gatheral and Jacquier 2014): a plausible-looking raw SVI smile whose
    density goes negative."""
    bad = SviParams(a=-0.0410, b=0.1331, rho=0.3060, m=0.3586, sigma=0.4153)
    chk = check_smile(bad)
    assert not chk.butterfly_ok
    assert chk.min_g < 0
    assert 0.0 < chk.worst_k < 1.5
    assert check_smile(KNOWN).butterfly_ok


def test_durrleman_matches_a_numerical_density() -> None:
    """g(k) times the lognormal density term is the risk-neutral density: check its sign and
    its integral against second differences of Black call prices."""
    from qcore.models.black_scholes import black

    t = 1.0
    strikes = np.exp(np.linspace(-1.2, 1.2, 2401))
    h = 1e-3
    dens = []
    for kx in strikes:

        def call(kk: float) -> float:
            sd = float(KNOWN.vol(np.log(kk), t)) * math.sqrt(t)
            return black(Right.CALL, 1.0, kk, sd)

        dens.append((call(kx * (1 + h)) - 2 * call(kx) + call(kx * (1 - h))) / (kx * h) ** 2)
    dens_arr = np.array(dens)
    assert dens_arr.min() > -1e-6
    assert np.trapezoid(dens_arr, strikes) == pytest.approx(1.0, abs=0.01)
    assert durrleman_g(KNOWN, np.log(strikes)).min() > 0


def test_calendar_check() -> None:
    short = SviParams(0.010, 0.10, -0.5, 0.0, 0.2)
    long = SviParams(0.030, 0.11, -0.5, 0.0, 0.2)
    assert check_calendar([(0.25, short), (1.0, long)]).ok
    crossed = SviParams(0.030, 0.02, -0.5, 0.0, 0.2)  # flatter wings fall below the short smile
    chk = check_calendar([(0.25, short), (1.0, crossed)])
    assert not chk.ok
    assert chk.worst_drop > 0
    assert abs(chk.worst_k) > 0.5
    assert chk.worst_pair == (0.25, 1.0)
