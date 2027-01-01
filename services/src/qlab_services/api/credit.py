"""The Credit page: the corporate spread curve, synthetic CDS names and the CDS pricer.

Real data: Treasury's HQM corporate bond yield curve (high-quality, AAA to A, spot rates,
monthly averages, semi-annual bond-equivalent). The spread is HQM minus our US Treasury zero
curve at the month end, on the same compounding.

Synthetic data: single-name CDS par spreads for invented names (SYN-AA1 ... SYN-B1), scaled
from that day's HQM spread curve (see qcore.data.synthetic). They are generated on request,
never stored, and labelled wherever shown. No free source publishes single-name CDS quotes.

CDS maths: the ISDA standard model (qcore.credit), discounted on the Treasury curve, not the
USD OIS curve the standard uses (a decision taken at sign-off; no free USD swap quotes).
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from qcore.credit import Cds, CdsQuote, bootstrap_hazard, cds_risk, upfront_from_spread, value_cds
from qcore.curves import DiscountCurve
from qcore.data.synthetic import CDS_TENORS, NAMES, synthetic_cds_quotes
from qlab_services.api.rates import RatesService, latest_known

HQM_SHOWN = ("1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y")
HISTORY_TENORS = ("2Y", "5Y", "10Y", "30Y")
HQM_START = date(2020, 1, 1)
STANDARD_COUPON_BP = {"AA": 100, "A": 100, "BBB": 100, "BB": 500, "B": 500}

NOTICES = [
    "Corporate curve: US Treasury HQM corporate bond yield curve, spot rates, monthly "
    "averages (Source: U.S. Department of the Treasury). High quality means AAA to A.",
    "Spread: HQM spot minus the US Treasury zero curve at the month end (semi-annual).",
    "CDS names are SYNTHETIC: invented codes, par spreads scaled from the HQM spread curve. "
    "No free source publishes single-name CDS quotes.",
    "CDS pricing: the ISDA standard model, discounted on the Treasury curve rather than "
    "USD OIS; recovery 40% (25% for SYN-B1).",
]


def tenor_years(label: str) -> float:
    n = float(label[:-1])
    return n / 12 if label.endswith("M") else n


def _r(x: float | None, nd: int = 6) -> float | None:
    return None if x is None or not math.isfinite(x) else round(float(x), nd)


def month_end_ns(day: date) -> int:
    """End of the day, UTC: what was known of a month-end curve by then."""
    t = datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=UTC)
    return int(t.timestamp() * 1e9)


@dataclass(frozen=True)
class CreditMarket:
    hqm_month: date
    hqm: dict[str, float]  # label -> spot rate, %
    ust_day: date
    ust: DiscountCurve  # the Treasury curve at the HQM month end
    spread_bp: dict[str, float]  # label -> HQM minus Treasury, bp
    today: date  # the Treasury curve day used for CDS pricing
    disc: DiscountCurve


class CreditService:
    def __init__(self, rates: RatesService):
        self.rates = rates
        self._spread_cache: dict[tuple[date, date], dict[str, float]] = {}

    def hqm_history(self, as_of_ns: int) -> dict[date, dict[str, float]]:
        end = datetime.fromtimestamp(as_of_ns / 1e9, tz=UTC).date()
        ids = [f"HQM.SPOT.{k}" for k in HQM_SHOWN]
        vals = latest_known(self.rates.store.daily(ids, HQM_START, end, as_of_ns))
        by_month: dict[date, dict[str, float]] = defaultdict(dict)
        for (sid, day), v in vals.items():
            by_month[day][sid.rsplit(".", 1)[1]] = v
        return {m: v for m, v in sorted(by_month.items()) if len(v) == len(HQM_SHOWN)}

    def _ust_at(self, as_of_ns: int) -> tuple[date, DiscountCurve] | None:
        try:
            b = self.rates.build(self.rates.inputs("UST", as_of_ns))
        except LookupError:
            return None
        return b.day, b.curve

    def _spreads(self, month: date, hqm: dict[str, float]) -> tuple[date, dict[str, float]] | None:
        got = self._ust_at(month_end_ns(month))
        if got is None or (month - got[0]).days > 7:
            return None  # no Treasury curve close enough to the month end
        day, ust = got
        key = (month, day)
        if key not in self._spread_cache:
            out = {}
            for k, v in hqm.items():
                # HQM maturities run from the month end; the curve's clock from its own day.
                t0, t1 = ust.time(month), ust.time(month) + tenor_years(k)
                growth = ust.df(t0) / ust.df(t1)
                z = 2 * (growth ** (1 / (2 * tenor_years(k))) - 1)  # semi-annual
                out[k] = round((v / 100 - z) * 1e4, 2)
            self._spread_cache[key] = out
        return day, self._spread_cache[key]

    def market(self, as_of_ns: int) -> CreditMarket:
        hist = self.hqm_history(as_of_ns)
        if not hist:
            raise LookupError("no HQM corporate curve known at this time")
        now = self._ust_at(as_of_ns)
        if now is None:
            raise LookupError("no Treasury curve known at this time")
        # The latest HQM month that has a Treasury curve at its end.
        for month in reversed(hist):
            got = self._spreads(month, hist[month])
            if got is not None:
                ust_day, spread = got
                ust = self._ust_at(month_end_ns(month))
                assert ust is not None
                return CreditMarket(month, hist[month], ust_day, ust[1], spread, now[0], now[1])
        raise LookupError("no Treasury curve at any HQM month end")

    def names(self, m: CreditMarket) -> list[tuple[Any, list[CdsQuote]]]:
        hg = {tenor_years(k): v for k, v in m.spread_bp.items() if tenor_years(k) <= 10}
        quotes = synthetic_cds_quotes(m.today, hg)
        out = []
        for n in NAMES:
            qs = [q for q in quotes if q.code == n.code]
            out.append((n, [CdsQuote(round(q.tenor * 12), q.spread_bp / 1e4) for q in qs]))
        return out

    def view(self, as_of_ns: int) -> dict[str, Any]:
        m = self.market(as_of_ns)
        hist = self.hqm_history(as_of_ns)
        history = []
        for month, hqm in hist.items():
            got = self._spreads(month, hqm)
            history.append(
                {
                    "month": month.isoformat(),
                    "hqm_pct": {k: hqm[k] for k in HISTORY_TENORS},
                    "spread_bp": None if got is None else {k: got[1][k] for k in HISTORY_TENORS},
                }
            )
        names = []
        for n, qs in self.names(m):
            hz = bootstrap_hazard(m.today, m.disc, qs, n.recovery)
            coupon = STANDARD_COUPON_BP[n.rating]
            five = next(q.spread for q in qs if q.tenor_months == 60)
            names.append(
                {
                    "code": n.code,
                    "rating": n.rating,
                    "recovery": n.recovery,
                    "spreads_bp": {
                        f"{q.tenor_months // 12}Y": round(q.spread * 1e4, 2) for q in qs
                    },
                    "coupon_bp": coupon,
                    "upfront_5y_pct": _r(
                        100
                        * upfront_from_spread(m.today, m.disc, 60, five, coupon / 1e4, n.recovery),
                        4,
                    ),
                    "default_prob_5y_pct": _r(100 * (1 - hz.survival(5.0)), 3),
                    "survival": [
                        {"years": t, "prob": _r(hz.survival(t), 6)} for t in (0.5, *CDS_TENORS)
                    ],
                    "hazard_pct": [
                        {"to_years": _r(t, 4), "rate": _r(100 * h, 4)}
                        for t, h in zip(hz.times, hz.hazards, strict=True)
                    ],
                    "synthetic": True,
                }
            )
        return {
            "hqm_month": m.hqm_month.isoformat(),
            "treasury_day_for_spread": m.ust_day.isoformat(),
            "treasury_day_for_cds": m.today.isoformat(),
            "curve": [
                {
                    "tenor": k,
                    "years": tenor_years(k),
                    "hqm_pct": m.hqm[k],
                    "treasury_pct": _r(m.hqm[k] - m.spread_bp[k] / 100, 4),
                    "spread_bp": m.spread_bp[k],
                }
                for k in HQM_SHOWN
            ],
            "history": history,
            "names": names,
            "cds": self.price(as_of_ns, "SYN-BBB1", 60, None, 10_000_000, True, market=m),
            "notices": NOTICES,
        }

    def price(
        self,
        as_of_ns: int,
        code: str,
        tenor_months: int,
        coupon_bp: float | None,
        notional: float,
        buyer: bool,
        market: CreditMarket | None = None,
    ) -> dict[str, Any]:
        m = market or self.market(as_of_ns)
        found = [(n, qs) for n, qs in self.names(m) if n.code == code.upper()]
        if not found:
            raise ValueError(f"unknown name {code!r}; one of {', '.join(n.code for n in NAMES)}")
        if not 6 <= tenor_months <= 120:
            raise ValueError("tenor must be 6 to 120 months")
        if notional <= 0:
            raise ValueError("notional must be positive")
        n, qs = found[0]
        coupon = (STANDARD_COUPON_BP[n.rating] if coupon_bp is None else coupon_bp) / 1e4
        cds = Cds.standard(m.today, tenor_months, coupon, notional, buyer)
        hz = bootstrap_hazard(m.today, m.disc, qs, n.recovery)
        v = value_cds(cds, m.disc, hz, n.recovery)
        risk = cds_risk(cds, m.disc, qs, n.recovery)
        sign = 1 if buyer else -1
        return {
            "name": n.code,
            "rating": n.rating,
            "synthetic": True,
            "side": "buy protection" if buyer else "sell protection",
            "trade_date": m.today.isoformat(),
            "maturity": cds.maturity.isoformat(),
            "notional": notional,
            "coupon_bp": round(coupon * 1e4, 4),
            "recovery": n.recovery,
            "par_spread_bp": _r(v.par_spread * 1e4, 4),
            "upfront_pct": _r(100 * v.upfront, 5),  # paid by the protection buyer
            "upfront_amount": _r(v.upfront * notional * sign, 2),  # paid (+) or received (-)
            "clean_price": _r(v.clean_price, 5),
            "value": _r(v.value, 2),
            "accrued": _r(v.accrued * notional, 2),  # rebated to the buyer at settlement
            "legs": {
                "protection": _r(v.protection, 2),
                "premium": _r(v.premium, 2),
                "accrual_on_default": _r(v.default_accrual, 2),
                "rebate": _r(v.rebate, 2),
            },
            "risky_annuity": _r(v.risky_annuity, 6),
            "risk": {
                "cs01": _r(risk.cs01, 2),
                "key_cs01": [
                    {"tenor": f"{q.tenor_months // 12}Y", "cs01": _r(k, 2)}
                    for q, k in zip(
                        sorted(qs, key=lambda q: q.tenor_months), risk.key_cs01, strict=True
                    )
                ],
                "rec01": _r(risk.rec01, 2),
                "jump_to_default": _r(risk.jump_to_default, 2),
            },
            "coupons": [
                {
                    "start": c.start.isoformat(),
                    "end": c.end.isoformat(),
                    "pay": c.pay.isoformat(),
                    "year_fraction": _r(c.year_fraction, 6),
                }
                for c in cds.coupons()[:4]
            ],
            "discounting": f"US Treasury curve of {m.today.isoformat()}",
        }
