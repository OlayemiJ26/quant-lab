"""Hazard curves and CDS under the ISDA standard model, against QuantLib 1.44's IsdaCdsEngine."""

from __future__ import annotations

import random
from datetime import date, timedelta

import numpy as np
import pytest
import QuantLib as ql  # noqa: N813 (its usual name)

from qcore.credit import (
    Cds,
    CdsQuote,
    HazardCurve,
    bootstrap_hazard,
    cds_maturity,
    cds_risk,
    cds_schedule,
    upfront_from_spread,
    value_cds,
)
from qcore.curves import DiscountCurve

TD = date(2026, 12, 17)
QUOTES = [
    CdsQuote(6, 0.0042),
    CdsQuote(12, 0.0055),
    CdsQuote(36, 0.0081),
    CdsQuote(60, 0.0102),
    CdsQuote(84, 0.0118),
    CdsQuote(120, 0.0131),
]


def qd(d: date) -> ql.Date:
    return ql.Date(d.day, d.month, d.year)


def pd(d: ql.Date) -> date:
    return date(d.year(), d.month(), d.dayOfMonth())


def curves(
    td: date, base: float = 0.04, hz: tuple[float, ...] = (0.010, 0.014, 0.019, 0.023, 0.026, 0.028)
):
    days = (30, 91, 182, 365, 730, 1095, 1826, 2557, 3652, 5478)
    dt = [td + timedelta(days=x) for x in days]
    t = np.array([(d - td).days / 365 for d in dt])
    dfs = np.exp(-(base + 0.006 * np.log1p(t)) * t)
    disc = DiscountCurve(td, t, dfs)
    ht = [td + timedelta(days=x) for x in (200, 700, 1300, 1900, 2700, 3700)]
    haz = HazardCurve(td, [(d - td).days / 365 for d in ht], list(hz))
    qdisc = ql.DiscountCurve([qd(td)] + [qd(d) for d in dt], [1.0, *dfs], ql.Actual365Fixed())
    qdisc.enableExtrapolation()
    qhaz = ql.HazardRateCurve([qd(td)] + [qd(d) for d in ht], [hz[0], *hz], ql.Actual365Fixed())
    qhaz.enableExtrapolation()
    return disc, haz, qdisc, qhaz


def ql_schedule(td: date, maturity: date) -> ql.Schedule:
    q = ql.Period(ql.Quarterly)
    rule = ql.DateGeneration.CDS2015
    return ql.Schedule(
        qd(td), qd(maturity), q, ql.WeekendsOnly(), ql.Following, ql.Unadjusted, rule, False
    )


def ql_cds(td: date, c: Cds) -> ql.CreditDefaultSwap:
    side = ql.Protection.Buyer if c.buyer else ql.Protection.Seller
    sch = ql_schedule(td, c.maturity)
    return ql.CreditDefaultSwap(
        side, c.notional, c.coupon, sch, ql.Following, ql.Actual360(),
        True, True, qd(td), None, ql.Actual360(True), True, qd(td), 3,
    )  # fmt: skip


def test_maturities_and_schedules_match_quantlib() -> None:
    rng = random.Random(7)
    for _ in range(300):
        td = date(2024, 1, 1) + timedelta(days=rng.randrange(1600))
        for m in (3, 6, 12, 36, 60, 120):
            ref = pd(ql.cdsMaturity(qd(td), ql.Period(m, ql.Months), ql.DateGeneration.CDS2015))
            assert cds_maturity(td, m) == ref, (td, m)
            assert cds_schedule(td, ref) == [pd(x) for x in ql_schedule(td, ref)], (td, m)


def test_roll_dates() -> None:
    # New 5-year contracts roll on 20 March and 20 September, to June and December maturities.
    assert cds_maturity(date(2026, 9, 19), 60) == date(2031, 6, 20)
    assert cds_maturity(date(2026, 9, 21), 60) == date(2031, 12, 20)  # rolled on 20 September
    assert cds_maturity(date(2026, 12, 21), 60) == date(2031, 12, 20)  # no roll on 20 December
    assert cds_maturity(date(2027, 3, 20), 60) == date(2032, 6, 20)


@pytest.mark.parametrize(
    "td", [date(2026, 12, 17), date(2026, 3, 20), date(2026, 6, 22), date(2027, 1, 4)]
)
def test_legs_match_quantlib_isda_engine(td: date) -> None:
    ql.Settings.instance().evaluationDate = qd(td)
    disc, haz, qdisc, qhaz = curves(td)
    engine = ql.IsdaCdsEngine(
        ql.DefaultProbabilityTermStructureHandle(qhaz), 0.4, ql.YieldTermStructureHandle(qdisc)
    )
    for m in (6, 12, 60, 120):
        for cpn in (0.01, 0.05):
            for buyer in (True, False):
                c = Cds.standard(td, m, cpn, 1e7, buyer)
                v = value_cds(c, disc, haz, 0.4)
                q = ql_cds(td, c)
                q.setPricingEngine(engine)
                assert v.protection == pytest.approx(
                    q.defaultLegNPV(), abs=1e-8
                )  # 1e-15 of notional
                assert v.premium == pytest.approx(q.couponLegNPV(), abs=1e-8)
                assert v.rebate == pytest.approx(q.accrualRebateNPV(), abs=1e-8)
                assert v.value == pytest.approx(q.NPV(), abs=1e-8)
                assert v.par_spread == pytest.approx(q.fairSpread(), abs=1e-14)
                if buyer:
                    assert v.upfront == pytest.approx(q.fairUpfront(), abs=1e-14)


