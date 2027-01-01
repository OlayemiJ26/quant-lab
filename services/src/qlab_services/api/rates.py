"""The Rates page: curves, headline numbers, carry and roll-down, butterflies, rich and cheap
Treasuries, and the SONIA swap pricer.

Every number comes from data known at the as-of time (published at or before it) and from
``qcore``; this module only chooses inputs and arranges results. Three curves:

    UST     US Treasury par yields (Treasury), bootstrapped; NSS fitted to the par yields
    SONIA   sterling OIS: par swap rates taken from the Bank of England's fitted OIS curve,
            then bootstrapped with SONIA swap conventions; NSS fitted to the Bank's zeros
    EURAAA  ECB AAA euro area zero rates; NSS fitted to them, shown beside the ECB's own fit

Rates in the payload are percent; spreads, carry and fit errors are basis points. Zero and
forward rates are continuously compounded (as the Bank of England and the ECB publish them).
"""

from __future__ import annotations

import math
import re
import threading
from collections import OrderedDict, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import numpy as np

from qcore.curves import DiscountCurve, OISQuote, ParYieldQuote, Quote, Tenor, bootstrap
from qcore.curves.nss import NSSFit, NSSParams, fit_par, fit_zero, nss_curve, nss_forward, nss_zero
from qcore.data import BondPrice, DailyObservation, SecurityType
from qcore.data.calendars import UK
from qcore.instruments import FixedRateBond, OISSwap
from qcore.risk.rates import butterfly_bp, carry_roll_down, dv01, key_rate_dv01, spread_bp, zscore
from qlab_services.api.store import MarketStore
from qlab_services.loaders.rates_sources import BOE_SHORT_MONTHS, ECB_ZERO_TENORS, tenor_label

HISTORY_DAYS = 400  # calendar days of inputs read for z-scores (about one year of business days)
ZSCORE_POINTS = 252
BOND_HISTORY_DAYS = 60  # business days of bond spreads behind each bond's z-score
CARRY_HORIZON = 0.25  # years
CHART_TIMES = [round(0.25 * i, 2) for i in range(1, 121)]  # 3 months to 30 years

# SONIA par swaps read off the Bank's curve: monthly to 6 months, 9M, 1Y, 18M, then yearly to
# 25 years with 30M and 42M added. With 16 pillars our curve strayed up to 2.7 bp from the
# Bank's between pillars; with these 35 it stays within 1 bp beyond the first month on
# every day of the 2026 backfill (results/phase-2/validation.md).
SONIA_SWAP_TENORS = (
    "1M", "2M", "3M", "4M", "5M", "6M", "9M", "1Y", "18M", "2Y", "30M", "3Y", "42M",
    *(f"{y}Y" for y in range(4, 26)),
)  # fmt: skip

NOTICES = {
    "UST": "Par yields: US Treasury. Bond prices: TreasuryDirect FedInvest, end of day.",
    "SONIA": (
        "Built from the Bank of England's fitted OIS curve (spreadsheets: personal and "
        "internal non-commercial use). SONIA is published by the Bank of England."
    ),
    "EURAAA": (
        "Source: ECB. The ECB says its curves are for information, not for price quotes or "
        "finding trading opportunities."
    ),
    "SOFR": (
        "SOFR data is subject to the Terms of Use posted at newyorkfed.org. The New York Fed "
        "is not responsible for publication of the SOFR by this site, does not sanction or "
        "endorse any particular republication, and has no liability for your use."
    ),
}


@dataclass(frozen=True)
class CurveSpec:
    key: str
    name: str
    prefix: str  # series id prefix, e.g. "UST.PAR."
    labels: tuple[str, ...]  # tenors loaded for this curve
    kind: str  # "par" or "zero": what the source publishes
    funding: str  # overnight fixing series used for carry
    tiles: tuple[str, str]  # the 2-year and 10-year tenors
    flies: tuple[tuple[str, str, str], ...]

    def series(self) -> list[str]:
        return [self.prefix + label for label in self.labels]


