"""The kdb handler: reads trades, quotes and bars from Redpanda into the KDB-X RDB."""

from __future__ import annotations

import logging
import os
import signal
import sys
import threading
import time
from datetime import UTC, datetime
from typing import Any

from qlab_runtime import HealthServer, HealthState, configure_logging
from qlab_services.bus.kafka import RecordConsumer
from qlab_services.bus.topics import BONDS, DAILY, ensure_topics
from qlab_services.ingest.pipeline import backoff_delay
from qlab_services.kdb_handler.batcher import KdbBatcher
from qlab_services.kdb_handler.columns import TOPIC_TABLE, to_q

REPLAY_MARGIN_S = 0  # from midnight exactly: earlier rows are already saved in the HDB

log = logging.getLogger("kdb-handler")


class KdbConnection:
    """One IPC connection to the RDB, reopened on demand."""

    def __init__(self, host: str, port: int) -> None:
        self.host, self.port = host, port
        self._conn: Any = None

    def send(self, table: str, columns: dict[str, Any]) -> None:
        import pykx as kx

        if self._conn is None:
            self._conn = kx.SyncQConnection(self.host, self.port, timeout=10.0)
        try:
            self._conn(".qlab.upd", kx.SymbolAtom(table), to_q(columns))
        except Exception:
            self.close()
            raise

    def stats(self, connect: bool = False) -> dict[str, Any]:
        import pykx as kx

        if self._conn is None:
            if not connect:
                return {}
            self._conn = kx.SyncQConnection(self.host, self.port, timeout=10.0)
        try:
            raw = self._conn(".qlab.stats[]").py()
        except Exception:
            self.close()
            raise
        return {
            str(k): v if isinstance(v, int | float | dict | list) else str(v)
            for k, v in raw.items()
        }

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None


def replay_from_midnight_s(stats: dict[str, Any], now: datetime) -> float | None:
    """How far back to read Kafka when the RDB is empty: to midnight UTC, so the whole day
    is reloaded after an RDB restart (ADR 0009). None when the RDB already holds rows."""
    rows = stats.get("rows")
    # A table-name dictionary from current RDBs; a bare list of counts from older ones.
    counts = list(rows.values()) if isinstance(rows, dict) else rows
    if not isinstance(counts, list) or not counts:
        log.warning("cannot tell whether the RDB is empty (rows=%r); not reloading", rows)
        return None
    if sum(int(n) for n in counts) > 0:
        return None
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return (now - midnight).total_seconds() + REPLAY_MARGIN_S


def rewind_plan(midnight_s: float, topics: list[str]) -> dict[str, float]:
    """Market data back to midnight; daily series and bond prices back to the start of
    their retention.

    Those rows are filed by publication date, and a lost RDB loses every day's prints whose
    end of day had not run; there are hundreds per day at most, so all are read again.
    Keys (series or CUSIP, date, publication time) make the re-reads harmless."""
    full = {DAILY.name: DAILY.retention_days, BONDS.name: BONDS.retention_days}
    return {t: (full[t] * 86_400 if t in full else midnight_s) for t in topics}


def rdb_restarted(first: dict[str, Any], current: dict[str, Any]) -> bool:
    """The RDB records when it started; a different value means it restarted under us.

    A start time appearing where there was none also counts: the handler may first have
    talked to an older RDB without the field, or to none at all, during a deploy."""
    a, b = first.get("started"), current.get("started")
    return b is not None and a != b


def wait_for_rdb(
    kdb: KdbConnection, stop: threading.Event, timeout_s: float = 120.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while not stop.is_set():
        try:
            return kdb.stats(connect=True)
        except Exception as err:
            if time.monotonic() > deadline:
                log.warning(
                    "RDB not reachable after %.0f s (%s); starting without replay", timeout_s, err
                )
                return {}
            stop.wait(2.0)
    return {}


def main() -> None:
    os.environ.setdefault("PYKX_UNLICENSED", "true")  # IPC only; the RDB holds the licence
    configure_logging("kdb-handler", os.environ.get("LOG_LEVEL", "INFO"))
    health = HealthState(service="kdb-handler")
    HealthServer(health, port=int(os.environ.get("HEALTH_PORT", "8000"))).start()

    bootstrap = os.environ.get("KAFKA_BOOTSTRAP", "redpanda:9092")
    ensure_topics(bootstrap)
    kdb = KdbConnection(
        os.environ.get("KDB_HOST", "kdb-rdb"), int(os.environ.get("KDB_PORT", "5010"))
    )
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    # An empty RDB (fresh start or restart) means today's rows are gone from memory: read
    # Kafka again from midnight UTC. Rows from earlier days are already in the HDB.
    first_stats = wait_for_rdb(kdb, stop)
    rewind_s = replay_from_midnight_s(first_stats, datetime.now(UTC))
    if rewind_s is not None:
        log.info("RDB is empty: reloading today from Kafka (%.0f s back)", rewind_s)
    consumer = RecordConsumer(
        bootstrap,
        os.environ.get("SCHEMA_REGISTRY_URL", "http://redpanda:8081"),
        group="kdb-handler",
        topic=list(TOPIC_TABLE),
        rewind_s=None if rewind_s is None else rewind_plan(rewind_s, list(TOPIC_TABLE)),
    )
    batcher = KdbBatcher(kdb.send)
    exit_code = 0

    failures = 0
    next_report = time.monotonic()
    while not stop.is_set():
        if batcher.size < batcher.max_rows:
            polled = consumer.poll(0.05)
            if polled is not None:
                record, msg = polled
                batcher.add(msg.topic() or "", record, msg)
        if batcher.due():
            try:
                for msg in batcher.flush():
                    consumer.done(msg)
                failures = 0
            except Exception as err:
                failures += 1
                delay = backoff_delay(min(failures, 5))
                log.warning("kdb send failed (%s); retrying in %.1f s", err, delay)
                health.set("degraded", last_error=str(err))
                stop.wait(delay)
        if time.monotonic() >= next_report:
            next_report += 5.0
            try:
                kdb_stats = kdb.stats(connect=True)
            except Exception as err:
                kdb_stats = {"error": str(err)}
            if rdb_restarted(first_stats, kdb_stats):
                # Exit on purpose: Docker restarts the handler, which finds the RDB empty and
                # reloads today. Unsent rows were never acknowledged, so Kafka keeps them.
                log.warning("RDB restarted; exiting so the handler restarts and reloads today")
                exit_code = 3
                break
            if failures == 0:
                health.set("ok", rows_sent=batcher.rows_sent, kdb=kdb_stats)
    consumer.close()
    kdb.close()
    if exit_code:
        sys.exit(exit_code)