def test_taylor_region_and_no_bias_options() -> None:
    """Near-zero rates and hazards use the model's Taylor expansion; both switches match."""
    td = date(2026, 12, 17)
    ql.Settings.instance().evaluationDate = qd(td)
    disc, haz, qdisc, qhaz = curves(td, base=0.00001, hz=(1e-6, 2e-6, 3e-6, 4e-6, 5e-6, 6e-6))
    for taylor, bias in ((True, True), (False, False)):
        hz = ql.DefaultProbabilityTermStructureHandle(qhaz)
        dc = ql.YieldTermStructureHandle(qdisc)
        fix = ql.IsdaCdsEngine.Taylor if taylor else ql.IsdaCdsEngine.NoFix
        acc = ql.IsdaCdsEngine.HalfDayBias if bias else ql.IsdaCdsEngine.NoBias
        eng = ql.IsdaCdsEngine(hz, 0.4, dc, False, fix, acc, ql.IsdaCdsEngine.Piecewise)
        c = Cds.standard(td, 60, 0.01, 1e7)
        q = ql_cds(td, c)
        q.setPricingEngine(eng)
        v = value_cds(c, disc, haz, 0.4, half_day_bias=bias, taylor=taylor)
        assert v.value == pytest.approx(q.NPV(), abs=1e-7)


def test_bootstrap_reprices_quotes_and_matches_quantlib() -> None:
    ql.Settings.instance().evaluationDate = qd(TD)
    disc, _, qdisc, _ = curves(TD)
    curve = bootstrap_hazard(TD, disc, QUOTES, 0.4)
    for q in QUOTES:
        par = value_cds(Cds.standard(TD, q.tenor_months, q.spread), disc, curve, 0.4).par_spread
        assert abs(par - q.spread) * 1e4 < 0.01  # acceptance: every quote to 0.01 bp
        assert abs(par - q.spread) < 1e-13
    dc = ql.YieldTermStructureHandle(qdisc)
    rule = ql.DateGeneration.CDS2015
    helpers = [
        ql.SpreadCdsHelper(
            q.spread, ql.Period(q.tenor_months, ql.Months), 0, ql.WeekendsOnly(), ql.Quarterly,
            ql.Following, rule, ql.Actual360(), 0.4, dc,
            True, True, ql.Date(), ql.Actual360(True), True, ql.CreditDefaultSwap.ISDA,
        )
        for q in QUOTES
    ]  # fmt: skip
    ref = ql.PiecewiseFlatHazardRate(qd(TD), helpers, ql.Actual365Fixed())
    ref.enableExtrapolation()
    assert curve.node_dates() == [pd(d) for d in list(ref.dates())[1:]]
    for t in (0.3, 1.0, 2.5, 4.9, 7.0, 9.9, 12.0):
        assert curve.survival(t) == pytest.approx(ref.survivalProbability(t), abs=1e-12)


def test_upfront_conversion_and_risk() -> None:
    ql.Settings.instance().evaluationDate = qd(TD)
    disc, _, _, _ = curves(TD)
    # A name quoted at 100 bp on a 100 bp coupon costs (almost) nothing upfront; wider costs more.
    assert abs(upfront_from_spread(TD, disc, 60, 0.0100, 0.01)) < 2e-4
    assert upfront_from_spread(TD, disc, 60, 0.0300, 0.01) > 0.07  # about 8 points
    assert upfront_from_spread(TD, disc, 60, 0.0300, 0.05) < 0  # 500 bp coupon on a 300 bp name
    c = Cds.standard(TD, 60, 0.01, 1e7, buyer=True)
    r = cds_risk(c, disc, QUOTES, 0.4)
    assert r.cs01 > 0  # a protection buyer gains when spreads widen
    assert sum(r.key_cs01) == pytest.approx(r.cs01, rel=0.01)  # acceptance: within 1%
    assert 0.9 * 4500 < r.cs01 < 1.1 * 4500  # about 4.5 years of risky duration on 10m per bp
    seller = cds_risk(Cds.standard(TD, 60, 0.01, 1e7, buyer=False), disc, QUOTES, 0.4)
    assert seller.cs01 == pytest.approx(-r.cs01, rel=1e-9)
    assert seller.jump_to_default < -5e6  # a seller loses most of the 60% unrecovered on default
