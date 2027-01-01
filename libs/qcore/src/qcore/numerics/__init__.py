"""Numerical pricing: Monte Carlo (`qcore.numerics.mc`) and Crank-Nicolson finite differences
(`qcore.numerics.fd`)."""

from qcore.numerics.fd import FdResult, black_scholes_fd
from qcore.numerics.mc import BarrierKind, McResult

__all__ = ["BarrierKind", "FdResult", "McResult", "black_scholes_fd"]
