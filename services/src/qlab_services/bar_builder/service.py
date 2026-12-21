"""The bar-builder service: reads trades from Redpanda, writes 1 s and 1 min bars back.

Delivery is at least once: offsets are stored only after a trade has been handled. After
a restart the builder starts with empty windows, so the first bar for each symbol can be
partial; ADR 0006 records this and the fix planned with the kdb write-down.
"""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from collections.abc import Callable

from qcore.data import Bar, BarInterval, Trade
from qcore.stream import BarBuilder
from qlab_runtime import HealthServer, HealthState, configure_logging
from qlab_services.bus.kafka import RecordConsumer, RecordProducer
from qlab_services.bus.topics import BARS_1M, BARS_1S, TRADES, ensure_topics

log = logging.getLogger("bar-builder")


class BarPipeline:
    """Feeds trades to one builder per interval and sends every closed bar on."""

    def __init__(self, sink: Callable[[str, Bar], None]) -> None:
        self.sink = sink
        self.builders = {
            BARS_1S.name: BarBuilder(BarInterval.S1),
            BARS_1M.name: BarBuilder(BarInterval.M1),
        }
        self.bars_sent = 0

    def on_trade(self, trade: Trade) -> None:
        for topic, builder in self.builders.items():
            self._send(topic, builder.add(trade))

    def on_tick(self, now_ns: int) -> None:
        for topic, builder in self.builders.items():
            self._send(topic, builder.advance(now_ns))

    @property
    def late_trades(self) -> int:
        return max(b.late_count for b in self.builders.values())

    def _send(self, topic: str, bars: list[Bar]) -> None:
        for bar in bars:
            self.sink(topic, bar)
            self.bars_sent += 1


def main() -> None:
    configure_logging("bar-builder", os.environ.get("LOG_LEVEL", "INFO"))
    health = HealthState(service="bar-builder")
    HealthServer(health, port=int(os.environ.get("HEALTH_PORT", "8000"))).start()

    bootstrap = os.environ.get("KAFKA_BOOTSTRAP", "redpanda:9092")
    registry = os.environ.get("SCHEMA_REGISTRY_URL", "http://redpanda:8081")
    ensure_topics(bootstrap)
    producer = RecordProducer(bootstrap, registry)
    consumer = RecordConsumer(bootstrap, registry, group="bar-builder", topic=TRADES.name)
    pipeline = BarPipeline(producer.send)

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    next_tick = time.monotonic()
    while not stop.is_set():
        polled = consumer.poll(0.2)
        if polled is not None:
            record, msg = polled
            if isinstance(record, Trade):
                pipeline.on_trade(record)
            consumer.done(msg)
        if time.monotonic() >= next_tick:
            pipeline.on_tick(time.time_ns())
            producer.poll()
            health.set(
                "ok",
                bars_sent=pipeline.bars_sent,
                late_trades=pipeline.late_trades,
                delivery_failed=producer.failed,
            )
            next_tick += 1.0
    producer.flush()
    consumer.close()
