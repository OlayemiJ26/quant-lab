"""What the Data and ops page shows: service health, consumer lag, kdb memory and latency,
and storage used. Each part is collected separately, so one failing part shows as an error
next to the others instead of failing the page.
"""

from __future__ import annotations

import json
import time
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pyarrow.fs as pafs

from qlab_services.bus.topics import BARS_1M, BARS_1S, DAILY, QUOTES, TRADES

CONSUMERS = {
    "kdb-handler": [TRADES.name, QUOTES.name, BARS_1S.name, BARS_1M.name, DAILY.name],
    "bar-builder": [TRADES.name],
    "archiver": [TRADES.name, QUOTES.name, BARS_1S.name, BARS_1M.name, DAILY.name],
}


def parse_health_urls(text: str) -> dict[str, str]:
    """``"ingest=http://ingest:8000/health,archiver=http://archiver:8000/health"``."""
    out = {}
    for part in filter(None, (p.strip() for p in text.split(","))):
        name, _, url = part.partition("=")
        if not url:
            raise ValueError(f"health url entry {part!r} must be name=url")
        out[name.strip()] = url.strip()
    return out


def fetch_health(urls: dict[str, str], timeout_s: float = 2.0) -> dict[str, Any]:
    def one(url: str) -> dict[str, Any]:
        try:
            with urllib.request.urlopen(url, timeout=timeout_s) as resp:
                body: dict[str, Any] = json.loads(resp.read())
                return body
        except Exception as err:
            return {"status": "unreachable", "error": str(err)}

    if not urls:
        return {}
    with ThreadPoolExecutor(max_workers=len(urls)) as pool:
        results = pool.map(one, urls.values())
        return dict(zip(urls, results, strict=True))


def consumer_lag(bootstrap: str, consumers: dict[str, list[str]] = CONSUMERS) -> dict[str, Any]:
    """Messages not yet processed, per consumer group and topic (high mark minus committed)."""
    from confluent_kafka import Consumer, TopicPartition

    out: dict[str, Any] = {}
    for group, topics in consumers.items():
        c = Consumer(
            {"bootstrap.servers": bootstrap, "group.id": group, "enable.auto.commit": False}
        )
        try:
            meta = c.list_topics(timeout=5)
            per_topic: dict[str, int] = {}
            for topic in topics:
                if topic not in meta.topics:
                    continue
                parts = [TopicPartition(topic, p) for p in meta.topics[topic].partitions]
                for tp in c.committed(parts, timeout=5):
                    low, high = c.get_watermark_offsets(tp, timeout=5, cached=False)
                    done = tp.offset if tp.offset >= 0 else low
                    per_topic[topic] = per_topic.get(topic, 0) + max(0, high - done)
            out[group] = {"topics": per_topic, "total": sum(per_topic.values())}
        except Exception as err:
            out[group] = {"error": str(err)}
        finally:
            c.close()
    return out


def storage_used(filesystem: pafs.FileSystem, bucket: str) -> dict[str, Any]:
    infos = filesystem.get_file_info(
        pafs.FileSelector(bucket, recursive=True, allow_not_found=True)
    )
    by_dataset: dict[str, int] = {}
    files = 0
    for info in infos:
        if info.type != pafs.FileType.File:
            continue
        files += 1
        rel = info.path[len(bucket) :].lstrip("/")
        name = rel.split("/", 1)[0]
        by_dataset[name] = by_dataset.get(name, 0) + (info.size or 0)
    return {
        "bucket": bucket,
        "files": files,
        "bytes": sum(by_dataset.values()),
        "by_dataset": by_dataset,
    }


class Cached:
    """Calls ``fn`` at most once per ``ttl_s``; the Data and ops page polls."""

    def __init__(
        self, fn: Callable[[], Any], ttl_s: float, clock: Callable[[], float] = time.monotonic
    ):
        self.fn, self.ttl_s, self.clock = fn, ttl_s, clock
        self._value: Any = None
        self._at = float("-inf")

    def __call__(self) -> Any:
        now = self.clock()
        if now - self._at >= self.ttl_s:
            try:
                self._value = self.fn()
            except Exception as err:
                self._value = {"error": str(err)}
            self._at = now
        return self._value
