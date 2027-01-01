"""Phase 3 validation on real history: every acceptance check that needs data, measured.

    uv run python tools/validate_phase3.py --archive data/archive

Reads the Parquet archive (HQM, Ken French, EDGAR facts and the Treasury curves) and writes
results/phase-3/validation.json and validation.md. Each figure is measured here; the run
records the days it used. The unit tests make the same checks on committed samples.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import time
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.fs as pafs
import QuantLib as ql  # noqa: N813 (its usual name)

from qcore.credit import Cds, bootstrap_hazard, value_cds
from qcore.curves import DiscountCurve
from qcore.data.synthetic import SURFACE_EXPIRIES, synthetic_vol_surface
from qcore.models.black_scholes import BsInputs, Right, implied_vol, price
from qcore.models.heston import HestonParams, SurfaceQuote, calibrate
from qcore.models.heston import price as heston_price
from qcore.numerics import mc
from qcore.numerics.fd import black_scholes_fd
from qcore.numerics.mc import BarrierKind
from qlab_services.api.archive import fact_records, local_archive_store
from qlab_services.api.credit import CreditService, month_end_ns
from qlab_services.api.rates import RatesService, end_of_day_ns

# Treasury's own HQM par yields (month-end averages, percent), read from FRED (series
# HQMCB5YRP and HQMCB10YRP, source U.S. Department of the Treasury) in December 2026. Used
# only to check which compounding the spot file uses; not republished anywhere else.
HQM_PAR = {
    "5Y": [
        4.94,
        4.80,
        4.65,
        4.68,
        4.66,
        4.55,
        4.50,
        4.32,
        4.20,
        4.17,
        4.25,
        4.25,
        4.28,
        4.20,
        4.45,
        4.47,
        4.65,
        4.70,
        4.86,
        4.94,
        5.36,
        5.51,
        5.42,
    ],
    "10Y": [
        5.36,
        5.20,
        5.12,
        5.23,
        5.27,
        5.17,
        5.11,
        4.97,
        4.81,
        4.75,
        4.85,
        4.84,
        4.89,
        4.83,
        5.03,
        5.03,
        5.18,
        5.18,
        5.35,
        5.47,
        5.77,
        5.92,
        5.82,
    ],
}
PAR_MONTHS = [date(2025 + (m // 12), m % 12 + 1, 1) for m in range(23)]


def month_end(d: date) -> date:
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def hqm_convention(store: Any) -> dict[str, Any]:
    """Par yields from the HQM spot curve under each compounding, against Treasury's par."""
    labels = [f"{m}M" if m % 12 else f"{m // 12}Y" for m in range(6, 121, 6)]
    vals: dict[tuple[date, str], float] = {}
    for o in store._daily.values():
        if o.series_id.startswith("HQM.SPOT."):
            vals[(o.obs_date, o.series_id[9:])] = o.value
    conv = {
        "semiannual": lambda s, t: (1 + s / 2) ** (-2 * t),
        "annual": lambda s, t: (1 + s) ** (-t),
        "continuous": lambda s, t: math.exp(-s * t),
    }
    out: dict[str, Any] = {}
    for name, df in conv.items():
        errs = []
        for tenor, pars in HQM_PAR.items():
            n = int(tenor[:-1]) * 2
            for m, par in zip(PAR_MONTHS, pars, strict=True):
                me = month_end(m)
                spots = [vals.get((me, lab)) for lab in labels[:n]]
                if any(s is None for s in spots):
                    continue
                d = [df(s / 100, (i + 1) / 2) for i, s in enumerate(spots)]  # type: ignore[operator]
                ours = 100 * 2 * (1 - d[-1]) / sum(d)
                errs.append(ours - par)
        out[name] = {
            "months_compared": len(errs),
            "mean_abs_error_bp": round(100 * float(np.mean(np.abs(errs))), 2) if errs else None,
            "max_abs_error_bp": round(100 * float(np.max(np.abs(errs))), 2) if errs else None,
        }
    best = min(
        (k for k in out if out[k]["mean_abs_error_bp"] is not None),
        key=lambda k: out[k]["mean_abs_error_bp"],
    )
    return {
        "by_convention": out,
        "best": best,
        "tenors": list(HQM_PAR),
        "note": "par = 2(1 - D_n) / sum D_i with semi-annual coupons; Treasury publishes par "
        "yields rounded to 0.01%, so about 0.5 bp of error is rounding",
    }


def qd(d: date) -> ql.Date:
    return ql.Date(d.day, d.month, d.year)


