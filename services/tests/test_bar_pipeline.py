from qcore.data import Side, Trade, Venue
from qlab_services.bar_builder.service import BarPipeline

S = 1_000_000_000
T0 = 1_766_313_000 * S


def test_trades_become_1s_and_1m_bars_on_their_topics() -> None:
    sent: list[tuple[str, object]] = []
    pipe = BarPipeline(lambda topic, bar: sent.append((topic, bar)))
    for i, offset in enumerate([0.1, 0.5, 1.2, 30.0]):
        ts = T0 + int(offset * S)
        pipe.on_trade(Trade(Venue.BINANCE, "BTCUSDT", i, 100.0 + i, 1.0, Side.BUY, ts, ts))
    pipe.on_tick(T0 + 63 * S)
    topics = [t for t, _ in sent]
    assert topics.count("md.bars.1s.v1") == 3  # seconds 0, 1 and 30
    assert topics.count("md.bars.1m.v1") == 1
    assert pipe.bars_sent == 4


def test_bars_starting_before_the_replay_window_are_skipped() -> None:
    sent: list[tuple[str, object]] = []
    pipe = BarPipeline(lambda topic, bar: sent.append((topic, bar)), replay_from_ns=T0 + 30 * S)
    for i, offset in enumerate([31.0, 40.0, 61.0]):
        ts = T0 + int(offset * S)
        pipe.on_trade(Trade(Venue.BINANCE, "BTCUSDT", i, 100.0, 1.0, Side.BUY, ts, ts))
    pipe.on_tick(T0 + 130 * S)
    one_minute = [b for t, b in sent if t == "md.bars.1m.v1"]
    # The 10:30 minute started before the replay began, so it would be partial: skipped.
    assert [b.start_ns for b in one_minute] == [T0 + 60 * S]
    assert pipe.bars_skipped == 1
