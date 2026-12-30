"""Nelson-Siegel-Svensson (NSS): a smooth zero curve from six numbers.

    y(t) = b0 + b1 L1(t) + b2 C1(t) + b3 C2(t)
    L(t; tau) = (1 - exp(-t/tau)) / (t/tau)       slope loading, 1 at t=0 falling to 0
    C(t; tau) = L(t; tau) - exp(-t/tau)           hump loading, 0 at both ends

b0 is the long-run level, b0 + b1 the instantaneous short rate, b2 and b3 humps whose
positions are set by tau1 and tau2. Central banks (the ECB, the Fed's Gürkaynak-Sack-Wright
curve) publish curves in this form, which is why it is the standard reading of level,
slope and curvature, and why bonds are judged rich or cheap against it: a smooth curve
cannot chase one bond's price.

Fitting: for fixed taus the model is linear in the betas, so the betas follow by least
squares. A grid of tau pairs finds a good start, then a bounded non-linear least squares
refines all six. Fitting to par yields (the US Treasury case) prices each par bond off
the NSS discount factors, so the fit error is measured in the quoted yields themselves.

Rates here are decimals with continuous compounding, as in ``DiscountCurve``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
from scipy.optimize import least_squares

from qcore.curves.bootstrap import ParYieldQuote, bootstrap
from qcore.curves.curve import DiscountCurve, FloatArray

_TAU1_GRID = (0.3, 0.6, 1.0, 1.5, 2.0, 3.0, 5.0)
_TAU2_GRID = (3.0, 5.0, 8.0, 12.0, 18.0, 25.0)


@dataclass(frozen=True)
class NSSParams:
    """Svensson parameters: betas as decimals, taus in years."""

    beta0: float
    beta1: float
    beta2: float
    beta3: float
    tau1: float
    tau2: float

    def as_tuple(self) -> tuple[float, float, float, float, float, float]:
        return (self.beta0, self.beta1, self.beta2, self.beta3, self.tau1, self.tau2)


def _loadings(t: FloatArray, tau1: float, tau2: float) -> FloatArray:
    """Columns [1, L1, C1, C2] at each time; t -> 0 uses the limits L = 1, C = 0."""
    t = np.maximum(np.asarray(t, dtype=float), 1e-10)
    x1, x2 = t / tau1, t / tau2
    l1 = -np.expm1(-x1) / x1
    l2 = -np.expm1(-x2) / x2
    return np.column_stack([np.ones_like(t), l1, l1 - np.exp(-x1), l2 - np.exp(-x2)])


def nss_zero(params: NSSParams, t: float | Sequence[float] | FloatArray) -> float | FloatArray:
    """Zero rate (continuous) at time ``t`` in years."""
    tt = np.atleast_1d(np.asarray(t, dtype=float))
    b = np.array(params.as_tuple()[:4])
    out = _loadings(tt, params.tau1, params.tau2) @ b
    return float(out[0]) if np.ndim(t) == 0 else out


def nss_forward(params: NSSParams, t: float | Sequence[float] | FloatArray) -> float | FloatArray:
    """Instantaneous forward rate at time ``t``: f = d(t y)/dt, in closed form."""
    tt = np.asarray(t, dtype=float)
    b0, b1, b2, b3, k1, k2 = params.as_tuple()
    e1, e2 = np.exp(-tt / k1), np.exp(-tt / k2)
    out = b0 + b1 * e1 + b2 * (tt / k1) * e1 + b3 * (tt / k2) * e2
    return float(out) if out.ndim == 0 else out


def nss_curve(
    params: NSSParams,
    reference: date,
    max_years: float = 50.0,
    step: float = 1 / 12,
    name: str = "",
) -> DiscountCurve:
    """A ``DiscountCurve`` sampled from the NSS curve on a monthly grid."""
    t = np.arange(step, max_years + step / 2, step)
    zero = np.asarray(nss_zero(params, t))
    return DiscountCurve(reference, t, np.exp(-zero * t), name)


@dataclass(frozen=True)
class NSSFit:
    params: NSSParams
    residuals_bp: FloatArray  # fitted minus input, in basis points, in input order
    rmse_bp: float


def _betas_for(t: FloatArray, y: FloatArray, w: FloatArray, tau1: float, tau2: float) -> FloatArray:
    x = _loadings(t, tau1, tau2) * w[:, None]
    betas, *_ = np.linalg.lstsq(x, y * w, rcond=None)
    return np.asarray(betas, dtype=np.float64)


def _finish(model: FloatArray, target: FloatArray, p: FloatArray) -> NSSFit:
    resid = (model - target) * 1e4
    return NSSFit(NSSParams(*map(float, p)), resid, float(np.sqrt(np.mean(resid**2))))


def fit_zero(
    times: Sequence[float] | FloatArray,
    zero_rates: Sequence[float] | FloatArray,
    weights: Sequence[float] | FloatArray | None = None,
) -> NSSFit:
    """Fit NSS to zero rates (continuous, decimals) at ``times`` in years."""
    t, y = np.asarray(times, float), np.asarray(zero_rates, float)
    w = np.ones_like(t) if weights is None else np.asarray(weights, float)
    if t.size < 6:
        raise ValueError("an NSS fit needs at least six points")
    best: tuple[float, FloatArray] | None = None
    for k1 in _TAU1_GRID:
        for k2 in _TAU2_GRID:
            if k2 <= k1:
                continue
            b = _betas_for(t, y, w, k1, k2)
            err = float(np.sum(((_loadings(t, k1, k2) @ b - y) * w) ** 2))
            if best is None or err < best[0]:
                best = (err, np.concatenate([b, [k1, k2]]))
    assert best is not None

    def resid(p: FloatArray) -> FloatArray:
        return np.asarray((_loadings(t, p[4], p[5]) @ p[:4] - y) * w, dtype=np.float64)

    sol = least_squares(resid, best[1], bounds=_BOUNDS, x_scale="jac", xtol=1e-15, ftol=1e-15)
    return _finish(_loadings(t, sol.x[4], sol.x[5]) @ sol.x[:4], y, sol.x)


_BOUNDS = ([-1.0, -1.0, -2.0, -2.0, 0.05, 0.5], [1.0, 1.0, 2.0, 2.0, 30.0, 60.0])


def _par_yields(p: FloatArray, quotes: Sequence[ParYieldQuote]) -> FloatArray:
    """Par yields the NSS curve gives for each quote's coupon structure."""
    out = np.empty(len(quotes))
    params = NSSParams(*map(float, p))
    for i, q in enumerate(quotes):
        times = np.array(q.payment_times())
        dfs = np.exp(-np.asarray(nss_zero(params, times)) * times)
        accruals = np.diff(np.concatenate(([0.0], times)))
        out[i] = (1.0 - dfs[-1]) / float(np.sum(accruals * dfs))
    return out


def fit_par(quotes: Sequence[ParYieldQuote]) -> NSSFit:
    """Fit NSS to par yields: each quote is repriced as a par bond off the NSS curve.

    Starts from a zero-rate fit to the bootstrapped curve, then refines on par yields.
    """
    if len(quotes) < 6:
        raise ValueError("an NSS fit needs at least six points")
    target = np.array([q.par_yield for q in quotes])
    boot = bootstrap(date(2000, 1, 3), quotes)  # dates are irrelevant: par quotes use tenor time
    start = fit_zero(boot.times, np.asarray(boot.zero_rate(boot.times))).params

    def resid(p: FloatArray) -> FloatArray:
        return np.asarray(_par_yields(p, quotes) - target, dtype=np.float64)

    sol = least_squares(
        resid, np.array(start.as_tuple()), bounds=_BOUNDS, x_scale="jac", xtol=1e-15, ftol=1e-15
    )
    return _finish(_par_yields(sol.x, quotes), target, sol.x)
