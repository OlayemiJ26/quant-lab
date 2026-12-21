"""Thin wrappers over confluent-kafka: Avro producer and consumer for our records."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from confluent_kafka import Consumer, KafkaError, Message, Producer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer, AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext

from qcore.data import Bar, Quote, Trade, Venue
from qlab_services.bus import schemas, topics

log = logging.getLogger(__name__)

Record = Trade | Quote | Bar

# topic -> (schema, to_dict, from_dict)
_CODECS: dict[str, tuple[dict[str, Any], Callable[..., Any], Callable[..., Any]]] = {
    topics.TRADES.name: (schemas.TRADE_SCHEMA, schemas.trade_to_dict, schemas.trade_from_dict),
    topics.QUOTES.name: (schemas.QUOTE_SCHEMA, schemas.quote_to_dict, schemas.quote_from_dict),
    topics.BARS_1S.name: (schemas.BAR_SCHEMA, schemas.bar_to_dict, schemas.bar_from_dict),
    topics.BARS_1M.name: (schemas.BAR_SCHEMA, schemas.bar_to_dict, schemas.bar_from_dict),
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
        self._producer.produce(
            topic,
            key=record_key(record.venue, record.symbol),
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
    """Reads Avro records from one topic. Offsets are stored only after processing."""

    def __init__(self, bootstrap: str, registry_url: str, group: str, topic: str) -> None:
        schema, _, from_dict = _CODECS[topic]
        registry = SchemaRegistryClient({"url": registry_url})
        self.topic = topic
        self._deserializer = AvroDeserializer(registry, json.dumps(schema), from_dict)
        self._consumer = Consumer(
            {
                "bootstrap.servers": bootstrap,
                "group.id": group,
                "auto.offset.reset": "earliest",
                "enable.auto.offset.store": False,  # we store after handling each record
            }
        )
        self._consumer.subscribe([topic])

    def poll(self, timeout_s: float) -> tuple[Record, Message] | None:
        msg = self._consumer.poll(timeout_s)
        if msg is None:
            return None
        if msg.error():
            log.warning("consumer error: %s", msg.error())
            return None
        record = self._deserializer(
            msg.value(), SerializationContext(self.topic, MessageField.VALUE)
        )
        return record, msg

    def done(self, msg: Message) -> None:
        """Mark ``msg`` handled; its offset is committed on the next auto-commit."""
        self._consumer.store_offsets(msg)

    def close(self) -> None:
        self._consumer.close()
