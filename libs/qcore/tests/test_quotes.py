import math

import pytest

from qcore.data import InvalidQuoteError, InvalidRecordError, Quote, Venue

T0 = 1_766_313_000_000_000_000  # 2025-12-21 10:30:00 UTC in nanoseconds


def make(**overrides: object) -> Quote:
    fields: dict[str, object] = {
        "venue": Venue.BINANCE,
        "symbol": "BTCUSDT",
        "update_id": 400_900_217,
        "bid_price": 100.0,
        "bid_size": 3.0,
        "ask_price": 100.5,
        "ask_size": 1.0,
        "exchange_ts_ns": None,  # Binance's best bid/offer stream has no event time
        "ingest_ts_ns": T0,
    }
    fields.update(overrides)
    return Quote(**fields)  # type: ignore[arg-type]


def test_derived_prices() -> None:
    q = make()
    assert q.mid == pytest.approx(100.25)
    assert q.spread == pytest.approx(0.5)
    assert q.spread_bps == pytest.approx(0.5 / 100.25 * 10_000)  # about 49.9 bp
    # 3 units bid, 1 offered: buyers are heavier, so fair value leans to the ask.
    assert q.microprice == pytest.approx((100.0 * 1.0 + 100.5 * 3.0) / 4.0)  # 100.375
    assert q.mid < q.microprice < q.ask_price


def test_balanced_sizes_make_microprice_equal_mid() -> None:
    q = make(bid_size=2.0, ask_size=2.0)
    assert q.microprice == pytest.approx(q.mid)


def test_exchange_time_is_optional_but_checked_when_given() -> None:
    make(exchange_ts_ns=T0 - 1_000_000)
    with pytest.raises(InvalidQuoteError, match="after it was received"):
        make(exchange_ts_ns=T0 + 6_000_000_000)


@pytest.mark.parametrize("bid, ask", [(100.5, 100.5), (101.0, 100.5)])
def test_locked_or_crossed_book_rejected(bid: float, ask: float) -> None:
    with pytest.raises(InvalidQuoteError, match="crossed book"):
        make(bid_price=bid, ask_price=ask)


@pytest.mark.parametrize("field", ["bid_price", "bid_size", "ask_price", "ask_size"])
@pytest.mark.parametrize("value", [0.0, -1.0, math.nan])
def test_bad_price_or_size_rejected(field: str, value: float) -> None:
    with pytest.raises(InvalidQuoteError, match=field):
        make(**{field: value})


def test_quote_errors_share_a_parent_with_trade_errors() -> None:
    # Ingest can catch every bad record with one except clause.
    with pytest.raises(InvalidRecordError):
        make(symbol="btc")
