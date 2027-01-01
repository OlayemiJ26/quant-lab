"""Hazard-rate (default intensity) curves: piecewise flat between node dates.

Survival to time t is Q(t) = exp(-integral of the hazard rate from 0 to t). With the hazard
rate flat on each interval (t_{i-1}, t_i], ln Q is linear between nodes: the same curve as
log-linear survival probabilities, which is what the ISDA standard model assumes. Time is
ACT/365F from the reference date, like every Phase 2 curve. Past the last node the last
hazard rate carries on.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]


class InvalidHazardCurveError(ValueError):
    """Raised when a hazard curve's nodes or rates are not usable."""


@dataclass(frozen=True)
class HazardCurve:
    """A survival curve from piecewise-flat hazard rates.

    Attributes:
        reference: the valuation date; Q = 1 there.
        times: node times in years (ACT/365F), strictly increasing and positive.
        hazards: the hazard rate on (previous node, this node]; the first applies from 0.
    """

    reference: date
    times: FloatArray
    hazards: FloatArray
    _t: FloatArray = field(init=False, repr=False, compare=False)
    _cum: FloatArray = field(init=False, repr=False, compare=False)

    def __init__(
        self,
        reference: date,
        times: Sequence[float] | FloatArray,
        hazards: Sequence[float] | FloatArray,
    ):
        t = np.asarray(times, dtype=float)
        h = np.asarray(hazards, dtype=float)
        if t.ndim != 1 or t.shape != h.shape or t.size == 0:
            raise InvalidHazardCurveError("times and hazards must be equal-length, non-empty lists")
        if t[0] <= 0 or np.any(np.diff(t) <= 0):
            raise InvalidHazardCurveError("node times must be positive and strictly increasing")
        if not np.all(np.isfinite(h)) or np.any(h < 0):
            raise InvalidHazardCurveError("hazard rates must be finite and non-negative")
        t.setflags(write=False)
        h.setflags(write=False)
        object.__setattr__(self, "reference", reference)
        object.__setattr__(self, "times", t)
        object.__setattr__(self, "hazards", h)
        grid = np.concatenate(([0.0], t))
        object.__setattr__(self, "_t", grid)
        object.__setattr__(self, "_cum", np.concatenate(([0.0], np.cumsum(h * np.diff(grid)))))

    def time(self, day: date) -> float:
        return (day - self.reference).days / 365.0

    def node_dates(self) -> list[date]:
        return [self.reference + timedelta(days=round(t * 365)) for t in self.times]

    def cumulative(self, t: float) -> float:
        """Integral of the hazard rate from 0 to t."""
        if t <= 0:
            return 0.0
        i = int(np.searchsorted(self._t, t, side="left"))
        if i >= len(self._t):  # past the last node: the last rate carries on
            return float(self._cum[-1] + self.hazards[-1] * (t - self._t[-1]))
        return float(self._cum[i - 1] + self.hazards[i - 1] * (t - self._t[i - 1]))

    def survival(self, t: float) -> float:
        return float(np.exp(-self.cumulative(t)))

    def survival_at(self, day: date) -> float:
        return self.survival(self.time(day))

    def default_probability(self, t: float) -> float:
        return 1.0 - self.survival(t)

    def hazard(self, t: float) -> float:
        """The hazard rate in force just before t (backward flat)."""
        i = min(int(np.searchsorted(self.times, t, side="left")), len(self.hazards) - 1)
        return float(self.hazards[i])

    def with_hazards(self, hazards: Sequence[float] | FloatArray) -> HazardCurve:
        return HazardCurve(self.reference, self.times, hazards)
