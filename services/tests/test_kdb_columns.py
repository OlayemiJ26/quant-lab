import contextlib
import os
import re
from pathlib import Path

os.environ.setdefault("PYKX_UNLICENSED", "true")

from datetime import date

import pykx as kx

from qcore.data import Bar, BarInterval, DailyObservation, Quote, Side, Trade, Venue
from qlab_services.bus.topics import DAILY
from qlab_services.kdb_handler.batcher import KdbBatcher
from qlab_services.kdb_handler.columns import TOPIC_TABLE, columns_for, q_vectors, to_q

T0 = 1_766_313_000_123_456_789
TRADE = Trade(Venue.BINANCE, "BTCUSDT", 7, 96_412.5, 0.25, Side.SELL, T0, T0 + 1_000)
QUOTE = Quote(Venue.BINANCE, "BTCUSDT", 9, 100.0, 1.0, 100.5, 2.0, None, T0)
BAR = Bar(
    Venue.BINANCE,
    "BTCUSDT",
    BarInterval.M1,
    1_766_313_000 * 10**9,
    100.0,
    102.0,
    100.0,
    101.0,
    4.0,
    405.0,
    3,
)

# Column order must match infra/kdb/q/schema.q exactly.
Q_SCHEMA = {
    "trade": ["time", "sym", "venue", "tradeId", "price", "qty", "side", "ingestTime"],
    "quote": ["time", "sym", "venue", "updateId", "bid", "bidSize", "ask", "askSize", "exchTime"],
    "bar1m": [
        "sym",
        "venue",
        "time",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "quoteVolume",
        "trades",
    ],
    "daily": ["series", "obsDate", "published", "val", "source"],
}


def test_column_order_matches_q_schema() -> None:
    assert list(columns_for("trade", [TRADE])) == Q_SCHEMA["trade"]
    assert list(columns_for("quote", [QUOTE])) == Q_SCHEMA["quote"]
    assert list(columns_for("bar1m", [BAR])) == Q_SCHEMA["bar1m"]


def test_q_schema_file_declares_the_same_columns() -> None:
    import re
    from pathlib import Path

    text = Path(__file__).parents[2].joinpath("infra/kdb/q/schema.q").read_text()
    for table, src in (
        ("trade", "trade"),
        ("quote", "quote"),
        ("bar1m", "bar1s"),
        ("daily", "daily"),
    ):
        block = text.split(f"{src}:(")[1].split("$());")[0] + "$()"  # up to the last column
        assert re.findall(r"(\w+):`\w+\$\(\)", block) == Q_SCHEMA[table]


def test_q_types_symbols_longs_floats_timestamps() -> None:
    q = q_vectors(columns_for("trade", [TRADE]))
    assert isinstance(q["sym"], kx.SymbolVector)
    assert isinstance(q["tradeId"], kx.LongVector)
    assert isinstance(q["price"], kx.FloatVector)
    assert isinstance(q["time"], kx.LongVector)  # cast to timestamp inside q
    assert q["time"].py() == [T0 - 946_684_800_000_000_000]  # ns since 2000
    assert isinstance(to_q(columns_for("trade", [TRADE])), kx.Dictionary)


def test_daily_dates_are_days_since_2000() -> None:
    from datetime import date

    from qcore.data import DailyObservation

    cols = columns_for("daily", [DailyObservation("SOFR", date(2025, 12, 1), 3.66, "fred", T0)])
    assert list(cols) == Q_SCHEMA["daily"]
    assert int(cols["obsDate"][0]) == (date(2025, 12, 1) - date(2000, 1, 1)).days


def test_missing_exchange_time_becomes_q_null() -> None:
    q = q_vectors(columns_for("quote", [QUOTE]))
    assert q["exchTime"].py(raw=True) == [-(2**63)]  # q's null long: "p"$ makes it 0Np


def test_batcher_sends_per_table_and_releases_handles_only_after_success() -> None:
    sent: list[tuple[str, int]] = []
    now = [0.0]
    b = KdbBatcher(
        lambda table, cols: sent.append((table, len(cols["sym"]))),
        max_rows=3,
        max_age_s=0.1,
        clock=lambda: now[0],
    )
    b.add("md.trades.v1", TRADE, "m1")
    b.add("md.quotes.v1", QUOTE, "m2")
    assert not b.due()
    now[0] = 0.2
    assert b.due()
    assert b.flush() == ["m1", "m2"]
    assert sorted(sent) == [("quote", 1), ("trade", 1)]
    assert b.size == 0 and b.rows_sent["trade"] == 1


def test_failed_send_keeps_the_batch_for_retry() -> None:
    calls = [0]

    def flaky(table: str, cols: dict) -> None:
        calls[0] += 1
        if calls[0] == 1:
            raise ConnectionError("rdb down")

    b = KdbBatcher(flaky, max_rows=1)
    b.add("md.trades.v1", TRADE, "m1")
    with contextlib.suppress(ConnectionError):
        b.flush()
    assert b.size == 1  # nothing lost
    assert b.flush() == ["m1"]


def test_every_kdb_table_has_a_topic_feeding_it() -> None:
    """The handler subscribes to TOPIC_TABLE's topics, so a table missing here never fills.
    (The daily table was, until the first server run showed empty rates.)"""
    schema = (Path(__file__).parents[2] / "infra/kdb/q/schema.q").read_text()
    declared = re.search(r"^\.qlab\.tables:`(.*);$", schema, re.M)
    assert declared is not None
    assert sorted(TOPIC_TABLE.values()) == sorted(declared.group(1).split("`"))


def test_batcher_routes_daily_records_to_the_daily_table() -> None:
    sent: list[tuple[str, int]] = []
    batcher = KdbBatcher(lambda table, cols: sent.append((table, len(next(iter(cols.values()))))))
    obs = DailyObservation("SONIA", date(2025, 12, 19), 3.97, "boe", 1_766_404_800 * 10**9)
    batcher.add(DAILY.name, obs, "handle")
    assert batcher.flush() == ["handle"]
    assert sent == [("daily", 1)]
