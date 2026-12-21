"""The ingest service: live Binance and Coinbase connections into Redpanda."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import time

import websockets

from qcore.stream import TradeDeduplicator
from qlab_runtime import HealthServer, HealthState, configure_logging
from qlab_services.bus.kafka import RecordProducer
from qlab_services.bus.topics import ensure_topics
from qlab_services.ingest import binance, coinbase
from qlab_services.ingest.pipeline import FeedPipeline, FeedStats, backoff_delay

log = logging.getLogger("ingest")

# Binance closes every connection after 24 h; reconnect on our own terms before that.
MAX_SESSION_S = 23 * 3600


async def run_feed(
    name: str, url: str, subscribe: str | None, pipeline: FeedPipeline, stop: asyncio.Event
) -> None:
    stats = pipeline.stats
    attempt = 0
    while not stop.is_set():
        try:
            async with websockets.connect(
                url, ping_interval=20, ping_timeout=20, open_timeout=10, max_size=2**20
            ) as ws:
                if subscribe:
                    await ws.send(subscribe)
                stats.connected, attempt = True, 0
                log.info("%s connected", name)
                session_end = time.monotonic() + MAX_SESSION_S
                async for raw in ws:
                    pipeline.handle(raw, time.time_ns())
                    if stop.is_set() or time.monotonic() > session_end:
                        break
        except (OSError, TimeoutError, websockets.WebSocketException) as err:
            log.warning("%s connection lost: %s", name, err)
        stats.connected = False
        if stop.is_set():
            break
        stats.reconnects += 1
        delay = backoff_delay(attempt)
        attempt += 1
        log.info("%s reconnecting in %.1f s", name, delay)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=delay)


async def report(
    health: HealthState, feeds: dict[str, FeedStats], producer: RecordProducer, stop: asyncio.Event
) -> None:
    previous = {n: 0 for n in feeds}
    while not stop.is_set():
        await asyncio.sleep(1)
        producer.poll()
        details: dict[str, object] = {
            "delivered": producer.delivered,
            "delivery_failed": producer.failed,
        }
        for n, s in feeds.items():
            details[n] = {**vars(s), "msgs_per_s": s.messages - previous[n]}
            previous[n] = s.messages
        connected = [s.connected for s in feeds.values()]
        status = "ok" if all(connected) else "degraded" if any(connected) else "failed"
        health.set(status, **details)


async def main() -> None:
    configure_logging("ingest", os.environ.get("LOG_LEVEL", "INFO"))
    health = HealthState(service="ingest")
    HealthServer(health, port=int(os.environ.get("HEALTH_PORT", "8000"))).start()

    bootstrap = os.environ.get("KAFKA_BOOTSTRAP", "redpanda:9092")
    created = ensure_topics(bootstrap)
    if created:
        log.info("created topics: %s", ", ".join(created))
    producer = RecordProducer(
        bootstrap, os.environ.get("SCHEMA_REGISTRY_URL", "http://redpanda:8081")
    )

    pairs = os.environ.get("STREAM_PAIRS", "BTCUSDT,ETHUSDT").split(",")
    products = os.environ.get("COINBASE_PRODUCTS", "BTC-USD,ETH-USD,SOL-USD").split(",")
    dedupe = TradeDeduplicator()
    feeds = {"binance": FeedStats(), "coinbase": FeedStats()}

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    await asyncio.gather(
        run_feed(
            "binance",
            binance.stream_url(pairs),
            None,
            FeedPipeline(binance.parse, producer.send, dedupe, feeds["binance"]),
            stop,
        ),
        run_feed(
            "coinbase",
            coinbase.WS_URL,
            coinbase.subscribe_message(products),
            FeedPipeline(coinbase.parse, producer.send, dedupe, feeds["coinbase"]),
            stop,
        ),
        report(health, feeds, producer, stop),
    )
    left = producer.flush()
    log.info("stopped; %d messages not delivered", left)