_BOE_MONTHS = list(BOE_SHORT_MONTHS) + list(range(24, 301, 6))  # the OIS curve stops at 25Y
CURVES: dict[str, CurveSpec] = {
    "UST": CurveSpec(
        "UST", "US Treasury", "UST.PAR.",
        ("1M", "6W", "2M", "3M", "4M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"),
        "par", "SOFR", ("2Y", "10Y"),
        (("2Y", "5Y", "10Y"), ("5Y", "10Y", "30Y")),
    ),
    "SONIA": CurveSpec(
        "SONIA", "SONIA OIS", "SONIA.ZERO.",
        tuple(tenor_label(m) for m in _BOE_MONTHS),
        "zero", "SONIA", ("2Y", "10Y"),
        (("2Y", "5Y", "10Y"), ("5Y", "10Y", "25Y")),
    ),
    "EURAAA": CurveSpec(
        "EURAAA", "EUR AAA government", "EURAAA.ZERO.", ECB_ZERO_TENORS,
        "zero", "ESTR", ("2Y", "10Y"),
        (("2Y", "5Y", "10Y"), ("5Y", "10Y", "30Y")),
    ),
}  # fmt: skip
ECB_SV = ("BETA0", "BETA1", "BETA2", "BETA3", "TAU1", "TAU2")

_LABEL = re.compile(r"^(\d+)([WMY])$")


def tenor_years(label: str) -> float:
    """ "6W" -> 1.5/12 (Treasury's 6-week bill), "18M" -> 1.5, "10Y" -> 10."""
    m = _LABEL.match(label)
    if not m:
        raise ValueError(f"not a tenor label: {label!r}")
    n, unit = int(m.group(1)), m.group(2)
    return {"W": n * 7 / 365 if n != 6 else 1.5 / 12, "M": n / 12, "Y": float(n)}[unit]


def end_of_day_ns(day: date) -> int:
    return (
        int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp() * 1e9)
        + 86_400 * 10**9
        - 1
    )


def latest_known(obs: Sequence[DailyObservation]) -> dict[tuple[str, date], float]:
    """{(series, date): value}, the last print of each, for rows already filtered by known-at."""
    out: dict[tuple[str, date], tuple[int, float]] = {}
    for o in obs:
        k = (o.series_id, o.obs_date)
        if k not in out or o.published_ts_ns >= out[k][0]:
            out[k] = (o.published_ts_ns, o.value)
    return {k: v for k, (_, v) in out.items()}


@dataclass
class Inputs:
    """One curve's published values by day, as known at the as-of time."""

    spec: CurveSpec
    by_day: dict[date, dict[str, float]]  # day -> {label: percent}
    fixings: dict[date, float]  # the funding fixing, percent
    params: dict[date, dict[str, float]]  # ECB Svensson parameters, EUR only

    def days(self, min_points: int) -> list[date]:
        return sorted(d for d, v in self.by_day.items() if len(v) >= min_points)

    def history(self, label: str, before: date) -> list[float]:
        vals = [
            self.by_day[d][label]
            for d in sorted(self.by_day)
            if d < before and label in self.by_day[d]
        ]
        return vals[-ZSCORE_POINTS:]


def load_inputs(
    store: MarketStore, spec: CurveSpec, as_of_ns: int, lookback_days: int = HISTORY_DAYS
) -> Inputs:
    end = datetime.fromtimestamp(as_of_ns / 1e9, tz=UTC).date()
    start = end - timedelta(days=lookback_days)
    series = [*spec.series(), spec.funding]
    if spec.key == "EURAAA":
        series += [f"EURAAA.SV.{k}" for k in ECB_SV]
    values = latest_known(store.daily(series, start, end, as_of_ns))
    by_day: dict[date, dict[str, float]] = defaultdict(dict)
    fixings: dict[date, float] = {}
    params: dict[date, dict[str, float]] = defaultdict(dict)
    for (sid, day), v in values.items():
        if sid == spec.funding:
            fixings[day] = v
        elif sid.startswith("EURAAA.SV."):
            params[day][sid.rsplit(".", 1)[1]] = v
        else:
            by_day[day][sid[len(spec.prefix) :]] = v
    return Inputs(spec, dict(by_day), fixings, dict(params))


