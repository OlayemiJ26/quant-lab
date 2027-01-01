"""Where each record goes in the Parquet archive, and the Arrow schema of each dataset.

    <dataset>/venue=<venue>/symbol=<symbol>/date=<YYYY-MM-DD>/hour=<HH>/part-<p>-<offset>.parquet

Raw streams (trades, quotes) are filed by the time we received them, so reading an hour back
replays it in arrival order; bars are filed by their start time. Daily series go to
``daily/source=<source>/series=<id>/year=<YYYY>/``, bond prices to
``bonds/source=<source>/year=<YYYY>/`` (hundreds of CUSIPs a day, so not one folder each), and
company facts to ``facts/source=<source>/ticker=<ticker>/``.
The file name carries the
Kafka partition and first offset, so rewriting after a crash overwrites the same file.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pyarrow as pa

from qcore.data import Bar, BondPrice, CompanyFact, DailyObservation, Quote, Trade
from qlab_services.bus.topics import BARS_1M, BARS_1S, BONDS, DAILY, FACTS, QUOTES, TRADES

DATASET = {
    TRADES.name: "trades",
    QUOTES.name: "quotes",
    BARS_1S.name: "bars_1s",
    BARS_1M.name: "bars_1m",
    DAILY.name: "daily",
    BONDS.name: "bonds",
    FACTS.name: "facts",
}

TS = pa.timestamp("ns", tz="UTC")
TEXT = pa.dictionary(pa.int32(), pa.string())

SCHEMAS = {
    "trades": pa.schema(
        [
            ("exchange_time", TS),
            ("ingest_time", TS),
            ("venue", TEXT),
            ("symbol", TEXT),
            ("trade_id", pa.int64()),
            ("price", pa.float64()),
            ("quantity", pa.float64()),
            ("side", TEXT),
        ]
    ),
    "quotes": pa.schema(
        [
            ("ingest_time", TS),
            ("exchange_time", TS),
            ("venue", TEXT),
            ("symbol", TEXT),
            ("update_id", pa.int64()),
            ("bid_price", pa.float64()),
            ("bid_size", pa.float64()),
            ("ask_price", pa.float64()),
            ("ask_size", pa.float64()),
        ]
    ),
    "bars": pa.schema(
        [
            ("start_time", TS),
            ("venue", TEXT),
            ("symbol", TEXT),
            ("interval_s", pa.int32()),
            ("open", pa.float64()),
            ("high", pa.float64()),
            ("low", pa.float64()),
            ("close", pa.float64()),
            ("volume", pa.float64()),
            ("quote_volume", pa.float64()),
            ("trade_count", pa.int64()),
        ]
    ),
    "daily": pa.schema(
        [
            ("series_id", TEXT),
            ("obs_date", pa.date32()),
            ("value", pa.float64()),
            ("source", TEXT),
            ("published_time", TS),
        ]
    ),
    "bonds": pa.schema(
        [
            ("cusip", pa.string()),
            ("obs_date", pa.date32()),
            ("security_type", TEXT),
            ("coupon", pa.float64()),
            ("maturity", pa.date32()),
            ("buy", pa.float64()),
            ("sell", pa.float64()),
            ("end_of_day", pa.float64()),
            ("source", TEXT),
            ("published_time", TS),
        ]
    ),
    "facts": pa.schema(
        [
            ("cik", pa.string()),
            ("ticker", pa.string()),
            ("concept", TEXT),
            ("tag", TEXT),
            ("start", pa.date32()),
            ("end", pa.date32()),
            ("value", pa.float64()),
            ("unit", TEXT),
            ("form", TEXT),
            ("filed", pa.date32()),
            ("accession", pa.string()),
            ("source", TEXT),
            ("published_time", TS),
        ]
    ),
}

Archivable = Trade | Quote | Bar | DailyObservation | BondPrice | CompanyFact


def file_time_ns(record: Archivable) -> int:
    if isinstance(record, DailyObservation | BondPrice | CompanyFact):
        return record.published_ts_ns
    return record.start_ns if isinstance(record, Bar) else record.ingest_ts_ns


def partition_dir(dataset: str, record: Archivable) -> str:
    if isinstance(record, BondPrice):
        return f"{dataset}/source={record.source}/year={record.obs_date.year}"
    if isinstance(record, CompanyFact):
        return f"{dataset}/source={record.source}/ticker={record.ticker}"
    if isinstance(record, DailyObservation):
        return (
            f"{dataset}/source={record.source}/series={record.series_id}"
            f"/year={record.obs_date.year}"
        )
    t = datetime.fromtimestamp(file_time_ns(record) / 1e9, tz=UTC)
    return (
        f"{dataset}/venue={record.venue.value}/symbol={record.symbol}/date={t:%Y-%m-%d}/hour={t:%H}"
    )


def file_name(kafka_partition: int, first_offset: int) -> str:
    return f"part-{kafka_partition:02d}-{first_offset:020d}.parquet"


def to_table(dataset: str, rows: Sequence[Any]) -> pa.Table:
    if dataset == "trades":
        cols: dict[str, list[Any]] = {
            "exchange_time": [r.exchange_ts_ns for r in rows],
            "ingest_time": [r.ingest_ts_ns for r in rows],
            "venue": [r.venue.value for r in rows],
            "symbol": [r.symbol for r in rows],
            "trade_id": [r.trade_id for r in rows],
            "price": [r.price for r in rows],
            "quantity": [r.quantity for r in rows],
            "side": [r.side.value for r in rows],
        }
        schema = SCHEMAS["trades"]
    elif dataset == "quotes":
        cols = {
            "ingest_time": [r.ingest_ts_ns for r in rows],
            "exchange_time": [r.exchange_ts_ns for r in rows],
            "venue": [r.venue.value for r in rows],
            "symbol": [r.symbol for r in rows],
            "update_id": [r.update_id for r in rows],
            "bid_price": [r.bid_price for r in rows],
            "bid_size": [r.bid_size for r in rows],
            "ask_price": [r.ask_price for r in rows],
            "ask_size": [r.ask_size for r in rows],
        }
        schema = SCHEMAS["quotes"]
    elif dataset == "daily":
        cols = {
            "series_id": [r.series_id for r in rows],
            "obs_date": [r.obs_date for r in rows],
            "value": [r.value for r in rows],
            "source": [r.source for r in rows],
            "published_time": [r.published_ts_ns for r in rows],
        }
        schema = SCHEMAS["daily"]
    elif dataset == "bonds":
        cols = {
            "cusip": [r.cusip for r in rows],
            "obs_date": [r.obs_date for r in rows],
            "security_type": [r.security_type.value for r in rows],
            "coupon": [r.coupon for r in rows],
            "maturity": [r.maturity for r in rows],
            "buy": [r.buy for r in rows],
            "sell": [r.sell for r in rows],
            "end_of_day": [r.end_of_day for r in rows],
            "source": [r.source for r in rows],
            "published_time": [r.published_ts_ns for r in rows],
        }
        schema = SCHEMAS["bonds"]
    elif dataset == "facts":
        cols = {
            "cik": [r.cik for r in rows],
            "ticker": [r.ticker for r in rows],
            "concept": [r.concept for r in rows],
            "tag": [r.tag for r in rows],
            "start": [r.start for r in rows],
            "end": [r.end for r in rows],
            "value": [r.value for r in rows],
            "unit": [r.unit for r in rows],
            "form": [r.form for r in rows],
            "filed": [r.filed for r in rows],
            "accession": [r.accession for r in rows],
            "source": [r.source for r in rows],
            "published_time": [r.published_ts_ns for r in rows],
        }
        schema = SCHEMAS["facts"]
    else:
        cols = {
            "start_time": [r.start_ns for r in rows],
            "venue": [r.venue.value for r in rows],
            "symbol": [r.symbol for r in rows],
            "interval_s": [int(r.interval) // 1_000_000_000 for r in rows],
            "open": [r.open for r in rows],
            "high": [r.high for r in rows],
            "low": [r.low for r in rows],
            "close": [r.close for r in rows],
            "volume": [r.volume for r in rows],
            "quote_volume": [r.quote_volume for r in rows],
            "trade_count": [r.trade_count for r in rows],
        }
        schema = SCHEMAS["bars"]
    return pa.Table.from_pydict(cols, schema=schema)
