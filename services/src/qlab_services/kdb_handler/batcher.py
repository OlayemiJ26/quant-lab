"""Collect records per table and send them to kdb in batches.

Sending one record at a time would mean one network round trip per trade; batching sends
thousands of rows per call. Offsets are stored only after kdb has accepted a batch, so a
crash re-sends at most one batch (the RDB drops exact repeats at end of day).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from qlab_services.kdb_handler.columns import TOPIC_TABLE, columns_for

Sender = Callable[[str, dict[str, Any]], None]  # (table, columns) -> None, raises on failure


class KdbBatcher:
    def __init__(
        self,
        send: Sender,
        max_rows: int = 5_000,
        max_age_s: float = 0.1,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.send = send
        self.max_rows = max_rows
        self.max_age_s = max_age_s
        self.clock = clock
        self._rows: dict[str, list[Any]] = {}
        self._pending: list[Any] = []  # opaque message handles, released after a flush
        self._oldest: float | None = None
        self.rows_sent: dict[str, int] = dict.fromkeys(TOPIC_TABLE.values(), 0)

    def add(self, topic: str, record: Any, handle: Any) -> None:
        self._rows.setdefault(TOPIC_TABLE[topic], []).append(record)
        self._pending.append(handle)
        if self._oldest is None:
            self._oldest = self.clock()

    @property
    def size(self) -> int:
        return len(self._pending)

    def due(self) -> bool:
        if not self._pending:
            return False
        assert self._oldest is not None
        return self.size >= self.max_rows or self.clock() - self._oldest >= self.max_age_s

    def flush(self) -> list[Any]:
        """Send every table's rows. Returns the handles now safe to commit.

        If a send fails, nothing is cleared and the exception propagates, so the same
        batch is retried after reconnecting.
        """
        for table, rows in self._rows.items():
            if rows:
                self.send(table, columns_for(table, rows))
        for table, rows in self._rows.items():
            self.rows_sent[table] += len(rows)
        done, self._pending, self._rows, self._oldest = self._pending, [], {}, None
        return done
