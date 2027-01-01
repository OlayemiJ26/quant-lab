"""Heston stochastic volatility: European prices by Fourier integration, and calibration.

    dS = (r - q) S dt + sqrt(v) S dW1
    dv = kappa (theta - v) dt + sigma sqrt(v) dW2,   dW1 dW2 = rho dt

Prices use Lewis's single-integral formula on x = ln(S_T / F):

    call = e^{-rT} [F - sqrt(F K) / pi * I],
    I = int_0^inf Re(e^{-i u ln(K/F)} phi(u - i/2)) / (u^2 + 1/4) du

with the characteristic function phi in the "little Heston trap" form of Albrecher et al.
(2007). Heston's original form takes the complex logarithm of a quantity that winds around
zero for long expiries, so its principal branch jumps and the price goes wrong; the trap form
stays on the principal branch. Both are here, so the difference can be shown.

The integral runs on a fixed Gauss-Legendre grid sized to the expiry, vectorised over strikes,
so a whole surface prices in milliseconds; that is what makes calibration quick.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy.optimize import least_squares

from qcore.models.black_scholes import Right, black

F = NDArray[np.float64]
C = NDArray[np.complex128]


@dataclass(frozen=True, slots=True)
class HestonParams:
    v0: float  # initial variance
    kappa: float  # speed of mean reversion
    theta: float  # long-run variance
    sigma: float  # vol of variance
    rho: float  # correlation of spot and variance moves

    def __post_init__(self) -> None:
        if min(self.v0, self.kappa, self.theta, self.sigma) <= 0 or not -1 < self.rho < 1:
            raise ValueError(f"invalid Heston parameters {self}")

    @property
    def feller(self) -> float:
        """2 kappa theta - sigma^2: positive means the variance never touches zero."""
        return 2 * self.kappa * self.theta - self.sigma**2

    def as_array(self) -> F:
        return np.array([self.v0, self.kappa, self.theta, self.sigma, self.rho])


def char_fn(u: ArrayLike, t: float, p: HestonParams, stable: bool = True) -> C:
    """E[exp(i u ln(S_T / F))] for complex u."""
    u = np.asarray(u, dtype=complex)
    s2 = p.sigma * p.sigma
    xi = p.kappa - p.sigma * p.rho * 1j * u
    d = np.sqrt(xi * xi + s2 * (u * u + 1j * u))
    if stable:
        g = (xi - d) / (xi + d)
        e = np.exp(-d * t)
        c = p.kappa * p.theta / s2 * ((xi - d) * t - 2 * np.log((1 - g * e) / (1 - g)))
        dd = (xi - d) / s2 * (1 - e) / (1 - g * e)
    else:  # Heston (1993): the same function, written with e^{+dT}
        g = (xi + d) / (xi - d)
        e = np.exp(d * t)
        c = p.kappa * p.theta / s2 * ((xi + d) * t - 2 * np.log((1 - g * e) / (1 - g)))
        dd = (xi + d) / s2 * (1 - e) / (1 - g * e)
    return np.asarray(np.exp(c + dd * p.v0), dtype=complex)


@lru_cache(maxsize=16)
def _legendre(n: int) -> tuple[F, F]:
    x, w = np.polynomial.legendre.leggauss(n)
    return x, w


def _grid(t: float, p: HestonParams, panels: int, order: int) -> tuple[F, F]:
    """Nodes and weights on [0, U], with U where |phi(u - i/2)| has fallen below about e^-40.

    ln|phi| behaves like -u^2 vbar T / 2 for moderate u (vbar the average variance) and like
    -c u far out, with c = sqrt(1 - rho^2) (v0 + kappa theta T) / sigma; the slower of the two
    sets the cut-off, so a large vol of variance needs a much longer range."""
    avg = p.theta + (p.v0 - p.theta) * (1 - math.exp(-p.kappa * t)) / (p.kappa * t)
    vbar = max(min(p.v0, p.theta, avg), 1e-4)
    c = math.sqrt(1 - p.rho**2) * (p.v0 + p.kappa * p.theta * t) / p.sigma
    upper = min(max(math.sqrt(2 * 40.0 / (vbar * t)), 40.0 / max(c, 1e-12), 50.0), 1e5)
    # Panels crowd towards zero, where the integrand changes fastest.
    edges = upper * np.linspace(0, 1, panels + 1) ** 2
    x, w = _legendre(order)
    lo, hi = edges[:-1, None], edges[1:, None]
    nodes = (lo + hi) / 2 + (hi - lo) / 2 * x[None, :]
    weights = (hi - lo) / 2 * w[None, :]
    return nodes.ravel(), weights.ravel()


def price(
    right: Right | str,
    spot: float,
    strikes: ArrayLike,
    expiry: float,
    rate: float,
    div_yield: float,
    p: HestonParams,
    stable: bool = True,
    panels: int = 96,
    order: int = 16,
) -> F:
    """Prices of European options at one expiry, vectorised over strikes."""
    right = Right(right)
    k = np.atleast_1d(np.asarray(strikes, dtype=float))
    fwd = spot * math.exp((rate - div_yield) * expiry)
    disc = math.exp(-rate * expiry)
    u, w = _grid(expiry, p, panels, order)
    phi = char_fn(u - 0.5j, expiry, p, stable)
    lk = np.log(k / fwd)
    integrand = np.real(np.exp(-1j * np.outer(lk, u)) * phi[None, :]) / (u * u + 0.25)
    calls = disc * (fwd - np.sqrt(fwd * k) / math.pi * (integrand @ w))
    if right is Right.CALL:
        return np.asarray(calls, dtype=float)
    return np.asarray(calls - disc * (fwd - k), dtype=float)


@dataclass(frozen=True, slots=True)
class SurfaceQuote:
    expiry: float
    strike: float
    vol: float  # Black-Scholes implied vol (mid)
    weight: float = 1.0


@dataclass(frozen=True, slots=True)
class Calibration:
    params: HestonParams
    rmse_vol: float  # root mean square error in implied vol, across all quotes
    rmse_by_expiry: dict[float, float]
    iterations: int
    converged: bool


LOWER = np.array([1e-4, 1e-2, 1e-4, 1e-2, -0.999])
UPPER = np.array([1.0, 20.0, 1.0, 5.0, 0.999])


def calibrate(
    spot: float,
    rate: float,
    div_yield: float,
    quotes: Sequence[SurfaceQuote],
    start: HestonParams | None = None,
) -> Calibration:
    """Least-squares fit of the five Heston parameters to a surface of implied vols.

    Residuals are price errors divided by the Black-Scholes vega at the quoted vol: to first
    order the error in implied vol, without inverting an implied vol at every iteration."""
    by_t: dict[float, list[SurfaceQuote]] = {}
    for q in quotes:
        by_t.setdefault(q.expiry, []).append(q)
    groups = []
    for t, qs in sorted(by_t.items()):
        k = np.array([q.strike for q in qs])
        vol = np.array([q.vol for q in qs])
        fwd = spot * math.exp((rate - div_yield) * t)
        disc = math.exp(-rate * t)
        # Out-of-the-money options only: calls above the forward, puts below.
        calls = k >= fwd
        sd = vol * math.sqrt(t)
        mkt = np.array(
            [
                disc * black(Right.CALL if c else Right.PUT, fwd, kk, s)
                for c, kk, s in zip(calls, k, sd, strict=True)
            ]
        )
        d1 = (np.log(fwd / k) + 0.5 * sd * sd) / sd
        vega = disc * fwd * np.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) * math.sqrt(t)
        wt = np.array([q.weight for q in qs])
        groups.append((t, k, calls, fwd, disc, mkt, np.maximum(vega, 1e-8), wt))

    def residuals(x: F) -> F:
        p = HestonParams(*(float(v) for v in x))
        out = []
        for t, k, calls, fwd, disc, mkt, vega, wt in groups:
            c = price(Right.CALL, spot, k, t, rate, div_yield, p)
            model = np.where(calls, c, c - disc * (fwd - k))
            out.append(wt * (model - mkt) / vega)
        return np.concatenate(out)

    if start is None:
        atm = float(np.median([q.vol for q in quotes if abs(math.log(q.strike / spot)) < 0.05]
                              or [q.vol for q in quotes]))  # fmt: skip
        start = HestonParams(atm**2, 1.5, atm**2, 0.5, -0.5)
    x0 = np.clip(start.as_array(), LOWER + 1e-9, UPPER - 1e-9)
    res = least_squares(
        residuals, x0, bounds=(LOWER, UPPER), method="trf", x_scale="jac",
        xtol=1e-15, ftol=1e-15, gtol=1e-15, max_nfev=2000,
    )  # fmt: skip
    p = HestonParams(*(float(v) for v in res.x))
    r = residuals(res.x)
    by_exp: dict[float, float] = {}
    i = 0
    for t, k, *_ in groups:
        n = k.size
        by_exp[t] = float(np.sqrt(np.mean(r[i : i + n] ** 2)))
        i += n
    return Calibration(p, float(np.sqrt(np.mean(r**2))), by_exp, int(res.nfev), bool(res.success))
