"""Topic names and settings, and a one-shot command that creates them.

python -m qlab_services.bus.topics
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DAY_MS = 24 * 60 * 60 * 1000


@dataclass(frozen=True)
class TopicSpec:
    name: str
    retention_days: int
    partitions: int = 6


TRADES = TopicSpec("md.trades.v1", retention_days=7)
QUOTES = TopicSpec("md.quotes.v1", retention_days=7)
BARS_1S = TopicSpec("md.bars.1s.v1", retention_days=30)
BARS_1M = TopicSpec("md.bars.1m.v1", retention_days=30)
DAILY = TopicSpec("md.daily.v1", retention_days=90)
BONDS = TopicSpec("md.bond.v1", retention_days=90, partitions=1)
# Company facts from SEC filings: archived to Parquet only (no kdb table; ADR 0012).
FACTS = TopicSpec("md.fact.v1", retention_days=90, partitions=1)
HEALTH = TopicSpec("ops.health.v1", retention_days=7)
ALL_TOPICS = (TRADES, QUOTES, BARS_1S, BARS_1M, DAILY, BONDS, FACTS, HEALTH)


def ensure_topics(bootstrap: str, specs: tuple[TopicSpec, ...] = ALL_TOPICS) -> list[str]:
    """Create any topic that does not exist yet. Returns the names created."""
    from confluent_kafka.admin import (  # type: ignore[attr-defined]  # stubs omit NewTopic
        AdminClient,
        NewTopic,
    )

    admin = AdminClient({"bootstrap.servers": bootstrap})
    existing = set(admin.list_topics(timeout=10).topics)
    missing = [s for s in specs if s.name not in existing]
    if not missing:
        return []
    futures = admin.create_topics(
        [
            NewTopic(
                s.name,
                num_partitions=s.partitions,
                replication_factor=1,
                config={"retention.ms": str(s.retention_days * DAY_MS)},
            )
            for s in missing
        ]
    )
    for f in futures.values():
        f.result(timeout=30)
    return [s.name for s in missing]


if __name__ == "__main__":
    created = ensure_topics(os.environ.get("KAFKA_BOOTSTRAP", "localhost:19092"))
    print("created:", ", ".join(created) or "nothing, all topics exist")
