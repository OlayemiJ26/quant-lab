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


# ---- Synthetic equity vol surface -----------------------------------------------------------
#
# An invented index, "SYN-IDX". Each day's option quotes come from known Heston parameters,
# then get seeded noise and a bid-ask spread, so a calibration can be scored against the truth.

SURFACE_EXPIRIES = (7 / 365, 14 / 365, 1 / 12, 2 / 12, 3 / 12, 6 / 12, 9 / 12, 1.0, 1.5, 2.0)
SURFACE_Z = (-2.6, -2.0, -1.5, -1.0, -0.6, -0.3, 0.0, 0.3, 0.6, 1.0, 1.4, 1.8)
SURFACE_RATE = 0.040  # flat, continuously compounded; stated wherever the surface is shown
SURFACE_DIV = 0.013
TRUE_KAPPA, TRUE_THETA, TRUE_SIGMA, TRUE_RHO = 2.1, 0.035, 0.55, -0.68


@dataclass(frozen=True, slots=True)
class SyntheticOptionQuote:
    expiry: float  # years
    strike: float
    bid_vol: float
    ask_vol: float
    mid_vol: float
    true_vol: float  # before noise: what the known Heston parameters give
    synthetic: bool = True


@dataclass(frozen=True, slots=True)
class SyntheticSurface:
    underlying: str
    day: date
    spot: float
    rate: float
    div_yield: float
    true_v0: float
    true_kappa: float
    true_theta: float
    true_sigma: float
    true_rho: float
    quotes: tuple[SyntheticOptionQuote, ...]
    synthetic: bool = True


def _normal(*parts: object) -> float:
    """A deterministic standard normal draw (Box-Muller on two seeded uniforms)."""
    u1 = max(_unit(*parts, "u1"), 1e-300)
    u2 = _unit(*parts, "u2")
    return math.sqrt(-2 * math.log(u1)) * math.cos(2 * math.pi * u2)


def synthetic_vol_surface(day: date, noise: bool = True) -> SyntheticSurface:
    """The day's SYN-IDX surface. Spot and v0 move from day to day; kappa, theta, sigma and
    rho stay fixed. Noise is 0.15 vol points (standard deviation) on the mid, and the bid-ask
    spread widens for short expiries and far strikes."""
    from qcore.models.black_scholes import Right, implied_vol
    from qcore.models.heston import HestonParams, price

    d = day.isoformat()
    spot = round(5000.0 * math.exp(0.15 * (_unit("spot", d) - 0.5)), 2)
    v0 = 0.028 * (0.7 + 0.7 * _unit("v0", d))
    p = HestonParams(v0, TRUE_KAPPA, TRUE_THETA, TRUE_SIGMA, TRUE_RHO)
    quotes = []
    for t in SURFACE_EXPIRIES:
        fwd = spot * math.exp((SURFACE_RATE - SURFACE_DIV) * t)
        atm = math.sqrt(p.theta + (p.v0 - p.theta) * (1 - math.exp(-p.kappa * t)) / (p.kappa * t))
        strikes = sorted(
            {round(fwd * math.exp(z * atm * math.sqrt(t)) / 5) * 5.0 for z in SURFACE_Z}
        )
        calls = price(Right.CALL, spot, strikes, t, SURFACE_RATE, SURFACE_DIV, p)
        for k, c in zip(strikes, calls, strict=True):
            right = Right.CALL if k >= fwd else Right.PUT
            prem = c if right is Right.CALL else c - math.exp(-SURFACE_RATE * t) * (fwd - k)
            try:
                true_vol = implied_vol(right, prem, spot, k, t, SURFACE_RATE, SURFACE_DIV)
            except ValueError:
                continue  # too far out to carry a price
            z = math.log(k / fwd) / (atm * math.sqrt(t))
            half = 0.0025 + 0.002 * abs(z) + 0.004 * math.sqrt(1 / 12 / t)  # half spread
            mid = true_vol + (0.0015 * _normal("vol", d, t, k) if noise else 0.0)
            if not noise:
                half = 0.0
            quotes.append(SyntheticOptionQuote(t, k, mid - half, mid + half, mid, true_vol))
    return SyntheticSurface(
        "SYN-IDX", day, spot, SURFACE_RATE, SURFACE_DIV,
        v0, TRUE_KAPPA, TRUE_THETA, TRUE_SIGMA, TRUE_RHO, tuple(quotes),
    )  # fmt: skip
