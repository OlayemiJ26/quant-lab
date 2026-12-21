"""Coinbase Exchange public feed: subscription and message conversion.

Trades come from the ``matches`` channel, best bid/offer from ``ticker``. Neither needs
authentication. Docs: https://docs.cdp.coinbase.com/exchange/websocket-feed/channels
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import datetime

from qcore.data import Quote, Side, Trade, Venue

WS_URL = "wss://ws-feed.exchange.coinbase.com"


def subscribe_message(products: Iterable[str]) -> str:
    ids = [p.strip().upper() for p in products if p.strip()]
    if not ids:
        raise ValueError("at least one product is needed")
    return json.dumps({"type": "subscribe", "product_ids": ids, "channels": ["matches", "ticker"]})


def canonical_symbol(product_id: str) -> str:
    """``"BTC-USD"`` -> ``"BTCUSD"``."""
    return product_id.replace("-", "").upper()


def _ts_ns(iso: str) -> int:
    """Coinbase times are ISO 8601 in UTC with microseconds, e.g. 2025-12-21T10:30:00.123456Z."""
    dt = datetime.fromisoformat(iso)
    whole = int(dt.replace(microsecond=0).timestamp())
    return whole * 1_000_000_000 + dt.microsecond * 1_000


def parse(message: str | bytes, ingest_ts_ns: int) -> Trade | Quote | None:
    """Convert one feed message. Returns ``None`` for messages we do not use.

    Raises:
        InvalidRecordError: if the converted record fails validation.
        KeyError, ValueError: if the message is not shaped as documented.
    """
    msg = json.loads(message)
    kind = msg.get("type")

    if kind in ("match", "last_match"):
        # Coinbase's "side" is the side of the resting (maker) order; the aggressor
        # took the other side.
        return Trade(
            venue=Venue.COINBASE,
            symbol=canonical_symbol(msg["product_id"]),
            trade_id=int(msg["trade_id"]),
            price=float(msg["price"]),
            quantity=float(msg["size"]),
            side=Side.BUY if msg["side"] == "sell" else Side.SELL,
            exchange_ts_ns=_ts_ns(msg["time"]),
            ingest_ts_ns=ingest_ts_ns,
        )
    if kind == "ticker":
        return Quote(
            venue=Venue.COINBASE,
            symbol=canonical_symbol(msg["product_id"]),
            update_id=int(msg["sequence"]),
            bid_price=float(msg["best_bid"]),
            bid_size=float(msg["best_bid_size"]),
            ask_price=float(msg["best_ask"]),
            ask_size=float(msg["best_ask_size"]),
            exchange_ts_ns=_ts_ns(msg["time"]),
            ingest_ts_ns=ingest_ts_ns,
        )
    return None