def cds_vs_quantlib(rates: RatesService, credit: CreditService, days: list[date]) -> dict[str, Any]:
    worst_npv = worst_par = worst_reprice = 0.0
    checked = 0
    used = 0
    for day in days:
        try:
            m = credit.market(end_of_day_ns(day))
        except LookupError:
            continue
        td = m.today
        used += 1
        ql.Settings.instance().evaluationDate = qd(td)
        # QuantLib's curves take dates, and the Treasury curve's pillars are fractions of a
        # year (1M = 1/12): re-pillar it on whole days, same discount factors, for both sides.
        ts = [round(t * 365) / 365 for t in m.disc.times]
        disc = DiscountCurve(
            td, np.array(ts), np.array([float(m.disc.df(t)) for t in m.disc.times])
        )
        qdisc = ql.DiscountCurve(
            [qd(td)] + [qd(td + timedelta(days=round(t * 365))) for t in ts],
            [1.0, *[float(disc.df(t)) for t in ts]],
            ql.Actual365Fixed(),
        )
        qdisc.enableExtrapolation()
        for n, qs in credit.names(m):
            hz = bootstrap_hazard(td, disc, qs, n.recovery)
            nodes = [qd(d) for d in hz.node_dates()]
            qhaz = ql.HazardRateCurve(
                [qd(td), *nodes], [hz.hazards[0], *hz.hazards], ql.Actual365Fixed()
            )
            qhaz.enableExtrapolation()
            eng = ql.IsdaCdsEngine(
                ql.DefaultProbabilityTermStructureHandle(qhaz),
                n.recovery,
                ql.YieldTermStructureHandle(qdisc),
            )
            for q in qs:
                c = Cds.standard(td, q.tenor_months, 0.01, 1e7)
                v = value_cds(c, disc, hz, n.recovery)
                sch = ql.Schedule(
                    qd(td),
                    qd(c.maturity),
                    ql.Period(ql.Quarterly),
                    ql.WeekendsOnly(),
                    ql.Following,
                    ql.Unadjusted,
                    ql.DateGeneration.CDS2015,
                    False,
                )
                o = ql.CreditDefaultSwap(
                    ql.Protection.Buyer,
                    1e7,
                    0.01,
                    sch,
                    ql.Following,
                    ql.Actual360(),
                    True,
                    True,
                    qd(td),
                    None,
                    ql.Actual360(True),
                    True,
                    qd(td),
                    3,
                )
                o.setPricingEngine(eng)
                worst_npv = max(worst_npv, abs(v.value - o.NPV()) / 1e7)
                worst_par = max(worst_par, abs(v.par_spread - o.fairSpread()) * 1e4)
                worst_reprice = max(worst_reprice, abs(v.par_spread - q.spread) * 1e4)
                checked += 1
    return {
        "contracts": checked,
        "days": used,
        "max_npv_error_per_unit_notional": float(f"{worst_npv:.3g}"),
        "max_par_spread_error_bp": float(f"{worst_par:.3g}"),
        "max_bootstrap_reprice_error_bp": float(f"{worst_reprice:.3g}"),
    }


def iv_round_trip() -> dict[str, Any]:
    """Price to vol to price. Where vega is tiny (deep in or out of the money), the last
    binary digit of the premium already moves the vol by more than 1e-10, so those cases
    are reported apart: no solver can recover more than the price holds."""
    from qcore.models.black_scholes import greeks

    worst = worst_all = 0.0
    n = n_all = 0
    for right in (Right.CALL, Right.PUT):
        for k in np.linspace(50, 200, 31):
            for t in (0.02, 0.1, 0.5, 1, 2, 5):
                for v in (0.05, 0.15, 0.3, 0.6, 1.2):
                    x = BsInputs(100.0, float(k), t, 0.04, 0.013, v)
                    vega = greeks(right, x).vega
                    if vega < 1e-6:
                        continue
                    iv = implied_vol(right, price(right, x), 100.0, float(k), t, 0.04, 0.013)
                    err = abs(iv - v)
                    worst_all, n_all = max(worst_all, err), n_all + 1
                    if vega >= 1e-2:
                        worst, n = max(worst, err), n + 1
    return {
        "cases": n,
        "max_vol_error": float(f"{worst:.3g}"),
        "rule": "vega at least 0.01 per unit vol (a vol point moves the price by 1e-4 on spot 100)",
        "cases_incl_tiny_vega": n_all,
        "max_vol_error_incl_tiny_vega": float(f"{worst_all:.3g}"),
    }