@dataclass(frozen=True)
class CurveBuild:
    """One day's curve: the inputs, the exact curve through them and the NSS fit."""

    spec: CurveSpec
    day: date
    inputs: list[tuple[str, float, float]]  # (label, years, rate as a decimal) shown as dots
    input_kind: str  # "par yield", "par swap rate" or "zero rate"
    quotes: list[Quote]  # what the exact curve was bootstrapped from (empty for EUR)
    curve: DiscountCurve
    fit: NSSFit
    reference: NSSParams | None  # the ECB's own Svensson parameters


def _zero_curve(day: date, points: list[tuple[float, float]], name: str) -> DiscountCurve:
    t = np.array([p[0] for p in points])
    z = np.array([p[1] for p in points])
    return DiscountCurve(day, t, np.exp(-z * t), name)


def build_curve(inputs: Inputs, day: date) -> CurveBuild:
    spec = inputs.spec
    raw = inputs.by_day[day]
    pts = sorted((tenor_years(k), v / 100, k) for k, v in raw.items())
    if spec.key == "UST":
        quotes: list[Quote] = [ParYieldQuote(t, y) for t, y, _ in pts]
        curve = bootstrap(day, quotes, "UST")
        fit = fit_par([q for q in quotes if isinstance(q, ParYieldQuote)])
        shown = [(k, t, y) for t, y, k in pts]
        return CurveBuild(spec, day, shown, "par yield", quotes, curve, fit, None)
    if spec.key == "SONIA":
        boe = _zero_curve(day, [(t, z) for t, z, _ in pts], "BoE OIS")
        quotes = []
        for label in SONIA_SWAP_TENORS:
            tenor = Tenor.parse(label)
            quotes.append(OISQuote(tenor, OISSwap(tenor, 0.0).par_rate(boe), UK))
        curve = bootstrap(day, quotes, "SONIA")
        fit = fit_zero([t for t, _, _ in pts], [z for _, z, _ in pts])
        shown = [
            (label, tenor_years(label), q.rate)
            for label, q in zip(SONIA_SWAP_TENORS, quotes, strict=True)
            if isinstance(q, OISQuote)
        ]
        return CurveBuild(spec, day, shown, "par swap rate", quotes, curve, fit, None)
    curve = _zero_curve(day, [(t, z) for t, z, _ in pts], "EURAAA")
    fit = fit_zero([t for t, _, _ in pts], [z for _, z, _ in pts])
    p = inputs.params.get(day, {})
    ref = None
    if all(k in p for k in ECB_SV):
        ref = NSSParams(
            p["BETA0"] / 100,
            p["BETA1"] / 100,
            p["BETA2"] / 100,
            p["BETA3"] / 100,
            p["TAU1"],
            p["TAU2"],
        )
    shown = [(k, t, z) for t, z, k in pts]
    return CurveBuild(spec, day, shown, "zero rate", [], curve, fit, ref)


def _r(x: float | None, nd: int = 4) -> float | None:
    return None if x is None or not math.isfinite(x) else round(float(x), nd)


def _funding(inputs: Inputs, day: date, build: CurveBuild) -> tuple[float, str]:
    """The latest overnight fixing on or before ``day`` (decimal), or the curve's own
    3-month forward if there is none."""
    known = [d for d in inputs.fixings if d <= day]
    if known:
        d = max(known)
        return inputs.fixings[d] / 100, f"{inputs.spec.funding} fixing {d.isoformat()}"
    return build.curve.forward_rate(0.0, CARRY_HORIZON), "curve's 3-month forward"


