"""Raw SVI smiles per expiry, and the checks that a surface of them has no static arbitrage.

Raw SVI (Gatheral 2004) gives total implied variance w = vol^2 T at log-moneyness k = ln(K/F):

    w(k) = a + b (rho (k - m) + sqrt((k - m)^2 + sigma^2))

Five numbers per expiry: a sets the level, b the slope of the wings, rho their tilt, m shifts the
smile, sigma rounds its bottom. The fit is the quasi-explicit method (Zeliade 2009): for fixed
(m, sigma) the smile is linear in three numbers, which a small constrained least squares
solves exactly; an outer search then picks (m, sigma).

Checks:
- Butterfly (Durrleman's condition): g(k) >= 0 everywhere, equivalent to a non-negative
  density of the terminal price.
- Calendar: total variance must not fall with expiry at any fixed k.
- Wings: slopes b(1 + rho) and b(1 - rho) at most 2 (Roger Lee's moment bound).
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy.optimize import minimize

F = NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class SviParams:
    a: float
    b: float
    rho: float
    m: float
    sigma: float

    def __post_init__(self) -> None:
        if self.b < 0 or not -1 < self.rho < 1 or self.sigma <= 0:
            raise ValueError(f"invalid SVI parameters {self}")

    def w(self, k: ArrayLike) -> F:
        x = np.asarray(k, dtype=float) - self.m
        return np.asarray(self.a + self.b * (self.rho * x + np.sqrt(x * x + self.sigma**2)), float)

    def dw(self, k: ArrayLike) -> F:
        x = np.asarray(k, dtype=float) - self.m
        return np.asarray(self.b * (self.rho + x / np.sqrt(x * x + self.sigma**2)), float)

    def d2w(self, k: ArrayLike) -> F:
        x = np.asarray(k, dtype=float) - self.m
        return np.asarray(self.b * self.sigma**2 / (x * x + self.sigma**2) ** 1.5, float)

    def vol(self, k: ArrayLike, expiry: float) -> F:
        return np.sqrt(np.maximum(self.w(k), 0.0) / expiry)

    @property
    def min_variance(self) -> float:
        """The lowest total variance, a + b sigma sqrt(1 - rho^2); must not be negative."""
        return self.a + self.b * self.sigma * float(np.sqrt(1 - self.rho**2))


def durrleman_g(p: SviParams, k: ArrayLike) -> F:
    """Durrleman's function; the smile is free of butterfly arbitrage where it is >= 0."""
    k = np.asarray(k, dtype=float)
    w, w1, w2 = p.w(k), p.dw(k), p.d2w(k)
    return np.asarray((1 - k * w1 / (2 * w)) ** 2 - w1 * w1 / 4 * (1 / w + 0.25) + w2 / 2, float)


@dataclass(frozen=True, slots=True)
class SmileCheck:
    butterfly_ok: bool
    min_g: float
    worst_k: float
    positive_variance: bool
    wings_ok: bool

    @property
    def ok(self) -> bool:
        return self.butterfly_ok and self.positive_variance and self.wings_ok


CHECK_GRID = np.linspace(-1.5, 1.5, 3001)


def check_grid(k: ArrayLike, n: int = 121) -> F:
    """Log-moneyness from two quoted ranges below the lowest quote to two above the highest."""
    kk = np.asarray(k, dtype=float)
    span = float(kk.max() - kk.min())
    return np.linspace(kk.min() - 2 * span, kk.max() + 2 * span, n)


def check_smile(p: SviParams, grid: ArrayLike = CHECK_GRID) -> SmileCheck:
    k = np.asarray(grid, dtype=float)
    positive = p.min_variance > 0
    g = durrleman_g(p, k) if positive else np.full_like(k, -np.inf)
    i = int(np.argmin(g))
    wings = p.b * (1 + abs(p.rho)) <= 2 + 1e-12
    return SmileCheck(bool(g[i] >= -1e-9), float(g[i]), float(k[i]), positive, bool(wings))


