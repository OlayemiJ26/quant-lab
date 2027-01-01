"""The Equities part of the Equities and vol page: factor returns and company fundamentals.

Factors: Kenneth French's daily Fama-French five factors plus momentum, in percent per day.
Only values known at the as-of are used (a month counts as known at the end of the second
month after it; ADR 0012). The raw files are copyrighted and are not republished: the page
shows figures derived from them.

Fundamentals: SEC EDGAR company facts for twelve large US companies, as filed. Trailing
twelve months (TTM) = the last annual figure + this year's year-to-date - last year's
year-to-date. A figure a company does not report stays empty; none is derived from others.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import numpy as np

from qcore.data.facts import CompanyFact
from qlab_services.api.rates import latest_known
from qlab_services.api.store import MarketStore
from qlab_services.loaders.credit_equity_sources import COMPANIES

NAMES = {
    "AAPL": "Apple",
    "MSFT": "Microsoft",
    "GOOGL": "Alphabet",
    "AMZN": "Amazon",
    "NVDA": "NVIDIA",
    "META": "Meta Platforms",
    "XOM": "Exxon Mobil",
    "JNJ": "Johnson & Johnson",
    "WMT": "Walmart",
    "PG": "Procter & Gamble",
    "KO": "Coca-Cola",
    "CAT": "Caterpillar",
}

FACTORS = {
    "MKTRF": "Market minus risk-free",
    "SMB": "Size (small minus big)",
    "HML": "Value (high minus low book-to-market)",
    "RMW": "Profitability (robust minus weak)",
    "CMA": "Investment (conservative minus aggressive)",
    "MOM": "Momentum (winners minus losers)",
}
WINDOWS = {"1Y": 365, "3Y": 3 * 365, "ALL": None}
FACTOR_START = date(2020, 1, 1)
FLOWS = ("Revenue", "OperatingIncome", "NetIncome")
BALANCES = ("Cash", "LongTermDebt", "Equity")

NOTICES = [
    "Factors: Fama-French five factors and momentum, daily (Source: Kenneth R. French Data "
    "Library). Derived figures only; the data files are not republished here.",
    "Fundamentals: SEC EDGAR company facts as filed (10-K and 10-Q). TTM = last annual + "
    "year to date - prior year to date. Figures a company does not report are left empty.",
    "No equity price data: valuation ratios need prices, which no free source here licenses.",
]


def _r(x: float | None, nd: int = 4) -> float | None:
    return None if x is None or not math.isfinite(x) else round(float(x), nd)


def factor_stats(returns_pct: Sequence[float] | np.ndarray) -> dict[str, float | None]:
    r = np.asarray(returns_pct, dtype=float) / 100
    if r.size < 20:
        return {
            "ann_return_pct": None,
            "ann_vol_pct": None,
            "ratio": None,
            "max_drawdown_pct": None,
        }
    growth = np.cumprod(1 + r)
    years = r.size / 252
    ann_ret = growth[-1] ** (1 / years) - 1
    ann_vol = r.std(ddof=1) * math.sqrt(252)
    peak = np.maximum.accumulate(growth)
    dd = float((growth / peak - 1).min())
    return {
        "ann_return_pct": _r(100 * ann_ret, 3),
        "ann_vol_pct": _r(100 * ann_vol, 3),
        "ratio": _r((r.mean() * 252) / ann_vol if ann_vol > 0 else None, 3),
        "max_drawdown_pct": _r(100 * dd, 3),
    }


@dataclass(frozen=True)
class Period:
    start: date | None
    end: date
    value: float
    form: str
    filed: date
    tag: str

    @property
    def months(self) -> int:
        if self.start is None:
            return 0
        return round((self.end - self.start).days / 30.44)


def latest_periods(
    facts: Sequence[CompanyFact], as_of_ns: int
) -> dict[tuple[str, str], list[Period]]:
    """(ticker, concept) -> each period's latest filed value known at as-of."""
    best: dict[tuple[str, str, date | None, date], CompanyFact] = {}
    for f in facts:
        if f.published_ts_ns > as_of_ns or f.unit not in ("USD", "shares"):
            continue
        k = (f.ticker, f.concept, f.start, f.end)
        if k not in best or (f.filed, f.accession) > (best[k].filed, best[k].accession):
            best[k] = f
    out: dict[tuple[str, str], list[Period]] = defaultdict(list)
    for (t, c, _, _), f in best.items():
        out[(t, c)].append(Period(f.start, f.end, f.value, f.form, f.filed, f.tag))
    for v in out.values():
        v.sort(key=lambda p: (p.end, p.months))
    return out


