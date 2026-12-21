"""Converters, tested on messages shaped like the venues' documented examples.

These are synthetic samples (made-up values in the documented format). Real messages
captured on the server will be added under data/samples/ in milestone 8.
"""

import json

import pytest

from qcore.data import InvalidRecordError, Quote, Side, Trade, Venue
from qlab_services.ingest import binance, coinbase

NOW = 1_766_313_000_500_000_000


def bn(stream: str, data: dict) -> str:
    return json.dumps({"stream": stream, "data": data})


BN_TRADE = {
    "e": "trade",
    "E": 1766313000123,
    "s": "BTCUSDT",
    "t": 5000101,
    "p": "96412.50",
    "q": "0.25000",
    "T": 1766313000120,
    "m": True,
    "M": True,
}
BN_BOOK = {
    "u": 400900217,
    "s": "BTCUSDT",
    "b": "96412.40",
    "B": "3.00000",
    "a": "96412.60",
    "A": "1.00000",
}


def test_binance_url_combines_trade_and_book_streams() -> None:
    url = binance.stream_url(["BTCUSDT", "ethusdt"])
    assert url == (
        "wss://data-stream.binance.vision/stream?streams="
        "btcusdt@trade/btcusdt@bookTicker/ethusdt@trade/ethusdt@bookTicker"
    )


def test_binance_trade() -> None:
    t = binance.parse(bn("btcusdt@trade", BN_TRADE), NOW)
    assert t == Trade(
        Venue.BINANCE, "BTCUSDT", 5000101, 96412.5, 0.25, Side.SELL, 1766313000120 * 1_000_000, NOW
    )


def test_binance_buyer_maker_false_means_buyer_was_aggressor() -> None:
    t = binance.parse(bn("btcusdt@trade", {**BN_TRADE, "m": False}), NOW)
    assert isinstance(t, Trade) and t.side is Side.BUY


def test_binance_book_ticker_has_no_exchange_time() -> None:
    q = binance.parse(bn("btcusdt@bookTicker", BN_BOOK), NOW)
    assert isinstance(q, Quote)
    assert (q.bid_price, q.ask_size, q.exchange_ts_ns) == (96412.4, 1.0, None)


def test_binance_other_streams_ignored() -> None:
    assert binance.parse(bn("btcusdt@kline_1m", {}), NOW) is None


def test_binance_bad_values_raise_record_error() -> None:
    with pytest.raises(InvalidRecordError):
        binance.parse(bn("btcusdt@trade", {**BN_TRADE, "p": "0"}), NOW)


def test_binance_missing_field_raises_key_error() -> None:
    with pytest.raises(KeyError):
        binance.parse(bn("btcusdt@trade", {"s": "BTCUSDT"}), NOW)


CB_MATCH = {
    "type": "match",
    "trade_id": 10,
    "sequence": 50,
    "maker_order_id": "a",
    "taker_order_id": "b",
    "time": "2025-12-21T10:30:00.123456Z",
    "product_id": "BTC-USD",
    "size": "0.5",
    "price": "96400.10",
    "side": "sell",
}
CB_TICKER = {
    "type": "ticker",
    "sequence": 37475248783,
    "product_id": "ETH-USD",
    "price": "1285.22",
    "best_bid": "1285.04",
    "best_bid_size": "0.46688654",
    "best_ask": "1285.27",
    "best_ask_size": "1.56637040",
    "side": "buy",
    "time": "2025-12-21T10:30:00.000001Z",
    "trade_id": 370843401,
    "last_size": "0.1",
}


def test_coinbase_subscribe_message() -> None:
    msg = json.loads(coinbase.subscribe_message(["btc-usd", " ETH-USD"]))
    assert msg == {
        "type": "subscribe",
        "product_ids": ["BTC-USD", "ETH-USD"],
        "channels": ["matches", "ticker"],
    }


def test_coinbase_match_side_is_flipped_to_aggressor() -> None:
    t = coinbase.parse(json.dumps(CB_MATCH), NOW)
    # maker was a sell order, so the buyer crossed the spread
    assert t == Trade(
        Venue.COINBASE, "BTCUSD", 10, 96400.1, 0.5, Side.BUY, 1_766_313_000_123_456_000, NOW
    )
    t2 = coinbase.parse(json.dumps({**CB_MATCH, "side": "buy"}), NOW)
    assert isinstance(t2, Trade) and t2.side is Side.SELL


def test_coinbase_ticker_becomes_quote_with_microsecond_time() -> None:
    q = coinbase.parse(json.dumps(CB_TICKER), NOW)
    assert isinstance(q, Quote)
    assert (q.symbol, q.update_id, q.bid_size) == ("ETHUSD", 37475248783, 0.46688654)
    assert q.exchange_ts_ns == 1_766_313_000_000_001_000


def test_coinbase_other_messages_ignored() -> None:
    assert coinbase.parse(json.dumps({"type": "subscriptions", "channels": []}), NOW) is None
