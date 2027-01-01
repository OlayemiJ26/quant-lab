"""Phase 3 loaders on real samples (Treasury HQM, Apple's EDGAR facts) and on a Ken French
file built in the library's layout from made-up numbers (its files are copyrighted)."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from qcore.data import CompanyFact
from qcore.data.synthetic import CDS_TENORS, NAMES, synthetic_cds_quotes
from qlab_services.archiver.layout import partition_dir, to_table
from qlab_services.bus.schemas import fact_from_dict, fact_to_dict
from qlab_services.loaders import credit_equity_sources as ce
from qlab_services.loaders.service import load_credit_equity_once
from qlab_services.loaders.tracker import ChangeTracker

S = Path(__file__).resolve().parents[2] / "data" / "samples"
NOW_NS = int(datetime(2027, 1, 1, 12, tzinfo=UTC).timestamp()) * 10**9


def french_zip(header: str, rows: list[str]) -> bytes:
    text = "\n".join(
        [
            "This file was created by using the 202610 CRSP database.",
            "Made-up numbers in the Ken French layout, for tests.",
            "",
            header,
            *rows,
            "",
            "Copyright line",
        ]
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("F-F_test_daily.csv", text)
    return buf.getvalue()


FIVE = french_zip(
    ",Mkt-RF,SMB,HML,RMW,CMA,RF",
    [
        "20261029,    0.50,   -0.10,    0.20,    0.05,   -0.03,    0.02",
        "20261030,   -1.93,    0.38,    1.35,    2.26,    0.98,    0.02",
    ],
)
MOM = french_zip(",Mom", ["20261029,   0.30", "20261030,  -1.09"])


def test_hqm_real_file() -> None:
    rows = ce.parse_hqm((S / "treasury/hqm_spot_24_28.xls").read_bytes())
    got = {(o.series_id, o.obs_date): o for o in rows}
    nov = got[("HQM.SPOT.5Y", date(2026, 11, 30))]
    assert nov.value == 5.44  # Treasury's published 5-year spot, November 2026 average
    assert got[("HQM.SPOT.6M", date(2024, 1, 31))].value == 5.31
    assert ("HQM.SPOT.30Y", date(2026, 11, 30)) in got
    assert all(tenor_years(o.series_id) <= 30 for o in rows)  # the file runs to 100 years
    # Known from the 7th of the next month, 18:00 UTC, never on the month-end date itself.
    assert nov.published_ts_ns == int(datetime(2026, 12, 7, 18, tzinfo=UTC).timestamp()) * 10**9
    assert max(o.obs_date for o in rows) == date(2026, 11, 30)  # empty months are skipped


def tenor_years(sid: str) -> float:
    label = sid.rsplit(".", 1)[1]
    return int(label[:-1]) / (12 if label.endswith("M") else 1)


def test_french_layout() -> None:
    rows = ce.parse_french(FIVE, date(2026, 10, 30)) + ce.parse_french(MOM, date(2026, 10, 30))
    got = {o.series_id: o for o in rows}
    assert set(got) == {"FF.MKTRF", "FF.SMB", "FF.HML", "FF.RMW", "FF.CMA", "FF.RF", "FF.MOM"}
    assert got["FF.MKTRF"].value == -1.93 and got["FF.MOM"].value == -1.09  # percent, as published
    assert all(o.obs_date == date(2026, 10, 30) for o in rows)  # rows before `since` dropped
    # October rows are taken as known at the end of December (the library posts with a lag).
    assert (
        got["FF.HML"].published_ts_ns
        == int(datetime(2026, 12, 31, 18, tzinfo=UTC).timestamp()) * 10**9
    )
    live = ce.parse_french(FIVE, date(2026, 10, 1), loaded_ns=NOW_NS)
    assert all(o.published_ts_ns == NOW_NS for o in live)


def test_edgar_real_sample() -> None:
    facts = ce.parse_companyfacts(
        (S / "edgar/aapl_companyfacts_2025_26.json").read_bytes(), "AAPL", date(2025, 6, 1)
    )
    assert {f.concept for f in facts} == set(ce.CONCEPTS)
    q = [
        f for f in facts if f.concept == "Revenue" and f.months == 3 and f.end == date(2026, 6, 27)
    ]
    assert q and q[0].value == 109_417_000_000 and q[0].form == "10-Q"  # as filed on 31 July 2026
    fy = [
        f for f in facts if f.concept == "Revenue" and f.months == 12 and f.end == date(2026, 9, 26)
    ]
    assert fy[0].value == 478_834_000_000 and fy[0].filed == date(2026, 11, 3)
    assert all(
        f.published_ts_ns
        >= int(datetime(f.filed.year, f.filed.month, f.filed.day, tzinfo=UTC).timestamp()) * 10**9
        for f in facts
    )
    cash = [f for f in facts if f.concept == "Cash"]
    assert cash and all(f.start is None for f in cash)  # balances have no start


def test_edgar_takes_the_tag_with_the_latest_figures() -> None:
    def row(end: str, val: float) -> dict[str, object]:
        start = f"{int(end[:4]) - 1}{end[4:]}"
        return {
            "start": start,
            "end": end,
            "val": val,
            "accn": f"acc-{end}",
            "form": "10-K",
            "filed": f"{int(end[:4]) + 1}-02-15",
            "fy": 1,
            "fp": "FY",
        }

    doc = {
        "cik": 18230,
        "facts": {"us-gaap": {
            "NetIncomeLoss": {"units": {"USD": [row("2024-12-31", 1.0), row("2025-12-31", 2.0)]}},
            "ProfitLoss": {"units": {"USD": [row("2025-12-31", 2.5), row("2026-09-30", 3.0)]}},
        }},
    }  # fmt: skip
    facts = ce.parse_companyfacts(json.dumps(doc).encode(), "CAT", date(2024, 1, 1))
    assert {f.tag for f in facts} == {"ProfitLoss"}  # switched tags: the current one wins
    assert [f.value for f in facts] == [2.5, 3.0] and facts[0].cik == "0000018230"


def test_fact_travels_through_avro_archive_and_tracker() -> None:
    f = ce.parse_companyfacts(
        (S / "edgar/aapl_companyfacts_2025_26.json").read_bytes(), "AAPL", date(2025, 6, 1)
    )[0]
    assert fact_from_dict(fact_to_dict(f)) == f
    assert partition_dir("facts", f) == "facts/source=edgar/ticker=AAPL"
    t = to_table("facts", [f])
    assert t.num_rows == 1 and t.column("tag").to_pylist() == [f.tag]
    tracker = ChangeTracker()
    assert tracker.changed([f]) == [f] and tracker.changed([f]) == []


def test_fact_validation() -> None:
    with pytest.raises(ValueError, match="filed"):
        CompanyFact(
            "0000320193", "AAPL", "Revenue", "Revenues", date(2026, 1, 1), date(2026, 3, 31),
            1.0, "USD", "10-Q", date(2026, 3, 1), "a", "edgar", NOW_NS,
        )  # fmt: skip


class Session:
    """Serves the samples by address, like the real hosts."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def get(self, url: str, headers: dict[str, str] | None = None) -> bytes:
        self.asked.append(url)
        if "hqm_" in url:
            return (S / "treasury/hqm_spot_24_28.xls").read_bytes()
        if "Momentum" in url:
            return MOM
        if "ken.french" in url:
            return FIVE
        if "companyfacts" in url:
            if "320193" not in url:
                raise OSError("only Apple in the samples")
            return (S / "edgar/aapl_companyfacts_2025_26.json").read_bytes()
        raise AssertionError(url)


