"""Thin wrappers over confluent-kafka: Avro producer and consumer for our records."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from typing import Any

from confluent_kafka import Consumer, KafkaError, Message, Producer, TopicPartition
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer, AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext

from qcore.data import Bar, BondPrice, CompanyFact, DailyObservation, Quote, Trade, Venue
from qlab_services.bus import schemas, topics

log = logging.getLogger(__name__)

Record = Trade | Quote | Bar | DailyObservation | BondPrice | CompanyFact

# topic -> (schema, to_dict, from_dict)
_CODECS: dict[str, tuple[dict[str, Any], Callable[..., Any], Callable[..., Any]]] = {
    topics.TRADES.name: (schemas.TRADE_SCHEMA, schemas.trade_to_dict, schemas.trade_from_dict),
    topics.QUOTES.name: (schemas.QUOTE_SCHEMA, schemas.quote_to_dict, schemas.quote_from_dict),
    topics.BARS_1S.name: (schemas.BAR_SCHEMA, schemas.bar_to_dict, schemas.bar_from_dict),
    topics.BARS_1M.name: (schemas.BAR_SCHEMA, schemas.bar_to_dict, schemas.bar_from_dict),
    topics.DAILY.name: (schemas.DAILY_SCHEMA, schemas.daily_to_dict, schemas.daily_from_dict),
    topics.BONDS.name: (schemas.BOND_SCHEMA, schemas.bond_to_dict, schemas.bond_from_dict),
    topics.FACTS.name: (schemas.FACT_SCHEMA, schemas.fact_to_dict, schemas.fact_from_dict),
}


def record_key(venue: Venue, symbol: str) -> bytes:
    """Partition key: one symbol on one venue always lands on one partition, in order."""
    return f"{venue.value}:{symbol}".encode()


class RecordProducer:
    """Sends records to their topics as Avro, registering schemas on first use."""

    def __init__(self, bootstrap: str, registry_url: str) -> None:
        self._producer = Producer(
            {
                "bootstrap.servers": bootstrap,
                "enable.idempotence": True,  # no duplicates from producer retries
                "linger.ms": 5,
                "compression.type": "zstd",
            }
        )
        registry = SchemaRegistryClient({"url": registry_url})
        self._serializers = {
            topic: AvroSerializer(registry, json.dumps(schema), to_dict)
            for topic, (schema, to_dict, _) in _CODECS.items()
        }
        self.delivered = 0
        self.failed = 0

    def send(self, topic: str, record: Record) -> None:
        value = self._serializers[topic](record, SerializationContext(topic, MessageField.VALUE))
        if isinstance(record, DailyObservation):
            key = record.series_id.encode()
        elif isinstance(record, BondPrice):
            key = record.cusip.encode()
        elif isinstance(record, CompanyFact):
            key = record.cik.encode()
        else:
            key = record_key(record.venue, record.symbol)
        self._producer.produce(
            topic,
            key=key,
            value=value,
            on_delivery=self._on_delivery,
        )
        self._producer.poll(0)

    def poll(self) -> None:
        self._producer.poll(0)

    def flush(self, timeout_s: float = 10.0) -> int:
        return int(self._producer.flush(timeout_s))

    def _on_delivery(self, err: KafkaError | None, _msg: Message) -> None:
        if err is None:
            self.delivered += 1
        else:
            self.failed += 1
            log.error("delivery failed: %s", err)


class RecordConsumer:
    """Reads Avro records from one or more topics. Offsets are stored only after processing.

    Args:
        rewind_s: If set, each partition assigned to this consumer starts from the first
            message at or after ``now - rewind_s`` instead of the committed offset; a dict
            gives seconds per topic. The bar builder uses this to rebuild the windows it lost
            in a restart (ADR 0006), the kdb handler to reload the RDB (ADR 0009).
    """

    def __init__(
        self,
        bootstrap: str,
        registry_url: str,
        group: str,
        topic: str | list[str],
        rewind_s: float | dict[str, float] | None = None,
    ) -> None:
        topic_list = [topic] if isinstance(topic, str) else list(topic)
        registry = SchemaRegistryClient({"url": registry_url})
        self.topic = topic_list[0]
        self._deserializers = {
            t: AvroDeserializer(registry, json.dumps(_CODECS[t][0]), _CODECS[t][2])
            for t in topic_list
        }
        self._rewind_s = rewind_s
        self._consumer = Consumer(
            {
                "bootstrap.servers": bootstrap,
                "group.id": group,
                "auto.offset.reset": "earliest",
                "enable.auto.offset.store": False,  # we store after handling each record
            }
        )
        self._consumer.subscribe(topic_list, on_assign=self._on_assign)

    def _on_assign(self, consumer: Consumer, partitions: list[TopicPartition]) -> None:
        if self._rewind_s is None:
            return
        rewind = self._rewind_s
        now = time.time()

        def since_ms(topic: str) -> int:
            back = rewind.get(topic, 0.0) if isinstance(rewind, dict) else rewind
            return int((now - back) * 1000)

        found = consumer.offsets_for_times(
            [TopicPartition(p.topic, p.partition, since_ms(p.topic)) for p in partitions],
            timeout=10,
        )
        # No message since then: offset < 0, so fall back to the committed offset.
        consumer.assign(
            [f if f.offset >= 0 else TopicPartition(f.topic, f.partition) for f in found]
        )
        log.info("rewound partitions: %s", self._rewind_s)

    def poll(self, timeout_s: float) -> tuple[Record, Message] | None:
        msg = self._consumer.poll(timeout_s)
        if msg is None:
            return None
        if msg.error():
            log.warning("consumer error: %s", msg.error())
            return None
        topic = msg.topic() or self.topic
        record = self._deserializers[topic](
            msg.value(), SerializationContext(topic, MessageField.VALUE)
        )
        return record, msg

    def done(self, msg: Message) -> None:
        """Mark ``msg`` handled; its offset is committed on the next auto-commit."""
        self._consumer.store_offsets(msg)

    def store(self, offsets: dict[tuple[str, int], int]) -> None:
        """Store explicit next-offsets per (topic, partition); committed on the next auto-commit."""
        if offsets:
            self._consumer.store_offsets(
                offsets=[TopicPartition(t, p, o) for (t, p), o in offsets.items()]
            )

    def close(self) -> None:
        self._consumer.close()
