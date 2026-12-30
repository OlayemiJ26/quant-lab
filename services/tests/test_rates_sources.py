"""Phase 2 parsers, run on real responses saved from each source (data/samples)."""

from datetime import date
from pathlib import Path

import boe_synthetic
import pytest

from qcore.data import SecurityType
from qlab_services.loaders import rates_sources as rs

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"
T0 = 1_798_000_000 * 10**9  # a load time late in 2026, after every sample day


def by_series(rows):
    return {(r.series_id, r.obs_date): r.value for r in rows}


def test_tenor_labels() -> None:
    assert [rs.tenor_label(m) for m in (1, 1.5, 6, 12, 18, 30, 120)] == [
        "1M",
        "6W",
        "6M",
        "1Y",
        "18M",
        "30M",
        "10Y",
    ]


def test_treasury_par_yields() -> None:
    rows = rs.parse_treasury_par(
        (SAMPLES / "treasury/par_yield_curve_2025-12.xml").read_bytes(), T0
    )
    got = by_series(rows)
    assert got[("UST.PAR.1M", date(2025, 12, 1))] == pytest.approx(3.98)
    assert {r.series_id for r in rows} >= {"UST.PAR.6W", "UST.PAR.2Y", "UST.PAR.10Y", "UST.PAR.30Y"}
    days = sorted({r.obs_date for r in rows})
    assert days[0] == date(2025, 12, 1) and len(days) >= 20
    assert all(r.source == "treasury" for r in rows)
    assert all(0 < r.value < 10 for r in rows)


def test_nyfed_sofr() -> None:
    rows = rs.parse_nyfed_sofr((SAMPLES / "nyfed/sofr_2025-12-01_05.json").read_bytes(), T0)
    assert by_series(rows)[("SOFR", date(2025, 12, 5))] == pytest.approx(3.93)
    assert len(rows) == 5 and {r.source for r in rows} == {"nyfed"}


def test_ecb_svensson_zero_and_estr() -> None:
    sv = rs.parse_ecb_curve((SAMPLES / "ecb/yc_svensson_aaa_2025-12-01_05.csv").read_bytes(), T0)
    assert {r.series_id for r in sv} == {
        f"EURAAA.SV.{p}" for p in ("BETA0", "BETA1", "BETA2", "BETA3", "TAU1", "TAU2")
    }
    assert by_series(sv)[("EURAAA.SV.BETA0", date(2025, 12, 1))] == pytest.approx(1.2172248323)
    zero = rs.parse_ecb_curve((SAMPLES / "ecb/yc_spot_aaa_2025-12-01_05.csv").read_bytes(), T0)
    assert by_series(zero)[("EURAAA.ZERO.10Y", date(2025, 12, 1))] == pytest.approx(2.8399621085)
    estr = rs.parse_ecb_curve((SAMPLES / "ecb/estr_2025-12-01_05.csv").read_bytes(), T0)
    assert by_series(estr)[("ESTR", date(2025, 12, 1))] == pytest.approx(1.93)


def test_boe_ois_workbook() -> None:
    # synthetic numbers in the Bank's layout: the real workbooks may not be republished
    rows = rs.parse_boe_workbook(boe_synthetic.workbook(), "SONIA", T0)
    got = by_series(rows)
    d = date(2026, 12, 1)
    assert got[("SONIA.ZERO.1M", d)] == pytest.approx(boe_synthetic.short_rate(0, 1))
    assert got[("SONIA.ZERO.18M", d)] == pytest.approx(boe_synthetic.short_rate(0, 18))
    assert got[("SONIA.ZERO.2Y", d)] == pytest.approx(boe_synthetic.long_rate(0, 2))  # long sheet
    assert got[("SONIA.ZERO.10Y", date(2026, 12, 2))] == pytest.approx(
        boe_synthetic.long_rate(1, 10)
    )
    tenors = {r.series_id.rsplit(".", 1)[1] for r in rows if r.obs_date == d}
    assert {"1M", "3M", "9M", "18M", "2Y", "30M", "10Y", "25Y"} <= tenors
    assert "7M" not in tenors and "40Y" not in tenors  # 7M not kept; 40Y empty on day 1
    assert len({r.obs_date for r in rows}) == 13


def test_fedinvest_csv() -> None:
    body = (SAMPLES / "fedinvest/prices_2025-12-01.head.csv").read_bytes()
    rows = rs.parse_fedinvest(body, date(2025, 12, 1), T0)
    types = {r.security_type for r in rows}
    assert SecurityType.BILL in types and SecurityType.NOTE in types and SecurityType.BOND in types
    first = rows[0]
    assert first.cusip == "912797RR0" and first.buy is None and first.end_of_day == 100.0
    notes = [r for r in rows if r.security_type is SecurityType.NOTE]
    assert all(0 < r.coupon < 10 and r.maturity > date(2025, 12, 1) for r in notes)
    # the file gives coupons as decimals (0.0425); the record keeps percent (4.25)
    assert {r.cusip: r.coupon for r in notes}["91282CJS1"] == 4.25


class FakeSession:
    """Plays back the FedInvest three-step exchange."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, str] | None]] = []

    def get(self, url, headers=None):
        self.calls.append(("GET", url, None))
        return b'<form><input type="hidden" name="_csrf" value="tok1" /></form>'

    def post(self, url, data, headers=None):
        self.calls.append(("POST", url, data))
        if url == rs.FEDINVEST_FORM:
            return (
                b'<form action="/GA-FI/FedInvest/securityPriceDetail">'
                b'<input name="_csrf" value="tok2" /></form>'
            )
        return b"912828YB0,MARKET BASED NOTE,0.01625,08/15/2029,,0.000000,93.5,93.6\n"


def test_fedinvest_flow_sends_the_date_and_both_tokens() -> None:
    s = FakeSession()
    body = rs.fedinvest_csv(s, date(2025, 12, 1))
    assert [c[0] for c in s.calls] == ["GET", "POST", "POST"]
    assert s.calls[1][2] == {"priceDate": "2025-12-01", "submit": "Show Prices", "_csrf": "tok1"}
    assert s.calls[2][2]["_csrf"] == "tok2" and s.calls[2][2]["priceDateDay"] == "1"
    assert rs.parse_fedinvest(body, date(2025, 12, 1), T0)[0].coupon == 1.625


def test_months_between() -> None:
    assert list(rs.months_between(date(2025, 11, 20), date(2026, 1, 3))) == [
        "202511",
        "202512",
        "202601",
    ]


def test_values_dated_after_the_load_time_are_skipped() -> None:
    early = 1_764_806_400 * 10**9  # 2025-12-04 00:00 UTC
    rows = rs.parse_treasury_par(
        (SAMPLES / "treasury/par_yield_curve_2025-12.xml").read_bytes(), early
    )
    assert rows and max(r.obs_date for r in rows) == date(2025, 12, 4)
