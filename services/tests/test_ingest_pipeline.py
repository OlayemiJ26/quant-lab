import json
import random

from qcore.stream import TradeDeduplicator
from qlab_services.ingest import binance
from qlab_services.ingest.pipeline import FeedPipeline, FeedStats, backoff_delay

NOW = 1_766_313_000_500_000_000


def trade_msg(tid: int, price: str = "100.0") -> str:
    return json.dumps(
        {
            "stream": "btcusdt@trade",
            "data": {
                "s": "BTCUSDT",
                "t": tid,
                "p": price,
                "q": "1",
                "T": 1766313000000,
                "m": False,
            },
        }
    )


def make() -> tuple[FeedPipeline, list[tuple[str, object]]]:
    sent: list[tuple[str, object]] = []
    pipe = FeedPipeline(
        binance.parse,
        lambda topic, rec: sent.append((topic, rec)),
        TradeDeduplicator(),
        FeedStats(),
    )
    return pipe, sent


def test_trades_and_quotes_go_to_their_topics() -> None:
    pipe, sent = make()
    pipe.handle(trade_msg(1), NOW)
    pipe.handle(
        json.dumps(
            {
                "stream": "btcusdt@bookTicker",
                "data": {"u": 9, "s": "BTCUSDT", "b": "99", "B": "1", "a": "100", "A": "1"},
            }
        ),
        NOW,
    )
    assert [topic for topic, _ in sent] == ["md.trades.v1", "md.quotes.v1"]


def test_duplicates_are_dropped_and_counted() -> None:
    pipe, sent = make()
    for tid in (1, 2, 2, 3, 1):
        pipe.handle(trade_msg(tid), NOW)
    assert len(sent) == 3
    assert (pipe.stats.trades, pipe.stats.duplicates) == (3, 2)


def test_bad_messages_are_counted_not_fatal() -> None:
    pipe, _ = make()
    pipe.handle(trade_msg(1, price="-5"), NOW)  # fails validation
    pipe.handle("not json", NOW)  # not parseable
    pipe.handle(json.dumps({"stream": "btcusdt@trade", "data": {}}), NOW)  # missing fields
    pipe.handle(trade_msg(2), NOW)  # the feed carries on
    s = pipe.stats
    assert (s.messages, s.rejected, s.unparsed, s.trades) == (4, 1, 2, 1)
    assert s.last_message_ns == NOW


def test_backoff_doubles_to_a_cap_with_jitter() -> None:
    rng = random.Random(1)
    delays = [backoff_delay(a, rng=rng) for a in range(8)]
    for attempt, d in enumerate(delays):
        base = min(30.0, 2.0**attempt)
        assert base <= d <= base * 1.25
