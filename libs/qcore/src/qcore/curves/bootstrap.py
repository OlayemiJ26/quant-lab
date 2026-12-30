"""Bootstrapping: build a discount curve that reprices a set of market quotes exactly.

Quotes are sorted by maturity. For each one in turn, the discount factor at its maturity is
the single unknown: everything before it is already on the curve, and log-linear
interpolation fills the dates in between from the pillars on either side. A one-dimensional
root search (Brent's method on ln D) finds the value that makes the quote's residual zero,
then the next quote is solved on top of it. Each quote's residual is "PV of what it pays
minus PV of what it costs", so zero means the curve reprices it at the quoted rate.

Two kinds of quote are supported here:

- ``ParYieldQuote``: a constant-maturity par yield on the US Treasury convention, a bond
  paying c/2 every six months that prices at 100. Up to six months it is a single
  payment at maturity (a bill on the same yield basis). Curve time is the tenor in years,
  since par-curve points are constant maturities, not dated bonds.
- ``OISQuote``: an overnight index swap, fixed against the compounded overnight rate.
  With one curve for both projection and discounting the floating leg is worth
  D(start) - D(end) (the compounded overnight rate telescopes), so the swap prices at par
  when rate x sum(tau_i D(pay_i)) = D(start) - D(end).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

import numpy as np
from scipy.optimize import brentq

from qcore.curves.curve import DiscountCurve
from qcore.curves.schedule import Tenor, add_tenor, schedule
from qcore.data.calendars import BusinessDayConvention, Calendar
from qcore.data.daycount import DayCount, year_fraction


class Quote(Protocol):
    """Anything the bootstrapper can solve for: a maturity and a pricing residual."""

    def maturity_time(self, reference: date) -> float: ...
    def residual(self, curve: DiscountCurve) -> float: ...


@dataclass(frozen=True)
class ParYieldQuote:
    """A par yield (decimal, e.g. 0.0485) at a tenor in years, semi-annual coupons."""

    tenor_years: float
    par_yield: float
    frequency: int = 2

    def maturity_time(self, reference: date) -> float:
        return self.tenor_years

    def payment_times(self) -> list[float]:
        """Coupon times, counted back from maturity in steps of 1/frequency."""
        step = 1.0 / self.frequency
        times = [self.tenor_years]
        while times[-1] - step > 1e-9:
            times.append(times[-1] - step)
        return sorted(times)

    def residual(self, curve: DiscountCurve) -> float:
        times = self.payment_times()
        coupons = 0.0
        prev = 0.0
        for t in times:
            coupons += self.par_yield * (t - prev) * curve.df(t)  # short first period pays less
            prev = t
        return coupons + curve.df(times[-1]) - 1.0


@dataclass(frozen=True)
class OISQuote:
    """An overnight index swap par rate, e.g. 5Y SONIA at 0.0372.

    Defaults follow the sterling SONIA market: spot lag 0, annual fixed payments,
    ACT/365F accrual, modified following on the UK calendar, payment on the period end.
    A swap of a year or less has one payment at maturity.
    """

    tenor: Tenor
    rate: float
    calendar: Calendar
    day_count: DayCount = DayCount.ACT_365F
    spot_lag: int = 0
    period_months: int = 12
    convention: BusinessDayConvention = BusinessDayConvention.MODIFIED_FOLLOWING
    _cache: dict[date, tuple[date, list[date]]] = field(
        default_factory=dict, init=False, repr=False, compare=False, hash=False
    )

    def dates(self, reference: date) -> tuple[date, list[date]]:
        """Start date and the adjusted schedule [start, ..., end] for a trade on ``reference``."""
        if reference not in self._cache:
            start = self.calendar.adjust(
                self.calendar.add_business_days(reference, self.spot_lag), self.convention
            )
            # Count periods back from the unadjusted maturity; only the dates are adjusted.
            end = add_tenor(start, self.tenor)
            months = self.tenor.months
            if months is None or months <= self.period_months:
                dates = [start, self.calendar.adjust(end, self.convention)]
            else:
                dates = schedule(start, end, self.period_months, self.calendar, self.convention)
            self._cache[reference] = (start, dates)
        return self._cache[reference]

    def maturity_time(self, reference: date) -> float:
        return year_fraction(reference, self.dates(reference)[1][-1], DayCount.ACT_365F)

    def annuity(self, curve: DiscountCurve) -> float:
        """Sum of accrual x discount factor over the fixed payments: PV of 1 per year paid."""
        _, dates = self.dates(curve.reference)
        return sum(
            year_fraction(a, b, self.day_count) * curve.df_at(b)
            for a, b in itertools.pairwise(dates)
        )

    def residual(self, curve: DiscountCurve) -> float:
        start, dates = self.dates(curve.reference)
        floating = curve.df_at(start) - curve.df_at(dates[-1])
        return self.rate * self.annuity(curve) - floating


class BootstrapError(RuntimeError):
    """No discount factor reprices a quote (the quotes are inconsistent or out of order)."""


def bootstrap(
    reference: date, quotes: Sequence[Quote], name: str = "", tolerance: float = 1e-14
) -> DiscountCurve:
    """Build the curve that reprices every quote, solving one pillar at a time.

    Quotes must have distinct maturities; they are sorted here. Raises ``BootstrapError``
    if a pillar has no solution between a zero rate of -50% and +100% (continuous).
    """
    ordered = sorted(quotes, key=lambda q: q.maturity_time(reference))
    times = [q.maturity_time(reference) for q in ordered]
    if any(t <= 0 for t in times) or len(set(times)) != len(times):
        raise BootstrapError("quotes need distinct maturities after the reference date")
    solved_t: list[float] = []
    solved_df: list[float] = []
    for quote, t in zip(ordered, times, strict=True):

        def resid(ln_df: float, quote: Quote = quote, t: float = t) -> float:
            curve = DiscountCurve(reference, [*solved_t, t], [*solved_df, math.exp(ln_df)], name)
            return quote.residual(curve)

        lo, hi = -1.0 * t, 0.5 * t  # zero rates from +100% down to -50%
        try:
            ln_df = brentq(resid, lo, hi, xtol=tolerance, maxiter=200)
        except ValueError as err:
            raise BootstrapError(f"no discount factor reprices the {t:.4f}y quote") from err
        solved_t.append(t)
        solved_df.append(math.exp(ln_df))
    return DiscountCurve(reference, np.array(solved_t), np.array(solved_df), name)
