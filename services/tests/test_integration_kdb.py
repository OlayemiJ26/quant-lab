"""Against a real KDB-X RDB and HDB (infra/kdb/q): insert, upsert, end of day, reload.

Runs only when KDB_HOST_TEST is set; CI starts both q processes when the repository has the
KDB_LICENSE_B64 secret.
"""

import os

os.environ.setdefault("PYKX_UNLICENSED", "true")

from datetime import date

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
from qlab_services.kdb_handler.columns import columns_for
from qlab_services.kdb_handler.service import KdbConnection

HOST = os.environ.get("KDB_HOST_TEST")
pytestmark = pytest.mark.skipif(not HOST, reason="needs a KDB-X RDB (KDB_HOST_TEST)")

S = 10**9
T0 = 1_766_313_000 * S  # 2025-12-21 10:30:00 UTC: a past day, so end of day can save it


def test_rdb_insert_upsert_eod_and_hdb_reload() -> None:
    assert HOST
    rdb = KdbConnection(HOST, int(os.environ.get("KDB_PORT_TEST", "5010")))
    trades = [
        Trade(Venue.BINANCE, "BTCUSDT", i, 100.0 + i, 1.0, Side.BUY, T0 + i * S, T0 + i * S)
        for i in range(3)
    ]
    quotes = [Quote(Venue.BINANCE, "BTCUSDT", 1, 99.0, 1.0, 100.0, 2.0, None, T0)]
    bar = Bar(
        Venue.BINANCE, "BTCUSDT", BarInterval.M1, T0, 100.0, 102.0, 100.0, 102.0, 3.0, 303.0, 3
    )
    rdb.send("trade", columns_for("trade", trades))
    rdb.send("trade", columns_for("trade", trades[:1]))  # a redelivered row
    rdb.send("quote", columns_for("quote", quotes))
    rdb.send("bar1m", columns_for("bar1m", [bar]))
    rdb.send("bar1m", columns_for("bar1m", [bar]))  # the same bar again: upsert keeps one
    first = DailyObservation("SOFR", date(2025, 12, 19), 3.66, "fred", T0)
    revised = DailyObservation("SOFR", date(2025, 12, 19), 3.65, "fred", T0 + 3600 * S)
    rdb.send("daily", columns_for("daily", [first, revised, first]))  # both prints kept, once
    note = BondPrice(
        "91282CMM0",
        date(2025, 12, 19),
        SecurityType.NOTE,
        4.25,
        date(2034, 11, 15),
        None,
        99.5,
        99.6,
        "fedinvest",
        T0,
    )
    rdb.send("bondPrice", columns_for("bondPrice", [note, note]))  # redelivered: kept once

    with kx.SyncQConnection(HOST, int(os.environ.get("KDB_PORT_TEST", "5010"))) as q:
        assert q("count trade").py() == 4
        assert q("count bar1m").py() == 1
        assert q("exec first price from trade where tradeId=2").py() == 102.0
        assert q("null exec first exchTime from quote").py() is True
        assert q("exec val from daily where series=`SOFR").py() == [3.66, 3.65]
        assert q("exec first obsDate from daily").py() == date(2025, 12, 19)
        assert q("count bondPrice").py() == 1
        assert q("exec first maturity from bondPrice").py() == date(2034, 11, 15)
        assert q("null exec first buy from bondPrice").py() is True
        assert q("exec first secType from bondPrice").py() == "note"
        saved = q(".qlab.eod 2025.12.21").py()
        assert saved == {
            "trade": 3,
            "quote": 1,
            "bar1s": 0,
            "bar1m": 1,
            "daily": 2,
            "bondPrice": 1,
        }
        assert q("count trade").py() == 0  # the day left memory

    with kx.SyncQConnection(HOST, int(os.environ.get("KDB_HDB_PORT_TEST", "5012"))) as h:
        assert h("count select from trade where date=2025.12.21").py() == 3
        # exec with an aggregate is not implemented on date-partitioned tables: use select
        assert h("(select v:sum volume from bar1m where date=2025.12.21)`v").py() == [3.0]
        assert h("count select from daily where date=2025.12.21").py() == 2
        assert h("(select e:first eod from bondPrice where date=2025.12.21)`e").py() == [99.6]
    rdb.close()
