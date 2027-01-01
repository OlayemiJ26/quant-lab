# Architecture decision records

Each record states the decision, the options weighed, and the trade-off accepted. They feed the "system design decisions" part of each section's docs.

| # | Decision | Status |
| --- | --- | --- |
| [0001](0001-monorepo-and-stack.md) | One monorepo: `qcore` + FastAPI + Next.js | Accepted |
| [0002](0002-redpanda-as-kafka.md) | Redpanda as the Kafka-compatible bus | Accepted |
| [0003](0003-kdb-x-only-in-phase-1.md) | KDB-X as the only intraday store in Phase 1 | Accepted |
| [0004](0004-seaweedfs-for-s3.md) | SeaweedFS for S3-compatible storage | Accepted |
| [0005](0005-avro-with-schema-registry.md) | Avro records with a schema registry | Accepted |
| [0006](0006-bar-builder-delivery-and-restarts.md) | Bar builder: at least once; rewind on restart rebuilds open windows | Accepted, updated in M4 |
| [0007](0007-storage-layout-and-delivery.md) | Storage: kdb RDB/HDB and hourly Parquet on S3, at-least-once with idempotent writes | Accepted |
| [0008](0008-api-snapshot-and-history.md) | API: one snapshot call plus history from kdb and Parquet | Accepted |
| [0009](0009-reload-today-after-rdb-restart.md) | Reload today from Kafka after an RDB restart | Accepted, updated 27 Dec |
| [0010](0010-curve-points-and-bond-prices.md) | Curve points as daily observations; bond prices as their own record | Accepted |
| [0011](0011-rates-and-fx-pages-computed-on-request.md) | Rates and FX pages computed on request from stored inputs | Accepted |
| [0012](0012-company-facts-and-publication-times.md) | Company facts as their own record; publication times for monthly and lagged sources | Accepted |
