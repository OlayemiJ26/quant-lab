"""Fixed-rate bonds on the US Treasury conventions: price, yield, accrued, risk.

A Treasury note or bond pays coupon/2 per 100 face every six months on fixed dates counted
back from maturity, and 100 at maturity. Conventions (the "street" convention, which
QuantLib reproduces with ACT/ACT ICMA and semi-annual compounding):

- **Accrued interest** = coupon/2 x days since the last coupon / days in the period.
- **Price from yield**: each cash flow is discounted at (1 + y/2) per period, with the
  first, partial period counted as the fraction of it still to run.
- **Settlement** is the next US bond-market business day (T+1).
- **Coupon dates** are counted back from maturity; a bond maturing on a month's last day
  pays on the last day of each coupon month. Dates are not moved for holidays in the yield
  maths; a payment due on a closed day is paid the next business day, same amount.

The *quoted* (clean) price excludes accrued interest; what changes hands is the dirty price.
Pricing off a curve discounts each payment at its own discount factor, which is how a bond
is compared with a fitted curve to find rich and cheap bonds.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
from scipy.optimize import brentq

from qcore.curves.curve import DiscountCurve
from qcore.curves.schedule import add_months, is_month_end
from qcore.data.calendars import US_GOVT, BusinessDayConvention, Calendar


@dataclass(frozen=True)
class Cashflow:
    date: date  # payment date (adjusted)
    amount: float  # per 100 face
    periods: float  # time in coupon periods from settlement, for the yield convention


@dataclass(frozen=True)
class FixedRateBond:
    """A bullet fixed-coupon bond, per 100 face.

    Args:
        maturity: final payment date.
        coupon: annual coupon rate as a decimal (0.0425 for 4.25%).
        frequency: coupons per year (2 for Treasuries).
        calendar: for settlement and payment dates.
        settlement_days: business days from trade to settlement (1 for Treasuries).
        name: a label, e.g. "4.250% Nov-2034" or a CUSIP.
    """

    maturity: date
    coupon: float
    frequency: int = 2
    calendar: Calendar = US_GOVT
    settlement_days: int = 1
    name: str = ""

    @property
    def period_months(self) -> int:
        return 12 // self.frequency

    def _coupon_date(self, k: int) -> date:
        """The k-th scheduled coupon date before maturity (k = 0 is maturity)."""
        return add_months(self.maturity, -self.period_months * k, is_month_end(self.maturity))

    def settlement(self, trade_date: date) -> date:
        return self.calendar.add_business_days(trade_date, self.settlement_days)

    def coupon_dates_around(self, settle: date) -> tuple[date, date]:
        """The unadjusted coupon dates either side of ``settle``: (last on or before, next)."""
        if settle >= self.maturity:
            raise ValueError("settlement is on or after maturity")
        k = 0
        nxt = self.maturity
        while True:
            prev = self._coupon_date(k + 1)
            if prev <= settle:
                return prev, nxt
            nxt = prev
            k += 1

    def accrued(self, settle: date) -> float:
        """Accrued interest per 100 face at ``settle`` (ACT/ACT ICMA)."""
        prev, nxt = self.coupon_dates_around(settle)
        return 100 * self.coupon / self.frequency * (settle - prev).days / (nxt - prev).days

    def cashflows(self, settle: date) -> list[Cashflow]:
        """Payments after ``settle``, with their time in coupon periods from it."""
        prev, nxt = self.coupon_dates_around(settle)
        first = (nxt - settle).days / (nxt - prev).days  # fraction of the current period left
        # Count back from maturity, so a month-end maturity keeps its day where it can.
        unadjusted = [self.maturity]
        while unadjusted[-1] > nxt:
            unadjusted.append(self._coupon_date(len(unadjusted)))
        unadjusted.reverse()
        n = len(unadjusted)
        cpn = 100 * self.coupon / self.frequency
        out = []
        for i, d in enumerate(unadjusted):
            amount = cpn + (100.0 if i == n - 1 else 0.0)
            pay = self.calendar.adjust(d, BusinessDayConvention.FOLLOWING)
            out.append(Cashflow(pay, amount, first + i))
        return out

    # --- yield conventions -------------------------------------------------------------

    def dirty_from_yield(self, y: float, settle: date) -> float:
        """Dirty price per 100 at yield ``y`` (decimal, compounded ``frequency`` times a year)."""
        f = self.frequency
        return sum(cf.amount * (1 + y / f) ** -cf.periods for cf in self.cashflows(settle))

    def clean_from_yield(self, y: float, settle: date) -> float:
        return self.dirty_from_yield(y, settle) - self.accrued(settle)

    def yield_from_clean(self, clean: float, settle: date) -> float:
        """The yield that gives quoted price ``clean``; solved to 1e-14."""
        target = clean + self.accrued(settle)
        # The cash flows do not depend on the yield: build them once, not at every step.
        cfs = self.cashflows(settle)
        amounts = np.array([cf.amount for cf in cfs])
        periods = np.array([cf.periods for cf in cfs])
        f = self.frequency

        def gap(y: float) -> float:
            return float(np.sum(amounts * (1 + y / f) ** -periods)) - target

        return float(brentq(gap, -0.5, 2.0, xtol=1e-15))

    def modified_duration(self, y: float, settle: date) -> float:
        """-(1/P) dP/dy: percentage price change per unit change in yield."""
        f = self.frequency
        cfs = self.cashflows(settle)
        p = sum(cf.amount * (1 + y / f) ** -cf.periods for cf in cfs)
        dp = sum(-cf.periods / f * cf.amount * (1 + y / f) ** (-cf.periods - 1) for cf in cfs)
        return -dp / p

    def convexity(self, y: float, settle: date) -> float:
        """(1/P) d2P/dy2."""
        f = self.frequency
        cfs = self.cashflows(settle)
        p = sum(cf.amount * (1 + y / f) ** -cf.periods for cf in cfs)
        d2p = sum(
            cf.periods * (cf.periods + 1) / f**2 * cf.amount * (1 + y / f) ** (-cf.periods - 2)
            for cf in cfs
        )
        return d2p / p

    def dv01(self, y: float, settle: date) -> float:
        """Dirty price change per 100 face for a 1 bp fall in yield."""
        return self.modified_duration(y, settle) * self.dirty_from_yield(y, settle) * 1e-4

    # --- curve pricing -----------------------------------------------------------------

    def dirty_from_curve(self, curve: DiscountCurve, settle: date) -> float:
        """Dirty price per 100 at settlement: each payment at its discount factor.

        Discount factors from the curve's reference date are rolled forward to settlement.
        """
        cfs = self.cashflows(settle)
        dfs = curve.df(np.array([curve.time(cf.date) for cf in cfs]))
        return float(np.dot([cf.amount for cf in cfs], dfs)) / curve.df_at(settle)

    def spread_to_curve_bp(self, clean: float, curve: DiscountCurve, settle: date) -> float:
        """Market yield minus the yield of the curve's price, in bp. Positive = cheap.

        A positive spread means the market pays more yield than the fitted curve says the
        bond's cash flows deserve: the bond is cheap to the curve.
        """
        model_clean = self.dirty_from_curve(curve, settle) - self.accrued(settle)
        return (
            self.yield_from_clean(clean, settle) - self.yield_from_clean(model_clean, settle)
        ) * 1e4