@dataclass(frozen=True, slots=True)
class CalendarCheck:
    ok: bool
    worst_drop: float  # largest fall in total variance between consecutive expiries (0 if none)
    worst_k: float
    worst_pair: tuple[float, float]


def check_calendar(
    smiles: Sequence[tuple[float, SviParams]], grid: ArrayLike = CHECK_GRID
) -> CalendarCheck:
    """Total variance must rise (weakly) with expiry at every log-moneyness on the grid."""
    k = np.asarray(grid, dtype=float)
    ordered = sorted(smiles, key=lambda s: s[0])
    worst, wk, pair = 0.0, 0.0, (0.0, 0.0)
    for (t0, p0), (t1, p1) in itertools.pairwise(ordered):
        drop = p0.w(k) - p1.w(k)
        i = int(np.argmax(drop))
        if drop[i] > worst:
            worst, wk, pair = float(drop[i]), float(k[i]), (t0, t1)
    return CalendarCheck(worst <= 1e-12, worst, wk, pair)


@dataclass(frozen=True, slots=True)
class SviFit:
    params: SviParams
    rmse_variance: float  # root mean square error in total variance
    rmse_vol: float  # in implied vol, at this expiry
    check: SmileCheck


def _inner(y: F, w: F, weights: F, sigma: float, w_max: float) -> tuple[float, float, float, float]:
    """For fixed (m, sigma): w ~ a + d y + c sqrt(y^2 + 1) with y = (k - m) / sigma, solved
    exactly under the constraints |d| <= c (b >= 0, |rho| <= 1), |d| <= 2 sigma - c (Roger
    Lee's bound on the wing slopes, b (1 + |rho|) <= 2) and 0 <= a <= max w.

    The feasible set is a prism, so the answer is the unconstrained least squares if that is
    feasible, otherwise the best feasible solution with some constraints held as equalities:
    all 41 sets of one to three active constraints are solved (3 x 3 systems, microseconds)."""
    z = np.sqrt(y * y + 1)
    x = np.column_stack([np.ones_like(y), y, z]) * weights[:, None]
    t = w * weights
    q, g = x.T @ x, x.T @ t
    rows = np.array([[0, 1, -1], [0, -1, -1], [0, 1, 1], [0, -1, 1], [-1, 0, 0], [1, 0, 0]], float)
    rhs = np.array([0, 0, 2 * sigma, 2 * sigma, 0, w_max])

    def sse(v: F) -> float:
        return float(np.sum((x @ v - t) ** 2))

    def feasible(v: F) -> bool:
        return bool(np.all(rows @ v <= rhs + 1e-12))

    v0 = np.linalg.lstsq(q, g, rcond=None)[0]
    if feasible(v0):
        return float(v0[0]), float(v0[1]), float(v0[2]), sse(v0)
    # All active sets at once: a batch of 6 x 6 KKT systems. Unused constraint slots get an
    # identity row in the multiplier block, so their multiplier is zero.
    kkt = np.zeros((len(ACTIVE_SETS), 6, 6))
    rhs_b = np.zeros((len(ACTIVE_SETS), 6))
    kkt[:, :3, :3] = q
    rhs_b[:, :3] = g
    for j, act in enumerate(ACTIVE_SETS):
        for slot in range(3):
            if slot < len(act):
                kkt[j, :3, 3 + slot] = rows[act[slot]]
                kkt[j, 3 + slot, :3] = rows[act[slot]]
                rhs_b[j, 3 + slot] = rhs[act[slot]]
            else:
                kkt[j, 3 + slot, 3 + slot] = 1.0
    sols = _batch_solve(kkt, rhs_b)
    vs = sols[:, :3]
    ok = np.all(vs @ rows.T <= rhs + 1e-12, axis=1)
    if not ok.any():
        raise AssertionError("no feasible active set")  # a vertex of the prism always is
    errs = np.full(len(vs), np.inf)
    errs[ok] = np.sum((vs[ok] @ x.T - t) ** 2, axis=1)
    best_v = vs[int(np.argmin(errs))]
    return float(best_v[0]), float(best_v[1]), float(best_v[2]), float(errs.min())


