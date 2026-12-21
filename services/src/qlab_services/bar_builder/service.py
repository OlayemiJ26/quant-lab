"""The bar-builder service: reads trades from Redpanda, writes 1 s and 1 min bars back.

Delivery is at least once: offsets are stored only after a trade has been handled. On every
start (and rebalance) the consumer rewinds ``REWIND_S`` seconds, so windows that were open
when the service stopped are rebuilt from their trades instead of coming out partial. Bars
from the rewound period are sent again; downstream stores keep one row per bar key.

The clock only closes windows when the consumer is idle (caught up). While catching up,
windows close as the replayed trades move the watermark, exactly as they did live.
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

# One full minute bar, its 2 s lateness, plus margin.
REWIND_S = 180.0
REPLAY_MARGIN_S = 10.0


class BarPipeline:
    """Feeds trades to one builder per interval and sends every closed bar on."""

    def __init__(self, sink: Callable[[str, Bar], None], replay_from_ns: int = 0) -> None:
        """``replay_from_ns``: where the rewound trades start. A bar that starts before it
        would be missing its earlier trades, so it is skipped rather than sent."""
        self.sink = sink
        self.builders = {
            BARS_1S.name: BarBuilder(BarInterval.S1),
            BARS_1M.name: BarBuilder(BarInterval.M1),
        }
        self.replay_from_ns = replay_from_ns
        self.bars_sent = 0
        self.bars_skipped = 0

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
            if bar.start_ns < self.replay_from_ns:
                self.bars_skipped += 1
                continue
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
    consumer = RecordConsumer(
        bootstrap, registry, group="bar-builder", topic=TRADES.name, rewind_s=REWIND_S
    )
    # Rewinding is by Kafka message time (about when we received a trade), bars by exchange
    # time; skip bars starting in the first 10 s of the replay so that gap cannot bite.
    replay_from_ns = time.time_ns() - int((REWIND_S - REPLAY_MARGIN_S) * 1e9)
    pipeline = BarPipeline(producer.send, replay_from_ns=replay_from_ns)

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
        caught_up = polled is None
        if caught_up and time.monotonic() >= next_tick:
            pipeline.on_tick(time.time_ns())
            producer.poll()
            health.set(
                "ok",
                bars_sent=pipeline.bars_sent,
                late_trades=pipeline.late_trades,
                delivery_failed=producer.failed,
            )
            next_tick = time.monotonic() + 1.0
    producer.flush()
    consumer.close()