def curve_view(inputs: Inputs, build: CurveBuild) -> dict[str, Any]:
    spec, day = inputs.spec, build.day
    today = inputs.by_day[day]
    two, ten = spec.tiles
    s210 = spread_bp(today[two] / 100, today[ten] / 100)
    hist_210 = [
        spread_bp(a / 100, b / 100)
        for a, b in zip(inputs.history(two, day), inputs.history(ten, day), strict=False)
    ]
    # Align histories by day rather than by position, in case a tenor is missing somewhere.
    days = [d for d in sorted(inputs.by_day) if d < day]

    def series_on(labels: Sequence[str]) -> list[list[float]]:
        rows = [
            [inputs.by_day[d][k] / 100 for k in labels]
            for d in days
            if all(k in inputs.by_day[d] for k in labels)
        ]
        return rows[-ZSCORE_POINTS:]

    hist_210 = [spread_bp(a, b) for a, b in series_on([two, ten])]
    flies = []
    for legs in spec.flies:
        if not all(k in today for k in legs):
            continue
        value = butterfly_bp(*(today[k] / 100 for k in legs))
        hist = [butterfly_bp(*row) for row in series_on(legs)]
        flies.append(
            {
                "name": "s".join(k[:-1] for k in legs) + "s",
                "legs": list(legs),
                "value_bp": _r(value, 2),
                "zscore": _r(zscore(hist, value), 2),
                "history_points": len(hist),
            }
        )
    funding, funding_from = _funding(inputs, day, build)
    max_t = max(t for _, t, _ in build.inputs)
    carry = []
    for years in (1, 2, 3, 5, 7, 10, 20, 30):
        if years > max_t + 1e-9:
            continue
        c, r = carry_roll_down(build.curve, years, CARRY_HORIZON, funding)
        carry.append(
            {
                "tenor": f"{years}Y",
                "carry_bp": _r(c, 2),
                "roll_bp": _r(r, 2),
                "total_bp": _r(c + r, 2),
            }
        )
    t = np.array([x for x in CHART_TIMES if x <= max_t + 1e-9])
    chart: dict[str, Any] = {
        "times": t.tolist(),
        "nss_zero": [round(float(v) * 100, 4) for v in np.asarray(nss_zero(build.fit.params, t))],
        "nss_forward": [
            round(float(v) * 100, 4) for v in np.asarray(nss_forward(build.fit.params, t))
        ],
        "curve_zero": [round(float(v) * 100, 4) for v in np.asarray(build.curve.zero_rate(t))],
        "inputs": [
            {"tenor": k, "years": round(y, 4), "rate": round(r * 100, 4)}
            for k, y, r in build.inputs
        ],
        "input_kind": build.input_kind,
    }
    if build.reference is not None:
        chart["reference_zero"] = [
            round(float(v) * 100, 4) for v in np.asarray(nss_zero(build.reference, t))
        ]
        chart["reference_name"] = "ECB's own Svensson fit"
    reprice = max(abs(q.residual(build.curve)) for q in build.quotes) if build.quotes else 0.0
    p = build.fit.params
    return {
        "curve": spec.key,
        "name": spec.name,
        "date": day.isoformat(),
        "tiles": {
            "two_year": _r(today[two]),
            "ten_year": _r(today[ten]),
            "rate_kind": "par yield" if spec.kind == "par" else "zero rate",
            "s2s10_bp": _r(s210, 2),
            "s2s10_zscore": _r(zscore(hist_210, s210), 2),
            "s2s10_history_points": len(hist_210),
            "nss_rmse_bp": _r(build.fit.rmse_bp, 3),
        },
        "chart": chart,
        "fit": {
            "params": {
                k: _r(v, 6)
                for k, v in zip(
                    ("beta0", "beta1", "beta2", "beta3", "tau1", "tau2"), p.as_tuple(), strict=True
                )
            },
            "residuals_bp": [
                {"tenor": k, "bp": _r(float(r), 3)}
                for (k, _, _), r in zip(
                    sorted(build.inputs, key=lambda x: x[1]), build.fit.residuals_bp, strict=False
                )
            ]
            if spec.key != "SONIA"
            else None,
            "max_reprice_error_bp": _r(reprice * 1e4, 8),
        },
        "carry": {
            "horizon_months": int(CARRY_HORIZON * 12),
            "funding_rate": _r(funding * 100),
            "funding_from": funding_from,
            "rows": carry,
        },
        "flies": flies,
    }


# --- rich and cheap ------------------------------------------------------------------------


def _usable(b: BondPrice, day: date) -> bool:
    years = (b.maturity - day).days / 365.25
    return b.security_type in (SecurityType.NOTE, SecurityType.BOND) and 1.0 <= years <= 30.5


