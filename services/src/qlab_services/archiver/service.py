"""The archiver: writes every market-data topic to hourly Parquet files on S3."""

from __future__ import annotations

import logging
import os
import signal
import threading
import time

from pyarrow import fs

from qlab_runtime import HealthServer, HealthState, configure_logging
from qlab_services.archiver.buffers import ArchiveBuffers, WrittenFile
from qlab_services.archiver.layout import DATASET
from qlab_services.bus.kafka import RecordConsumer
from qlab_services.bus.topics import ensure_topics

log = logging.getLogger("archiver")


def s3_filesystem() -> tuple[fs.FileSystem, str]:
    """The S3 store and bucket from the environment. Connects lazily, on first use."""
    endpoint = os.environ.get("S3_ENDPOINT", "http://s3:8333")
    scheme, _, host = endpoint.partition("://")
    s3 = fs.S3FileSystem(
        endpoint_override=host,
        scheme=scheme,
        region="us-east-1",
        allow_bucket_creation=True,
        access_key=os.environ.get("S3_ACCESS_KEY"),
        secret_key=os.environ.get("S3_SECRET_KEY"),
    )
    return s3, os.environ.get("S3_BUCKET_RAW", "quantlab-raw")


def s3_from_env() -> tuple[fs.FileSystem, str]:
    s3, bucket = s3_filesystem()
    s3.create_dir(bucket)  # creates the bucket if it does not exist
    return s3, bucket


def main() -> None:
    configure_logging("archiver", os.environ.get("LOG_LEVEL", "INFO"))
    health = HealthState(service="archiver")
    HealthServer(health, port=int(os.environ.get("HEALTH_PORT", "8000"))).start()

    bootstrap = os.environ.get("KAFKA_BOOTSTRAP", "redpanda:9092")
    ensure_topics(bootstrap)
    consumer = RecordConsumer(
        bootstrap,
        os.environ.get("SCHEMA_REGISTRY_URL", "http://redpanda:8081"),
        group="archiver",
        topic=list(DATASET),
    )
    filesystem, bucket = s3_from_env()
    buffers = ArchiveBuffers(
        filesystem, bucket, on_write=lambda f: log.info("wrote %s (%d rows)", f.path, f.rows)
    )

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    next_check = time.monotonic()
    while not stop.is_set():
        polled = consumer.poll(0.2)
        if polled is not None:
            record, msg = polled
            buffers.add(msg.topic() or "", record, msg.partition() or 0, msg.offset() or 0)
        if time.monotonic() >= next_check:
            next_check += 5.0
            buffers.flush_due(time.time_ns())
            consumer.store(buffers.safe_offsets())
            health.set("ok", files_written=buffers.files_written, rows_written=buffers.rows_written)
    buffers.flush_all()
    consumer.store(buffers.safe_offsets())
    consumer.close()


__all__ = ["WrittenFile", "main"]