def heston_vs_quantlib() -> dict[str, Any]:
    today = ql.Date(2, 1, 2027)
    ql.Settings.instance().evaluationDate = today
    dc = ql.Actual365Fixed()
    rng = np.random.default_rng(3)
    worst, n = 0.0, 0
    for _ in range(12):
        p = HestonParams(
            float(rng.uniform(0.01, 0.1)),
            float(rng.uniform(0.3, 5)),
            float(rng.uniform(0.01, 0.1)),
            float(rng.uniform(0.2, 1.2)),
            float(rng.uniform(-0.95, 0.5)),
        )
        proc = ql.HestonProcess(
            ql.YieldTermStructureHandle(ql.FlatForward(today, 0.04, dc)),
            ql.YieldTermStructureHandle(ql.FlatForward(today, 0.013, dc)),
            ql.QuoteHandle(ql.SimpleQuote(100.0)),
            p.v0,
            p.kappa,
            p.theta,
            p.sigma,
            p.rho,
        )
        eng = ql.AnalyticHestonEngine(ql.HestonModel(proc), 1e-13, 1_000_000)
        for days in (7, 91, 365, 1825, 3650, 7300):
            e = today + days
            t = dc.yearFraction(today, e)
            ks = [60.0, 90.0, 100.0, 110.0, 160.0]
            ours = heston_price(Right.CALL, 100.0, ks, t, 0.04, 0.013, p)
            for k, o in zip(ks, ours, strict=True):
                opt = ql.VanillaOption(
                    ql.PlainVanillaPayoff(ql.Option.Call, k), ql.EuropeanExercise(e)
                )
                opt.setPricingEngine(eng)
                worst, n = max(worst, abs(float(o) - opt.NPV())), n + 1
    return {"cases": n, "max_price_error": float(f"{worst:.3g}"), "expiries": "1 week to 20 years"}


def calibration(days: list[date]) -> dict[str, Any]:
    clean, noisy, smiles_bad, cal_bad = [], [], 0, 0
    from qlab_services.api.vol import VolService

    vs = VolService()
    for d in days:
        s = synthetic_vol_surface(d, noise=False)
        c = calibrate(
            s.spot,
            s.rate,
            s.div_yield,
            [SurfaceQuote(q.expiry, q.strike, q.mid_vol) for q in s.quotes],
        )
        truth = np.array([s.true_v0, s.true_kappa, s.true_theta, s.true_sigma, s.true_rho])
        clean.append(float(np.max(np.abs(c.params.as_array() - truth))))
        body = vs._surface(d)[1]
        noisy.append(body["heston"]["rmse_vol_pct"])
        smiles_bad += sum(not (m["butterfly_ok"] and m["wings_ok"]) for m in body["smiles"])
        cal_bad += not body["calendar"]["ok"]
    return {
        "days": len(days),
        "expiries_per_day": len(SURFACE_EXPIRIES),
        "noise_free_max_parameter_error": float(f"{max(clean):.3g}"),
        "noisy_fit_rmse_vol_points": {
            "median": round(float(np.median(noisy)), 4),
            "max": round(max(noisy), 4),
        },
        "noise_vol_points": 0.15,
        "smiles_failing_butterfly_or_wings": smiles_bad,
        "days_failing_calendar": cal_bad,
    }


def monte_carlo() -> dict[str, Any]:
    x = BsInputs(100.0, 100.0, 1.0, 0.04, 0.013, 0.25)
    ref = price(Right.CALL, x)
    inside = [mc.european(Right.CALL, x, 20_000, s, False, False).within(ref) for s in range(1000)]
    se = [
        mc.european(Right.CALL, x, n, 1, False, False).std_error
        for n in (10_000, 40_000, 160_000, 640_000)
    ]
    eu = mc.european(Right.CALL, x, 200_000, 5)
    asian = mc.arithmetic_asian(Right.CALL, x, 12, 200_000, 5, antithetic=False)
    return {
        "coverage_within_3_se": round(float(np.mean(inside)), 4),
        "seeds": 1000,
        "expected_coverage": 0.9973,
        "std_error_ratio_per_4x_paths": [round(se[i] / se[i + 1], 3) for i in range(3)],
        "variance_cut_european_antithetic_control": round(eu.variance_ratio or 0.0, 1),
        "variance_cut_asian_geometric_control": round(asian.variance_ratio or 0.0, 1),
    }


