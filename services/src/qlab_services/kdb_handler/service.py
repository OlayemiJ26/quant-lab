"""The kdb handler: reads trades, quotes and bars from Redpanda into the KDB-X RDB."""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from typing import Any

from qlab_runtime import HealthServer, HealthState, configure_logging
from qlab_services.bus.kafka import RecordConsumer
from qlab_services.bus.topics import ensure_topics
from qlab_services.ingest.pipeline import backoff_delay
from qlab_services.kdb_handler.batcher import KdbBatcher
from qlab_services.kdb_handler.columns import TOPIC_TABLE, to_q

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

    def stats(self) -> dict[str, Any]:
        if self._conn is None:
            return {}
        raw = self._conn(".qlab.stats[]").py()
        return {str(k): v if isinstance(v, int | float | dict) else str(v) for k, v in raw.items()}

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None


def main() -> None:
    os.environ.setdefault("PYKX_UNLICENSED", "true")  # IPC only; the RDB holds the licence
    configure_logging("kdb-handler", os.environ.get("LOG_LEVEL", "INFO"))
    health = HealthState(service="kdb-handler")
    HealthServer(health, port=int(os.environ.get("HEALTH_PORT", "8000"))).start()

    bootstrap = os.environ.get("KAFKA_BOOTSTRAP", "redpanda:9092")
    ensure_topics(bootstrap)
    consumer = RecordConsumer(
        bootstrap,
        os.environ.get("SCHEMA_REGISTRY_URL", "http://redpanda:8081"),
        group="kdb-handler",
        topic=list(TOPIC_TABLE),
    )
    kdb = KdbConnection(
        os.environ.get("KDB_HOST", "kdb-rdb"), int(os.environ.get("KDB_PORT", "5010"))
    )
    batcher = KdbBatcher(kdb.send)

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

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
                kdb_stats = kdb.stats()
            except Exception as err:
                kdb_stats = {"error": str(err)}
            if failures == 0:
                health.set("ok", rows_sent=batcher.rows_sent, kdb=kdb_stats)
    consumer.close()
    kdb.close()
