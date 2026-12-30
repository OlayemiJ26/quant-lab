"""The rates load step end to end on saved responses, and the bond record's round trips."""

import dataclasses
import io
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import boe_synthetic

from qcore.data import BondPrice, SecurityType
from qlab_services.archiver.layout import DATASET, partition_dir, to_table
from qlab_services.bus import schemas
from qlab_services.bus.topics import BONDS
from qlab_services.kdb_handler.columns import TOPIC_TABLE, columns_for
from qlab_services.loaders import rates_sources as rs
from qlab_services.loaders.service import load_rates_once, recent_business_days
from qlab_services.loaders.tracker import ChangeTracker

S = Path(__file__).resolve().parents[2] / "data" / "samples"
NOW = datetime(2025, 12, 5, 22, 0, tzinfo=UTC)


def boe_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("OIS daily data current month.xlsx", boe_synthetic.workbook())
    return buf.getvalue()


class SampleSession:
    """Answers each source's URL with its saved response; FedInvest via its three steps."""

    def __init__(self, broken: str = "") -> None:
        self.broken = broken

    def get(self, url, headers=None):
        if self.broken and self.broken in url:
            raise OSError("down")
        if "treasury.gov" in url and "xml" in url:
            return (S / "treasury/par_yield_curve_2025-12.xml").read_bytes()
        if "SV_C_YM.BETA0" in url:
            return (S / "ecb/yc_svensson_aaa_2025-12-01_05.csv").read_bytes()
        if "SV_C_YM.SR_" in url:
            return (S / "ecb/yc_spot_aaa_2025-12-01_05.csv").read_bytes()
        if "/EST/" in url:
            return (S / "ecb/estr_2025-12-01_05.csv").read_bytes()
        if "newyorkfed" in url:
            return (S / "nyfed/sofr_2025-12-01_05.json").read_bytes()
        if "bankofengland" in url:
            return boe_zip()
        if url == rs.FEDINVEST_FORM:
            return b'<input type="hidden" name="_csrf" value="t" />'
        raise AssertionError(url)

    def post(self, url, data, headers=None):
        if url == rs.FEDINVEST_FORM:
            if data["priceDate"] != "2025-12-01":
                return b"<p>no prices</p>"
            return b'securityPriceDetail <input name="_csrf" value="t2" />'
        return (S / "fedinvest/prices_2025-12-01.head.csv").read_bytes()


def test_every_source_loads_and_bonds_skip_unpriced_days() -> None:
    daily, bonds, errors = load_rates_once(SampleSession(), NOW, lookback_days=10, bond_days=5)
    assert errors == {}
    series = {o.series_id.split(".")[0] for o in daily}
    assert {"UST", "EURAAA", "ESTR", "SOFR"} <= series
    assert bonds and {b.obs_date for b in bonds} == {date(2025, 12, 1)}  # other days: no prices
    # BoE's sample is for December 2026, outside this window, so none are kept.
    assert not any(o.series_id.startswith("SONIA") for o in daily)


def test_one_source_down_does_not_stop_the_rest() -> None:
    daily, _, errors = load_rates_once(SampleSession(broken="newyorkfed"), NOW)
    assert set(errors) == {"nyfed"} and any(o.series_id.startswith("UST") for o in daily)


def test_recent_business_days_skip_weekends_and_us_holidays() -> None:
    assert recent_business_days(date(2025, 11, 30), 3) == [
        date(2025, 11, 25),
        date(2025, 11, 26),
        date(2025, 11, 28),  # Thanksgiving 27 Nov
    ]


BOND = BondPrice(
    "91282CMM0",
    date(2025, 12, 1),
    SecurityType.NOTE,
    4.25,
    date(2034, 11, 15),
    None,
    99.5,
    99.6,
    "fedinvest",
    int(NOW.timestamp() * 1e9),
)


def test_bond_record_round_trips_and_tracks_changes() -> None:
    assert schemas.bond_from_dict(schemas.bond_to_dict(BOND)) == BOND
    t = ChangeTracker()
    assert t.changed([BOND]) == [BOND] and t.changed([BOND]) == []
    revised = dataclasses.replace(
        BOND, buy=99.4, end_of_day=99.55, published_ts_ns=BOND.published_ts_ns + 1
    )
    assert t.changed([revised]) == [revised] and t.revisions == 1


def test_bond_storage_layouts() -> None:
    assert TOPIC_TABLE[BONDS.name] == "bondPrice"
    cols = columns_for("bondPrice", [BOND])
    assert list(cols) == [
        "cusip",
        "obsDate",
        "published",
        "secType",
        "coupon",
        "maturity",
        "buy",
        "sell",
        "eod",
        "source",
    ]
    assert partition_dir(DATASET[BONDS.name], BOND) == "bonds/source=fedinvest/year=2025"
    table = to_table("bonds", [BOND])
    assert table.column("end_of_day").to_pylist() == [99.6] and table.column("buy").to_pylist() == [
        None
    ]


def test_boe_archive_files_are_picked_by_their_year_range() -> None:
    from qlab_services.loaders import history

    class Zips:
        def get(self, url, headers=None):
            if url == rs.BOE_LATEST:
                return boe_zip()
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("OIS daily data_2016 to 2024.xlsx", b"not read")  # out of range
                z.writestr(
                    "OIS daily data_2025 to present.xlsx",
                    boe_synthetic.workbook(),
                )
            return buf.getvalue()

    rows = history.boe_history(Zips(), date(2026, 12, 1), date(2026, 12, 31))
    assert rows and all(r.obs_date.year == 2026 for r in rows)
