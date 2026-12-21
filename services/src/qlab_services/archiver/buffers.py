"""Buffer records into hourly files and work out which Kafka offsets are safe to commit.

A Kafka offset may only be committed once every record before it is safely in a file. Each
buffer holds records from one Kafka partition, so the safe offset for a partition is the
first offset of its oldest unwritten buffer (or one past the last record, if none remain).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from pyarrow import fs

from qlab_services.archiver.layout import DATASET, file_name, file_time_ns, partition_dir, to_table

HOUR_NS = 3_600_000_000_000


@dataclass
class _Buffer:
    dataset: str
    directory: str
    kafka_partition: int
    first_offset: int
    hour_end_ns: int
    rows: list[Any] = field(default_factory=list)


@dataclass
class WrittenFile:
    path: str
    rows: int


class ArchiveBuffers:
    """Args:
    filesystem: Where files go (S3 in production, local disk in tests).
    base: Bucket or root folder.
    grace_ns: How long after an hour ends its buffer stays open for late records.
    max_rows: A buffer this big is written early, as an extra part of its hour.
    """

    def __init__(
        self,
        filesystem: fs.FileSystem,
        base: str,
        grace_ns: int = 300 * 10**9,
        max_rows: int = 250_000,
        on_write: Callable[[WrittenFile], None] | None = None,
    ) -> None:
        self.fs = filesystem
        self.base = base.rstrip("/")
        self.grace_ns = grace_ns
        self.max_rows = max_rows
        self.on_write = on_write
        self._buffers: dict[tuple[str, str, int], _Buffer] = {}
        self._next_offset: dict[tuple[str, int], int] = {}  # one past the last record seen
        self.files_written = 0
        self.rows_written = 0

    def add(self, topic: str, record: Any, kafka_partition: int, offset: int) -> None:
        dataset = DATASET[topic]
        directory = partition_dir(dataset, record)
        key = (topic, directory, kafka_partition)
        buf = self._buffers.get(key)
        if buf is None:
            t = file_time_ns(record)
            buf = _Buffer(dataset, directory, kafka_partition, offset, t - t % HOUR_NS + HOUR_NS)
            self._buffers[key] = buf
        buf.rows.append(record)
        self._next_offset[(topic, kafka_partition)] = offset + 1
        if len(buf.rows) >= self.max_rows:
            self._write(key)

    def flush_due(self, now_ns: int) -> int:
        """Write every buffer whose hour ended more than ``grace_ns`` ago."""
        due = [k for k, b in self._buffers.items() if b.hour_end_ns + self.grace_ns <= now_ns]
        for key in due:
            self._write(key)
        return len(due)

    def flush_all(self) -> None:
        for key in list(self._buffers):
            self._write(key)

    def safe_offsets(self) -> dict[tuple[str, int], int]:
        """(topic, partition) -> next offset to commit: everything before it is in a file."""
        safe = dict(self._next_offset)
        for (topic, _, part), buf in self._buffers.items():
            safe[(topic, part)] = min(safe[(topic, part)], buf.first_offset)
        return safe

    def _write(self, key: tuple[str, str, int]) -> None:
        buf = self._buffers.pop(key)
        table: pa.Table = to_table(buf.dataset, buf.rows)
        directory = f"{self.base}/{buf.directory}"
        self.fs.create_dir(directory, recursive=True)
        path = f"{directory}/{file_name(buf.kafka_partition, buf.first_offset)}"
        pq.write_table(table, path, filesystem=self.fs, compression="zstd")
        self.files_written += 1
        self.rows_written += table.num_rows
        if self.on_write:
            self.on_write(WrittenFile(path, table.num_rows))
