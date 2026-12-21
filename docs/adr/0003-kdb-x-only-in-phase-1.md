# 0003: KDB-X as the only intraday store in Phase 1

Date: 2026-12-18. Status: accepted.

## Context
Banks and funds use kdb+/q for tick data, and the portfolio targets those roles. QuestDB was also on the shortlist.

## Decision
KDB-X Community Edition only. Today's data in memory; end-of-day write-down to a date-partitioned on-disk database. QuestDB is not built.

## Options considered
- **QuestDB:** Apache-licensed SQL time-series database, easy to run; a strong alternative and the fallback if the KDB-X licence becomes a problem.
- **Both:** shows breadth, but doubles ingestion, schemas and tests for no new capability.

## Trade-offs accepted
Community Edition caps q at 16 GB of RAM and needs a registered licence key; this limits symbols and days held in memory and is shown on the Data and ops page.
