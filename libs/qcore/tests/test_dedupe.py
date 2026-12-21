import pytest

from qcore.data import Side, Trade, Venue
from qcore.stream import DedupeResult, TradeDeduplicator

T0 = 1_766_313_000_000_000_000
NEW, DUP, OLD = DedupeResult.NEW, DedupeResult.DUPLICATE, DedupeResult.TOO_OLD


def trade(tid: int, symbol: str = "BTCUSDT", venue: Venue = Venue.BINANCE) -> Trade:
    return Trade(venue, symbol, tid, 100.0, 1.0, Side.BUY, T0, T0)


def run(d: TradeDeduplicator, ids: list[int]) -> list[DedupeResult]:
    return [d.check(trade(i)) for i in ids]


def test_new_then_duplicate() -> None:
    assert run(TradeDeduplicator(), [1, 2, 3, 2, 3, 4]) == [NEW, NEW, NEW, DUP, DUP, NEW]


def test_reconnect_resends_an_overlap() -> None:
    # Feed drops after 105, reconnects and resends from 101.
    d = TradeDeduplicator()
    run(d, list(range(100, 106)))
    assert run(d, list(range(101, 109))) == [DUP] * 5 + [NEW] * 3


def test_late_trade_inside_window_is_accepted_once() -> None:
    d = TradeDeduplicator(window=10)
    assert run(d, [1, 2, 4, 5, 3, 3]) == [NEW, NEW, NEW, NEW, NEW, DUP]


def test_trade_older_than_window_is_too_old() -> None:
    d = TradeDeduplicator(window=10)
    run(d, [100])
    assert run(d, [91, 90, 89]) == [NEW, OLD, OLD]  # 90 = 100 - window


def test_symbols_and_venues_are_independent() -> None:
    d = TradeDeduplicator()
    assert d.check(trade(7)) is NEW
    assert d.check(trade(7, symbol="ETHUSDT")) is NEW
    assert d.check(trade(7, venue=Venue.COINBASE, symbol="BTCUSD")) is NEW
    assert d.check(trade(7)) is DUP


def test_memory_stays_bounded() -> None:
    d = TradeDeduplicator(window=100)
    run(d, list(range(10_000)))
    state = d._state[(Venue.BINANCE, "BTCUSDT")]
    assert len(state.recent) <= 2 * 100 + 1
    assert run(d, [9_999, 9_950]) == [DUP, DUP]  # recent ids still remembered


def test_counts_feed_the_ops_page() -> None:
    d = TradeDeduplicator(window=10)
    run(d, [1, 2, 2, 30, 5])
    assert d.counts == {NEW: 3, DUP: 1, OLD: 1}


def test_window_must_be_positive() -> None:
    with pytest.raises(ValueError):
        TradeDeduplicator(window=0)