class SpreadCache:
    """Each day's bond spreads to that day's NSS fit. A past day's prices and par yields do
    not change once published, so a day is computed once (keyed on its inputs)."""

    def __init__(self, size: int = 400):
        self._days: OrderedDict[tuple[date, int, int], dict[str, float]] = OrderedDict()
        self._size = size
        self._lock = threading.Lock()

    def day(self, day: date, par: dict[str, float], bonds: list[BondPrice]) -> dict[str, float]:
        key = (
            day,
            hash(tuple(sorted(par.items()))),
            hash(tuple(sorted((b.cusip, b.end_of_day) for b in bonds))),
        )
        with self._lock:
            if key in self._days:
                self._days.move_to_end(key)
                return self._days[key]
        fit = fit_par([ParYieldQuote(tenor_years(k), v / 100) for k, v in par.items()])
        curve = nss_curve(fit.params, day, max_years=32)
        out = {}
        for b in bonds:
            if not _usable(b, day):
                continue
            bond = FixedRateBond(b.maturity, b.coupon / 100)
            try:
                out[b.cusip] = bond.spread_to_curve_bp(b.end_of_day, curve, bond.settlement(day))
            except ValueError:
                continue
        with self._lock:
            self._days[key] = out
            if len(self._days) > self._size:
                self._days.popitem(last=False)
        return out


def rich_cheap(
    store: MarketStore,
    ust: Inputs,
    as_of_ns: int,
    cache: SpreadCache,
    history_days: int = BOND_HISTORY_DAYS,
) -> dict[str, Any]:
    end = datetime.fromtimestamp(as_of_ns / 1e9, tz=UTC).date()
    rows = store.bonds(end - timedelta(days=int(history_days * 1.6) + 10), end, as_of_ns)
    by_day: dict[date, dict[str, BondPrice]] = defaultdict(dict)
    for b in rows:  # the last print of each bond each day
        prev = by_day[b.obs_date].get(b.cusip)
        if prev is None or b.published_ts_ns >= prev.published_ts_ns:
            by_day[b.obs_date][b.cusip] = b
    full = set(ust.days(len(ust.spec.labels) - 1))
    days = [d for d in sorted(by_day) if d in full][-(history_days + 1) :]
    if not days:
        return {"date": None, "rows": [], "note": "no Treasury prices known at this time"}
    spreads = {d: cache.day(d, ust.by_day[d], list(by_day[d].values())) for d in days}
    today = days[-1]
    out: list[dict[str, Any]] = []
    for cusip, s in spreads[today].items():
        b = by_day[today][cusip]
        hist = [spreads[d][cusip] for d in days[:-1] if cusip in spreads[d]]
        z = zscore(hist, s)
        bond = FixedRateBond(b.maturity, b.coupon / 100)
        settle = bond.settlement(today)
        out.append(
            {
                "cusip": cusip,
                "type": b.security_type.value,
                "coupon": b.coupon,
                "maturity": b.maturity.isoformat(),
                "price": b.end_of_day,
                "yield": _r(bond.yield_from_clean(b.end_of_day, settle) * 100),
                "spread_bp": _r(s, 2),
                "zscore": _r(z, 2),
                "history_points": len(hist),
                "tag": None if z is None else "Cheap" if z >= 1 else "Rich" if z <= -1 else "Fair",
            }
        )
    out.sort(key=lambda r: float(r["spread_bp"] or 0.0), reverse=True)
    return {
        "date": today.isoformat(),
        "days_of_history": len(days) - 1,
        "rule": "spread = market yield minus the NSS curve's yield for the same cash flows; "
        "z-score against the bond's own spreads over the window; Cheap at z >= 1, Rich at z <= -1",
        "rows": out,
    }


# --- SONIA swap pricer ------------------------------------------------------------------------


