# 0005: Avro records with a schema registry

Date: 2026-12-18. Status: accepted.

## Context
Five topics are written and read by several services, and the schemas will change as sections are added.

## Decision
Records are Avro, with schemas generated from the `qcore.data` models and registered in Redpanda's schema registry under backward-compatible rules. Topic names carry a major version (`md.trades.v1`).

## Options considered
- **JSON:** readable and easy, but no enforced schema, so a renamed field breaks consumers silently, and larger on the wire.
- **Protobuf:** equally strong typing; Avro chosen because Parquet and the Python Kafka ecosystem handle it with less code.

## Trade-offs accepted
Messages are not human-readable without the registry; Redpanda Console decodes them for debugging.
