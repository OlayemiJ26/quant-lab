"""Turn batches of records into the column dicts the q tables expect.

Column names and order match infra/kdb/q/schema.q exactly; q's ``insert`` relies on it.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

import numpy as np

from qcore.data import Bar, BondPrice, DailyObservation, Quote, Trade
from qlab_services.bus.topics import BARS_1M, BARS_1S, BONDS, DAILY, QUOTES, TRADES

TOPIC_TABLE = {
    TRADES.name: "trade",
    QUOTES.name: "quote",
    BARS_1S.name: "bar1s",
    BARS_1M.name: "bar1m",
    DAILY.name: "daily",
    BONDS.name: "bondPrice",
}

# q timestamps count nanoseconds from 2000-01-01; ours count from 1970-01-01.
Q_EPOCH_OFFSET_NS = 946_684_800_000_000_000
Q_NULL = np.iinfo(np.int64).min  # q's null long; "p"$ turns it into the null timestamp 0Np
TIME_COLUMNS = {"time", "ingestTime", "exchTime", "published"}
Q_EPOCH_DATE = date(2000, 1, 1)


def _times(values: Sequence[int | None]) -> np.ndarray:
    """Raw q timestamp values (ns since 2000), with missing times as q's null.

    Sent as longs and cast with ``"p"$`` inside q, because converting through a timestamp
    type shifts the null marker as well, so q would no longer see it as null.
    """
    return np.array([Q_NULL if v is None else v - Q_EPOCH_OFFSET_NS for v in values], dtype="int64")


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


def daily_columns(rows: Sequence[DailyObservation]) -> dict[str, Any]:
    return {
        "series": [r.series_id for r in rows],
        "obsDate": np.array([(r.obs_date - Q_EPOCH_DATE).days for r in rows], dtype="int32"),
        "published": _times([r.published_ts_ns for r in rows]),
        "val": _f([r.value for r in rows]),
        "source": [r.source for r in rows],
    }


def bond_columns(rows: Sequence[BondPrice]) -> dict[str, Any]:
    nan = float("nan")
    return {
        "cusip": [r.cusip for r in rows],
        "obsDate": np.array([(r.obs_date - Q_EPOCH_DATE).days for r in rows], dtype="int32"),
        "published": _times([r.published_ts_ns for r in rows]),
        "secType": [r.security_type.value for r in rows],
        "coupon": _f([r.coupon for r in rows]),
        "maturity": np.array([(r.maturity - Q_EPOCH_DATE).days for r in rows], dtype="int32"),
        "buy": _f([nan if r.buy is None else r.buy for r in rows]),
        "sell": _f([r.sell for r in rows]),
        "eod": _f([r.end_of_day for r in rows]),
        "source": [r.source for r in rows],
    }


SYMBOL_COLUMNS = {"sym", "venue", "side", "series", "source", "cusip", "secType"}


def columns_for(table: str, rows: Sequence[Any]) -> dict[str, Any]:
    if table == "trade":
        return trade_columns(rows)
    if table == "quote":
        return quote_columns(rows)
    if table == "daily":
        return daily_columns(rows)
    if table == "bondPrice":
        return bond_columns(rows)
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