def fd_vs_quantlib() -> dict[str, Any]:
    today = ql.Date(2, 1, 2027)
    ql.Settings.instance().evaluationDate = today
    dc = ql.Actual365Fixed()
    worst_am = worst_bar = 0.0
    n = 0
    for vol in (0.15, 0.3):
        for k in (90.0, 100.0, 110.0):
            e = today + 365
            t = dc.yearFraction(today, e)
            x = BsInputs(100.0, k, t, 0.04, 0.013, vol)
            proc = ql.BlackScholesMertonProcess(
                ql.QuoteHandle(ql.SimpleQuote(100.0)),
                ql.YieldTermStructureHandle(ql.FlatForward(today, 0.013, dc)),
                ql.YieldTermStructureHandle(ql.FlatForward(today, 0.04, dc)),
                ql.BlackVolTermStructureHandle(
                    ql.BlackConstantVol(today, ql.NullCalendar(), vol, dc)
                ),
            )
            for right, kind in ((Right.PUT, ql.Option.Put), (Right.CALL, ql.Option.Call)):
                o = ql.VanillaOption(ql.PlainVanillaPayoff(kind, k), ql.AmericanExercise(today, e))
                o.setPricingEngine(ql.FdBlackScholesVanillaEngine(proc, 2000, 2000))
                worst_am = max(
                    worst_am, abs(black_scholes_fd(right, x, american=True).price - o.NPV())
                )
                for bk, bt, lvl in (
                    (BarrierKind.DOWN_OUT, ql.Barrier.DownOut, 80.0),
                    (BarrierKind.UP_OUT, ql.Barrier.UpOut, 125.0),
                ):
                    b = ql.BarrierOption(
                        bt, lvl, 0.0, ql.PlainVanillaPayoff(kind, k), ql.EuropeanExercise(e)
                    )
                    b.setPricingEngine(ql.AnalyticBarrierEngine(proc))
                    worst_bar = max(
                        worst_bar,
                        abs(
                            black_scholes_fd(right, x, barrier=lvl, barrier_kind=bk).price - b.NPV()
                        ),
                    )
                n += 1
    return {
        "cases": n,
        "max_american_error_vs_quantlib_fd": float(f"{worst_am:.3g}"),
        "max_barrier_error_vs_quantlib_analytic": float(f"{worst_bar:.3g}"),
    }


def replay_honesty(store: Any, facts: list[Any]) -> dict[str, Any]:
    """No value is ever used before its publication time: count the stamps that break the rules."""
    bad_hqm = sum(
        1
        for o in store._daily.values()
        if o.series_id.startswith("HQM.")
        and o.published_ts_ns < month_end_ns(o.obs_date) + 6 * 86400 * 10**9
    )

    def pub_day(ns: int) -> date:
        return datetime.fromtimestamp(ns / 1e9, tz=UTC).date()

    ff_rule = lambda d: month_end(d.replace(day=1) + timedelta(days=62))  # noqa: E731
    bad_ff = sum(
        1
        for o in store._daily.values()
        if o.series_id.startswith("FF.") and pub_day(o.published_ts_ns) < ff_rule(o.obs_date)
    )
    bad_facts = sum(
        1 for f in facts if datetime.fromtimestamp(f.published_ts_ns / 1e9, tz=UTC).date() < f.filed
    )
    per_company: dict[str, int] = defaultdict(int)
    for f in facts:
        per_company[f.ticker] += 1
    return {
        "hqm_stamped_too_early": bad_hqm,
        "factors_stamped_too_early": bad_ff,
        "facts_stamped_before_filing": bad_facts,
        "facts_by_company": dict(sorted(per_company.items())),
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive", default="data/archive")
    p.add_argument("--out", default="results/phase-3")
    p.add_argument("--surface-days", type=int, default=30)
    a = p.parse_args()
    t0 = time.time()
    store = local_archive_store(a.archive)
    facts = fact_records(pafs.LocalFileSystem(), str(Path(a.archive).resolve()))
    rates = RatesService(store)
    credit = CreditService(rates)
    ust_days = sorted({o.obs_date for o in store._daily.values() if o.series_id.startswith("UST.")})
    cds_days = ust_days[::10]
    surf_days = [date(2026, 12, 31) - timedelta(days=i) for i in range(a.surface_days)]
    res: dict[str, Any] = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True
        ).stdout.strip(),
        "archive": {
            "treasury_days": len(ust_days),
            "first": str(ust_days[0]),
            "last": str(ust_days[-1]),
        },
        "hqm_compounding": hqm_convention(store),
        "cds_vs_quantlib": cds_vs_quantlib(rates, credit, cds_days),
        "implied_vol": iv_round_trip(),
        "heston_vs_quantlib": heston_vs_quantlib(),
        "calibration_and_arbitrage": calibration(surf_days),
        "monte_carlo": monte_carlo(),
        "finite_differences": fd_vs_quantlib(),
        "replay": replay_honesty(store, facts),
    }
    res["seconds"] = round(time.time() - t0, 1)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "validation.json").write_text(json.dumps(res, indent=2) + "\n")
    (out / "validation.md").write_text(markdown(res))
    print(json.dumps(res, indent=2))


