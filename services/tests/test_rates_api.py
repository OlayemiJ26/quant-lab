"""The Rates and FX pages on real samples (Treasury, ECB, FedInvest, NY Fed, December 2025)
and on the synthetic Bank of England workbook: what the acceptance criteria ask of them."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime
from pathlib import Path

import boe_synthetic
import pytest
from fastapi.testclient import TestClient

from qcore.curves import OISQuote
from qlab_services.api.app import ApiDeps, create_app
from qlab_services.api.fx import FxService
from qlab_services.api.rates import CURVES, RatesService, end_of_day_ns, load_inputs, tenor_years
from qlab_services.api.store import MemoryStore
from qlab_services.loaders import rates_sources as rs
from qlab_services.loaders import sources as phase1
from qlab_services.loaders.history import evening_ns, stamped

S = Path(__file__).resolve().parents[2] / "data" / "samples"
FAR = 4_000_000_000 * 10**9


def sample_store() -> MemoryStore:
    daily = rs.parse_treasury_par((S / "treasury/par_yield_curve_2025-12.xml").read_bytes(), FAR)
    for f in (
        "yc_spot_aaa_2025-12-01_05.csv",
        "yc_svensson_aaa_2025-12-01_05.csv",
        "estr_2025-12-01_05.csv",
    ):
        daily += rs.parse_ecb_curve((S / "ecb" / f).read_bytes(), FAR)
    daily += rs.parse_nyfed_sofr((S / "nyfed/sofr_2025-12-01_05.json").read_bytes(), FAR)
    daily += phase1.parse_ecb((S / "ecb/exr_2025-12-01_05.csv").read_text(), FAR)
    daily += rs.parse_boe_workbook(boe_synthetic.workbook(), "SONIA", FAR)
    day = date(2025, 12, 1)
    bonds = rs.parse_fedinvest(
        (S / "fedinvest/prices_2025-12-01.head.csv").read_bytes(), day, evening_ns(day)
    )
    return MemoryStore(daily=stamped(daily), bonds=bonds)


@pytest.fixture(scope="module")
def svc() -> RatesService:
    return RatesService(sample_store())


DEC3 = end_of_day_ns(date(2025, 12, 3))
DEC26 = end_of_day_ns(date(2026, 12, 31))  # the synthetic Bank of England days


def test_tenor_years() -> None:
    assert tenor_years("6W") == pytest.approx(1.5 / 12)
    assert tenor_years("18M") == 1.5 and tenor_years("30Y") == 30


def test_treasury_curve_reprices_its_inputs(svc: RatesService) -> None:
    v = svc.view("UST", DEC3)
    assert v["date"] == "2025-12-03"
    assert v["fit"]["max_reprice_error_bp"] < 0.01  # acceptance: every input to 0.01 bp
    raw = load_inputs(svc.store, CURVES["UST"], DEC3).by_day[date(2025, 12, 3)]
    assert v["tiles"]["two_year"] == pytest.approx(raw["2Y"])
    assert v["tiles"]["s2s10_bp"] == pytest.approx((raw["10Y"] - raw["2Y"]) * 100)
    assert v["tiles"]["s2s10_zscore"] is None  # fewer than 20 days of history: no z-score
    assert v["tiles"]["nss_rmse_bp"] > 0  # measured, not assumed
    assert len(v["chart"]["nss_zero"]) == len(v["chart"]["times"]) and v["chart"]["times"][-1] == 30


def test_only_values_known_at_the_as_of_time_are_used(svc: RatesService) -> None:
    # Values are stamped 18:00 UTC on their own day: at 17:00 on 3 December, the 2nd is latest.
    at_five = int(datetime(2025, 12, 3, 17, tzinfo=UTC).timestamp() * 1e9)
    assert svc.view("UST", at_five)["date"] == "2025-12-02"
    assert svc.view("UST", DEC3)["date"] == "2025-12-03"


def test_carry_uses_the_sofr_fixing(svc: RatesService) -> None:
    v = svc.view("UST", DEC3)
    assert v["carry"]["funding_from"].startswith("SOFR fixing 2025-12-0")
    assert [r["tenor"] for r in v["carry"]["rows"]][:3] == ["1Y", "2Y", "3Y"]
    assert all(
        r["total_bp"] == pytest.approx(r["carry_bp"] + r["roll_bp"], abs=0.02)
        for r in v["carry"]["rows"]
    )
    assert any(n.startswith("SOFR data is subject to the Terms of Use") for n in v["notices"])


def test_rich_and_cheap_on_real_prices(svc: RatesService) -> None:
    rc = svc.view("UST", DEC3)["rich_cheap"]
    assert rc["date"] == "2025-12-01" and rc["rows"]
    spreads = [r["spread_bp"] for r in rc["rows"]]
    assert spreads == sorted(spreads, reverse=True)
    assert all(abs(s) < 50 for s in spreads)  # real Treasuries sit within tens of bp of the fit
    assert all(r["type"] in ("note", "bond") for r in rc["rows"])


def test_euro_fit_matches_the_ecb_own_svensson_curve(svc: RatesService) -> None:
    v = svc.view("EURAAA", DEC3)
    ours, ecb = v["chart"]["nss_zero"], v["chart"]["reference_zero"]
    times = v["chart"]["times"]
    gaps = [abs(a - b) * 100 for t, a, b in zip(times, ours, ecb, strict=True) if 1 <= t <= 30]
    assert max(gaps) < 2  # acceptance: within 2 bp, 1 to 30 years


def test_sonia_curve_matches_the_bank_zeros_and_reprices_swaps(svc: RatesService) -> None:
    inputs = svc.inputs("SONIA", DEC26)
    build = svc.build(inputs)
    assert max(abs(q.residual(build.curve)) for q in build.quotes) * 1e4 < 0.01
    bank = inputs.by_day[build.day]
    gaps = [
        abs(build.curve.zero_rate(tenor_years(k)) * 100 - v) * 100
        for k, v in bank.items()
        if tenor_years(k) <= 25
    ]
    assert max(gaps) < 1  # acceptance: within 1 bp of the Bank's curve


def test_swap_key_rates_add_up_to_the_dv01(svc: RatesService) -> None:
    par = svc.swap(DEC26, "10Y", 10_000_000, None, True)
    assert abs(par["pv"]) < 0.01
    off = svc.swap(DEC26, "7Y", 10_000_000, 0.05, False)
    assert off["dv01"] > 0  # receiving fixed gains when rates fall
    assert off["key_rate_sum"] == pytest.approx(off["dv01"], rel=0.01)
    # Bumping pillars beyond the swap's maturity must change nothing: the shortcut is exact.
    build = svc.build(svc.inputs("SONIA", DEC26))
    from qcore.curves import Tenor
    from qcore.instruments import OISSwap
    from qcore.risk.rates import key_rate_dv01

    swap = OISSwap(Tenor.parse("7Y"), 0.05, 10_000_000, False)
    full = key_rate_dv01(swap.pv, build.day, build.quotes)
    assert sum(full) == pytest.approx(off["key_rate_sum"], abs=0.01)
    assert all(isinstance(q, OISQuote) for q in build.quotes)


def test_fx_forwards_follow_covered_interest_parity(svc: RatesService) -> None:
    fx = FxService(svc)
    m = fx.market("EURUSD", DEC3)
    v = fx.view("EURUSD", DEC3)
    for row in v["ladder"]:
        d = date.fromisoformat(row["delivery"])
        parity = m.spot * m.growth(m.foreign, d) / m.growth(m.dom, d)
        assert row["outright"] == pytest.approx(parity, abs=1e-6)
        t = (d - m.spot_day).days / 365
        assert row["outright"] == pytest.approx(
            m.spot * math.exp((row["rate_quote"] - row["rate_base"]) / 100 * t), abs=2e-6
        )
    assert any("Cross-currency basis is not modelled" in n for n in v["notices"])


def test_fx_option_put_call_parity_and_labels(svc: RatesService) -> None:
    fx = FxService(svc)
    c = fx.option("EURUSD", DEC3, "6M", 1.17, 0.07, "call", 1_000_000)
    p = fx.option("EURUSD", DEC3, "6M", 1.17, 0.07, "put", 1_000_000)
    m = fx.market("EURUSD", DEC3)
    delivery = date.fromisoformat(c["delivery_date"])
    df_dom = m.growth(m.dom, delivery)
    forward = m.spot * m.growth(m.foreign, delivery) / df_dom  # unrounded
    # C - P = D_dom (F - K) per unit; premiums are rounded to cents
    assert c["premium"] - p["premium"] == pytest.approx(df_dom * (forward - 1.17) * 1e6, abs=0.011)
    atm = fx.option("EURUSD", DEC3)
    assert atm["greeks"]["forward_delta"] == pytest.approx(0.5, abs=1e-9)  # delta-neutral ATM
    assert atm["smile"]["rr_bf_from"] == "illustrative default, not market data"
    assert atm["smile"]["atm_from"].startswith("realised vol")
    pillars = {x["label"]: x["vol_pct"] for x in atm["smile"]["pillars"]}
    s = atm["smile"]
    assert pillars["25C"] == pytest.approx(
        s["atm_pct"] + s["bf25_pct"] + s["rr25_pct"] / 2, abs=1e-6
    )


def client(store: MemoryStore | None = None, now: int = DEC3 + 3600 * 10**9) -> TestClient:
    rates = RatesService(store or sample_store())
    return TestClient(create_app(ApiDeps(store=MemoryStore(), rates=rates, clock_ns=lambda: now)))


def test_api_routes() -> None:
    c = client()
    assert c.get("/v1/rates", params={"curve": "UST"}).json()["mode"] == "live"
    r = c.get("/v1/rates", params={"curve": "UST", "as_of": "2025-12-02T20:00:00Z"})
    assert (
        r.status_code == 200 and r.json()["date"] == "2025-12-02" and r.json()["mode"] == "replay"
    )
    assert c.get("/v1/rates", params={"curve": "JPY"}).status_code == 400
    assert (
        c.get("/v1/rates", params={"curve": "UST", "as_of": "2025-12-04T00:55:00Z"}).status_code
        == 400
    )
    assert c.get("/v1/fx", params={"pair": "EURUSD"}).json()["tiles"]["spot"] > 1
    opt = c.get(
        "/v1/fx/option", params={"pair": "EURUSD", "vol": 7, "strike": 1.16, "kind": "put"}
    ).json()
    assert opt["vol_pct"] == 7 and opt["vol_from"] == "user-set"
    swap = c.get("/v1/rates/swap", params={"tenor": "5Y", "fixed_rate": 4, "side": "receive"})
    assert swap.status_code == 404  # no Bank of England curve known in December 2025


def test_api_without_rates_data() -> None:
    c = TestClient(create_app(ApiDeps(store=MemoryStore())))
    assert c.get("/v1/rates").status_code == 503
    empty = client(MemoryStore())
    assert empty.get("/v1/rates").status_code == 404
