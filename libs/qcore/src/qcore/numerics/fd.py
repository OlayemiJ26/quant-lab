"""Crank-Nicolson finite differences for the Black-Scholes equation, with early exercise and
barriers.

In x = ln S and time to expiry tau, the price solves

    V_tau = 1/2 vol^2 V_xx + (r - q - vol^2 / 2) V_x - r V

on a uniform x grid, stepped from the payoff at tau = 0 to tau = T. Crank-Nicolson averages the
explicit and implicit steps, so it is second order in time, but it rings where the payoff has a
kink; Rannacher's fix takes the first few steps fully implicit (each as two half steps) to
damp that. An American option is projected onto its exercise value after every step
(first order in time near the exercise boundary, hence more steps by default). A barrier
sits exactly on a grid edge, where the price is set to zero (knock-outs); a knock-in is the
vanilla price minus the knock-out (in-out parity).

The spot sits on a grid node, so delta and gamma come from central differences there.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.linalg import solve_banded

from qcore.models.black_scholes import BsInputs, Right
from qcore.numerics.mc import BarrierKind

F = NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class FdResult:
    price: float
    delta: float
    gamma: float
    space_steps: int
    time_steps: int


def _solve(
    right: Right,
    x: BsInputs,
    payoff: F,
    grid: F,
    time_steps: int,
    american: bool,
    lower_zero: bool,
    upper_zero: bool,
    rannacher: int,
) -> F:
    dx = grid[1] - grid[0]
    dt = x.expiry / time_steps
    s2 = x.vol**2
    nu = x.rate - x.div_yield - 0.5 * s2
    # L V_i = a V_{i-1} + b V_i + c V_{i+1}
    a = 0.5 * s2 / dx**2 - 0.5 * nu / dx
    b = -s2 / dx**2 - x.rate
    c = 0.5 * s2 / dx**2 + 0.5 * nu / dx
    n = grid.size
    interior = slice(1, n - 1)
    s_grid = np.exp(grid)
    v = payoff.copy()

    def boundary(tau: float) -> tuple[float, float]:
        """Edge values: zero at a barrier; otherwise the deep in- or out-of-the-money value."""
        dq, dr = math.exp(-x.div_yield * tau), math.exp(-x.rate * tau)
        k, s_lo, s_hi = x.strike, s_grid[0], s_grid[-1]
        if right is Right.CALL:
            lo = 0.0
            hi = s_hi * dq - k * dr
            if american:
                hi = max(hi, s_hi - k)
        else:
            hi = 0.0
            lo = k * dr - s_lo * dq
            if american:
                lo = max(lo, k - s_lo)
        return (0.0 if lower_zero else lo), (0.0 if upper_zero else hi)

    def step(v: F, tau0: float, h: float, theta: float) -> F:
        """One step of size h; theta = 1/2 is Crank-Nicolson, theta = 1 fully implicit."""
        m = n - 2
        ab = np.zeros((3, m))
        ab[0, 1:] = -theta * h * c
        ab[1, :] = 1 - theta * h * b
        ab[2, :-1] = -theta * h * a
        rhs = v[interior] + (1 - theta) * h * (a * v[:-2] + b * v[interior] + c * v[2:])
        lo, hi = boundary(tau0 + h)
        rhs[0] += theta * h * a * lo
        rhs[-1] += theta * h * c * hi
        out = np.empty_like(v)
        out[interior] = solve_banded((1, 1), ab, rhs)
        out[0], out[-1] = lo, hi
        if american:
            np.maximum(out, payoff, out=out)
        return out

    tau = 0.0
    for i in range(time_steps):
        if i < rannacher:
            v = step(v, tau, dt / 2, 1.0)
            v = step(v, tau + dt / 2, dt / 2, 1.0)
        else:
            v = step(v, tau, dt, 0.5)
        tau += dt
    return v


def black_scholes_fd(
    right: Right,
    x: BsInputs,
    american: bool = False,
    barrier: float | None = None,
    barrier_kind: BarrierKind | str | None = None,
    space_steps: int = 1600,
    time_steps: int | None = None,
    rannacher: int = 2,
    width_sd: float = 6.0,
) -> FdResult:
    """Price, delta and gamma. time_steps defaults to 400, or 2000 for an American option:
    projecting onto the exercise value after each step is only first order in time near the
    exercise boundary, so early exercise needs smaller steps for the same accuracy."""
    right = Right(right)
    if time_steps is None:
        time_steps = 2000 if american else 400
    kind = BarrierKind(barrier_kind) if barrier_kind is not None else None
    if (barrier is None) != (kind is None):
        raise ValueError("give both barrier and barrier_kind, or neither")
    if kind is not None and kind.knock_in:
        out_kind = BarrierKind.DOWN_OUT if kind.down else BarrierKind.UP_OUT
        vanilla = black_scholes_fd(
            right, x, american, None, None, space_steps, time_steps, rannacher, width_sd
        )
        ko = black_scholes_fd(
            right, x, american, barrier, out_kind, space_steps, time_steps, rannacher, width_sd
        )
        return FdResult(
            vanilla.price - ko.price, vanilla.delta - ko.delta, vanilla.gamma - ko.gamma,
            space_steps, time_steps,
        )  # fmt: skip

    x0 = math.log(x.spot)
    half = width_sd * x.vol * math.sqrt(x.expiry) + abs(math.log(x.strike / x.spot))
    lo, hi = x0 - half, x0 + half
    if kind is not None and barrier is not None:
        if kind.down != (barrier < x.spot):
            raise ValueError("the spot is already through the barrier")
        if kind.down:
            lo = math.log(barrier)
        else:
            hi = math.log(barrier)
    # The spot sits on a node, and a barrier exactly on the grid's edge.
    if kind is not None and not kind.down:
        above = max(2, round(space_steps * (hi - x0) / (hi - lo)))
        dx = (hi - x0) / above
        below = max(2, math.ceil((x0 - lo) / dx - 1e-9))
    else:
        below = max(2, round(space_steps * (x0 - lo) / (hi - lo)))
        dx = (x0 - lo) / below
        above = max(2, math.ceil((hi - x0) / dx - 1e-9))
    grid = x0 + dx * np.arange(-below, above + 1)
    s = np.exp(grid)
    payoff = np.maximum(s - x.strike, 0.0) if right is Right.CALL else np.maximum(x.strike - s, 0.0)
    lower_zero = kind is not None and kind.down
    upper_zero = kind is not None and not kind.down
    if lower_zero:
        payoff[0] = 0.0
    if upper_zero:
        payoff[-1] = 0.0
    v = _solve(right, x, payoff, grid, time_steps, american, lower_zero, upper_zero, rannacher)
    i = below
    vm, v0, vp = v[i - 1], v[i], v[i + 1]
    dv = (vp - vm) / (2 * dx)
    d2v = (vp - 2 * v0 + vm) / dx**2
    delta = dv / x.spot
    gamma = (d2v - dv) / x.spot**2
    return FdResult(float(v0), float(delta), float(gamma), grid.size - 1, time_steps)