def markdown(r: dict[str, Any]) -> str:
    h, c, iv, he = (
        r["hqm_compounding"],
        r["cds_vs_quantlib"],
        r["implied_vol"],
        r["heston_vs_quantlib"],
    )
    ca, m, f, rp = (
        r["calibration_and_arbitrage"],
        r["monte_carlo"],
        r["finite_differences"],
        r["replay"],
    )
    conv = "\n".join(
        f"| {k} | {v['months_compared']} | {v['mean_abs_error_bp']} | {v['max_abs_error_bp']} |"
        for k, v in h["by_convention"].items()
    )
    clean = ca["noise_free_max_parameter_error"]
    noisy = ca["noisy_fit_rmse_vol_points"]
    ratios = m["std_error_ratio_per_4x_paths"]
    am = f["max_american_error_vs_quantlib_fd"]
    bar = f["max_barrier_error_vs_quantlib_analytic"]
    return f"""# Phase 3 validation

Run {r["run_at"]} at commit `{r["commit"]}` in {r["seconds"]} s, on the archive's
{r["archive"]["treasury_days"]} Treasury days ({r["archive"]["first"]} to {r["archive"]["last"]}).
Produced by `tools/validate_phase3.py`; the raw figures are in `validation.json`.

## HQM compounding

Par yields rebuilt from the HQM spot curve under each convention, against Treasury's own
HQM par yields ({", ".join(h["tenors"])}):

| Convention | Months | Mean error (bp) | Max error (bp) |
|---|---|---|---|
{conv}

Best: **{h["best"]}**, which the spread calculation uses. {h["note"]}.

## CDS (ISDA standard model) against QuantLib

{c["contracts"]} contracts (8 synthetic names, 6 tenors, on {c["days"]} days: every tenth
Treasury day that has an HQM month to scale from):
largest NPV difference {c["max_npv_error_per_unit_notional"]} per unit notional, largest par
spread difference {c["max_par_spread_error_bp"]} bp, largest bootstrap repricing error
{c["max_bootstrap_reprice_error_bp"]} bp (acceptance: 0.01 bp).

## Black-Scholes and Heston

- Implied vol round trip, {iv["cases"]} cases with {iv["rule"]}: largest vol error
  {iv["max_vol_error"]} (acceptance 1e-10). Including {iv["cases_incl_tiny_vega"]} cases down to
  vega 1e-6, where one binary digit of the premium moves the vol by more than that, the
  largest is {iv["max_vol_error_incl_tiny_vega"]}.
- Heston against QuantLib's analytic engine, {he["cases"]} prices ({he["expiries"]}, 12 random
  parameter sets): largest error {he["max_price_error"]} (acceptance 1e-8).

## Calibration and arbitrage on the synthetic surface

Over {ca["days"]} days x {ca["expiries_per_day"]} expiries:
- noise-free calibration recovers all five Heston parameters to {clean} (acceptance 1e-4);
- with {ca["noise_vol_points"]} vol points of noise, the fit error is {noisy["median"]}
  vol points (median), {noisy["max"]} at most;
- SVI smiles failing the butterfly or wing checks: {ca["smiles_failing_butterfly_or_wings"]};
  days failing the calendar check: {ca["days_failing_calendar"]}.

## Monte Carlo and finite differences

- European call within 3 standard errors of the formula in {m["coverage_within_3_se"]:.2%} of
  {m["seeds"]} seeds (theory: {m["expected_coverage"]:.2%}).
- Standard error ratio for each fourfold increase in paths: {ratios} (theory: 2).
- Variance cut: {m["variance_cut_european_antithetic_control"]}x for a European (antithetic
  and control), {m["variance_cut_asian_geometric_control"]}x for an arithmetic Asian
  (geometric control).
- Crank-Nicolson, {f["cases"]} cases: American within {am} of QuantLib's FD engine, barriers
  within {bar} of its analytic engine.

## Replay

Values stamped earlier than their publication rule allows: HQM {rp["hqm_stamped_too_early"]},
factors {rp["factors_stamped_too_early"]}, filings {rp["facts_stamped_before_filing"]}.
Company facts loaded: {", ".join(f"{k} {v}" for k, v in rp["facts_by_company"].items())}.
"""


if __name__ == "__main__":
    main()
