"""The API's kdb reader against a real RDB and HDB: the same answers before and after a day
moves from memory to disk. Runs after test_integration_kdb.py, only with KDB_HOST_TEST."""

import os

os.environ.setdefault("PYKX_UNLICENSED", "true")

from datetime import UTC, date, datetime, timedelta

import pykx as kx
import pytest

from qcore.data import (
    Bar,
    BarInterval,
    BondPrice,
    DailyObservation,
    Quote,
    SecurityType,
    Side,
    Trade,
    Venue,
)
from qlab_services.api.store import KdbStore
from qlab_services.kdb_handler.columns import columns_for
from qlab_services.kdb_handler.service import KdbConnection, replay_from_midnight_s

HOST = os.environ.get("KDB_HOST_TEST")
pytestmark = pytest.mark.skipif(not HOST, reason="needs a KDB-X RDB (KDB_HOST_TEST)")

S = 10**9
MIN, HOUR = 60 * S, 3600 * S
T1 = 1_766_221_200 * S  # 2025-12-20 09:00 UTC


def bar(sym: str, start: int, close: float) -> Bar:
    return Bar(
        Venue.BINANCE,
        sym,
        BarInterval.M1,
        start,
        close,
        close + 1,
        close - 1,
        close,
        2.0,
        2.0 * close,
        4,
    )


def test_kdb_store_reads_rdb_then_hdb() -> None:
    assert HOST
    rdb_port = int(os.environ.get("KDB_PORT_TEST", "5010"))
    feed = KdbConnection(HOST, rdb_port)
    bars = [
        bar("BTCUSDT", T1, 10.0),
        bar("BTCUSDT", T1 + 59 * MIN, 11.0),
        bar("BTCUSDT", T1 + 60 * MIN, 12.0),
        bar("ETHUSDT", T1, 5.0),
    ]
    feed.send("bar1m", columns_for("bar1m", bars))
    obs = [
        DailyObservation("SONIA", date(2025, 12, 19), 3.97, "boe", T1),
        DailyObservation("SONIA", date(2025, 12, 19), 3.96, "boe", T1 + HOUR),
    ]
    feed.send("daily", columns_for("daily", obs))
    # Two prints of one note: the later one (a revision) and the earlier one both stay.
    bonds = [
        BondPrice("91282CLW9", date(2025, 12, 19), SecurityType.NOTE, 4.25, date(2034, 11, 15),
                  99.5, 99.52, 99.51, "fedinvest", T1),
        BondPrice("91282CLW9", date(2025, 12, 19), SecurityType.NOTE, 4.25, date(2034, 11, 15),
                  None, 99.55, 99.6, "fedinvest", T1 + HOUR),
    ]  # fmt: skip
    feed.send("bondPrice", columns_for("bondPrice", bonds))
    feed.send(
        "trade",
        columns_for("trade", [Trade(Venue.BINANCE, "BTCUSDT", 99, 10.0, 1.0, Side.BUY, T1, T1)]),
    )

    store = KdbStore((HOST, rdb_port), (HOST, int(os.environ.get("KDB_HDB_PORT_TEST", "5012"))))

    def check() -> None:
        got = store.bars(Venue.BINANCE, ["BTCUSDT"], BarInterval.M1, T1, T1 + 2 * HOUR)
        assert [(b.start_ns, b.close, b.high, b.trade_count) for b in got] == [
            (T1, 10.0, 11.0, 4),
            (T1 + 59 * MIN, 11.0, 12.0, 4),
            (T1 + 60 * MIN, 12.0, 13.0, 4),
        ]
        assert store.bars(Venue.BINANCE, ["BTCUSDT"], BarInterval.M1, T1, T1 + MIN)[0] == bars[0]
        assert store.hourly_closes(Venue.BINANCE, ["BTCUSDT", "ETHUSDT"], T1, T1 + 2 * HOUR) == {
            "BTCUSDT": [(T1 + HOUR, 11.0), (T1 + 2 * HOUR, 12.0)],
            "ETHUSDT": [(T1 + HOUR, 5.0)],
        }
        every = store.daily(["SONIA"], date(2025, 12, 1), date(2025, 12, 31), None)
        assert every == obs
        assert store.daily(["SONIA"], date(2025, 12, 1), date(2025, 12, 31), T1) == obs[:1]

        # The Rates page's bond query: everything, then only what was known at T1.
        # (the other kdb test saves a different note into the same HDB, so keep to this one)
        def ours(rows: list[BondPrice]) -> list[BondPrice]:
            return [b for b in rows if b.cusip == "91282CLW9"]

        assert ours(store.bonds(date(2025, 12, 1), date(2025, 12, 31), None)) == bonds
        assert ours(store.bonds(date(2025, 12, 1), date(2025, 12, 31), T1)) == bonds[:1]
        assert ours(store.bonds(date(2025, 12, 20), date(2025, 12, 31), None)) == []

    # The latest BTC quote has no exchange time, like every real Binance quote.
    quotes = [
        Quote(Venue.BINANCE, "BTCUSDT", 1, 10.0, 1.0, 10.2, 1.0, T1, T1),
        Quote(Venue.BINANCE, "BTCUSDT", 2, 10.1, 1.0, 10.3, 1.0, None, T1 + S),
        Quote(Venue.BINANCE, "ETHUSDT", 5, 5.0, 1.0, 5.1, 1.0, T1, T1),
    ]
    feed.send("quote", columns_for("quote", quotes[:1]))
    feed.send("quote", columns_for("quote", quotes[1:]))
    latest = {q.symbol: q for q in store.latest_quotes(Venue.BINANCE, ["BTCUSDT", "ETHUSDT"])}
    assert latest == {"BTCUSDT": quotes[1], "ETHUSDT": quotes[2]}

    check()  # all in the RDB
    stats = store.stats()
    assert isinstance(stats["started"], int) and stats["started"] > 0
    # The handler's reload check reads these: table names to counts, from the real RDB.
    assert set(stats["rows"]) == {"trade", "quote", "bar1s", "bar1m", "daily", "bondPrice"}
    handler_view = KdbConnection(HOST, rdb_port).stats(connect=True)
    assert handler_view["rows"]["bar1m"] == 4
    assert replay_from_midnight_s(handler_view, datetime.now(UTC)) is None  # not empty
    assert stats["latency"]["count"] >= 1 and stats["latency"]["p95"] > 0
    assert stats["memCap"] == 16 * 1024**3

    with kx.SyncQConnection(HOST, rdb_port) as q:
        saved = q(".qlab.eod 2025.12.20").py()
        assert saved["bar1m"] == 4 and saved["daily"] == 2 and saved["bondPrice"] == 2
        assert q("count bar1m").py() == 0
    check()  # now all in the HDB

    with kx.SyncQConnection(HOST, rdb_port) as q:
        # End of day moves one day at a time, so a day the RDB fell behind on is not skipped.
        assert q(".qlab.today:2026.12.20; .qlab.eod 2026.12.20; .qlab.today").py() == date(
            2026, 12, 21
        )
        # A failing end of day is caught, logged and scheduled for a retry.
        q(".qlab.today:.z.d-1; .qlab.eodRetryAt:0Np; saved:.qlab.eod; .qlab.eod:{'boom}")
        q(".qlab.tryEod[]")
        assert q("not null .qlab.eodRetryAt").py() is True
        assert q(".qlab.today").py() == date.today() - timedelta(days=1)
        q(".qlab.eod:saved; .qlab.eodRetryAt:0Np; .qlab.today:.z.d")
    store.close()


