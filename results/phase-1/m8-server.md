# Milestone 8: live server measurements

**Run:** 27 Dec 2026, 15:46–16:16 UTC (30 minutes, a sample every 10 s, 175 samples, 4 failed).
**Machine:** Hetzner Cloud CPX52, Helsinki: 12 vCPU (AMD EPYC Genoa), 23 GB RAM, Ubuntu 24.04.
**Feeds:** Binance (10 USDT pairs, trades and best bid/offer) and Coinbase (BTC, ETH, SOL ticker).
**Command:** `python3 tools/measure_server.py --minutes 30`
**Raw output:** [m8-server-20261227T1546Z.json](m8-server-20261227T1546Z.json)

| Measure | Typical (median of samples) | Range over the run | Target |
|---|---|---|---|
| Exchange time to arrival in kdb, p50 | 277 ms | 237–411 ms | |
| Exchange time to arrival in kdb, p95 | 711 ms | 511–1,937 ms | under 1,000 ms |
| Exchange time to arrival in kdb, p99 | 958 ms | 592–2,136 ms | |
| Messages per second, all feeds | 162 | 29–2,335 | |
| Age of the newest closed 1-minute bar | 33 s | 3–63 s | under 60 s plus close delay |
| Services healthy | 5 of 5 throughout | | all |

Each latency sample is a percentile over the RDB's last 10,000 trades, measured from the
exchange's own timestamp to the moment `.qlab.upd` runs in kdb. It therefore includes the
network from Binance to Helsinki, Kafka, and the kdb handler's batching.

**At the end of the run:** kdb heap 2.6 GB of the 16 GB community cap, holding 3.6 million
trades and 13.7 million quotes for the day so far; 3.2 GB on S3 (Parquet archive).
Largest consumer lag: kdb handler 4,501 messages, bar builder 1,299, archiver 424,662
(the archiver writes an hour at a time by design, so its lag grows and falls each hour).

## What the numbers show

- **The p95 target is met in normal running** (median 711 ms). It was missed once: at 16:04,
  a burst of 2,196 messages a second pushed p95 to 1.9 s for about a minute before it
  recovered to around 530 ms. The kdb handler sends in batches, so a burst queues briefly;
  sizing batches by count as well as time is the obvious next step if this matters.
- **The 4 failed samples** were the API returning 503 when two requests shared one kdb
  connection at the same moment. Found during this run, fixed the same day (one request at
  a time per connection), with a test.
- **Bar age** is 0–60 s by design: the dashboard shows the last *closed* 1-minute bar, plus a
  few seconds for it to be built. The Live column (best bid/offer) is the fresh price.

## Incidents during the deployment (22–27 Dec)

- Out-of-memory kills on 25 Dec (kdb) and 26 Dec (Redpanda), so end of day did not save
  those days. Fixed by capping Redpanda at 3 GB and making end of day retry and catch up
  one day at a time. The lost days were rebuilt from the Parquet archive with
  `stack.sh backfill` (ADR 0009 and docs/deploy.md).
