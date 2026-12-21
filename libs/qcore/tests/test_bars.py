import math

import pytest

from qcore.data import Bar, BarInterval, InvalidBarError, Venue

T0 = 1_766_313_000_000_000_000  # 2025-12-21 10:30:00 UTC: a whole minute and second


def make(**overrides: object) -> Bar:
    # Three trades: 1 @ 100, 2 @ 102, 1 @ 101 -> volume 4, quote volume 405, vwap 101.25.
    fields: dict[str, object] = {
        "venue": Venue.BINANCE,
        "symbol": "BTCUSDT",
        "interval": BarInterval.M1,
        "start_ns": T0,
        "open": 100.0,
        "high": 102.0,
        "low": 100.0,
        "close": 101.0,
        "volume": 4.0,
        "quote_volume": 405.0,
        "trade_count": 3,
    }
    fields.update(overrides)
    return Bar(**fields)  # type: ignore[arg-type]


def test_derived_values() -> None:
    bar = make()
    assert bar.vwap == pytest.approx(101.25)
    assert bar.end_ns - bar.start_ns == 60_000_000_000
    assert bar.log_return == pytest.approx(math.log(101 / 100))


def test_single_trade_bar_has_vwap_equal_to_price() -> None:
    price = 0.1 + 0.2  # deliberately awkward float
    bar = make(
        open=price,
        high=price,
        low=price,
        close=price,
        volume=3.0,
        quote_volume=price * 3.0,
        trade_count=1,
    )
    assert bar.vwap == pytest.approx(price)


def test_start_must_align_to_interval() -> None:
    make(interval=BarInterval.S1, start_ns=T0 + 7_000_000_000)  # 10:30:07 is a whole second
    with pytest.raises(InvalidBarError, match="multiple of the interval"):
        make(start_ns=T0 + 7_000_000_000)  # but not a whole minute


@pytest.mark.parametrize(
    "prices",
    [
        {"high": 99.0},  # high below open
        {"low": 101.5},  # low above open
        {"close": 103.0},  # close above high
    ],
)
def test_prices_out_of_order_rejected(prices: dict[str, float]) -> None:
    with pytest.raises(InvalidBarError, match="out of order"):
        make(**prices)


def test_inconsistent_volumes_rejected() -> None:
    # 4 units for 500 USDT means an average of 125: impossible inside a 100-102 range.
    with pytest.raises(InvalidBarError, match="vwap"):
        make(quote_volume=500.0)


def test_empty_bar_rejected() -> None:
    with pytest.raises(InvalidBarError, match="trade_count"):
        make(trade_count=0)
