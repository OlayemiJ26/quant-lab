"""Black-Scholes-Merton for European options on a stock or index with a continuous dividend yield.

    call = S e^{-qT} N(d1) - K e^{-rT} N(d2)
    put  = K e^{-rT} N(-d2) - S e^{-qT} N(-d1)
    d1 = (ln(S/K) + (r - q + vol^2/2) T) / (vol sqrt T),  d2 = d1 - vol sqrt T

Rates and the yield are continuously compounded; T is in years. Theta is per year (divide by
365 for a day); vega and rho are per unit (multiply by 0.01 for one vol point or 1% of rate).
The implied-vol solver works on the normalised (undiscounted, forward) price, so a price
round-trips to its vol to about 1e-12 across the usual range of strikes and expiries.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from scipy.optimize import brentq
from scipy.special import ndtr

SQRT_2PI = math.sqrt(2.0 * math.pi)


class Right(StrEnum):
    CALL = "call"
    PUT = "put"


class ImpliedVolError(ValueError):
    """The price is outside what any volatility can produce (below intrinsic or above the cap)."""


@dataclass(frozen=True, slots=True)
class BsInputs:
    spot: float
    strike: float
    expiry: float  # years
    rate: float  # continuously compounded
    div_yield: float  # continuously compounded
    vol: float

    def __post_init__(self) -> None:
        if self.spot <= 0 or self.strike <= 0:
            raise ValueError("spot and strike must be positive")
        if self.expiry <= 0:
            raise ValueError("expiry must be positive")
        if self.vol <= 0:
            raise ValueError("vol must be positive")

    @property
    def forward(self) -> float:
        return self.spot * math.exp((self.rate - self.div_yield) * self.expiry)

    @property
    def discount(self) -> float:
        return math.exp(-self.rate * self.expiry)

    def with_vol(self, vol: float) -> BsInputs:
        return BsInputs(self.spot, self.strike, self.expiry, self.rate, self.div_yield, vol)


def _pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / SQRT_2PI


def _d1d2(x: BsInputs) -> tuple[float, float]:
    sd = x.vol * math.sqrt(x.expiry)
    d1 = (math.log(x.forward / x.strike) + 0.5 * sd * sd) / sd
    return d1, d1 - sd


def black(right: Right, forward: float, strike: float, total_sd: float) -> float:
    """Undiscounted Black price for a forward, with total standard deviation vol * sqrt T."""
    if total_sd <= 0:
        return max(forward - strike, 0.0) if right is Right.CALL else max(strike - forward, 0.0)
    d1 = (math.log(forward / strike) + 0.5 * total_sd * total_sd) / total_sd
    d2 = d1 - total_sd
    if right is Right.CALL:
        return float(forward * ndtr(d1) - strike * ndtr(d2))
    return float(strike * ndtr(-d2) - forward * ndtr(-d1))


def price(right: Right, x: BsInputs) -> float:
    return x.discount * black(right, x.forward, x.strike, x.vol * math.sqrt(x.expiry))


@dataclass(frozen=True, slots=True)
class BsGreeks:
    price: float
    delta: float  # d price / d spot
    gamma: float  # d2 price / d spot2
    vega: float  # d price / d vol, per unit vol
    theta: float  # d price / d calendar time, per year (negative of d/dT)
    rho: float  # d price / d rate, per unit rate
    div_rho: float  # d price / d dividend yield, per unit


def greeks(right: Right, x: BsInputs) -> BsGreeks:
    d1, d2 = _d1d2(x)
    t, s, k, r, q, v = x.expiry, x.spot, x.strike, x.rate, x.div_yield, x.vol
    dq, dr = math.exp(-q * t), math.exp(-r * t)
    sqt = math.sqrt(t)
    gamma = dq * _pdf(d1) / (s * v * sqt)
    vega = s * dq * _pdf(d1) * sqt
    decay = -s * dq * _pdf(d1) * v / (2 * sqt)
    if right is Right.CALL:
        p = s * dq * ndtr(d1) - k * dr * ndtr(d2)
        delta = dq * ndtr(d1)
        theta = decay + q * s * dq * ndtr(d1) - r * k * dr * ndtr(d2)
        rho = k * t * dr * ndtr(d2)
        div_rho = -s * t * dq * ndtr(d1)
    else:
        p = k * dr * ndtr(-d2) - s * dq * ndtr(-d1)
        delta = -dq * ndtr(-d1)
        theta = decay - q * s * dq * ndtr(-d1) + r * k * dr * ndtr(-d2)
        rho = -k * t * dr * ndtr(-d2)
        div_rho = s * t * dq * ndtr(-d1)
    return BsGreeks(float(p), float(delta), gamma, vega, float(theta), float(rho), float(div_rho))


def implied_vol(
    right: Right,
    premium: float,
    spot: float,
    strike: float,
    expiry: float,
    rate: float,
    div_yield: float,
    max_vol: float = 10.0,
) -> float:
    """The volatility at which Black-Scholes gives this premium.

    Solves on the normalised price (premium / discount / forward) for the total standard
    deviation, with Brent's method, which always converges once the price is bracketed."""
    disc = math.exp(-rate * expiry)
    fwd = spot * math.exp((rate - div_yield) * expiry)
    target = premium / disc
    lo = black(right, fwd, strike, 0.0)
    hi = black(right, fwd, strike, max_vol * math.sqrt(expiry))
    tol = 1e-14 * max(fwd, strike)
    if target < lo - tol or target > hi + tol:
        raise ImpliedVolError(
            f"premium {premium:.6g} is outside [{lo * disc:.6g}, {hi * disc:.6g}] "
            f"for strike {strike:g} at {expiry:g}y"
        )
    if target - lo <= tol:
        raise ImpliedVolError(f"premium {premium:.6g} is at intrinsic value; no vol is implied")
    # Solve on the out-of-the-money side, which has no intrinsic value to cancel out
    # (put-call parity: call - put = forward - strike, undiscounted).
    in_the_money = (right is Right.CALL) == (strike < fwd)
    if in_the_money:
        target -= (fwd - strike) if right is Right.CALL else (strike - fwd)
        right = Right.PUT if right is Right.CALL else Right.CALL

    def gap(sd: float) -> float:
        return black(right, fwd, strike, sd) - target

    sd = brentq(gap, 1e-12, max_vol * math.sqrt(expiry), xtol=1e-16, rtol=1e-15, maxiter=300)
    return float(sd) / math.sqrt(expiry)
