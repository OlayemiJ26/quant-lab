"""Phase 2 validation on real history: every acceptance check that needs data, every day.

    uv run python tools/validate_phase2.py --archive data/archive

Reads the Parquet archive written by the history backfill (qlab_services.loaders.history)
and writes results/phase-2/validation.json and validation.md. Nothing here is assumed: each
figure is measured on the days in the archive, and the run records which days those were.
The unit tests cover the same checks on committed samples; this covers a year of real data.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import subprocess
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import QuantLib as ql  # noqa: N813 (its usual name)

from qcore.curves import OISQuote, Tenor
from qcore.curves.nss import nss_zero
from qcore.data import SecurityType
from qcore.instruments import FixedRateBond, OISSwap
from qcore.risk.rates import dv01, key_rate_dv01
from qlab_services.api.archive import local_archive_store
from qlab_services.api.fx import FxService
from qlab_services.api.rates import (
    CURVES,
    RatesService,
    _zero_curve,
    build_curve,
    end_of_day_ns,
    load_inputs,
    tenor_years,
)
from qlab_services.api.store import MemoryStore

OUT = Path("results/phase-2")


def q(xs: list[float], p: float) -> float:
    return float(np.percentile(xs, p)) if xs else math.nan


def curve_checks(store: MemoryStore, as_of: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in CURVES:
        inputs = load_inputs(store, CURVES[key], as_of, lookback_days=10_000)
        days = inputs.days(max(4, len(CURVES[key].labels) - 2))
        reprice, rmse, vs_ref, vs_boe = [], [], [], []
        at_pillars: list[float] = []
        beyond_1m: list[float] = []
        over_at: dict[str, int] = {}
        worst: dict[str, tuple[float, str]] = {}
        for d in days:
            b = build_curve(inputs, d)
            if b.quotes:
                reprice.append(max(abs(x.residual(b.curve)) for x in b.quotes) * 1e4)
            rmse.append(b.fit.rmse_bp)
            if key == "SONIA":
                # (1) at our pillars: each swap's end date, against the Bank's curve there
                pts = sorted((tenor_years(k), v / 100) for k, v in inputs.by_day[d].items())
                bank = _zero_curve(d, pts, "BoE")
                at_pillars.append(
                    max(
                        abs(b.curve.zero_rate(t) - bank.zero_rate(t)) * 1e4
                        for t in (
                            b.curve.time(x.dates(d)[1][-1])
                            for x in b.quotes
                            if isinstance(x, OISQuote)
                        )
                    )
                )
                # (2) at every point the Bank publishes to 25 years, pillars or not
                gaps = [
                    (abs(b.curve.zero_rate(tenor_years(k)) * 100 - v) * 100, k)
                    for k, v in inputs.by_day[d].items()
                    if tenor_years(k) <= 25
                ]
                gap, where = max(gaps)
                vs_boe.append(gap)
                if gap > 1:
                    over_at[where] = over_at.get(where, 0) + 1
                beyond_1m.append(max(g for g, k in gaps if k != "1M"))
                if gap >= worst.get("boe", (-1.0, ""))[0]:
                    worst["boe"] = (gap, d.isoformat())
            if b.reference is not None:
                t = np.linspace(1, 30, 117)
                gap = (
                    float(
                        np.max(
                            np.abs(
                                np.asarray(nss_zero(b.fit.params, t))
                                - np.asarray(nss_zero(b.reference, t))
                            )
                        )
                    )
                    * 1e4
                )
                vs_ref.append(gap)
                if gap >= worst.get("ecb", (-1.0, ""))[0]:
                    worst["ecb"] = (gap, d.isoformat())
        r: dict[str, Any] = {
            "days": len(days),
            "first": days[0].isoformat(),
            "last": days[-1].isoformat(),
            "nss_rmse_bp": {
                "median": round(statistics.median(rmse), 3),
                "p95": round(q(rmse, 95), 3),
                "max": round(max(rmse), 3),
            },
        }
        if reprice:
            r["max_reprice_error_bp"] = float(f"{max(reprice):.2e}")
        if vs_boe:
            r["vs_bank_of_england_at_our_pillars_max_bp"] = {
                "worst_day": round(max(at_pillars), 4),
                "days_over_1bp": sum(g > 1 for g in at_pillars),
            }
            r["vs_bank_of_england_at_every_published_point_max_bp"] = {
                "median_day": round(statistics.median(vs_boe), 3),
                "worst_day": round(worst["boe"][0], 3),
                "worst_date": worst["boe"][1],
                "days_over_1bp": sum(g > 1 for g in vs_boe),
                "days_over_1bp_by_maturity": over_at,
                "worst_day_excluding_1M": round(max(beyond_1m), 3),
            }
        if vs_ref:
            r["vs_ecb_svensson_max_bp_1_to_30y"] = {
                "median_day": round(statistics.median(vs_ref), 3),
                "worst_day": round(worst["ecb"][0], 3),
                "worst_date": worst["ecb"][1],
                "days_over_2bp": sum(g > 2 for g in vs_ref),
            }
        out[key] = r
    return out


def treasuries_vs_quantlib(store: MemoryStore, as_of: int) -> dict[str, Any]:
    rows = store.bonds(date(2000, 1, 1), date(2100, 1, 1), as_of)
    day = max(b.obs_date for b in rows)
    bonds = [
        b
        for b in rows
        if b.obs_date == day
        and b.security_type in (SecurityType.NOTE, SecurityType.BOND)
        and (b.maturity - day).days > 7  # a note maturing at settlement has no yield
    ]
    ql.Settings.instance().evaluationDate = ql.Date(day.day, day.month, day.year)
    cal = ql.UnitedStates(ql.UnitedStates.GovernmentBond)
    dy, da, dp = [], [], []
    for b in bonds:
        ours = FixedRateBond(b.maturity, b.coupon / 100)
        settle = ours.settlement(day)
        y = ours.yield_from_clean(b.end_of_day, settle)
        m = ql.Date(b.maturity.day, b.maturity.month, b.maturity.year)
        eom = m == ql.Date.endOfMonth(m)
        back = ql.DateGeneration.Backward
        start = m - ql.Period(40, ql.Years)
        sch = ql.Schedule(
            start, m, ql.Period(ql.Semiannual), cal, ql.Unadjusted, ql.Unadjusted, back, eom
        )
        dc = ql.ActualActual(ql.ActualActual.ISMA, sch)
        ref = ql.FixedRateBond(1, 100.0, sch, [b.coupon / 100], dc, ql.Unadjusted)
        s = ql.Date(settle.day, settle.month, settle.year)
        qy = ref.bondYield(
            ql.BondPrice(b.end_of_day, ql.BondPrice.Clean), dc, ql.Compounded, ql.Semiannual, s
        )
        dy.append(abs(qy - y) * 1e4)
        da.append(abs(ref.accruedAmount(s) - ours.accrued(settle)))
        qclean = ql.BondFunctions.cleanPrice(
            ref, ql.InterestRate(y, dc, ql.Compounded, ql.Semiannual), s
        )
        dp.append(abs(qclean - ours.clean_from_yield(y, settle)))
    return {
        "date": day.isoformat(),
        "bonds": len(bonds),
        "max_yield_diff_bp": float(f"{max(dy):.2e}"),
        "max_accrued_diff_per_100": float(f"{max(da):.2e}"),
        "max_clean_price_diff_per_100": float(f"{max(dp):.2e}"),
    }


def swap_key_rates(svc: RatesService, as_of: int) -> dict[str, Any]:
    build = svc.build(svc.inputs("SONIA", as_of))
    worst = 0.0
    tested = 0
    for label in ("1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "25Y"):
        for fixed in (None, 0.03, 0.06):
            for pay in (True, False):
                r = svc.swap(as_of, label, 10_000_000, fixed, pay)
                worst = max(worst, abs(r["key_rate_sum"] / r["dv01"] - 1) * 100)
                tested += 1
    # The shortcut (bumping only pillars up to maturity) against bumping all 33.
    swap = OISSwap(Tenor.parse("7Y"), 0.05, 10_000_000, False)
    full = sum(key_rate_dv01(swap.pv, build.day, build.quotes))
    short = svc.swap(as_of, "7Y", 10_000_000, 0.05, False)["key_rate_sum"]
    bonds_worst = 0.0
    ust = svc.build(svc.inputs("UST", as_of))
    for years in (2, 5, 10, 30):
        bond = FixedRateBond(ust.day.replace(year=ust.day.year + years), 0.045)
        settle = bond.settlement(ust.day)

        def price(c: Any, bond: FixedRateBond = bond, settle: date = settle) -> float:
            return bond.dirty_from_curve(c, settle) * 100_000  # 10m face: price per 100 x 100k

        k = sum(key_rate_dv01(price, ust.day, ust.quotes))
        p = dv01(price, ust.day, ust.quotes)
        bonds_worst = max(bonds_worst, abs(k / p - 1) * 100)
    return {
        "sonia_date": build.day.isoformat(),
        "swaps_tested": tested,
        "worst_sum_vs_dv01_pct": round(worst, 6),
        "bonds_tested": 4,
        "bonds_worst_sum_vs_dv01_pct": round(bonds_worst, 6),
        "shortcut_vs_all_pillars_gbp": round(abs(full - short), 6),
    }


def no_lookahead(store: MemoryStore, days: list[date]) -> dict[str, Any]:
    """A view as of day D must equal the same view built only from rows published by then."""
    checked, same = 0, 0
    for d in days:
        t = end_of_day_ns(d)
        known = MemoryStore(daily=store.daily(None, date(2000, 1, 1), date(2100, 1, 1), t),
                            bonds=store.bonds(date(2000, 1, 1), date(2100, 1, 1), t))  # fmt: skip
        full, cut = RatesService(store), RatesService(known)
        for curve in ("UST", "EURAAA", "SONIA"):
            try:
                a, b = full.view(curve, t), cut.view(curve, t)
            except LookupError:
                continue
            checked += 1
            same += json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
        fa, fb = FxService(full).view("EURUSD", t), FxService(cut).view("EURUSD", t)
        checked += 1
        same += json.dumps(fa, sort_keys=True) == json.dumps(fb, sort_keys=True)
    return {"views_checked": checked, "identical": same, "days": [d.isoformat() for d in days]}


def timings(svc: RatesService, fx: FxService, as_of: int) -> dict[str, Any]:
    def ms(f: Any, n: int = 15) -> float:
        out = []
        for _ in range(n):
            t0 = time.perf_counter()
            f()
            out.append((time.perf_counter() - t0) * 1000)
        return round(statistics.median(out), 1)

    cold = time.perf_counter()
    svc.view("UST", as_of)
    cold_s = time.perf_counter() - cold
    return {
        "cold_treasury_view_s": round(cold_s, 1),
        "median_ms": {
            "rates UST": ms(lambda: svc.view("UST", as_of)),
            "rates SONIA": ms(lambda: svc.view("SONIA", as_of)),
            "rates EURAAA": ms(lambda: svc.view("EURAAA", as_of)),
            "swap 10Y at par": ms(lambda: svc.swap(as_of, "10Y", 1e7, None, True), 5),
            "fx EURUSD": ms(lambda: fx.view("EURUSD", as_of)),
            "fx option 1Y put": ms(lambda: fx.option("EURUSD", as_of, "1Y", None, None, "put")),
        },
        "note": "in-process on the build machine (no HTTP), warm caches except the cold line",
    }


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--archive", required=True)
    p.add_argument("--as-of", default=None, help="ISO date; default the archive's last day")
    a = p.parse_args()
    store = local_archive_store(a.archive)
    every = store.daily(None, date(2000, 1, 1), date(2100, 1, 1), None)
    last = date.fromisoformat(a.as_of) if a.as_of else max(o.obs_date for o in every)
    as_of = end_of_day_ns(last)
    svc = RatesService(store)
    fx = FxService(svc)
    t0 = time.time()
    res: dict[str, Any] = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True
        ).stdout.strip(),
        "as_of": last.isoformat(),
        "archive": {
            "daily_values": len(every),
            "bond_prices": len(store.bonds(date(2000, 1, 1), date(2100, 1, 1), None)),
        },
        "timings": timings(svc, fx, as_of),
        "curves": curve_checks(store, as_of),
        "treasuries_vs_quantlib": treasuries_vs_quantlib(store, as_of),
        "key_rates": swap_key_rates(svc, as_of),
        "no_lookahead": no_lookahead(
            store, [date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30), date(2026, 12, 17)]
        ),
    }
    res["seconds"] = round(time.time() - t0, 1)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "validation.json").write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
