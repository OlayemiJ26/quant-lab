# 0008: The API: one snapshot per page, replay rules, and where each endpoint reads

Date: 2026-12-22. Status: accepted.

## Context
The dashboard's panels must agree on the time they show, in live mode and when replaying a
past moment. A replay must give the same answer every time (an acceptance criterion), and it
must show only what was known then: no bar that had not closed, no daily print published
later, no revision made afterwards.

## Decision
**One snapshot endpoint.** `GET /v1/snapshot` returns everything Markets overview shows at one
`as_of`: the crypto table, rates, FX and alerts. Without `as_of` it is live (the server's
clock); with it, a replay. The figures are computed by pure functions in `qcore.markets` from
records filtered by when they were *known*: a bar once its window closed, a daily value once
published. Nothing in `qcore.markets` reads a clock.

**Replays are at least 10 minutes old, and cached.** Late rows can reach kdb a few seconds after
the bar builder's lateness window; ten minutes leaves a wide margin, after which the stored
data for that moment no longer changes. The most recent 64 replay answers are cached.

**Where each endpoint reads.** Snapshots and bar history read kdb: the RDB for today and the HDB
for earlier days, merged by key (the RDB copy wins in the moment end of day runs). Hourly bars
from trades read Parquet, preferring the bulk Binance archive for a day when it has that day
and otherwise the live archiver's files, never both (they would double count). Daily series
history can return every print, or only what was known at an `as_of`.

**Data and ops.** `GET /v1/ops` gathers each service's `/health`, consumer lag per group and
topic (high-water mark minus committed offset), kdb row counts, memory against the 16 GB
cap, exchange-to-kdb latency for the last 10,000 trades (measured in the RDB when a batch is
inserted), and bytes stored per dataset on S3. Each part fails on its own, so the page still
shows the rest. Results are cached for 5 seconds (storage for 5 minutes).

**Queries.** The q functions are fixed strings in `api/store.py`; request values reach q only
as typed arguments (symbols, longs), never as query text. Times cross the wire as raw longs and
are cast in q, as in the feed handler (ADR 0007).

## Consequences
- The z-score needs 24 hours of hourly bars, so a fresh install shows none for its first day.
- US series are checked against a Monday-to-Friday calendar until a US (SIFMA) holiday calendar
  is added, so a US holiday can show as "not yet published".
- End of day writes only tables that had rows, so the HDB runs `.Q.chk` on every reload to add
  empty copies; without it q cannot query a table missing from any day.
- An unreachable kdb gives 503 with the reason, not a crash.

## Alternatives considered
- **Separate endpoints per panel.** Simpler to write, but panels could disagree on time.
- **Snapshots from Parquet only.** One store, but full-day scans for every page load are too slow
  for live mode; kdb is there for exactly this.
