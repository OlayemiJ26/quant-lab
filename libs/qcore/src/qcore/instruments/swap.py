"""Overnight index swaps (OIS): fixed rate against the compounded overnight rate.

A SONIA swap pays a fixed rate once a year (ACT/365F) and receives SONIA compounded daily
over the same periods. On a single curve used for both projecting SONIA and discounting,
each floating period is worth D(start) - D(end): compounding the overnight rate exactly
reproduces the curve's own growth, so the floating leg telescopes to D(first) - D(last).

    PV to the fixed payer = notional x [ (D(start) - D(end)) - K x annuity ]
    annuity               = sum of accrual_i x D(pay_i)
    par rate              = (D(start) - D(end)) / annuity

The schedule rules are the ones the bootstrapper uses (``OISQuote``), so a swap struck at
a curve's input rate prices at exactly zero on that curve.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from qcore.curves.bootstrap import OISQuote
from qcore.curves.curve import DiscountCurve
from qcore.curves.schedule import Tenor
from qcore.data.calendars import UK, Calendar
from qcore.data.daycount import DayCount


@dataclass(frozen=True)
class OISSwap:
    """A spot-starting OIS on the curve's reference date.

    Args:
        tenor: e.g. ``Tenor.parse("5Y")``.
        fixed_rate: decimal, e.g. 0.038.
        notional: in the swap's currency.
        pay_fixed: True if we pay fixed and receive the overnight rate.
    """

    tenor: Tenor
    fixed_rate: float
    notional: float = 1_000_000.0
    pay_fixed: bool = True
    calendar: Calendar = UK
    day_count: DayCount = DayCount.ACT_365F
    spot_lag: int = 0
    _quote: OISQuote = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "_quote",
            OISQuote(self.tenor, self.fixed_rate, self.calendar, self.day_count, self.spot_lag),
        )

    def dates(self, reference: date) -> list[date]:
        return self._quote.dates(reference)[1]

    def annuity(self, curve: DiscountCurve) -> float:
        """PV of receiving 1 (as a rate, per unit notional) on every fixed payment."""
        return self._quote.annuity(curve)

    def floating_leg(self, curve: DiscountCurve) -> float:
        """PV of the floating leg per unit notional: D(start) - D(end)."""
        d = self.dates(curve.reference)
        return curve.df_at(d[0]) - curve.df_at(d[-1])

    def par_rate(self, curve: DiscountCurve) -> float:
        return self.floating_leg(curve) / self.annuity(curve)

    def pv(self, curve: DiscountCurve) -> float:
        """Present value in currency units, to us."""
        payer = self.notional * (self.floating_leg(curve) - self.fixed_rate * self.annuity(curve))
        return payer if self.pay_fixed else -payer