ACTIVE_SETS = [c for n in (1, 2, 3) for c in itertools.combinations(range(6), n)]


def _batch_solve(a: F, b: F) -> F:
    """Solve each system; a singular one (parallel constraints) gets NaNs, which fail the
    feasibility test and so drop out."""
    out = np.full(b.shape, np.nan)
    good = np.abs(np.linalg.det(a)) > 1e-300
    out[good] = np.linalg.solve(a[good], b[good][..., None])[..., 0]
    return out


def fit_svi(
    k: ArrayLike,
    total_variance: ArrayLike,
    expiry: float,
    weights: ArrayLike | None = None,
) -> SviFit:
    """Fit raw SVI to one expiry's total variances at log-moneyness k."""
    kk = np.asarray(k, dtype=float)
    ww = np.asarray(total_variance, dtype=float)
    if kk.shape != ww.shape or kk.size < 5:
        raise ValueError("need at least five points with matching k and variance")
    wt = np.ones_like(kk) if weights is None else np.asarray(weights, dtype=float)
    w_max = float(ww.max())

    # sigma has a floor of a twentieth of the quoted range, so the fit cannot shrink the
    # smile's bottom into a kink that chases one noisy quote.
    sigma_min = 0.05 * float(kk.max() - kk.min())

    # Durrleman's condition is enforced by a penalty on a grid reaching two quoted ranges
    # beyond each end, and reported on the same grid: past that, a smile is extrapolation.
    span = float(kk.max() - kk.min())
    grid = check_grid(kk)
    weight = float(np.mean(ww)) ** 2 * kk.size * 1e6

    def params(v: F) -> tuple[SviParams | None, float]:
        m, sigma = float(v[0]), sigma_min + float(np.exp(v[1]))
        a, d, c, sse = _inner((kk - m) / sigma, ww, wt, sigma, w_max)
        if c <= 0:
            return None, sse
        rho = float(np.clip(d / c, -1 + 1e-12, 1 - 1e-12))
        return SviParams(a, c / sigma, rho, m, sigma), sse

    def outer(v: F) -> float:
        p, sse = params(v)
        if p is None or p.min_variance <= 0:
            return sse + weight
        g = durrleman_g(p, grid)
        return sse + weight * float(np.sum(np.minimum(g, 0.0) ** 2))

    best: tuple[float, F] | None = None
    coarse = {"xatol": 1e-4, "fatol": 1e-14, "maxiter": 400}
    for m0 in np.linspace(kk.min() + 0.25 * span, kk.max() - 0.25 * span, 3):
        for s0 in (0.08, 0.4):
            res = minimize(outer, np.array([m0, np.log(s0)]), method="Nelder-Mead", options=coarse)
            if best is None or res.fun < best[0]:
                best = (float(res.fun), res.x)
    assert best is not None
    fine = {"xatol": 1e-9, "fatol": max(best[0] * 1e-12, 1e-24), "maxiter": 3000}
    res = minimize(outer, best[1], method="Nelder-Mead", options=fine)
    if res.fun <= best[0]:
        best = (float(res.fun), res.x)
    got, _ = params(best[1])
    m = float(best[1][0])
    p = got if got is not None else SviParams(float(np.mean(ww)), 0.0, 0.0, m, sigma_min + 1e-6)
    fitted = p.w(kk)
    rmse_w = float(np.sqrt(np.mean((fitted - ww) ** 2)))
    vol_err = np.sqrt(np.maximum(fitted, 0) / expiry) - np.sqrt(np.maximum(ww, 0) / expiry)
    return SviFit(p, rmse_w, float(np.sqrt(np.mean(vol_err**2))), check_smile(p, grid))
