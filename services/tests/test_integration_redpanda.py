"""End to end through a real Redpanda: topics, schema registry, trades in, bars out.

Runs only when KAFKA_BOOTSTRAP_TEST is set (CI starts a Redpanda container for it):
    KAFKA_BOOTSTRAP_TEST=localhost:19092 SCHEMA_REGISTRY_TEST=http://localhost:18081 pytest
"""

import os
import time
import uuid

import pytest

from qcore.data import Bar, BarInterval, Side, Trade, Venue
from qlab_services.bar_builder.service import BarPipeline
from qlab_services.bus.kafka import RecordConsumer, RecordProducer
from qlab_services.bus.topics import BARS_1M, TRADES, ensure_topics

BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP_TEST")
REGISTRY = os.environ.get("SCHEMA_REGISTRY_TEST", "http://localhost:18081")
pytestmark = pytest.mark.skipif(not BOOTSTRAP, reason="needs a Redpanda (KAFKA_BOOTSTRAP_TEST)")

S = 1_000_000_000
T0 = 1_766_313_000 * S


def drain(consumer: RecordConsumer, want: int, timeout_s: float = 30) -> list[object]:
    got: list[object] = []
    deadline = time.monotonic() + timeout_s
    while len(got) < want and time.monotonic() < deadline:
        polled = consumer.poll(0.5)
        if polled:
            record, msg = polled
            got.append(record)
            consumer.done(msg)
    return got


def test_trades_through_redpanda_become_bars() -> None:
    assert BOOTSTRAP
    ensure_topics(BOOTSTRAP)
    symbol = "IT" + uuid.uuid4().hex[:8].upper()  # unique per run
    trades = [
        Trade(Venue.BINANCE, symbol, i, price, qty, Side.BUY, T0 + off * S, T0 + off * S)
        for i, (off, price, qty) in enumerate([(1, 100.0, 1.0), (20, 102.0, 2.0), (59, 101.0, 1.0)])
    ]
    producer = RecordProducer(BOOTSTRAP, REGISTRY)
    for t in trades:
        producer.send(TRADES.name, t)
    assert producer.flush() == 0 and producer.failed == 0

    group = f"it-{uuid.uuid4().hex[:8]}"
    trades_in = RecordConsumer(BOOTSTRAP, REGISTRY, group, TRADES.name)
    received = [
        r
        for r in drain(trades_in, want=10_000, timeout_s=10)
        if isinstance(r, Trade) and r.symbol == symbol
    ]
    trades_in.close()
    assert received == trades  # same records, same order, after Avro both ways

    pipeline = BarPipeline(producer.send)
    for t in received:
        pipeline.on_trade(t)
    pipeline.on_tick(T0 + 62 * S)
    assert producer.flush() == 0

    bars_in = RecordConsumer(BOOTSTRAP, REGISTRY, group + "-bars", BARS_1M.name)
    bars = [
        b
        for b in drain(bars_in, want=10_000, timeout_s=10)
        if isinstance(b, Bar) and b.symbol == symbol
    ]
    bars_in.close()
    assert bars == [
        Bar(Venue.BINANCE, symbol, BarInterval.M1, T0, 100.0, 102.0, 100.0, 101.0, 4.0, 405.0, 3)
    ]
