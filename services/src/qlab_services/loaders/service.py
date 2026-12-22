"""The daily loader service: polls FRED, the ECB and the Bank of England every hour and sends
new or revised values to md.daily.v1."""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
import urllib.request
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta

from qcore.data import DailyObservation
from qlab_runtime import HealthServer, HealthState, configure_logging
from qlab_services.bus.kafka import RecordConsumer, RecordProducer
from qlab_services.bus.topics import DAILY, ensure_topics
from qlab_services.loaders import sources
from qlab_services.loaders.tracker import ChangeTracker

log = logging.getLogger("loaders")

LOOKBACK_DAYS = 10
POLL_S = 3600
HTTP_TIMEOUT_S = 90  # the Bank of England can take over 30 s to answer


def fetch(req: sources.Request) -> str:
    with urllib.request.urlopen(
        urllib.request.Request(req.url, headers=req.headers), timeout=HTTP_TIMEOUT_S
    ) as resp:
        return str(resp.read().decode())


def load_once(
    fetcher: Callable[[sources.Request], str], fred_key: str | None, now: datetime
) -> tuple[list[DailyObservation], dict[str, str]]:
    """Fetch every source for the last LOOKBACK_DAYS. Returns observations and errors."""
    end = now.date()
    start = end - timedelta(days=LOOKBACK_DAYS)
    loaded_ns = int(now.timestamp() * 1e9)
    out: list[DailyObservation] = []
    errors: dict[str, str] = {}

    def attempt(name: str, call: Callable[[], list[DailyObservation]]) -> None:
        try:
            out.extend(call())
        except Exception as err:  # one bad source must not stop the others
            errors[name] = f"{type(err).__name__}: {err}"
            log.warning("%s failed: %s", name, err)

    def fred(series: str, key: str) -> Callable[[], list[DailyObservation]]:
        return lambda: sources.parse_fred(
            fetcher(sources.fred_request(series, key, start, end)), series, loaded_ns
        )

    if fred_key:
        for fred_series in sources.FRED_SERIES:
            attempt(f"fred:{fred_series}", fred(fred_series, fred_key))
    else:
        errors["fred"] = "FRED_API_KEY not set"
    attempt("ecb", lambda: sources.parse_ecb(fetcher(sources.ecb_request(start, end)), loaded_ns))
    attempt("boe", lambda: sources.parse_boe(fetcher(sources.boe_request(start, end)), loaded_ns))
    return out, errors


def prime(tracker: ChangeTracker, bootstrap: str, registry: str) -> int:
    """Read the daily topic from the start so values already sent are not sent again."""
    consumer = RecordConsumer(
        bootstrap, registry, group=f"loaders-prime-{time.time_ns()}", topic=DAILY.name
    )
    seen, idle = 0, 0
    while idle < 5:  # five empty polls in a row: caught up
        polled = consumer.poll(1.0)
        if polled is None:
            idle += 1
            continue
        idle = 0
        record, _ = polled
        if isinstance(record, DailyObservation):
            tracker.remember(record)
            seen += 1
    consumer.close()
    return seen


def rows_by_source(observations: Iterable[DailyObservation]) -> dict[str, int]:
    """For the Data and ops loaders table."""
    out: dict[str, int] = {}
    for o in observations:
        out[o.source] = out.get(o.source, 0) + 1
    return out


def main() -> None:
    configure_logging("loaders", os.environ.get("LOG_LEVEL", "INFO"))
    health = HealthState(service="loaders")
    HealthServer(health, port=int(os.environ.get("HEALTH_PORT", "8000"))).start()
    bootstrap = os.environ.get("KAFKA_BOOTSTRAP", "redpanda:9092")
    registry = os.environ.get("SCHEMA_REGISTRY_URL", "http://redpanda:8081")
    ensure_topics(bootstrap)
    producer = RecordProducer(bootstrap, registry)
    tracker = ChangeTracker()
    log.info("primed with %d known values", prime(tracker, bootstrap, registry))

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        observations, errors = load_once(fetch, os.environ.get("FRED_API_KEY"), datetime.now(UTC))
        new = tracker.changed(observations)
        for obs in new:
            producer.send(DAILY.name, obs)
        producer.flush()
        log.info("loaded %d rows, sent %d new or revised", len(observations), len(new))
        run_ns = time.time_ns()
        health.set(
            "ok" if not errors else "degraded",
            sent=len(new),
            errors=errors,
            last_run_ns=run_ns,
            next_run_ns=run_ns + POLL_S * 1_000_000_000,
            rows_by_source=rows_by_source(observations),
            new_by_source=rows_by_source(new),
            first_prints=tracker.first_prints,
            revisions=tracker.revisions,
        )
        stop.wait(POLL_S)