def test_live_step_runs_each_source_when_due(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ce, "COMPANIES", {"AAPL": "0000320193", "MSFT": "0000789019"})
    monkeypatch.setattr("qlab_services.loaders.service.time.sleep", lambda s: None)
    now = datetime(2026, 12, 20, 12, tzinfo=UTC)
    runs: dict[str, float] = {}
    s = Session()
    daily, facts, errors = load_credit_equity_once(s, now, runs)
    assert any(o.series_id == "HQM.SPOT.10Y" for o in daily)
    assert any(o.series_id == "FF.MOM" for o in daily)
    assert facts and {f.ticker for f in facts} == {"AAPL"}
    assert "edgar" in errors and "MSFT" not in str(facts)  # one company down is reported
    assert "hqm_24_28" in s.asked[0]
    again = Session()
    daily2, _, _ = load_credit_equity_once(again, now, runs)
    assert not any("hqm_" in u or "ken.french" in u for u in again.asked)  # not due yet
    assert daily2 == []


def test_synthetic_cds_quotes_are_labelled_deterministic_and_ordered() -> None:
    hg = {1.0: 32.0, 2.0: 47.0, 3.0: 56.0, 5.0: 66.0, 7.0: 75.0, 10.0: 91.0}
    a = synthetic_cds_quotes(date(2026, 11, 30), hg)
    assert a == synthetic_cds_quotes(date(2026, 11, 30), hg)
    assert len(a) == len(NAMES) * len(CDS_TENORS) and all(q.synthetic for q in a)
    five = {q.code: q.spread_bp for q in a if q.tenor == 5.0}
    assert five["SYN-AA1"] < five["SYN-BBB1"] < five["SYN-BB1"] < five["SYN-B1"]
    b1 = [q.spread_bp for q in a if q.code == "SYN-B1"]
    aa = [q.spread_bp for q in a if q.code == "SYN-AA1"]
    assert b1[-1] / b1[0] < aa[-1] / aa[0]  # lower ratings have flatter curves
    assert synthetic_cds_quotes(date(2026, 12, 1), hg) != a  # a small daily wobble
    with pytest.raises(ValueError):
        synthetic_cds_quotes(date(2026, 11, 30), {})
