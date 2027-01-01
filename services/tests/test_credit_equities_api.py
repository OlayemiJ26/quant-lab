"""The Credit and Equities and vol pages on real samples (Treasury par yields for December
2025, the HQM spreadsheet, Apple's EDGAR facts) plus seeded test factor returns."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_rates_api import FAR, S

from qcore.data import DailyObservation
from qlab_services.api.app import ApiDeps, create_app
from qlab_services.api.credit import CreditService
from qlab_services.api.equities import EquitiesService, factor_stats
from qlab_services.api.rates import RatesService
from qlab_services.api.store import MemoryStore
from qlab_services.api.vol import VolService
from qlab_services.loaders import credit_equity_sources as ce
from qlab_services.loaders import rates_sources as rs
from qlab_services.loaders.history import evening_ns, stamped

JAN15 = int(datetime(2026, 1, 15, 23, tzinfo=UTC).timestamp() * 1e9)
JAN05 = int(datetime(2026, 1, 5, 23, tzinfo=UTC).timestamp() * 1e9)


def test_factors() -> list[DailyObservation]:
    """Made-up daily factor returns for tests (the real files are copyrighted)."""
    rng = np.random.default_rng(1)
    out = []
    day = date(2022, 1, 3)
    while day <= date(2025, 11, 28):
        if day.weekday() < 5:
            for k, (mu, sd) in {"MKTRF": (0.04, 1.0), "SMB": (0.0, 0.6), "HML": (0.01, 0.6),
                                "RMW": (0.01, 0.4), "CMA": (0.0, 0.4), "MOM": (0.02, 0.8),
                                "RF": (0.015, 0.0)}.items():  # fmt: skip
                v = round(float(rng.normal(mu, sd)), 2)
                out.append(DailyObservation(f"FF.{k}", day, v, "kenfrench", evening_ns(day)))
        day += timedelta(days=1)
    return out


test_factors.__test__ = False  # type: ignore[attr-defined]


@pytest.fixture(scope="module")
def store() -> MemoryStore:
    daily = stamped(
        rs.parse_treasury_par((S / "treasury/par_yield_curve_2025-12.xml").read_bytes(), FAR)
    )
    daily += ce.parse_hqm((S / "treasury/hqm_spot_24_28.xls").read_bytes())
    daily += test_factors()
    return MemoryStore(daily=daily)


@pytest.fixture(scope="module")
def facts() -> list:
    body = (S / "edgar/aapl_companyfacts_2025_26.json").read_bytes()
    return ce.parse_companyfacts(body, "AAPL")


@pytest.fixture(scope="module")
def credit(store: MemoryStore) -> CreditService:
    return CreditService(RatesService(store))


def test_hqm_spread_curve(credit: CreditService) -> None:
    v = credit.view(JAN15)
    assert v["hqm_month"] == "2025-12-31"
    assert v["treasury_day_for_spread"] == "2025-12-31"
    for p in v["curve"]:
        assert 0 < p["spread_bp"] < 250, p
        assert p["hqm_pct"] == pytest.approx(p["treasury_pct"] + p["spread_bp"] / 100, abs=1e-4)
    assert any("SYNTHETIC" in n for n in v["notices"])


def test_hqm_month_is_not_known_before_publication(credit: CreditService) -> None:
    """December's averages appear on 7 January; on the 5th, November is the latest."""
    assert max(credit.hqm_history(JAN05)) == date(2025, 11, 30)
    assert max(credit.hqm_history(JAN15)) == date(2025, 12, 31)


def test_synthetic_names(credit: CreditService) -> None:
    names = credit.view(JAN15)["names"]
    assert names[0]["code"] == "SYN-AA1" and len(names) == 8
    assert all(n["synthetic"] for n in names)
    pd5 = [n["default_prob_5y_pct"] for n in names]
    assert pd5 == sorted(pd5)  # riskier ratings default more
    for n in names:
        surv = [s["prob"] for s in n["survival"]]
        assert surv == sorted(surv, reverse=True) and 0 < surv[-1] < 1


def test_cds_pricer(credit: CreditService) -> None:
    quotes = {n["code"]: n for n in credit.view(JAN15)["names"]}
    p = credit.price(JAN15, "SYN-BB1", 60, None, 10_000_000, True)
    # The curve is bootstrapped from these quotes, so the 5-year par spread comes back.
    assert p["par_spread_bp"] == pytest.approx(quotes["SYN-BB1"]["spreads_bp"]["5Y"], abs=1e-6)
    assert p["coupon_bp"] == 500 and p["upfront_pct"] < 0  # a 500 coupon on a ~250 bp name
    keys = sum(k["cs01"] for k in p["risk"]["key_cs01"])
    assert keys == pytest.approx(p["risk"]["cs01"], rel=0.01)
    assert p["risk"]["cs01"] > 0 and p["risk"]["jump_to_default"] > 5e6
    seller = credit.price(JAN15, "SYN-BB1", 60, None, 10_000_000, False)
    assert seller["value"] == pytest.approx(-p["value"], abs=0.01)
    assert p["maturity"] == "2030-12-20" and len(p["coupons"]) == 4
    with pytest.raises(ValueError):
        credit.price(JAN15, "ACME", 60, None, 1e6, True)


