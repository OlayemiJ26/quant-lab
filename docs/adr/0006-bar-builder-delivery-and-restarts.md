# 0006: Bar builder delivery guarantees and restarts

Date: 2026-12-21. Status: accepted; restart fix added in milestone 4 (see Update).

## Context
The bar builder keeps open windows in memory. It reads trades from `md.trades.v1` and
writes bars to `md.bars.1s.v1` and `md.bars.1m.v1`.

## Decision
- **At least once.** A trade's offset is stored only after the builder has taken it in, and the
  producer is idempotent, so producer retries never duplicate a bar.
- **Restarts lose open windows.** After a restart the builder starts empty, so the first bar for
  each symbol may be partial, and a bar may be written twice if the service stopped after
  sending it but before its offset was committed.
- **Bars are keyed by (venue, symbol, interval, start).** Downstream stores (kdb, Parquet)
  upsert on that key, so a repeated bar replaces itself rather than double counting.

## Options considered
- **Exactly-once with Kafka transactions:** removes repeats but not partial bars, and adds
  complexity to every consumer.
- **Rebuild on start by re-reading the last few minutes of trades:** fixes partial bars; planned
  for milestone 4, when the kdb handler gives a cheap way to find the last complete bar.

## Trade-offs accepted
Until milestone 4, a restart can leave one partial bar per symbol per interval. It is visible
on the Data and ops page as a gap in trade counts and is never silent.

## Update (milestone 4)
On every start the bar builder now rewinds its consumer 180 seconds (by Kafka message time)
and rebuilds the open windows from those trades. Bars that start in the first 10 seconds of
the rewound period, or before it, are skipped because they would miss earlier trades. The
1-second clock only closes windows once the consumer has caught up, so replayed windows close
on replayed trade times, exactly as they did live.
