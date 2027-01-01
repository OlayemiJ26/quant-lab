"""Monte Carlo pricing: European, arithmetic Asian, barrier and American options.

Every price comes with its standard error, so "within three standard errors of the analytic
price" is a test, not a hope. Two variance reduction methods:

- Antithetic variates: each normal draw z is paired with -z. The pair's average has lower
  variance whenever the payoff is monotone in z. The standard error is computed on pair
  averages, because the two halves of a pair are not independent.
- Control variates: subtract beta (Y - E[Y]) for a quantity Y with a known mean that moves
  with the payoff: the discounted terminal price for Europeans, the geometric-average option
  (which has a closed form) for arithmetic Asians. beta is the regression slope, estimated on
  the same paths (the small bias this adds shrinks like 1/N).

Stock paths are exact draws of geometric Brownian motion at the dates needed. Heston paths use
the full-truncation Euler scheme (Lord, Koekkoek and van Dijk 2010), which has a time-step
bias that shrinks as steps are added; the tests measure it.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray
from scipy.special import ndtr

from qcore.models.black_scholes import BsInputs, Right
from qcore.models.heston import HestonParams

F = NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class McResult:
    price: float
    std_error: float
    paths: int
    method: str
    variance_ratio: float | None = None  # plain variance / reduced variance, if measured

    def within(self, reference: float, n_se: float = 3.0) -> bool:
        return abs(self.price - reference) <= n_se * self.std_error


def _normals(rng: np.random.Generator, n: int, m: int, antithetic: bool) -> F:
    if antithetic:
        half = rng.standard_normal((n // 2, m))
        return np.concatenate([half, -half])
    return rng.standard_normal((n, m))


def _estimate(samples: F, antithetic: bool) -> tuple[float, float]:
    """Mean and standard error; antithetic samples are paired (first half with second)."""
    if antithetic:
        h = samples.size // 2
        pairs = 0.5 * (samples[:h] + samples[h:])
        return float(pairs.mean()), float(pairs.std(ddof=1) / math.sqrt(h))
    return float(samples.mean()), float(samples.std(ddof=1) / math.sqrt(samples.size))


def _control(y: F, c: F, c_mean: float, antithetic: bool) -> tuple[float, float, float]:
    """Control-variate estimate y - beta (c - E[c]); returns mean, standard error, and the
    measured ratio of plain to reduced variance."""
    if antithetic:
        h = y.size // 2
        y, c = 0.5 * (y[:h] + y[h:]), 0.5 * (c[:h] + c[h:])
    cov = np.cov(y, c, ddof=1)
    beta = cov[0, 1] / cov[1, 1] if cov[1, 1] > 0 else 0.0
    adj = y - beta * (c - c_mean)
    n = adj.size
    return float(adj.mean()), float(adj.std(ddof=1) / math.sqrt(n)), float(y.var() / adj.var())


def gbm_paths(
    x: BsInputs, times: F, n: int, rng: np.random.Generator, antithetic: bool = True
) -> F:
    """Stock prices at the given times (years, increasing), shape (n, len(times))."""
    dt = np.diff(np.concatenate([[0.0], times]))
    z = _normals(rng, n, dt.size, antithetic)
    drift = (x.rate - x.div_yield - 0.5 * x.vol**2) * dt
    return x.spot * np.exp(np.cumsum(drift + x.vol * np.sqrt(dt) * z, axis=1))


def _payoff(right: Right, s: F, k: float) -> F:
    return np.maximum(s - k, 0.0) if right is Right.CALL else np.maximum(k - s, 0.0)


def european(
    right: Right,
    x: BsInputs,
    n: int = 100_000,
    seed: int = 7,
    antithetic: bool = True,
    control: bool = True,
) -> McResult:
    rng = np.random.default_rng(seed)
    st = gbm_paths(x, np.array([x.expiry]), n, rng, antithetic)[:, 0]
    y = x.discount * _payoff(right, st, x.strike)
    label = "+".join(["antithetic"] * antithetic + ["control"] * control) or "plain"
    if control:  # discounted terminal price, whose mean is S e^{-qT}
        mean, se, ratio = _control(
            y, x.discount * st, x.spot * math.exp(-x.div_yield * x.expiry), antithetic
        )
        return McResult(mean, se, y.size, label, ratio)
    mean, se = _estimate(y, antithetic)
    return McResult(mean, se, y.size, label)


def geometric_asian(right: Right, x: BsInputs, fixings: int) -> float:
    """Closed form for an option on the geometric average of the price at fixings equally
    spaced dates T/m, 2T/m, ..., T: the log of the average is normal."""
    m = fixings
    t_i = x.expiry * np.arange(1, m + 1) / m
    mu = math.log(x.spot) + (x.rate - x.div_yield - 0.5 * x.vol**2) * float(t_i.mean())
    var = x.vol**2 * float(np.minimum.outer(t_i, t_i).sum()) / m**2
    sd = math.sqrt(var)
    fwd_g = math.exp(mu + 0.5 * var)  # expected geometric average
    d1 = (math.log(fwd_g / x.strike) + 0.5 * var) / sd
    d2 = d1 - sd
    if right is Right.CALL:
        return x.discount * float(fwd_g * ndtr(d1) - x.strike * ndtr(d2))
    return x.discount * float(x.strike * ndtr(-d2) - fwd_g * ndtr(-d1))


def arithmetic_asian(
    right: Right,
    x: BsInputs,
    fixings: int = 12,
    n: int = 100_000,
    seed: int = 7,
    antithetic: bool = True,
    control: bool = True,
) -> McResult:
    """Option on the arithmetic average of the price at equally spaced fixing dates."""
    rng = np.random.default_rng(seed)
    times = x.expiry * np.arange(1, fixings + 1) / fixings
    s = gbm_paths(x, times, n, rng, antithetic)
    y = x.discount * _payoff(right, s.mean(axis=1), x.strike)
    label = "+".join(["antithetic"] * antithetic + ["control"] * control) or "plain"
    if control:
        geo = x.discount * _payoff(right, np.exp(np.log(s).mean(axis=1)), x.strike)
        mean, se, ratio = _control(y, geo, geometric_asian(right, x, fixings), antithetic)
        return McResult(mean, se, y.size, label, ratio)
    mean, se = _estimate(y, antithetic)
    return McResult(mean, se, y.size, label)


class BarrierKind(StrEnum):
    DOWN_OUT = "down-and-out"
    UP_OUT = "up-and-out"
    DOWN_IN = "down-and-in"
    UP_IN = "up-and-in"

    @property
    def down(self) -> bool:
        return self in (BarrierKind.DOWN_OUT, BarrierKind.DOWN_IN)

    @property
    def knock_in(self) -> bool:
        return self in (BarrierKind.DOWN_IN, BarrierKind.UP_IN)


def barrier(
    right: Right,
    x: BsInputs,
    level: float,
    kind: BarrierKind,
    steps: int = 250,
    n: int = 100_000,
    seed: int = 7,
    antithetic: bool = True,
    bridge: bool = True,
) -> McResult:
    """Barrier option, monitored continuously, no rebate.

    Between simulated dates the path can cross the barrier and come back unseen. With the
    Brownian bridge correction, each step's chance of an unseen crossing,
    exp(-2 ln(S_i/B) ln(S_{i+1}/B) / (vol^2 dt)), multiplies the survival weight, so the
    estimate targets continuous monitoring. Without it the estimate is for monitoring at the
    simulated dates only and is biased towards survival."""
    kind = BarrierKind(kind)
    if (kind.down and x.spot <= level) or (not kind.down and x.spot >= level):
        raise ValueError("the spot is already through the barrier")
    rng = np.random.default_rng(seed)
    times = x.expiry * np.arange(1, steps + 1) / steps
    s = gbm_paths(x, times, n, rng, antithetic)
    dt = x.expiry / steps
    full = np.column_stack([np.full(s.shape[0], x.spot), s])
    side = (full > level) if kind.down else (full < level)
    alive = side.all(axis=1).astype(float)
    if bridge:
        a = np.log(full[:, :-1] / level)
        b = np.log(full[:, 1:] / level)
        cross = np.exp(-2.0 * np.maximum(a * b, 0.0) / (x.vol**2 * dt))
        alive = alive * np.prod(1.0 - cross, axis=1)
    vanilla = x.discount * _payoff(right, s[:, -1], x.strike)
    y = vanilla * ((1.0 - alive) if kind.knock_in else alive)
    mean, se = _estimate(y, antithetic)
    return McResult(mean, se, y.size, "bridge" if bridge else "discrete")


def american_lsm(
    right: Right,
    x: BsInputs,
    steps: int = 50,
    n: int = 100_000,
    seed: int = 7,
    degree: int = 3,
) -> McResult:
    """American option by Longstaff-Schwartz: at each exercise date, regress the discounted
    future cash flow of in-the-money paths on powers of the price, and exercise where the
    payoff beats the fitted continuation value. The exercise rule is fitted on one set of
    paths and priced on a second, independent set, so the estimate is a lower bound and
    not biased upwards by fitting to its own noise."""
    times = x.expiry * np.arange(1, steps + 1) / steps
    dt = x.expiry / steps
    disc = math.exp(-x.rate * dt)
    rng = np.random.default_rng(seed)
    fit = gbm_paths(x, times, n, rng, antithetic=False)
    value = _payoff(right, fit[:, -1], x.strike)
    rules: list[F | None] = []
    for i in range(steps - 2, -1, -1):
        value = value * disc
        ex = _payoff(right, fit[:, i], x.strike)
        itm = ex > 0
        if itm.sum() <= degree + 1:
            rules.append(None)
            continue
        sk = fit[itm, i] / x.strike
        coef = np.polynomial.polynomial.polyfit(sk, value[itm], degree)
        cont = np.polynomial.polynomial.polyval(sk, coef)
        exercise = np.zeros_like(itm)
        exercise[itm] = ex[itm] > cont
        value = np.where(exercise, ex, value)
        rules.append(np.asarray(coef, dtype=float))
    rules.reverse()  # rules[i] is for time index i (i = 0 .. steps - 2)

    price_paths = gbm_paths(x, times, n, rng, antithetic=False)
    cash = np.zeros(n)
    done = np.zeros(n, dtype=bool)
    for i in range(steps):
        ex = _payoff(right, price_paths[:, i], x.strike)
        if i == steps - 1:
            go = ~done & (ex > 0)
        else:
            rule = rules[i]
            if rule is None:
                continue
            cont = np.polynomial.polynomial.polyval(price_paths[:, i] / x.strike, rule)
            go = ~done & (ex > 0) & (ex > cont)
        cash[go] = ex[go] * math.exp(-x.rate * times[i])
        done |= go
    mean, se = _estimate(cash, antithetic=False)
    # Exercise at time zero, if that is worth more than waiting.
    now = float(_payoff(right, np.array([x.spot]), x.strike)[0])
    return McResult(max(mean, now), se, n, "longstaff-schwartz")


def heston_european(
    right: Right,
    spot: float,
    strike: float,
    expiry: float,
    rate: float,
    div_yield: float,
    p: HestonParams,
    steps: int = 100,
    n: int = 100_000,
    seed: int = 7,
    antithetic: bool = True,
) -> McResult:
    """European option under Heston, full-truncation Euler: the variance is floored at zero
    wherever it enters the drift and diffusion, and the log price is stepped exactly given
    that variance."""
    rng = np.random.default_rng(seed)
    dt = expiry / steps
    lns = np.full(n, math.log(spot))
    v = np.full(n, p.v0)
    rho_c = math.sqrt(1 - p.rho**2)
    for _ in range(steps):
        z = _normals(rng, n, 2, antithetic)
        z1, z2 = z[:, 0], p.rho * z[:, 0] + rho_c * z[:, 1]
        vp = np.maximum(v, 0.0)
        sq = np.sqrt(vp * dt)
        lns += (rate - div_yield - 0.5 * vp) * dt + sq * z1
        v = v + p.kappa * (p.theta - vp) * dt + p.sigma * sq * z2
    y = math.exp(-rate * expiry) * _payoff(Right(right), np.exp(lns), strike)
    mean, se = _estimate(y, antithetic)
    return McResult(mean, se, n, f"full-truncation Euler, {steps} steps")


def convergence(
    pricer: Callable[[int, int], McResult], paths: tuple[int, ...], seeds: int = 1
) -> list[tuple[int, float, float]]:
    """(paths, price, standard error) for growing path counts, for the convergence chart."""
    out = []
    for n in paths:
        rs = [pricer(n, s) for s in range(seeds)]
        out.append(
            (n, float(np.mean([r.price for r in rs])), float(np.mean([r.std_error for r in rs])))
        )
    return out
