"""Garman-Kohlhagen: Black-Scholes for currency options, and FX smile conventions.

A currency pays its own interest rate, like a stock paying a continuous dividend, so the
FX forward is F = S x D_for / D_dom and a European option on the pair is Black's formula
on that forward, discounted at the domestic (quote currency) rate:

    call = D_dom x [F N(d1) - K N(d2)],   put = D_dom x [K N(-d2) - F N(-d1)]
    d1,2 = (ln(F/K) +- sigma^2 T / 2) / (sigma sqrt T)

Prices are in domestic currency per unit of foreign notional: for EUR/USD, USD per EUR.

**Deltas.** FX markets quote vols by delta, not strike. The two common deltas are the
spot delta, D_for x N(d1) for a call, and the forward delta, N(d1). Both are "premium
unadjusted" here, the convention for EUR/USD, GBP/USD and EUR/GBP (pairs where the premium
is paid in the quote currency). Premium-adjusted deltas (USD/JPY and others) are left out.

**ATM** is the delta-neutral straddle strike: K = F exp(sigma^2 T / 2), where a call and a
put have equal and opposite deltas.

**Smile from quotes.** Brokers quote ATM vol, the 25-delta risk reversal RR (call vol minus
put vol) and the 25-delta butterfly BF (average wing vol minus ATM). On the "smile
strangle" reading used here:

    sigma(25d call) = ATM + BF + RR/2,   sigma(25d put) = ATM + BF - RR/2

and the same at 10 delta. (The "broker strangle" reading needs an extra solve and is a
known simplification left out; it shifts BF by a few hundredths of a vol.)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq
from scipy.stats import norm


class OptionType(StrEnum):
    CALL = "call"
    PUT = "put"


@dataclass(frozen=True)
class GKInputs:
    """Everything a European FX option price needs.

    Args:
        spot: units of domestic per unit of foreign (EUR/USD 1.0695 = USD per EUR).
        strike: same units.
        expiry: years to expiry.
        df_dom: domestic discount factor to the delivery date.
        df_for: foreign discount factor to the delivery date.
        vol: annualised volatility, decimal.
    """

    spot: float
    strike: float
    expiry: float
    df_dom: float
    df_for: float
    vol: float

    @property
    def forward(self) -> float:
        return self.spot * self.df_for / self.df_dom

    def _d(self) -> tuple[float, float]:
        sd = self.vol * math.sqrt(self.expiry)
        d1 = (math.log(self.forward / self.strike) + 0.5 * sd * sd) / sd
        return d1, d1 - sd


def price(kind: OptionType, x: GKInputs) -> float:
    """Premium in domestic currency per unit of foreign notional."""
    d1, d2 = x._d()
    f, k = x.forward, x.strike
    if kind is OptionType.CALL:
        return float(x.df_dom * (f * norm.cdf(d1) - k * norm.cdf(d2)))
    return float(x.df_dom * (k * norm.cdf(-d2) - f * norm.cdf(-d1)))


@dataclass(frozen=True)
class Greeks:
    spot_delta: float  # d price / d spot
    forward_delta: float  # N(d1) for a call, -N(-d1) for a put
    gamma: float  # d2 price / d spot2
    vega: float  # d price / d vol, per 1.00 of vol (divide by 100 for one vol point)
    theta: float  # d price / d calendar time, per year, rates held fixed (negative: decay)


def greeks(kind: OptionType, x: GKInputs, rd: float, rf: float) -> Greeks:
    """Analytic Greeks. ``rd`` and ``rf`` are the continuous rates behind the two discount
    factors, used for theta only (rates held constant as time passes)."""
    d1, d2 = x._d()
    sq = math.sqrt(x.expiry)
    pdf = norm.pdf(d1)
    s, k = x.spot, x.strike
    if kind is OptionType.CALL:
        fwd_delta = float(norm.cdf(d1))
        theta = (
            -x.df_for * s * pdf * x.vol / (2 * sq)
            + rf * x.df_for * s * norm.cdf(d1)
            - rd * x.df_dom * k * norm.cdf(d2)
        )
    else:
        fwd_delta = float(-norm.cdf(-d1))
        theta = (
            -x.df_for * s * pdf * x.vol / (2 * sq)
            - rf * x.df_for * s * norm.cdf(-d1)
            + rd * x.df_dom * k * norm.cdf(-d2)
        )
    return Greeks(
        spot_delta=x.df_for * fwd_delta,
        forward_delta=fwd_delta,
        gamma=float(x.df_for * pdf / (s * x.vol * sq)),
        vega=float(x.df_for * s * pdf * sq),
        theta=float(theta),
    )


def implied_vol(kind: OptionType, premium: float, x: GKInputs) -> float:
    """The vol that reproduces ``premium`` (``x.vol`` is ignored)."""

    def diff(v: float) -> float:
        return price(kind, GKInputs(x.spot, x.strike, x.expiry, x.df_dom, x.df_for, v)) - premium

    return float(brentq(diff, 1e-6, 5.0, xtol=1e-14))


# --- delta conventions and the smile ---------------------------------------------------


def atm_dns_strike(forward: float, vol: float, expiry: float) -> float:
    """Delta-neutral straddle strike: call and put deltas cancel there."""
    return forward * math.exp(0.5 * vol * vol * expiry)


def strike_from_forward_delta(
    delta: float, kind: OptionType, forward: float, vol: float, expiry: float
) -> float:
    """Strike with the given (unadjusted) forward delta: 0.25 for a 25-delta call,
    0.25 (as a size) for a 25-delta put."""
    if not 0 < delta < 1:
        raise ValueError("delta must be between 0 and 1")
    sd = vol * math.sqrt(expiry)
    d1 = norm.ppf(delta) if kind is OptionType.CALL else -norm.ppf(delta)
    return forward * math.exp(-d1 * sd + 0.5 * sd * sd)


def forward_delta(
    kind: OptionType, forward: float, strike: float, vol: float, expiry: float
) -> float:
    sd = vol * math.sqrt(expiry)
    d1 = (math.log(forward / strike) + 0.5 * sd * sd) / sd
    return float(norm.cdf(d1)) if kind is OptionType.CALL else float(norm.cdf(-d1))


@dataclass(frozen=True)
class SmileQuotes:
    """Market-style smile quotes for one expiry, vols as decimals (0.075 = 7.5%)."""

    atm: float
    rr25: float
    bf25: float
    rr10: float | None = None
    bf10: float | None = None

    def pillar_vols(self) -> dict[str, float]:
        """Vols at the quoted deltas: 10P, 25P, ATM, 25C, 10C (10-delta only if quoted)."""
        out = {
            "25P": self.atm + self.bf25 - self.rr25 / 2,
            "ATM": self.atm,
            "25C": self.atm + self.bf25 + self.rr25 / 2,
        }
        if self.rr10 is not None and self.bf10 is not None:
            out = {
                "10P": self.atm + self.bf10 - self.rr10 / 2,
                **out,
                "10C": self.atm + self.bf10 + self.rr10 / 2,
            }
        return out


@dataclass(frozen=True)
class Smile:
    """A smile for one expiry: vol as a smooth function of strike through the pillars.

    The pillars are placed at their strikes (25-delta call strike, ATM strike, ...), then a
    shape-preserving cubic (PCHIP) in log-moneyness joins them, flat beyond the wings.
    """

    forward: float
    expiry: float
    pillars: dict[str, float]  # label -> vol
    strikes: dict[str, float]  # label -> strike

    @classmethod
    def from_quotes(cls, quotes: SmileQuotes, forward: float, expiry: float) -> Smile:
        vols = quotes.pillar_vols()
        strikes = {}
        for label, v in vols.items():
            if label == "ATM":
                strikes[label] = atm_dns_strike(forward, v, expiry)
            else:
                kind = OptionType.CALL if label.endswith("C") else OptionType.PUT
                strikes[label] = strike_from_forward_delta(
                    int(label[:-1]) / 100, kind, forward, v, expiry
                )
        return cls(forward, expiry, vols, strikes)

    def vol(self, strike: float) -> float:
        labels = sorted(self.strikes, key=lambda k: self.strikes[k])
        x = np.log(np.array([self.strikes[k] for k in labels]) / self.forward)
        y = np.array([self.pillars[k] for k in labels])
        z = math.log(strike / self.forward)
        z = min(max(z, x[0]), x[-1])
        return float(PchipInterpolator(x, y)(z))
