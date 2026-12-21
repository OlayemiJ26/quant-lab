"""Binance spot market-data stream: URL building and message conversion.

Combined-stream messages look like ``{"stream": "btcusdt@trade", "data": {...}}``.
Docs: https://developers.binance.com/en/docs/products/spot/web-socket-streams
"""

from __future__ import annotations

import json
from collections.abc import Iterable

from qcore.data import Quote, Side, Trade, Venue

WS_BASE_URL = "wss://data-stream.binance.vision/stream"
MS = 1_000_000  # nanoseconds per millisecond


def stream_url(pairs: Iterable[str]) -> str:
    """One combined stream carrying trades and best bid/offer for every pair."""
    names = []
    for pair in pairs:
        p = pair.strip().lower()
        names += [f"{p}@trade", f"{p}@bookTicker"]
    if not names:
        raise ValueError("at least one pair is needed")
    return f"{WS_BASE_URL}?streams={'/'.join(names)}"


def parse(message: str | bytes, ingest_ts_ns: int) -> Trade | Quote | None:
    """Convert one combined-stream message. Returns ``None`` for messages we do not use.

    Raises:
        InvalidRecordError: if the converted record fails validation.
        KeyError, ValueError: if the message is not shaped as documented.
    """
    envelope = json.loads(message)
    stream: str = envelope.get("stream", "")
    data = envelope.get("data", {})

    if stream.endswith("@trade"):
        # "m" is True when the buyer was the resting (maker) order, so the seller
        # crossed the spread: the aggressor is the seller.
        return Trade(
            venue=Venue.BINANCE,
            symbol=data["s"],
            trade_id=int(data["t"]),
            price=float(data["p"]),
            quantity=float(data["q"]),
            side=Side.SELL if data["m"] else Side.BUY,
            exchange_ts_ns=int(data["T"]) * MS,
            ingest_ts_ns=ingest_ts_ns,
        )
    if stream.endswith("@bookTicker"):
        return Quote(
            venue=Venue.BINANCE,
            symbol=data["s"],
            update_id=int(data["u"]),
            bid_price=float(data["b"]),
            bid_size=float(data["B"]),
            ask_price=float(data["a"]),
            ask_size=float(data["A"]),
            exchange_ts_ns=None,  # this stream sends no event time
            ingest_ts_ns=ingest_ts_ns,
        )
    return None