def ttm(periods: Sequence[Period], at: date | None = None) -> tuple[float, date, str] | None:
    """Trailing twelve months ending at the latest period end (or at/before ``at``)."""
    ps = [p for p in periods if p.start is not None and (at is None or p.end <= at)]
    annual = [p for p in ps if 11 <= p.months <= 13]
    if not annual:
        return None
    a = max(annual, key=lambda p: p.end)
    ytd = [
        p
        for p in ps
        if p.end > a.end
        and p.start is not None
        and abs((p.start - a.end).days) <= 10
        and 2 <= p.months <= 10
    ]
    if not ytd:
        return a.value, a.end, "annual"
    y = max(ytd, key=lambda p: p.end)
    prior = [
        p
        for p in ps
        if abs((p.end - (y.end - timedelta(days=365))).days) <= 10 and p.months == y.months
    ]
    if not prior:
        return a.value, a.end, "annual"
    return a.value + y.value - prior[0].value, y.end, f"annual + {y.months}M YTD"


def latest_balance(periods: Sequence[Period]) -> Period | None:
    ps = [p for p in periods if p.start is None]
    return max(ps, key=lambda p: p.end) if ps else None


class EquitiesService:
    def __init__(self, store: MarketStore, facts: Callable[[], list[CompanyFact]] | None):
        self.store = store
        self.facts = facts

    def factors(self, as_of_ns: int, window: str) -> dict[str, Any]:
        if window not in WINDOWS:
            raise ValueError(f"unknown window {window!r}; one of {', '.join(WINDOWS)}")
        end = datetime.fromtimestamp(as_of_ns / 1e9, tz=UTC).date()
        ids = [f"FF.{k}" for k in FACTORS]
        vals = latest_known(self.store.daily(ids, FACTOR_START, end, as_of_ns))
        by_day: dict[date, dict[str, float]] = defaultdict(dict)
        for (sid, day), v in vals.items():
            by_day[day][sid[3:]] = v
        days = sorted(d for d, v in by_day.items() if len(v) == len(FACTORS))
        if not days:
            raise LookupError("no factor returns known at this time")
        span = WINDOWS[window]
        if span is not None:
            days = [d for d in days if d > days[-1] - timedelta(days=span)]
        mat = np.array([[by_day[d][k] for k in FACTORS] for d in days])
        growth = np.cumprod(1 + mat / 100, axis=0)
        step = max(1, len(days) // 300)
        idx = list(range(0, len(days), step))
        if idx[-1] != len(days) - 1:
            idx.append(len(days) - 1)
        corr = np.corrcoef(mat.T)
        return {
            "window": window,
            "first_day": days[0].isoformat(),
            "last_day": days[-1].isoformat(),
            "days": len(days),
            "factors": [
                {"key": k, "name": name, **factor_stats(mat[:, j])}
                for j, (k, name) in enumerate(FACTORS.items())
            ],
            "growth": {
                "dates": [days[i].isoformat() for i in idx],
                "series": {
                    k: [_r(float(growth[i, j]), 5) for i in idx] for j, k in enumerate(FACTORS)
                },
            },
            "correlation": {
                "keys": list(FACTORS),
                "matrix": [[_r(float(c), 3) for c in row] for row in corr],
            },
        }

    def fundamentals(self, as_of_ns: int) -> list[dict[str, Any]]:
        if self.facts is None:
            return []
        per = latest_periods(self.facts(), as_of_ns)
        rows = []
        for ticker, cik in COMPANIES.items():
            row: dict[str, Any] = {"ticker": ticker, "name": NAMES[ticker], "cik": cik}
            latest_end: date | None = None
            for c in FLOWS:
                got = ttm(per.get((ticker, c), []))
                row[f"{c}_ttm"] = None if got is None else got[0]
                if c == "Revenue" and got is not None:
                    latest_end = got[1]
                    row["ttm_basis"] = got[2]
                    prev = ttm(per.get((ticker, c), []), at=got[1] - timedelta(days=355))
                    row["revenue_growth_pct"] = (
                        _r(100 * (got[0] / prev[0] - 1), 2) if prev and prev[0] else None
                    )
            rev = row.get("Revenue_ttm")
            for c, key in (
                ("OperatingIncome", "operating_margin_pct"),
                ("NetIncome", "net_margin_pct"),
            ):
                v = row.get(f"{c}_ttm")
                row[key] = _r(100 * v / rev, 2) if v is not None and rev else None
            for c in BALANCES:
                b = latest_balance(per.get((ticker, c), []))
                row[c] = None if b is None else b.value
            shares = per.get((ticker, "DilutedShares"), [])
            row["DilutedShares"] = shares[-1].value if shares else None
            filed = [p.filed for (t, _), ps in per.items() if t == ticker for p in ps]
            row["period_end"] = latest_end.isoformat() if latest_end else None
            row["last_filed"] = max(filed).isoformat() if filed else None
            cash, debt = row.get("Cash"), row.get("LongTermDebt")
            row["net_debt"] = None if cash is None or debt is None else debt - cash
            rows.append(row)
        return rows

    def view(self, as_of_ns: int, window: str = "3Y") -> dict[str, Any]:
        return {
            "factors": self.factors(as_of_ns, window),
            "fundamentals": self.fundamentals(as_of_ns),
            "notices": NOTICES,
        }
