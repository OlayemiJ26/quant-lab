import random

import pytest

from qcore.data import Bar, BarInterval, Side, Trade, Venue
from qcore.stream import BarBuilder

S = 1_000_000_000
MS = 1_000_000
T0 = 1_766_313_000 * S  # 2025-12-21 10:30:00 UTC, a whole minute
M1 = BarInterval.M1


def trade(tid: int, ts: int, price: float, qty: float, symbol: str = "BTCUSDT") -> Trade:
    return Trade(Venue.BINANCE, symbol, tid, price, qty, Side.BUY, ts, ts)


def test_one_minute_bar_from_three_trades() -> None:
    b = BarBuilder(M1)
    assert b.add(trade(1, T0 + 1 * S, 100.0, 1.0)) == []
    assert b.add(trade(2, T0 + 20 * S, 102.0, 2.0)) == []
    assert b.add(trade(3, T0 + 59 * S, 101.0, 1.0)) == []
    bars = b.advance(T0 + 62 * S)  # minute ended at +60 s, plus 2 s lateness
    assert bars == [
        Bar(Venue.BINANCE, "BTCUSDT", M1, T0, 100.0, 102.0, 100.0, 101.0, 4.0, 405.0, 3)
    ]
    assert bars[0].vwap == pytest.approx(101.25)


def test_window_stays_open_during_lateness_then_closes() -> None:
    b = BarBuilder(M1)
    b.add(trade(1, T0 + 10 * S, 100.0, 1.0))
    assert b.add(trade(2, T0 + 60 * S + 500 * MS, 100.5, 1.0)) == []  # 10:31:00.5: too soon
    assert b.advance(T0 + 61 * S + 999 * MS) == []
    closed = b.advance(T0 + 62 * S)
    assert [bar.start_ns for bar in closed] == [T0]


def test_straggler_within_lateness_lands_in_its_own_bar() -> None:
    b = BarBuilder(M1)
    b.add(trade(1, T0 + 10 * S, 100.0, 1.0))
    b.add(trade(3, T0 + 60 * S + 100 * MS, 101.0, 1.0))  # next minute starts
    b.add(trade(2, T0 + 59 * S, 99.0, 1.0))  # arrives late but within 2 s
    (bar,) = b.advance(T0 + 62 * S)
    assert (bar.trade_count, bar.low, bar.close) == (2, 99.0, 99.0)


def test_trade_after_its_window_closed_is_late_and_dropped() -> None:
    b = BarBuilder(M1)
    b.add(trade(1, T0 + 10 * S, 100.0, 1.0))
    b.advance(T0 + 62 * S)
    assert b.add(trade(2, T0 + 30 * S, 100.0, 1.0)) == []
    assert b.late_count == 1
    assert b.advance(T0 + 200 * S) == []  # nothing resurrected


def test_open_and_close_follow_trade_id_not_arrival() -> None:
    b = BarBuilder(M1)
    b.add(trade(12, T0 + 5 * S, 101.0, 1.0))
    b.add(trade(10, T0 + 5 * S, 100.0, 1.0))  # lower id arrives second: it is the open
    b.add(trade(11, T0 + 6 * S, 102.0, 1.0))
    (bar,) = b.advance(T0 + 62 * S)
    assert (bar.open, bar.close) == (100.0, 101.0)


def test_empty_minutes_produce_no_bar() -> None:
    b = BarBuilder(M1)
    bars = b.add(trade(1, T0 + 1 * S, 100.0, 1.0))
    bars += b.add(trade(2, T0 + 180 * S + S, 101.0, 1.0))  # three minutes later
    bars += b.advance(T0 + 300 * S)
    assert [bar.start_ns for bar in bars] == [T0, T0 + 180 * S]


def test_quiet_symbol_is_closed_by_the_clock() -> None:
    b = BarBuilder(M1)
    b.add(trade(1, T0 + 1 * S, 50.0, 1.0, symbol="LTCUSDT"))
    b.add(trade(1, T0 + 100 * S, 100.0, 1.0))  # BTC moves on; LTC stays quiet
    assert [bar.symbol for bar in b.advance(T0 + 62 * S)] == ["LTCUSDT"]


def test_one_second_bars() -> None:
    b = BarBuilder(BarInterval.S1, lateness_ns=0)
    b.add(trade(1, T0 + 100 * MS, 100.0, 1.0))
    b.add(trade(2, T0 + 900 * MS, 101.0, 1.0))
    bars = b.add(trade(3, T0 + 1 * S, 102.0, 1.0))  # next second closes the first
    assert len(bars) == 1 and bars[0].close == 101.0


def test_same_trades_in_any_order_give_identical_bars() -> None:
    rng = random.Random(7)
    trades = [
        trade(
            i,
            T0 + rng.randrange(60 * S),
            round(rng.uniform(96_000, 97_000), 2),
            round(rng.uniform(0.0001, 0.5), 5),
        )
        for i in range(2_000)
    ]

    def build(order: list[Trade]) -> list[Bar]:
        b = BarBuilder(M1, lateness_ns=10 * S)
        for t in order:
            b.add(t)
        return b.advance(T0 + 120 * S)

    shuffled = trades[:]
    rng.shuffle(shuffled)
    assert build(trades) == build(shuffled)  # exact equality, not approximate


def test_negative_lateness_rejected() -> None:
    with pytest.raises(ValueError):
        BarBuilder(M1, lateness_ns=-1)