def test_factor_stats_on_known_returns() -> None:
    s = factor_stats([0.1] * 252)
    assert s["ann_return_pct"] == pytest.approx(100 * (1.001**252 - 1), abs=1e-3)
    assert s["max_drawdown_pct"] == 0.0


def test_equities(store: MemoryStore, facts: list) -> None:
    eq = EquitiesService(store, lambda: facts)
    v = eq.view(JAN15, "1Y")
    f = v["factors"]
    assert f["last_day"] == "2025-11-28" and 250 < f["days"] < 265
    corr = np.array(f["correlation"]["matrix"])
    assert np.allclose(np.diag(corr), 1.0) and np.allclose(corr, corr.T)
    assert len(f["growth"]["dates"]) == len(f["growth"]["series"]["MKTRF"])
    aapl = next(r for r in v["fundamentals"] if r["ticker"] == "AAPL")
    assert aapl["Revenue_ttm"] > 3e11 and 0 < aapl["net_margin_pct"] < 40
    assert aapl["period_end"] is not None and aapl["last_filed"] <= "2026-01-15"
    msft = next(r for r in v["fundamentals"] if r["ticker"] == "MSFT")
    assert msft["Revenue_ttm"] is None  # no facts loaded for it: left empty, not guessed
    # Replay: nothing filed after the as-of is used.
    early = EquitiesService(store, lambda: facts).fundamentals(
        int(datetime(2025, 12, 1, tzinfo=UTC).timestamp() * 1e9)
    )
    assert next(r for r in early if r["ticker"] == "AAPL")["last_filed"] <= "2025-12-01"


@pytest.fixture(scope="module")
def vol() -> VolService:
    return VolService()


def test_vol_surface(vol: VolService) -> None:
    s = vol.surface(JAN15)
    assert s["synthetic"] and s["underlying"] == "SYN-IDX" and len(s["smiles"]) == 10
    assert all(sm["butterfly_ok"] for sm in s["smiles"]) and s["calendar"]["ok"]
    h = s["heston"]
    assert h["converged"] and h["rmse_vol_pct"] < 0.25
    assert abs(h["fitted"]["rho"] - h["true"]["rho"]) < 0.05


def test_vol_pricer(vol: VolService) -> None:
    a = vol.price(JAN15, method="analytic")
    m = vol.price(JAN15, method="mc")
    f = vol.price(JAN15, method="fd")
    assert abs(m["price"] - a["price"]) < 3 * m["std_error"]
    assert f["price"] == pytest.approx(a["price"], rel=1e-4)
    conv = m["convergence"]
    assert conv[0]["paths"] == 1000 and conv[-1]["paths"] == 100_000
    assert conv[0]["std_error"] > 5 * conv[-1]["std_error"]
    am = vol.price(JAN15, style="american", method="fd", right="put")
    assert am["price"] >= am["european"]
    bar = vol.price(JAN15, style="barrier", method="mc", barrier_kind="down-and-out")
    assert abs(bar["price"] - bar["reference"]) < 3 * bar["std_error"]
    asian = vol.price(JAN15, style="asian", method="mc")
    assert asian["variance_ratio"] > 50 and asian["price"] > asian["geometric_closed_form"]
    hm = vol.price(JAN15, model="heston", method="mc", paths=50_000)
    assert abs(hm["price"] - hm["reference"]) < 3.5 * hm["std_error"]
    with pytest.raises(ValueError):
        vol.price(JAN15, style="american", method="analytic")


def test_endpoints(store: MemoryStore, facts: list) -> None:
    c = TestClient(create_app(ApiDeps(store=MemoryStore(), rates=RatesService(store),
                                      facts=lambda: facts, clock_ns=lambda: JAN15)))  # fmt: skip
    r = c.get("/v1/credit")
    assert r.status_code == 200 and r.json()["mode"] == "live"
    r = c.get("/v1/credit/cds", params={"name": "syn-a1", "tenor_months": 36, "side": "sell"})
    assert r.status_code == 200 and r.json()["side"] == "sell protection"
    assert c.get("/v1/credit/cds", params={"tenor_months": 200}).status_code == 422
    assert c.get("/v1/credit/cds", params={"name": "NOPE"}).status_code == 400
    r = c.get("/v1/equities", params={"window": "ALL"})
    assert r.status_code == 200 and r.json()["factors"]["window"] == "ALL"
    assert c.get("/v1/vol/surface").json()["synthetic"] is True
    r = c.get("/v1/vol/price", params={"style": "barrier", "method": "fd", "barrier": 4000})
    assert r.status_code == 200 and math.isfinite(r.json()["price"])
    assert c.get("/v1/vol/price", params={"paths": 10}).status_code == 422