def sonia_swap(
    build: CurveBuild, tenor: str, notional: float, fixed_rate: float | None, pay_fixed: bool
) -> dict[str, Any]:
    """Par rate, PV, DV01 and key-rate DV01s of a spot-starting SONIA swap. ``fixed_rate`` is
    a decimal; None prices at par. PV and DV01 are in pounds, positive = gain to us."""
    t = Tenor.parse(tenor)
    if t.months is None or not 1 <= t.months <= 300:
        raise ValueError("tenor must be 1M to 25Y")
    par = OISSwap(t, 0.0).par_rate(build.curve)
    rate = par if fixed_rate is None else fixed_rate
    swap = OISSwap(t, rate, notional, pay_fixed)
    pricer: Callable[[DiscountCurve], float] = swap.pv
    # The bootstrap solves pillars in maturity order, so the curve up to the first pillar at
    # or beyond the swap's maturity does not depend on later pillars: bumping those changes
    # nothing the swap pays. Bump only the pillars that matter; the rest are exactly zero.
    last = swap.dates(build.day)[-1]
    n = next(
        (
            i + 1
            for i, q in enumerate(build.quotes)
            if isinstance(q, OISQuote) and q.dates(build.day)[1][-1] >= last
        ),
        len(build.quotes),
    )
    used = build.quotes[:n]
    keys = key_rate_dv01(pricer, build.day, used) + [0.0] * (len(build.quotes) - n)
    total = dv01(pricer, build.day, used)
    return {
        "date": build.day.isoformat(),
        "tenor": tenor,
        "notional": notional,
        "pay_fixed": pay_fixed,
        "fixed_rate": _r(rate * 100, 6),
        "par_rate": _r(par * 100, 6),
        "pv": round(swap.pv(build.curve), 2),
        "dv01": round(total, 2),
        "key_rate_dv01": [
            {"tenor": label, "dv01": round(k, 2)}
            for label, k in zip(SONIA_SWAP_TENORS, keys, strict=True)
            if abs(k) >= 0.005
        ],
        "key_rate_sum": round(sum(keys), 2),
        "convention": "SONIA OIS: spot start, annual payments, ACT/365F, UK calendar, "
        "modified following",
    }


class RatesService:
    """What the API calls: picks the curve day known at as-of and keeps results warm."""

    def __init__(self, store: MarketStore):
        self.store = store
        self.spreads = SpreadCache()
        self._builds: OrderedDict[tuple[str, date, int], CurveBuild] = OrderedDict()
        self._lock = threading.Lock()

    def inputs(self, curve: str, as_of_ns: int) -> Inputs:
        if curve not in CURVES:
            raise ValueError(f"unknown curve {curve!r}; one of {', '.join(CURVES)}")
        return load_inputs(self.store, CURVES[curve], as_of_ns)

    def build(self, inputs: Inputs) -> CurveBuild:
        days = inputs.days(max(4, len(inputs.spec.labels) - 2))
        if not days:
            raise LookupError(f"no {inputs.spec.name} curve known at this time")
        day = days[-1]
        key = (inputs.spec.key, day, hash(tuple(sorted(inputs.by_day[day].items()))))
        with self._lock:
            if key in self._builds:
                return self._builds[key]
        b = build_curve(inputs, day)
        with self._lock:
            self._builds[key] = b
            if len(self._builds) > 64:
                self._builds.popitem(last=False)
        return b

    def warm(self, as_of_ns: int) -> None:
        """Compute the bond spread history once, so the first page view is quick."""
        for curve in CURVES:
            try:
                self.view(curve, as_of_ns)
            except LookupError:
                continue

    def view(self, curve: str, as_of_ns: int) -> dict[str, Any]:
        inputs = self.inputs(curve, as_of_ns)
        build = self.build(inputs)
        body = curve_view(inputs, build)
        body["rich_cheap"] = (
            rich_cheap(self.store, inputs, as_of_ns, self.spreads) if curve == "UST" else None
        )
        body["notices"] = [NOTICES[curve]] + ([NOTICES["SOFR"]] if curve == "UST" else [])
        return body

    def swap(
        self, as_of_ns: int, tenor: str, notional: float, fixed_rate: float | None, pay_fixed: bool
    ) -> dict[str, Any]:
        build = self.build(self.inputs("SONIA", as_of_ns))
        return sonia_swap(build, tenor, notional, fixed_rate, pay_fixed)
