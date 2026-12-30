"""Garman-Kohlhagen against QuantLib, parity and finite differences; smile; forwards."""

import math
from datetime import date

import numpy as np
import pytest

from qcore.curves import DiscountCurve
from qcore.data.calendars import TARGET
from qcore.instruments.fx import carry, forward_outright, forward_points, realised_vol, spot_date
from qcore.models import (
    GKInputs,
    OptionType,
    Smile,
    SmileQuotes,
    atm_dns_strike,
    forward_delta,
    greeks,
    implied_vol,
    price,
)

RD, RF, T = 0.048, 0.021, 0.25


def inputs(
    strike: float = 1.08, vol: float = 0.075, spot: float = 1.0695, t: float = T
) -> GKInputs:
    return GKInputs(spot, strike, t, math.exp(-RD * t), math.exp(-RF * t), vol)


@pytest.mark.parametrize("strike", [0.98, 1.05, 1.08, 1.15])
@pytest.mark.parametrize("kind", list(OptionType))
def test_matches_quantlib_black_calculator(strike: float, kind: OptionType) -> None:
    ql = pytest.importorskip("QuantLib")
    x = inputs(strike)
    qt = ql.Option.Call if kind is OptionType.CALL else ql.Option.Put
    payoff = ql.PlainVanillaPayoff(qt, strike)
    calc = ql.BlackCalculator(payoff, x.forward, x.vol * math.sqrt(T), x.df_dom)
    assert price(kind, x) == pytest.approx(calc.value(), abs=1e-12)


def test_put_call_parity() -> None:
    for k in (0.9, 1.0695, 1.2):
        x = inputs(k)
        lhs = price(OptionType.CALL, x) - price(OptionType.PUT, x)
        assert lhs == pytest.approx(x.df_dom * (x.forward - k), abs=1e-12)


def test_the_spec_example() -> None:
    x = inputs()
    assert price(OptionType.CALL, x) * 1e6 == pytest.approx(14_382, abs=1)  # USD on EUR 1m
    assert greeks(OptionType.CALL, x, RD, RF).spot_delta == pytest.approx(0.4729, abs=1e-4)


@pytest.mark.parametrize("kind", list(OptionType))
def test_greeks_match_finite_differences(kind: OptionType) -> None:
    x = inputs(1.06)
    g = greeks(kind, x, RD, RF)
    h = 1e-4

    def p(spot: float = x.spot, vol: float = x.vol, t: float = T) -> float:
        return price(kind, inputs(1.06, vol, spot, t))

    assert g.spot_delta == pytest.approx(
        (p(spot=x.spot + h) - p(spot=x.spot - h)) / (2 * h), rel=1e-6
    )
    assert g.gamma == pytest.approx(
        (p(spot=x.spot + h) - 2 * p() + p(spot=x.spot - h)) / h**2, rel=1e-4
    )
    assert g.vega == pytest.approx((p(vol=x.vol + h) - p(vol=x.vol - h)) / (2 * h), rel=1e-6)
    assert g.theta == pytest.approx(-(p(t=T + h) - p(t=T - h)) / (2 * h), rel=1e-6)


def test_implied_vol_round_trip() -> None:
    x = inputs(1.1, 0.093)
    assert implied_vol(OptionType.PUT, price(OptionType.PUT, x), x) == pytest.approx(
        0.093, abs=1e-12
    )


def test_smile_quotes_convert_to_strikes_and_back() -> None:
    q = SmileQuotes(atm=0.075, rr25=-0.004, bf25=0.0025, rr10=-0.0075, bf10=0.008)
    f = inputs().forward
    smile = Smile.from_quotes(q, f, T)
    for label, v in q.pillar_vols().items():
        k = smile.strikes[label]
        assert smile.vol(k) == pytest.approx(v, abs=1e-14)
        if label != "ATM":
            kind = OptionType.CALL if label.endswith("C") else OptionType.PUT
            assert forward_delta(kind, f, k, v, T) == pytest.approx(
                int(label[:-1]) / 100, abs=1e-12
            )
    atm = smile.strikes["ATM"]
    assert atm == pytest.approx(atm_dns_strike(f, 0.075, T))
    assert forward_delta(OptionType.CALL, f, atm, 0.075, T) == pytest.approx(
        forward_delta(OptionType.PUT, f, atm, 0.075, T), abs=1e-12
    )
    assert (
        smile.strikes["10P"]
        < smile.strikes["25P"]
        < atm
        < smile.strikes["25C"]
        < smile.strikes["10C"]
    )
    assert q.pillar_vols()["25P"] == pytest.approx(0.0795)


def flat(r: float, ref: date) -> DiscountCurve:
    t = np.linspace(0.02, 5, 250)
    return DiscountCurve(ref, t, np.exp(-r * t))


def test_forward_is_parity_from_the_spot_date() -> None:
    trade = date(2026, 12, 24)
    spot_day = spot_date(trade, TARGET)
    assert spot_day == date(2026, 12, 29)  # 25 and 26 Dec closed
    usd, eur = flat(RD, trade), flat(RF, trade)
    delivery = date(2027, 12, 29)
    f = forward_outright(1.0695, usd, eur, spot_day, delivery)
    tau = usd.time(delivery) - usd.time(spot_day)
    assert f == pytest.approx(1.0695 * math.exp((RD - RF) * tau), rel=1e-13)
    assert forward_points(1.0695, f) == pytest.approx((f - 1.0695) * 1e4)


def test_realised_vol_and_carry() -> None:
    rng = np.random.default_rng(7)
    path = 1.07 * np.exp(np.cumsum(rng.normal(0, 0.08 / math.sqrt(252), 5000)))
    assert realised_vol(path) == pytest.approx(0.08, rel=0.03)
    assert carry(0.048, 0.021) == pytest.approx(0.027)
    with pytest.raises(ValueError):
        realised_vol([1.0, 1.1])
