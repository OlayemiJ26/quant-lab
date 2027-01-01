"""Avro schemas for every topic, and conversion between records and Avro dicts.

Schemas are versioned in the topic name (``.v1``). Within a version, changes must stay
backward compatible: new fields need defaults (ADR 0005).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from qcore.data import (
    Bar,
    BarInterval,
    BondPrice,
    CompanyFact,
    DailyObservation,
    Quote,
    SecurityType,
    Side,
    Trade,
    Venue,
)

TRADE_SCHEMA: dict[str, Any] = {
    "type": "record",
    "name": "Trade",
    "namespace": "quantlab.md.v1",
    "fields": [
        {"name": "venue", "type": "string"},
        {"name": "symbol", "type": "string"},
        {"name": "trade_id", "type": "long"},
        {"name": "price", "type": "double"},
        {"name": "quantity", "type": "double"},
        {"name": "side", "type": "string"},
        {"name": "exchange_ts_ns", "type": "long"},
        {"name": "ingest_ts_ns", "type": "long"},
    ],
}

QUOTE_SCHEMA: dict[str, Any] = {
    "type": "record",
    "name": "Quote",
    "namespace": "quantlab.md.v1",
    "fields": [
        {"name": "venue", "type": "string"},
        {"name": "symbol", "type": "string"},
        {"name": "update_id", "type": "long"},
        {"name": "bid_price", "type": "double"},
        {"name": "bid_size", "type": "double"},
        {"name": "ask_price", "type": "double"},
        {"name": "ask_size", "type": "double"},
        {"name": "exchange_ts_ns", "type": ["null", "long"], "default": None},
        {"name": "ingest_ts_ns", "type": "long"},
    ],
}

BAR_SCHEMA: dict[str, Any] = {
    "type": "record",
    "name": "Bar",
    "namespace": "quantlab.md.v1",
    "fields": [
        {"name": "venue", "type": "string"},
        {"name": "symbol", "type": "string"},
        {"name": "interval_ns", "type": "long"},
        {"name": "start_ns", "type": "long"},
        {"name": "open", "type": "double"},
        {"name": "high", "type": "double"},
        {"name": "low", "type": "double"},
        {"name": "close", "type": "double"},
        {"name": "volume", "type": "double"},
        {"name": "quote_volume", "type": "double"},
        {"name": "trade_count", "type": "long"},
    ],
}


def trade_to_dict(t: Trade, _ctx: object = None) -> dict[str, Any]:
    return {
        "venue": t.venue.value,
        "symbol": t.symbol,
        "trade_id": t.trade_id,
        "price": t.price,
        "quantity": t.quantity,
        "side": t.side.value,
        "exchange_ts_ns": t.exchange_ts_ns,
        "ingest_ts_ns": t.ingest_ts_ns,
    }


def trade_from_dict(d: dict[str, Any], _ctx: object = None) -> Trade:
    return Trade(
        venue=Venue(d["venue"]),
        symbol=d["symbol"],
        trade_id=d["trade_id"],
        price=d["price"],
        quantity=d["quantity"],
        side=Side(d["side"]),
        exchange_ts_ns=d["exchange_ts_ns"],
        ingest_ts_ns=d["ingest_ts_ns"],
    )


def quote_to_dict(q: Quote, _ctx: object = None) -> dict[str, Any]:
    return {
        "venue": q.venue.value,
        "symbol": q.symbol,
        "update_id": q.update_id,
        "bid_price": q.bid_price,
        "bid_size": q.bid_size,
        "ask_price": q.ask_price,
        "ask_size": q.ask_size,
        "exchange_ts_ns": q.exchange_ts_ns,
        "ingest_ts_ns": q.ingest_ts_ns,
    }


def quote_from_dict(d: dict[str, Any], _ctx: object = None) -> Quote:
    return Quote(
        venue=Venue(d["venue"]),
        symbol=d["symbol"],
        update_id=d["update_id"],
        bid_price=d["bid_price"],
        bid_size=d["bid_size"],
        ask_price=d["ask_price"],
        ask_size=d["ask_size"],
        exchange_ts_ns=d["exchange_ts_ns"],
        ingest_ts_ns=d["ingest_ts_ns"],
    )


def bar_to_dict(b: Bar, _ctx: object = None) -> dict[str, Any]:
    return {
        "venue": b.venue.value,
        "symbol": b.symbol,
        "interval_ns": int(b.interval),
        "start_ns": b.start_ns,
        "open": b.open,
        "high": b.high,
        "low": b.low,
        "close": b.close,
        "volume": b.volume,
        "quote_volume": b.quote_volume,
        "trade_count": b.trade_count,
    }


def bar_from_dict(d: dict[str, Any], _ctx: object = None) -> Bar:
    return Bar(
        venue=Venue(d["venue"]),
        symbol=d["symbol"],
        interval=BarInterval(d["interval_ns"]),
        start_ns=d["start_ns"],
        open=d["open"],
        high=d["high"],
        low=d["low"],
        close=d["close"],
        volume=d["volume"],
        quote_volume=d["quote_volume"],
        trade_count=d["trade_count"],
    )


DAILY_SCHEMA: dict[str, Any] = {
    "type": "record",
    "name": "DailyObservation",
    "namespace": "quantlab.md.v1",
    "fields": [
        {"name": "series_id", "type": "string"},
        {"name": "obs_date", "type": {"type": "int", "logicalType": "date"}},
        {"name": "value", "type": "double"},
        {"name": "source", "type": "string"},
        {"name": "published_ts_ns", "type": "long"},
    ],
}


def daily_to_dict(d: DailyObservation, _ctx: object = None) -> dict[str, Any]:
    return {
        "series_id": d.series_id,
        "obs_date": d.obs_date,
        "value": d.value,
        "source": d.source,
        "published_ts_ns": d.published_ts_ns,
    }


def daily_from_dict(d: dict[str, Any], _ctx: object = None) -> DailyObservation:
    obs = d["obs_date"]
    return DailyObservation(
        series_id=d["series_id"],
        obs_date=obs
        if isinstance(obs, date)
        else date.fromordinal(date(1970, 1, 1).toordinal() + obs),
        value=d["value"],
        source=d["source"],
        published_ts_ns=d["published_ts_ns"],
    )


BOND_SCHEMA: dict[str, Any] = {
    "type": "record",
    "name": "BondPrice",
    "namespace": "quantlab.md.v1",
    "fields": [
        {"name": "cusip", "type": "string"},
        {"name": "obs_date", "type": {"type": "int", "logicalType": "date"}},
        {"name": "security_type", "type": "string"},
        {"name": "coupon", "type": "double"},
        {"name": "maturity", "type": {"type": "int", "logicalType": "date"}},
        {"name": "buy", "type": ["null", "double"], "default": None},
        {"name": "sell", "type": "double"},
        {"name": "end_of_day", "type": "double"},
        {"name": "source", "type": "string"},
        {"name": "published_ts_ns", "type": "long"},
    ],
}


def _avro_date(v: date | int) -> date:
    return v if isinstance(v, date) else date.fromordinal(date(1970, 1, 1).toordinal() + v)


def bond_to_dict(b: BondPrice, _ctx: object = None) -> dict[str, Any]:
    return {
        "cusip": b.cusip,
        "obs_date": b.obs_date,
        "security_type": b.security_type.value,
        "coupon": b.coupon,
        "maturity": b.maturity,
        "buy": b.buy,
        "sell": b.sell,
        "end_of_day": b.end_of_day,
        "source": b.source,
        "published_ts_ns": b.published_ts_ns,
    }


def bond_from_dict(d: dict[str, Any], _ctx: object = None) -> BondPrice:
    return BondPrice(
        cusip=d["cusip"],
        obs_date=_avro_date(d["obs_date"]),
        security_type=SecurityType(d["security_type"]),
        coupon=d["coupon"],
        maturity=_avro_date(d["maturity"]),
        buy=d.get("buy"),
        sell=d["sell"],
        end_of_day=d["end_of_day"],
        source=d["source"],
        published_ts_ns=d["published_ts_ns"],
    )


FACT_SCHEMA: dict[str, Any] = {
    "type": "record",
    "name": "CompanyFact",
    "namespace": "quantlab.md.v1",
    "fields": [
        {"name": "cik", "type": "string"},
        {"name": "ticker", "type": "string"},
        {"name": "concept", "type": "string"},
        {
            "name": "start",
            "type": ["null", {"type": "int", "logicalType": "date"}],
            "default": None,
        },
        {"name": "end", "type": {"type": "int", "logicalType": "date"}},
        {"name": "value", "type": "double"},
        {"name": "unit", "type": "string"},
        {"name": "form", "type": "string"},
        {"name": "filed", "type": {"type": "int", "logicalType": "date"}},
        {"name": "accession", "type": "string"},
        {"name": "source", "type": "string"},
        {"name": "published_ts_ns", "type": "long"},
    ],
}


def fact_to_dict(f: CompanyFact, _ctx: object = None) -> dict[str, Any]:
    return {
        "cik": f.cik,
        "ticker": f.ticker,
        "concept": f.concept,
        "tag": f.tag,
        "start": f.start,
        "end": f.end,
        "value": f.value,
        "unit": f.unit,
        "form": f.form,
        "filed": f.filed,
        "accession": f.accession,
        "source": f.source,
        "published_ts_ns": f.published_ts_ns,
    }


def fact_from_dict(d: dict[str, Any], _ctx: object = None) -> CompanyFact:
    return CompanyFact(
        cik=d["cik"],
        ticker=d["ticker"],
        concept=d["concept"],
        tag=d["tag"],
        start=None if d.get("start") is None else _avro_date(d["start"]),
        end=_avro_date(d["end"]),
        value=d["value"],
        unit=d["unit"],
        form=d["form"],
        filed=_avro_date(d["filed"]),
        accession=d["accession"],
        source=d["source"],
        published_ts_ns=d["published_ts_ns"],
    )
