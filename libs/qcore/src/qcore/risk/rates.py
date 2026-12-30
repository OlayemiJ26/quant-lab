"""Rates risk and relative value: DV01, key-rate DV01, carry and roll-down, flies.

**DV01 by bump-and-rebuild.** Move the curve's market inputs (the quotes it was
bootstrapped from), rebuild the curve, reprice. That measures risk to things a trader can
hedge, rather than to abstract zero rates. DV01 here is the value change for rates
*falling* 1 bp, from a central difference (half of PV(-1bp) - PV(+1bp)), so a long bond
or a receive-fixed swap has a positive DV01.

**Key-rate DV01**: the same, one input at a time. Because each input is bumped separately
and the parallel bump moves them all, key rates add up to the parallel DV01 (exactly, to
first order; the small gap is convexity).

**Carry and roll-down**, in yield basis points over a horizon h, for a par bond at tenor T
held while the curve stays unchanged:

    carry_bp = (y_T - r_funding) x h / D_mod x 10,000   the coupon earned over funding
    roll_bp  = (y_T - y_{T-h}) x 10,000                  the yield falling as maturity shortens

Their sum is the break-even: how far yields could rise over the horizon before the
position loses money.

**Spreads and butterflies** in bp: 2s10s = y10 - y2; the 2s5s10s fly = 2 y5 - y2 - y10.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from datetime import date

import numpy as np

from qcore.curves.bootstrap import OISQuote, ParYieldQuote, Quote, bootstrap
from qcore.curves.curve import DiscountCurve, FloatArray

Pricer = Callable[[DiscountCurve], float]


def bump_quote(quote: Quote, bp: float) -> Quote:
    """The same quote with its rate moved by ``bp`` basis points."""
    if isinstance(quote, OISQuote):
        return dataclasses.replace(quote, rate=quote.rate + bp * 1e-4)
    if isinstance(quote, ParYieldQuote):
        return dataclasses.replace(quote, par_yield=quote.par_yield + bp * 1e-4)
    raise TypeError(f"cannot bump a {type(quote).__name__}")


def _rebuilt(reference: date, quotes: Sequence[Quote], bumps: Sequence[float]) -> DiscountCurve:
    return bootstrap(reference, [bump_quote(q, b) for q, b in zip(quotes, bumps, strict=True)])


def dv01(pricer: Pricer, reference: date, quotes: Sequence[Quote]) -> float:
    """Value change for every input rate falling 1 bp (central difference)."""
    down = pricer(_rebuilt(reference, quotes, [-1.0] * len(quotes)))
    up = pricer(_rebuilt(reference, quotes, [1.0] * len(quotes)))
    return float(down - up) / 2


def key_rate_dv01(pricer: Pricer, reference: date, quotes: Sequence[Quote]) -> list[float]:
    """DV01 to each input rate on its own, in the order the quotes were given."""
    out = []
    n = len(quotes)
    for i in range(n):
        bump = [0.0] * n
        bump[i] = -1.0
        down = pricer(_rebuilt(reference, quotes, bump))
        bump[i] = 1.0
        up = pricer(_rebuilt(reference, quotes, bump))
        out.append((down - up) / 2)
    return out


def par_yield(curve: DiscountCurve, tenor_years: float, frequency: int = 2) -> float:
    """The coupon at which a bond of this tenor prices at par on ``curve``."""
    q = ParYieldQuote(tenor_years, 0.0, frequency)
    times = np.array(q.payment_times())
    dfs = curve.df(times)
    accruals = np.diff(np.concatenate(([0.0], times)))
    return float((1.0 - dfs[-1]) / np.sum(accruals * dfs))


def par_duration(y: float, tenor_years: float, frequency: int = 2) -> float:
    """Modified duration of a par bond: (1 - (1 + y/f)^(-n)) / y, in years."""
    if abs(y) < 1e-12:
        return tenor_years
    return float((1 - (1 + y / frequency) ** (-tenor_years * frequency)) / y)


def carry_roll_down(
    curve: DiscountCurve, tenor_years: float, horizon_years: float, funding_rate: float
) -> tuple[float, float]:
    """(carry_bp, roll_bp) for a par bond at ``tenor_years`` held ``horizon_years``.

    ``funding_rate`` is the simple rate paid to finance the position over the horizon
    (for example SOFR, or the curve's own forward from 0 to the horizon).
    """
    if not 0 < horizon_years < tenor_years:
        raise ValueError("the horizon must be shorter than the tenor")
    y_t = par_yield(curve, tenor_years)
    y_rolled = par_yield(curve, tenor_years - horizon_years)
    carry = (y_t - funding_rate) * horizon_years / par_duration(y_t, tenor_years) * 1e4
    return carry, (y_t - y_rolled) * 1e4


def spread_bp(short_rate: float, long_rate: float) -> float:
    return (long_rate - short_rate) * 1e4


def butterfly_bp(short_rate: float, belly_rate: float, long_rate: float) -> float:
    """2 x belly - wings, in bp: positive when the belly is high (cheap) against the wings."""
    return (2 * belly_rate - short_rate - long_rate) * 1e4


def zscore(history: Sequence[float] | FloatArray, value: float) -> float | None:
    """(value - mean) / standard deviation of ``history``; None if it has under 20 points."""
    h = np.asarray(history, dtype=float)
    h = h[np.isfinite(h)]
    if h.size < 20:
        return None
    sd = float(np.std(h, ddof=1))
    return None if sd == 0 else (value - float(np.mean(h))) / sd