def test_backfill_writes_a_lost_day_from_the_archive(tmp_path) -> None:
    """A day missing from kdb, rebuilt from archived Parquet, reads back like any other."""
    import pyarrow.fs as pafs
    import pyarrow.parquet as pq

    from qlab_services.archiver.layout import DATASET, file_name, partition_dir, to_table
    from qlab_services.backfill import backfill_day
    from qlab_services.bus.topics import BARS_1M

    assert HOST
    t0 = 1_765_789_200 * S  # 2025-12-15 09:00 UTC, a day no other test writes
    day = date(2025, 12, 15)
    eth = [bar("ETHUSDT", t0, 5.0)]
    btc = [bar("BTCUSDT", t0, 10.0), bar("BTCUSDT", t0 + MIN, 11.0)]
    redelivered = [bar("BTCUSDT", t0 + MIN, 11.0)]  # Kafka sent this bar twice
    for i, rows in enumerate([eth, btc, redelivered]):
        d = tmp_path / partition_dir(DATASET[BARS_1M.name], rows[0])
        d.mkdir(parents=True, exist_ok=True)
        pq.write_table(to_table("bars", rows), d / file_name(0, i))

    rdb = kx.SyncQConnection(HOST, int(os.environ.get("KDB_PORT_TEST", "5010")))
    hdb_port = int(os.environ.get("KDB_HDB_PORT_TEST", "5012"))
    hdb = kx.SyncQConnection(HOST, hdb_port)
    fs = pafs.LocalFileSystem()
    assert backfill_day(fs, str(tmp_path), rdb, hdb, day, "bar1m", force=False) == 3
    hdb(".qlab.reload[]")
    assert day in hdb("date").py()
    assert backfill_day(fs, str(tmp_path), rdb, hdb, day, "bar1m", force=False) == 0  # skipped

    store = KdbStore((HOST, int(os.environ.get("KDB_PORT_TEST", "5010"))), (HOST, hdb_port))
    got = store.bars(Venue.BINANCE, ["BTCUSDT", "ETHUSDT"], BarInterval.M1, t0, t0 + HOUR)
    assert sorted(got, key=lambda b: (b.symbol, b.start_ns)) == btc + eth
