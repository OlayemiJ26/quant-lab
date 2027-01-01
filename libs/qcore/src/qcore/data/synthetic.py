"""Synthetic market data, for what no free source publishes: single-name CDS quotes.

Every value made here is labelled ``synthetic=True`` and comes from a fixed seed, so the same
inputs always give the same numbers and nothing synthetic can pass for loaded data. Names are
codes (``SYN-BBB1``), not company names, so none can be mistaken for a real firm.

CDS quotes are anchored to something real: the high-grade corporate spread curve (Treasury
HQM minus Treasuries) on the day. Each name's par spread at each tenor is that curve times a
multiple for its rating, times a fixed factor for the name and a small daily wobble. Lower
ratings get flatter curves, as traded high-yield curves are.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from datetime import date
from itertools import pairwise

CDS_TENORS = (1.0, 2.0, 3.0, 5.0, 7.0, 10.0)
SEED = 20270101


@dataclass(frozen=True, slots=True)
class SyntheticName:
    code: str
    rating: str
    multiple: float  # of the high-grade spread at 5 years
    flatten: float  # 0 keeps the high-grade shape; 1 makes the curve flat at its 5-year level
    recovery: float


NAMES = (
    SyntheticName("SYN-AA1", "AA", 0.55, 0.0, 0.40),
    SyntheticName("SYN-A1", "A", 0.90, 0.0, 0.40),
    SyntheticName("SYN-A2", "A", 1.10, 0.1, 0.40),
    SyntheticName("SYN-BBB1", "BBB", 1.70, 0.2, 0.40),
    SyntheticName("SYN-BBB2", "BBB", 2.20, 0.3, 0.40),
    SyntheticName("SYN-BB1", "BB", 3.80, 0.5, 0.40),
    SyntheticName("SYN-BB2", "BB", 4.60, 0.6, 0.40),
    SyntheticName("SYN-B1", "B", 7.50, 0.8, 0.25),
)


@dataclass(frozen=True, slots=True)
class SyntheticCdsQuote:
    """A par spread for one invented name, tenor and day. ``synthetic`` is always True."""

    code: str
    rating: str
    day: date
    tenor: float  # years
    spread_bp: float
    recovery: float
    synthetic: bool = True


def _unit(*parts: object) -> float:
    """A deterministic number in [0, 1) from the parts and the seed."""
    h = hashlib.sha256("|".join(str(p) for p in (SEED, *parts)).encode()).digest()
    return int.from_bytes(h[:8], "big") / 2**64


def _interp(points: dict[float, float], t: float) -> float:
    ts = sorted(points)
    if t <= ts[0]:
        return points[ts[0]]
    if t >= ts[-1]:
        return points[ts[-1]]
    for a, b in pairwise(ts):
        if a <= t <= b:
            w = (t - a) / (b - a)
            return points[a] * (1 - w) + points[b] * w
    raise AssertionError("unreachable")


def synthetic_cds_quotes(day: date, high_grade_bp: dict[float, float]) -> list[SyntheticCdsQuote]:
    """Par spreads for every name in ``NAMES`` at ``CDS_TENORS``.

    ``high_grade_bp`` maps years to the high-grade corporate spread in bp on ``day`` (from
    Treasury HQM); it sets the level and shape every name scales from.
    """
    if not high_grade_bp or any(not math.isfinite(v) or v <= 0 for v in high_grade_bp.values()):
        raise ValueError("high_grade_bp needs positive spreads by maturity")
    five = _interp(high_grade_bp, 5.0)
    out = []
    for n in NAMES:
        name_factor = 0.9 + 0.2 * _unit(n.code)  # fixed for the name: 0.9 to 1.1
        wobble = 0.97 + 0.06 * _unit(n.code, day.isoformat())  # daily: 0.97 to 1.03
        for t in CDS_TENORS:
            shape = _interp(high_grade_bp, t) / five
            s = five * n.multiple * name_factor * wobble * ((1 - n.flatten) * shape + n.flatten)
            out.append(SyntheticCdsQuote(n.code, n.rating, day, t, round(s, 2), n.recovery))
    return out
