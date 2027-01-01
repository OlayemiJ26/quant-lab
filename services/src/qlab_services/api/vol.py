"""The vol part of the Equities and vol page: the synthetic surface, SVI, Heston, the pricer.

Everything here runs on SYN-IDX, an invented index whose option quotes are generated each day
from known Heston parameters plus noise (qcore.data.synthetic). Calibrations can therefore be
scored against the truth. The surface is labelled synthetic wherever it is shown.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from dataclasses import asdict
from datetime import UTC, date, datetime
from typing import Any

import numpy as np

from qcore.data.synthetic import (
    SURFACE_EXPIRIES,
    SURFACE_Z,
    SyntheticSurface,
    synthetic_vol_surface,
)
from qcore.models.black_scholes import BsInputs, Right, greeks
from qcore.models.heston import HestonParams, SurfaceQuote, calibrate
from qcore.models.heston import price as heston_price
from qcore.models.svi import check_calendar, fit_svi
from qcore.numerics import mc
from qcore.numerics.fd import black_scholes_fd
from qcore.numerics.mc import BarrierKind

STYLES = ("european", "american", "barrier", "asian")
METHODS = ("analytic", "mc", "fd")
EXPIRY_LABELS = {
    t: lab
    for t, lab in zip(
        SURFACE_EXPIRIES, ("1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y", "18M", "2Y"), strict=True
    )
}
MAX_PATHS = 400_000

NOTICES = [
    "SYNTHETIC: SYN-IDX is an invented index. Its option quotes are generated from known Heston "
    "parameters, with 0.15 vol points of noise and a bid-ask spread, so fits can be checked "
    "against the truth. Rates: 4.0% flat; dividend yield 1.3%.",
    "SVI: raw SVI per expiry (quasi-explicit fit), wing slopes held within Roger Lee's bound. "
    "Butterfly: Durrleman's condition, enforced in the fit and checked from two quoted ranges "
    "below the lowest strike to two above the highest. Calendar: total variance must rise "
    "between neighbouring expiries over the strikes both quote.",
]


def _r(x: float | None, nd: int = 6) -> float | None:
    return None if x is None or not math.isfinite(x) else round(float(x), nd)


class VolService:
    def __init__(self) -> None:
        self._surfaces: OrderedDict[date, dict[str, Any]] = OrderedDict()

    @staticmethod
    def day(as_of_ns: int) -> date:
        return datetime.fromtimestamp(as_of_ns / 1e9, tz=UTC).date()

    def _surface(self, day: date) -> tuple[SyntheticSurface, dict[str, Any]]:
        s = synthetic_vol_surface(day)
        if day in self._surfaces:
            return s, self._surfaces[day]
        smiles = []
        fits: list[dict[str, Any]] = []
        ranges: list[tuple[float, float]] = []
        for t in SURFACE_EXPIRIES:
            qs = [q for q in s.quotes if q.expiry == t]
            fwd = s.spot * math.exp((s.rate - s.div_yield) * t)
            k = np.log(np.array([q.strike for q in qs]) / fwd)
            f = fit_svi(k, np.array([q.mid_vol for q in qs]) ** 2 * t, t)
            ranges.append((float(k.min()), float(k.max())))
            atm = float(f.params.vol(0.0, t))
            zs = [min(SURFACE_Z, key=lambda z: abs(z - kk / (atm * math.sqrt(t)))) for kk in k]
            smiles.append((t, f.params))
            grid = np.linspace(k.min() - 0.05, k.max() + 0.05, 41)
            fits.append(
                {
                    "expiry": EXPIRY_LABELS[t],
                    "years": _r(t),
                    "forward": _r(fwd, 4),
                    "quotes": [
                        {
                            "strike": q.strike,
                            "k": _r(float(kk)),
                            "mid": _r(100 * q.mid_vol, 4),
                            "bid": _r(100 * q.bid_vol, 4),
                            "ask": _r(100 * q.ask_vol, 4),
                            "true": _r(100 * q.true_vol, 4),
                            "z": z,
                        }
                        for q, kk, z in zip(qs, k, zs, strict=True)
                    ],
                    "svi": {key: _r(v) for key, v in asdict(f.params).items()},
                    "svi_curve": [
                        {"k": _r(float(g)), "vol": _r(100 * float(f.params.vol(g, t)), 4)}
                        for g in grid
                    ],
                    "rmse_vol_pct": _r(100 * f.rmse_vol, 4),
                    "butterfly_ok": f.check.butterfly_ok,
                    "min_g": _r(f.check.min_g, 6),
                    "wings_ok": f.check.wings_ok,
                }
            )
        # Calendar: each pair of neighbouring expiries, over the strikes both of them quote.
        worst, lo, hi = 0.0, min(r[0] for r in ranges), max(r[1] for r in ranges)
        for i in range(len(smiles) - 1):
            a = max(ranges[i][0], ranges[i + 1][0])
            b = min(ranges[i][1], ranges[i + 1][1])
            pair = check_calendar(smiles[i : i + 2], np.linspace(a, b, 201))
            worst = max(worst, pair.worst_drop)
        cal_ok = worst <= 1e-12
        quotes = [SurfaceQuote(q.expiry, q.strike, q.mid_vol) for q in s.quotes]
        c = calibrate(s.spot, s.rate, s.div_yield, quotes)
        truth = HestonParams(s.true_v0, s.true_kappa, s.true_theta, s.true_sigma, s.true_rho)
        body = {
            "underlying": s.underlying,
            "day": day.isoformat(),
            "synthetic": True,
            "spot": s.spot,
            "rate": s.rate,
            "div_yield": s.div_yield,
            "smiles": fits,
            "calendar": {
                "ok": cal_ok,
                "worst_drop": _r(worst, 8),
                "range_k": [_r(lo, 4), _r(hi, 4)],
            },
            "heston": {
                "fitted": {k: _r(v) for k, v in asdict(c.params).items()},
                "true": {k: _r(v) for k, v in asdict(truth).items()},
                "rmse_vol_pct": _r(100 * c.rmse_vol, 4),
                "rmse_by_expiry_pct": [
                    {"expiry": EXPIRY_LABELS[t], "rmse": _r(100 * e, 4)}
                    for t, e in c.rmse_by_expiry.items()
                ],
                "feller": _r(c.params.feller, 6),
                "evaluations": c.iterations,
                "converged": c.converged,
            },
            "z_buckets": list(SURFACE_Z),
            "notices": NOTICES,
        }
        self._surfaces[day] = body
        if len(self._surfaces) > 16:
            self._surfaces.popitem(last=False)
        return s, body

    def surface(self, as_of_ns: int) -> dict[str, Any]:
        _, body = self._surface(self.day(as_of_ns))
        return body

    def price(
        self,
        as_of_ns: int,
        style: str = "european",
        model: str = "bs",
        method: str = "analytic",
        right: str = "call",
        strike: float | None = None,
        expiry_years: float = 1.0,
        vol: float | None = None,
        barrier: float | None = None,
        barrier_kind: str = "down-and-out",
        fixings: int = 12,
        paths: int = 100_000,
        seed: int = 7,
    ) -> dict[str, Any]:
        if style not in STYLES:
            raise ValueError(f"style must be one of {', '.join(STYLES)}")
        if method not in METHODS:
            raise ValueError(f"method must be one of {', '.join(METHODS)}")
        if model not in ("bs", "heston"):
            raise ValueError("model must be bs or heston")
        if not 1 / 365 <= expiry_years <= 5:
            raise ValueError("expiry must be between one day and five years")
        if not 1_000 <= paths <= MAX_PATHS:
            raise ValueError(f"paths must be 1,000 to {MAX_PATHS:,}")
        s, body = self._surface(self.day(as_of_ns))
        k = s.spot if strike is None else float(strike)
        if k <= 0:
            raise ValueError("strike must be positive")
        r = Right(right)
        hp = HestonParams(**body["heston"]["fitted"])
        # Black-Scholes vol: given, or the Heston fit's implied vol at this strike and expiry.
        if vol is None:
            c = float(heston_price(Right.CALL, s.spot, k, expiry_years, s.rate, s.div_yield, hp)[0])
            from qcore.models.black_scholes import implied_vol

            vol_used = implied_vol(Right.CALL, c, s.spot, k, expiry_years, s.rate, s.div_yield)
            vol_from = "the Heston fit's implied vol at this strike and expiry"
        else:
            vol_used = vol / 100
            vol_from = "user-set"
        x = BsInputs(s.spot, k, expiry_years, s.rate, s.div_yield, vol_used)
        out: dict[str, Any] = {
            "underlying": s.underlying,
            "synthetic": True,
            "spot": s.spot,
            "strike": k,
            "expiry_years": expiry_years,
            "style": style,
            "model": model,
            "method": method,
            "right": r.value,
            "vol_pct": _r(100 * vol_used, 4),
            "vol_from": vol_from,
            "std_error": None,
            "greeks": None,
            "convergence": None,
            "reference": None,
            "reference_from": None,
        }
        kind = BarrierKind(barrier_kind)
        level = barrier if barrier is not None else (0.85 if kind.down else 1.15) * s.spot
        if model == "heston":
            if style != "european":
                raise ValueError("Heston prices European options only, by formula or Monte Carlo")
            if method == "fd":
                raise ValueError("finite differences are for Black-Scholes here")
            ref = float(heston_price(r, s.spot, k, expiry_years, s.rate, s.div_yield, hp)[0])
            out["heston_params"] = body["heston"]["fitted"]
            out["reference_from"] = "the Heston formula"
            if method == "analytic":
                out["price"] = _r(ref, 6)
            else:
                res = mc.heston_european(
                    r,
                    s.spot,
                    k,
                    expiry_years,
                    s.rate,
                    s.div_yield,
                    hp,
                    steps=max(50, round(expiry_years * 200)),
                    n=paths,
                    seed=seed,
                )
                out.update(price=_r(res.price), std_error=_r(res.std_error), reference=_r(ref))
                out["note"] = res.method
            return out
        if style == "european":
            g = greeks(r, x)
            out["reference"] = _r(g.price)
            out["reference_from"] = "the Black-Scholes formula"
            out["greeks"] = {
                "delta": _r(g.delta),
                "gamma": _r(g.gamma),
                "vega_per_point": _r(g.vega / 100),
                "theta_per_day": _r(g.theta / 365),
                "rho_per_point": _r(g.rho / 100),
            }
            if method == "analytic":
                out["price"] = _r(g.price)
            elif method == "mc":
                res = mc.european(r, x, paths, seed)
                out.update(
                    price=_r(res.price),
                    std_error=_r(res.std_error),
                    variance_ratio=_r(res.variance_ratio, 2),
                )
                out["convergence"] = self._convergence(
                    lambda n, sd: mc.european(r, x, n, sd, True, False), paths, g.price
                )
            else:
                f = black_scholes_fd(r, x)
                out["price"] = _r(f.price)
                out["greeks"].update(fd_delta=_r(f.delta), fd_gamma=_r(f.gamma))
            return out
        if style == "american":
            if method == "analytic":
                raise ValueError("no closed form for American options: use fd or mc")
            fd = black_scholes_fd(r, x, american=True)
            out["reference"] = _r(fd.price)
            out["reference_from"] = "finite differences"
            out["european"] = _r(greeks(r, x).price)
            if method == "fd":
                out.update(
                    price=_r(fd.price), greeks={"delta": _r(fd.delta), "gamma": _r(fd.gamma)}
                )
            else:
                res = mc.american_lsm(
                    r, x, steps=max(20, round(expiry_years * 50)), n=min(paths, 200_000), seed=seed
                )
                out.update(
                    price=_r(res.price),
                    std_error=_r(res.std_error),
                    note="Longstaff-Schwartz: a lower bound",
                )
            return out
        if style == "barrier":
            out.update(barrier=level, barrier_kind=kind.value)
            fd = black_scholes_fd(r, x, barrier=level, barrier_kind=kind)
            out["reference"] = _r(fd.price)
            out["reference_from"] = "finite differences"
            if method == "analytic":
                raise ValueError("barrier options are priced here by fd or mc")
            if method == "fd":
                out.update(
                    price=_r(fd.price), greeks={"delta": _r(fd.delta), "gamma": _r(fd.gamma)}
                )
            else:
                res = mc.barrier(
                    r, x, level, kind, steps=max(50, round(expiry_years * 250)), n=paths, seed=seed
                )
                out.update(
                    price=_r(res.price),
                    std_error=_r(res.std_error),
                    note="Brownian-bridge correction",
                )
            return out
        # Asian: arithmetic average over equally spaced fixings.
        out["fixings"] = fixings
        if not 2 <= fixings <= 260:
            raise ValueError("fixings must be 2 to 260")
        geo = mc.geometric_asian(r, x, fixings)
        out["geometric_closed_form"] = _r(geo)
        if method != "mc":
            raise ValueError("arithmetic Asians are priced here by Monte Carlo")
        res = mc.arithmetic_asian(r, x, fixings, paths, seed)
        out.update(
            price=_r(res.price),
            std_error=_r(res.std_error),
            variance_ratio=_r(res.variance_ratio, 1),
        )
        # No formula exists: the control-variate estimate, far more precise, is the yardstick.
        out["reference"] = _r(res.price)
        out["reference_from"] = "the control-variate estimate (no formula exists)"
        plain = mc.arithmetic_asian(r, x, fixings, paths, seed, antithetic=False, control=False)
        out["plain_std_error"] = _r(plain.std_error)
        out["convergence"] = self._convergence(
            lambda n, sd: mc.arithmetic_asian(r, x, fixings, n, sd, antithetic=True, control=False),
            paths,
            res.price,
        )
        return out

    @staticmethod
    def _convergence(pricer: Any, paths: int, reference: float) -> list[dict[str, float | None]]:
        """Price and standard error for 1,000 paths up to the chosen count, quadrupling."""
        ns, n = [], 1_000
        while n < paths:
            ns.append(n)
            n *= 4
        ns.append(paths)
        rows = []
        for n in ns:
            res = pricer(n, 11)
            rows.append(
                {
                    "paths": n,
                    "price": _r(res.price),
                    "std_error": _r(res.std_error),
                    "error": _r(res.price - reference),
                }
            )
        return rows
