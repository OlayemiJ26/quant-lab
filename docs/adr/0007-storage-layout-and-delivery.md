# 0007: Storage layout and delivery into kdb and Parquet

Date: 2026-12-21. Status: accepted.

## Context
Every market-data topic is stored twice: in KDB-X for fast intraday queries and in Parquet on
S3 for full history. Both consumers read at least once, so a record can arrive twice after a
crash, and bars can be re-sent after a bar-builder restart (ADR 0006).

## Decision
**kdb.** One RDB process holds today in memory; one HDB process serves past days from a
date-partitioned database. Trades and quotes are appended; bars are keyed by
(sym, venue, time) and upserted, so a repeated bar replaces itself. At midnight UTC the RDB
saves the finished day with `.Q.dpft`, removing exact repeats with `distinct`, then tells the
HDB to reload. The kdb handler sends batches (up to 5,000 rows or 100 ms) and stores Kafka
offsets only after the RDB accepts a batch.

**Parquet.** `<dataset>/venue=/symbol=/date=/hour=/part-<partition>-<first offset>.parquet`,
zstd-compressed. Trades and quotes are filed by receive time, so reading an hour back replays
it in arrival order, which is what the bar builder needs to reproduce live bars exactly.
Bars are filed by start time. An hour's buffer is written 5 minutes after the hour ends;
offsets are committed only up to the first record not yet in a file. File names come from
Kafka offsets, so a rewrite after a crash overwrites the same file instead of adding one.

## Options considered
- **Keyed trade table in kdb** (dedupe on insert): exact at all times, but hashing millions
  of keys costs memory under the 16 GB cap. Chosen instead: append, and drop repeats at end
  of day. Intraday counts can be slightly high for a few seconds after a handler crash.
- **Filing raw data by exchange time:** more natural for analysts, but Binance quotes have no
  exchange time, and replay would no longer follow arrival order.
- **Kafka Connect S3 sink:** standard, but another JVM service to run, and less to show.

## Trade-offs accepted
Bar files in Parquet may hold a bar more than once after a bar-builder restart; readers keep
the last row per (venue, symbol, interval, start). Data for a past day that arrives after its
end of day stays in the RDB until the next restart: rare, and visible in `.qlab.stats`.
