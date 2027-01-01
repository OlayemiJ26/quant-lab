"""Credit default swaps under the ISDA standard model, and the hazard-rate bootstrap.

The contract follows the post-2015 standard ("CDS2015"): quarterly premium dates on the 20th
of March, June, September and December, moved to the next weekday; new maturities roll twice a
year, on 20 March and 20 September, to 20 June and 20 December dates; ACT/360 accrual with one
extra day in the last period; protection from the day after the trade date; the upfront and
the rebate of accrued premium settle three business days after the trade.

Pricing follows the ISDA standard model: the discount curve has flat forwards between its
nodes and the hazard curve flat hazard rates between its nodes, so each leg is an exact sum
over the union of both curves' nodes (with the model's Taylor expansion when a segment's
forward plus hazard is tiny, and its half-day bias in the accrual on default). QuantLib's
``IsdaCdsEngine`` implements the same model; the tests compare the two.

Money is per unit of notional unless a notional is given; spreads and coupons are decimals
(0.01 = 100 bp); ``upfront`` is a fraction of notional paid by the protection buyer.
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from scipy.optimize import brentq

from qcore.credit.hazard import HazardCurve
from qcore.curves.curve import DiscountCurve
from qcore.curves.schedule import add_months
from qcore.data.calendars import WEEKDAYS, BusinessDayConvention

FOLLOWING = BusinessDayConvention.FOLLOWING
TAYLOR_LIMIT = 1e-4
HALF_DAY = 1.0 / 730.0


def previous_twentieth(day: date) -> date:
    """The last 20 March, June, September or December on or before ``day``."""
    d = date(day.year, day.month, 20)
    if d > day:
        d = add_months(d, -1)
    return add_months(d, -(d.month % 3))


def next_twentieth(day: date) -> date:
    """The first 20 March, June, September or December on or after ``day``."""
    d = date(day.year, day.month, 20)
    if d < day:
        d = add_months(d, 1)
    return add_months(d, (3 - d.month % 3) % 3)


def cds_maturity(trade_date: date, tenor_months: int) -> date:
    """Standard maturity for a tenor (CDS2015: new contracts roll on 20 March and
    20 September, to June and December maturities)."""
    if tenor_months <= 0 or tenor_months % 3:
        raise ValueError("tenor must be a positive multiple of 3 months")
    anchor = previous_twentieth(trade_date)
    if anchor.month in (6, 12):
        anchor = add_months(anchor, -3)
    return add_months(anchor, tenor_months + 3)


def cds_schedule(trade_date: date, maturity: date) -> list[date]:
    """Accrual dates: the IMM date on or before the trade (moved to a weekday), every IMM date
    after it (moved to a weekday), then the maturity itself, unadjusted."""
    prev20 = previous_twentieth(trade_date)
    dates = []
    if WEEKDAYS.adjust(prev20, FOLLOWING) > trade_date:
        dates.append(add_months(prev20, -3))
    dates.append(prev20)
    seed = prev20
    nxt = next_twentieth(trade_date)
    if nxt != trade_date:
        dates.append(nxt)
        seed = nxt
    n = 1
    while True:
        d = add_months(seed, 3 * n)
        if d > maturity:
            break
        if WEEKDAYS.adjust(dates[-1], FOLLOWING) != WEEKDAYS.adjust(d, FOLLOWING):
            dates.append(d)
        n += 1
    if dates[-1] != maturity:
        dates.append(next_twentieth(maturity))
    dates[0] = WEEKDAYS.adjust(dates[0], FOLLOWING)
    for i in range(1, len(dates) - 1):
        dates[i] = WEEKDAYS.adjust(dates[i], FOLLOWING)
    if len(dates) >= 2 and dates[-2] >= dates[-1]:
        dates[-2] = dates[-1]
        dates.pop()
    if len(dates) >= 2 and dates[1] <= dates[0]:
        dates.pop(0)
    return dates


@dataclass(frozen=True)
class Coupon:
    start: date
    end: date
    pay: date
    year_fraction: float  # ACT/360; the last period counts its end date too
    last: bool

    def accrued(self, day: date) -> float:
        """Accrual fraction earned by ``day`` (QuantLib's FixedRateCoupon.accruedAmount)."""
        if day <= self.start or day > self.pay:
            return 0.0
        days = (min(day, self.end) - self.start).days + (1 if self.last else 0)
        return days / 360.0


@dataclass(frozen=True)
class Cds:
    """A standard CDS traded (and valued) on ``trade_date``.

    Attributes:
        trade_date: the trade and valuation date; curves must start on it.
        maturity: the scheduled end of protection (a 20th IMM date).
        coupon: the running premium as a decimal (0.01 or 0.05 for standard contracts,
            or the par spread for a par contract).
        notional: face amount protected.
        buyer: True for the protection buyer (pays premium), False for the seller.
    """

    trade_date: date
    maturity: date
    coupon: float
    notional: float = 1.0
    buyer: bool = True
    settle_days: int = 3

    @classmethod
    def standard(
        cls,
        trade_date: date,
        tenor_months: int,
        coupon: float,
        notional: float = 1.0,
        buyer: bool = True,
    ) -> Cds:
        return cls(trade_date, cds_maturity(trade_date, tenor_months), coupon, notional, buyer)

    def coupons(self) -> list[Coupon]:
        d = cds_schedule(self.trade_date, self.maturity)
        out = []
        for i in range(len(d) - 1):
            last = i == len(d) - 2
            days = (d[i + 1] - d[i]).days + (1 if last else 0)
            out.append(
                Coupon(d[i], d[i + 1], WEEKDAYS.adjust(d[i + 1], FOLLOWING), days / 360.0, last)
            )
        return out

    @property
    def settlement_date(self) -> date:
        return WEEKDAYS.add_business_days(self.trade_date, self.settle_days)

    def accrued(self) -> float:
        """Premium accrued to the step-in date (trade + 1), per unit notional and coupon
        rate 1: what the buyer is rebated at settlement."""
        step_in = self.trade_date + timedelta(days=1)
        cps = self.coupons()
        if self.trade_date < cps[0].start:
            return 0.0
        for i, c in enumerate(cps):
            if step_in > c.pay:
                continue
            if step_in == c.pay:
                return c.year_fraction if i == len(cps) - 1 else 0.0
            return c.accrued(step_in)
        return 0.0


@dataclass(frozen=True)
class CdsValue:
    """The legs of a CDS, signed from the holder's side (buyer or seller), per ``notional``."""

    protection: float  # default leg
    premium: float  # coupons including accrual paid on default
    default_accrual: float
    rebate: float  # accrued premium rebated at settlement
    settlement_df: float  # discount factor to the settlement date
    par_spread: float  # the coupon that makes the contract worth zero with no upfront
    upfront: float  # fraction of notional the buyer pays at settlement for this coupon
    risky_annuity: float  # premium leg value per unit coupon rate (the coupon leg's "RPV01")
    accrued: float  # rebated accrued premium, as a fraction of notional

    @property
    def value(self) -> float:
        """Worth of the contract to its holder with no upfront exchanged."""
        return self.protection + self.premium + self.rebate

    @property
    def clean_price(self) -> float:
        """Quoted price per 100: 100 minus the points upfront, as markets quote it."""
        return 100.0 * (1.0 - self.upfront)


def _nodes(disc: DiscountCurve, hazard: HazardCurve) -> list[date]:
    ref = disc.reference
    d_nodes = {ref + timedelta(days=round(t * 365)) for t in disc.times}
    return sorted(d_nodes | set(hazard.node_dates()))


def value_cds(
    cds: Cds,
    disc: DiscountCurve,
    hazard: HazardCurve,
    recovery: float,
    half_day_bias: bool = True,
    taylor: bool = True,
) -> CdsValue:
    """Value ``cds`` under the ISDA standard model (QuantLib ``IsdaCdsEngine`` defaults)."""
    if disc.reference != cds.trade_date or hazard.reference != cds.trade_date:
        raise ValueError("both curves must start on the trade date")
    if not 0 <= recovery < 1:
        raise ValueError("recovery must be in [0, 1)")
    ref = cds.trade_date

    def t(d: date) -> float:
        return (d - ref).days / 365.0

    def pq(d: date) -> tuple[float, float]:
        return disc.df(t(d)), hazard.survival(t(d))

    nodes = _nodes(disc, hazard) or [cds.maturity]
    eps = max(cds.coupons()[0].start, ref + timedelta(days=1))  # effective protection start
    fix = 0.0 if taylor else 1e-50

    # Protection leg.
    protection = 0.0
    d0 = eps - timedelta(days=1)
    p0, q0 = pq(d0)
    for node in nodes[bisect.bisect_right(nodes, eps) :]:
        d1 = min(node, cds.maturity)
        p1, q1 = pq(d1)
        fh, hh = math.log(p0) - math.log(p1), math.log(q0) - math.log(q1)
        g = fh + hh
        if taylor and g < TAYLOR_LIMIT:
            g2 = g * g
            protection += p0 * q0 * hh * (1 - 0.5 * g + g2 / 6 - g2 * g / 24 + g2 * g2 / 120)
        else:
            protection += hh / (g + fix) * (p0 * q0 - p1 * q1)
        p0, q0 = p1, q1
        if node > cds.maturity:
            break
    protection *= (1 - recovery) * cds.notional

    # Premium leg: coupons plus premium accrued at default.
    premium_unit = 0.0  # per unit coupon rate and notional
    accrual_unit = 0.0
    for c in cds.coupons():
        if c.pay > eps:
            p, _ = pq(c.pay)
            _, q = pq(c.pay - timedelta(days=1))
            premium_unit += c.year_fraction * p * q
        if c.end > eps:
            start = max(c.start, eps) - timedelta(days=1)
            end = c.pay - timedelta(days=1)
            tstart = t(c.start - timedelta(days=1)) - (HALF_DAY if half_day_bias else 0.0)
            local = [
                start,
                *nodes[bisect.bisect_right(nodes, start) : bisect.bisect_left(nodes, end)],
                end,
            ]
            acc = 0.0
            t0 = t(local[0])
            p0, q0 = pq(local[0])
            for d1 in local[1:]:
                t1 = t(d1)
                p1, q1 = pq(d1)
                fh, hh = math.log(p0) - math.log(p1), math.log(q0) - math.log(q1)
                g = fh + hh
                if taylor and g < TAYLOR_LIMIT:
                    g2 = g * g
                    acc += (
                        hh
                        * p0
                        * q0
                        * (
                            (t0 - tstart) * (1 - 0.5 * g + g2 / 6 - g2 * g / 24)
                            + (t1 - t0) * (0.5 - g / 3 + g2 / 8 - g2 * g / 30)
                        )
                    )
                else:
                    acc += (hh / (g + fix)) * (
                        (t1 - t0) * ((p0 * q0 - p1 * q1) / (g + fix) - p1 * q1)
                        + (t0 - tstart) * (p0 * q0 - p1 * q1)
                    )
                t0, p0, q0 = t1, p1, q1
            accrual_unit += acc * 365.0 / 360.0

    settle_df = disc.df(t(cds.settlement_date))
    accrued = cds.accrued()
    n, s = cds.notional, cds.coupon
    premium = (premium_unit + accrual_unit) * s * n
    rebate = settle_df * accrued * s * n
    sign = 1.0 if cds.buyer else -1.0
    # Worth to the buyer: protection received, premium paid, accrued rebated to them.
    buyer_value = protection - premium + rebate
    annuity = (premium_unit + accrual_unit) - settle_df * accrued  # net of the rebate, per unit
    par = protection / (annuity * n) if annuity > 0 else math.nan
    upfront = buyer_value / (settle_df * n)
    return CdsValue(
        protection=sign * protection,
        premium=-sign * premium,
        default_accrual=-sign * accrual_unit * s * n,
        rebate=sign * rebate,
        settlement_df=settle_df,
        par_spread=par,
        upfront=upfront,
        risky_annuity=(premium_unit + accrual_unit) * n,
        accrued=accrued * s,
    )


@dataclass(frozen=True)
class CdsQuote:
    """A par spread quote: the coupon at which a standard CDS of this tenor is worth zero."""

    tenor_months: int
    spread: float  # decimal


def bootstrap_hazard(
    trade_date: date, disc: DiscountCurve, quotes: Sequence[CdsQuote], recovery: float
) -> HazardCurve:
    """Hazard curve that reprices every par-spread quote, solved in maturity order.

    Each quote's node sits one day after its last premium payment date (as in QuantLib), so
    it covers everything that contract reads, survival to the day before the last payment
    and protection to maturity, and later quotes cannot move an earlier contract's value."""
    qs = sorted(quotes, key=lambda q: q.tenor_months)
    if not qs:
        raise ValueError("no quotes")
    times: list[float] = []
    rates: list[float] = []
    for q in qs:
        cds = Cds.standard(trade_date, q.tenor_months, q.spread)
        node = cds.coupons()[-1].pay + timedelta(days=1)
        tm = (node - trade_date).days / 365.0
        if times and tm <= times[-1]:
            raise ValueError(f"two quotes share the maturity {cds.maturity}")

        def gap(h: float, cds: Cds = cds, tm: float = tm) -> float:
            curve = HazardCurve(trade_date, [*times, tm], [*rates, h])
            return value_cds(cds, disc, curve, recovery).value

        rates.append(brentq(gap, 1e-12, 20.0, xtol=1e-16, rtol=1e-15, maxiter=200))
        times.append(tm)
    return HazardCurve(trade_date, times, rates)


def flat_hazard_from_spread(
    trade_date: date, disc: DiscountCurve, tenor_months: int, spread: float, recovery: float
) -> HazardCurve:
    """The flat hazard curve that prices one quote at par: how markets turn a quoted spread
    into an upfront for a standard coupon."""
    return bootstrap_hazard(trade_date, disc, [CdsQuote(tenor_months, spread)], recovery)


def upfront_from_spread(
    trade_date: date,
    disc: DiscountCurve,
    tenor_months: int,
    spread: float,
    coupon: float,
    recovery: float = 0.4,
) -> float:
    """Points upfront (fraction of notional, buyer pays) for a standard coupon, from a quoted
    spread on a flat hazard curve: the market's conversion."""
    curve = flat_hazard_from_spread(trade_date, disc, tenor_months, spread, recovery)
    return value_cds(Cds.standard(trade_date, tenor_months, coupon), disc, curve, recovery).upfront


@dataclass(frozen=True)
class CdsRisk:
    cs01: float  # change in value for every quote up 1 bp
    key_cs01: list[float]  # one quote up 1 bp at a time, in quote order
    rec01: float  # recovery up 1 percentage point, curve rebuilt from the same quotes
    jump_to_default: float  # change in value if the name defaulted now


def cds_risk(cds: Cds, disc: DiscountCurve, quotes: Sequence[CdsQuote], recovery: float) -> CdsRisk:
    """Sensitivities by bump and rebuild, like DV01 in Phase 2: money per ``cds.notional``,
    positive = the holder gains."""
    qs = sorted(quotes, key=lambda q: q.tenor_months)
    base = value_cds(
        cds, disc, bootstrap_hazard(cds.trade_date, disc, qs, recovery), recovery
    ).value

    def revalue(bumped: Sequence[CdsQuote], rec: float = recovery) -> float:
        curve = bootstrap_hazard(cds.trade_date, disc, bumped, rec)
        return value_cds(cds, disc, curve, rec).value - base

    up = [CdsQuote(q.tenor_months, q.spread + 1e-4) for q in qs]
    keys = [revalue([up[j] if j == i else q for j, q in enumerate(qs)]) for i in range(len(qs))]
    sign = 1.0 if cds.buyer else -1.0
    # On default now: protection pays (1 - R) of notional, accrued premium is settled, and the
    # contract's current value is given up.
    owed = (
        cds.notional * cds.coupon * cds.accrued()
    )  # premium accrued to default, paid by the buyer
    jtd = sign * ((1 - recovery) * cds.notional - owed) - base
    return CdsRisk(revalue(up), keys, revalue(qs, recovery + 0.01), jtd)
