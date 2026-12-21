import dataclasses
import math

import pytest

from qcore.data import InvalidTradeError, Side, Trade, Venue
from qcore.data.trades import MAX_CLOCK_SKEW_NS

T0 = 1_766_313_000_000_000_000  # 2025-12-21 10:30:00 UTC in nanoseconds


def make(**overrides: object) -> Trade:
    fields: dict[str, object] = {
        "venue": Venue.BINANCE,
        "symbol": "BTCUSDT",
        "trade_id": 42,
        "price": 96_412.5,
        "quantity": 0.25,
        "side": Side.BUY,
        "exchange_ts_ns": T0,
        "ingest_ts_ns": T0 + 150_000_000,  # received 150 ms later
    }
    fields.update(overrides)
    return Trade(**fields)  # type: ignore[arg-type]


def test_valid_trade_builds() -> None:
    trade = make()
    assert trade.notional == pytest.approx(24_103.125)
    assert trade.key == (Venue.BINANCE, "BTCUSDT", 42)


def test_trade_cannot_be_changed_after_creation() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        make().price = 1.0  # type: ignore[misc]


@pytest.mark.parametrize("price", [0.0, -1.0, math.nan, math.inf])
def test_bad_price_rejected(price: float) -> None:
    with pytest.raises(InvalidTradeError, match="price"):
        make(price=price)


@pytest.mark.parametrize("quantity", [0.0, -0.1, math.nan])
def test_bad_quantity_rejected(quantity: float) -> None:
    with pytest.raises(InvalidTradeError, match="quantity"):
        make(quantity=quantity)


@pytest.mark.parametrize("symbol", ["btcusdt", "BTC-USDT", "", "B"])
def test_non_canonical_symbol_rejected(symbol: str) -> None:
    with pytest.raises(InvalidTradeError, match="symbol"):
        make(symbol=symbol)


def test_negative_trade_id_rejected() -> None:
    with pytest.raises(InvalidTradeError, match="trade_id"):
        make(trade_id=-1)


def test_small_clock_skew_is_allowed() -> None:
    # Exchange clock 2 s ahead of ours: normal, keep it.
    make(exchange_ts_ns=T0 + 2_000_000_000, ingest_ts_ns=T0)


def test_trade_from_the_future_rejected() -> None:
    with pytest.raises(InvalidTradeError, match="after it was received"):
        make(exchange_ts_ns=T0 + MAX_CLOCK_SKEW_NS + 1, ingest_ts_ns=T0)
