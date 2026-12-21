# 0002: Redpanda as the Kafka-compatible bus

Date: 2026-12-18. Status: accepted.

## Context
Feeds must be decoupled from consumers, replayable for demos, and run on one small server.

## Decision
Redpanda Community Edition, single node, speaking the Kafka API, with its built-in schema registry. Free to use in production on up to 50 cores (licence checked 2026-12-18).

## Options considered
- **Apache Kafka (KRaft):** the reference implementation and fully open source, but heavier on a small server and needs a separate schema registry.
- **No bus (write straight to kdb):** simpler, but loses replay and couples every consumer to the feed handler.

## Trade-offs accepted
Redpanda's community licence is source-available, not open source. Clients use the standard Kafka protocol, so moving to Apache Kafka later changes configuration, not code.
