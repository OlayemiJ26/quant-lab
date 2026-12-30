"""A discount curve: the value today of 1 unit paid at each future date.

Everything in rates pricing comes from discount factors D(t). A zero rate, a forward rate
and a par rate are all ways of restating them. The curve stores D at a set of pillar times
and fills in between by interpolating ln D linearly in time ("log-linear"). That choice
means the instantaneous forward rate is constant between pillars, which keeps forwards
positive whenever discount factors fall, and makes each pillar affect only its neighbours
(important for key-rate risk). The trade-off is that forwards jump at each pillar; the
smooth Nelson-Siegel-Svensson fit in ``qcore.curves.nss`` is the tool for reading shape.

Time is measured in years from the curve's reference date, ACT/365F, the usual choice for
curve time. Past the last pillar the curve keeps the last segment's forward rate flat.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import overload

import numpy as np
from numpy.typing import ArrayLike, NDArray

from qcore.data.daycount import DayCount, year_fraction

FloatArray = NDArray[np.float64]


class Compounding(StrEnum):
    """How a rate turns into a discount factor over a time t."""

    CONTINUOUS = "continuous"  # D = exp(-r t)
    ANNUAL = "annual"  # D = (1 + r)^-t
    SEMIANNUAL = "semiannual"  # D = (1 + r/2)^(-2t), the US bond convention
    SIMPLE = "simple"  # D = 1 / (1 + r t), money markets


class InvalidCurveError(ValueError):
    """The pillar times or discount factors cannot form a curve."""


def rate_from_df(df: ArrayLike, t: ArrayLike, compounding: Compounding) -> FloatArray:
    """The rate that discounts by ``df`` over ``t`` years under ``compounding``."""
    d, tt = np.asarray(df, dtype=float), np.asarray(t, dtype=float)
    if compounding is Compounding.CONTINUOUS:
        return np.asarray(-np.log(d) / tt, dtype=np.float64)
    if compounding is Compounding.ANNUAL:
        return np.asarray(d ** (-1.0 / tt) - 1.0, dtype=np.float64)
    if compounding is Compounding.SEMIANNUAL:
        return np.asarray(2.0 * (d ** (-1.0 / (2.0 * tt)) - 1.0), dtype=np.float64)
    return np.asarray((1.0 / d - 1.0) / tt, dtype=np.float64)


def df_from_rate(rate: ArrayLike, t: ArrayLike, compounding: Compounding) -> FloatArray:
    """The discount factor over ``t`` years for ``rate`` under ``compounding``."""
    r, tt = np.asarray(rate, dtype=float), np.asarray(t, dtype=float)
    if compounding is Compounding.CONTINUOUS:
        return np.asarray(np.exp(-r * tt), dtype=np.float64)
    if compounding is Compounding.ANNUAL:
        return np.asarray((1.0 + r) ** (-tt), dtype=np.float64)
    if compounding is Compounding.SEMIANNUAL:
        return np.asarray((1.0 + r / 2.0) ** (-2.0 * tt), dtype=np.float64)
    return np.asarray(1.0 / (1.0 + r * tt), dtype=np.float64)


@dataclass(frozen=True)
class DiscountCurve:
    """Discount factors at pillar times, log-linear in between.

    Args:
        reference: the date the curve is built for; D = 1 there.
        times: pillar times in years from ``reference`` (ACT/365F), strictly increasing, > 0.
        dfs: discount factors at those times, each > 0.
        name: a label such as ``"SONIA"`` or ``"UST"``.

    Examples:
        >>> c = DiscountCurve(date(2026, 1, 2), [1.0, 2.0], [0.96, 0.92])
        >>> round(float(c.df(1.5)), 6)  # geometric mean of 0.96 and 0.92
        0.939787
    """

    reference: date
    times: FloatArray
    dfs: FloatArray
    name: str = ""
    _ln: FloatArray = field(init=False, repr=False, compare=False)
    _t: FloatArray = field(init=False, repr=False, compare=False)

    def __init__(
        self,
        reference: date,
        times: Sequence[float] | FloatArray,
        dfs: Sequence[float] | FloatArray,
        name: str = "",
    ) -> None:
        t = np.asarray(times, dtype=float)
        d = np.asarray(dfs, dtype=float)
        if t.ndim != 1 or t.shape != d.shape or t.size == 0:
            raise InvalidCurveError("times and dfs must be equal-length, non-empty 1-D lists")
        if not np.all(np.isfinite(t)) or not np.all(np.isfinite(d)):
            raise InvalidCurveError("times and dfs must be finite")
        if t[0] <= 0 or np.any(np.diff(t) <= 0):
            raise InvalidCurveError("pillar times must be positive and strictly increasing")
        if np.any(d <= 0):
            raise InvalidCurveError("discount factors must be positive")
        t.setflags(write=False)
        d.setflags(write=False)
        object.__setattr__(self, "reference", reference)
        object.__setattr__(self, "times", t)
        object.__setattr__(self, "dfs", d)
        object.__setattr__(self, "name", name)
        # Internal grid with the anchor D(0) = 1 in front.
        object.__setattr__(self, "_t", np.concatenate(([0.0], t)))
        object.__setattr__(self, "_ln", np.concatenate(([0.0], np.log(d))))

    def time(self, day: date) -> float:
        """Curve time of ``day``: years from the reference date, ACT/365F."""
        return year_fraction(self.reference, day, DayCount.ACT_365F)

    @overload
    def df(self, t: float) -> float: ...
    @overload
    def df(self, t: Sequence[float] | FloatArray) -> FloatArray: ...
    def df(self, t: float | Sequence[float] | FloatArray) -> float | FloatArray:
        """Discount factor at time ``t`` (years). Accepts a number or an array."""
        tt = np.asarray(t, dtype=float)
        if np.any(tt < 0):
            raise ValueError("curve time must not be negative")
        ln = np.interp(tt, self._t, self._ln)
        last_t, last_ln = self._t[-1], self._ln[-1]
        if np.any(tt > last_t):
            # Flat forward past the last pillar: the last segment's slope carries on.
            slope = (self._ln[-1] - self._ln[-2]) / (self._t[-1] - self._t[-2])
            ln = np.where(tt > last_t, last_ln + slope * (tt - last_t), ln)
        out = np.exp(ln)
        return float(out) if out.ndim == 0 else out

    def df_at(self, day: date) -> float:
        """Discount factor for a payment on ``day``."""
        return float(self.df(self.time(day)))

    def zero_rate(
        self,
        t: float | Sequence[float] | FloatArray,
        compounding: Compounding = Compounding.CONTINUOUS,
    ) -> float | FloatArray:
        """Zero (spot) rate to time ``t`` under ``compounding``; at t = 0, the first forward."""
        tt = np.asarray(t, dtype=float)
        safe = np.where(tt > 0, tt, 1e-8)
        out = rate_from_df(self.df(safe), safe, compounding)
        return float(out) if out.ndim == 0 else out

    def forward_rate(self, t1: float, t2: float, accrual: float | None = None) -> float:
        """Simple forward rate from ``t1`` to ``t2``: (D1/D2 - 1) / accrual.

        ``accrual`` is the period's year fraction under the instrument's own day count;
        it defaults to ``t2 - t1`` (curve time).
        """
        if t2 <= t1:
            raise ValueError("t2 must be after t1")
        tau = t2 - t1 if accrual is None else accrual
        return (self.df(t1) / self.df(t2) - 1.0) / tau

    def instantaneous_forward(self, t: float | Sequence[float] | FloatArray) -> float | FloatArray:
        """f(t) = -d ln D / dt. Constant on each segment; the right-hand value at a pillar."""
        tt = np.asarray(t, dtype=float)
        slopes = -np.diff(self._ln) / np.diff(self._t)
        idx = np.clip(np.searchsorted(self._t, tt, side="right") - 1, 0, slopes.size - 1)
        out = slopes[idx]
        return float(out) if out.ndim == 0 else out

    def with_dfs(self, dfs: Sequence[float] | FloatArray) -> DiscountCurve:
        """The same pillars with new discount factors (used when bumping and rebuilding)."""
        return DiscountCurve(self.reference, self.times, dfs, self.name)
