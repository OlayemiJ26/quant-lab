"""Turn batches of records into the column dicts the q tables expect.

Column names and order match infra/kdb/q/schema.q exactly; q's ``insert`` relies on it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

from qcore.data import Bar, Quote, Trade
from qlab_services.bus.topics import BARS_1M, BARS_1S, QUOTES, TRADES

TOPIC_TABLE = {
    TRADES.name: "trade",
    QUOTES.name: "quote",
    BARS_1S.name: "bar1s",
    BARS_1M.name: "bar1m",
}

NULL_NS = np.iinfo(np.int64).min  # becomes q's null timestamp (0Np)


def _times(values: Sequence[int | None]) -> np.ndarray:
    return np.array([NULL_NS if v is None else v for v in values], dtype="int64").view(
        "datetime64[ns]"
    )


def _f(values: Sequence[float]) -> np.ndarray:
    return np.array(values, dtype="float64")


def _j(values: Sequence[int]) -> np.ndarray:
    return np.array(values, dtype="int64")


def trade_columns(rows: Sequence[Trade]) -> dict[str, Any]:
    return {
        "time": _times([r.exchange_ts_ns for r in rows]),
        "sym": [r.symbol for r in rows],
        "venue": [r.venue.value for r in rows],
        "tradeId": _j([r.trade_id for r in rows]),
        "price": _f([r.price for r in rows]),
        "qty": _f([r.quantity for r in rows]),
        "side": [r.side.value for r in rows],
        "ingestTime": _times([r.ingest_ts_ns for r in rows]),
    }


def quote_columns(rows: Sequence[Quote]) -> dict[str, Any]:
    return {
        "time": _times([r.ingest_ts_ns for r in rows]),
        "sym": [r.symbol for r in rows],
        "venue": [r.venue.value for r in rows],
        "updateId": _j([r.update_id for r in rows]),
        "bid": _f([r.bid_price for r in rows]),
        "bidSize": _f([r.bid_size for r in rows]),
        "ask": _f([r.ask_price for r in rows]),
        "askSize": _f([r.ask_size for r in rows]),
        "exchTime": _times([r.exchange_ts_ns for r in rows]),
    }


def bar_columns(rows: Sequence[Bar]) -> dict[str, Any]:
    return {
        "sym": [r.symbol for r in rows],
        "venue": [r.venue.value for r in rows],
        "time": _times([r.start_ns for r in rows]),
        "open": _f([r.open for r in rows]),
        "high": _f([r.high for r in rows]),
        "low": _f([r.low for r in rows]),
        "close": _f([r.close for r in rows]),
        "volume": _f([r.volume for r in rows]),
        "quoteVolume": _f([r.quote_volume for r in rows]),
        "trades": _j([r.trade_count for r in rows]),
    }


SYMBOL_COLUMNS = {"sym", "venue", "side"}


def columns_for(table: str, rows: Sequence[Any]) -> dict[str, Any]:
    if table == "trade":
        return trade_columns(rows)
    if table == "quote":
        return quote_columns(rows)
    return bar_columns(rows)


def q_vectors(columns: dict[str, Any]) -> dict[str, Any]:
    """Each column as a typed q vector: symbols for text, long, float or timestamp otherwise."""
    import pykx as kx

    return {
        name: kx.SymbolVector(values) if name in SYMBOL_COLUMNS else kx.toq(values)
        for name, values in columns.items()
    }


def to_q(columns: dict[str, Any]) -> Any:
    """The q dictionary sent to ``.qlab.upd``."""
    import pykx as kx

    return kx.toq(q_vectors(columns))
