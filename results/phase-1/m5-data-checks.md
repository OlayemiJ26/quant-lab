# Milestone 5: measured results

All figures are from one run of the "Data checks (real sources)" workflow:
https://github.com/OlayemiJ26/quant-lab/actions/runs/51055657998 (22 Dec 2026), on a GitHub-hosted
runner with 4 CPUs, 15.6 GB RAM, Python 3.12.16 and PyArrow 27.0.0. One run only, so these are
single measurements, not averages.

## Bars vs Binance klines (BTCUSDT, 2025-12-01)

7,709,685 archived trades were fed through the same `Trade` record and `BarBuilder` used live.

| Check | Result |
|---|---|
| 1-minute bars (ours / Binance) | 1,440 / 1,440 |
| Missing or extra bars | 0 / 0 |
| Open, high, low or close mismatches | 0 |
| Trade-count mismatches | 0 |
| Largest volume difference (relative) | 2.1e-16 |
| Largest quote-volume difference (relative) | 2.2e-16 |
| Time to build the day's bars | 27.0 s |

The volume differences are at the limit of 64-bit floating point: Binance sums exact decimals.

## Scale test (BTCUSDT, all of November 2025)

| Measure | Result |
|---|---|
| Archive zip downloaded and checksum verified | 1,209,872,299 bytes in 36.8 s |
| Trades loaded | 169,048,376 (0 rejected) |
| Convert and write to Parquet | 189.3 s, about 893,000 rows/s |
| Parquet written (zstd) | 1,547,298,580 bytes in 912 files (date/hour partitions) |
| Query: one symbol, one month, VWAP over every trade | 1.51 s, VWAP 95,617.33 |

Notes:
- The Parquet is about 28 % larger than the zip. The side, date and hour columns are stored as
  plain strings; dictionary-encoding them is an easy follow-up.
- This is one symbol. ETH and SOL months (1.33 GB and 0.59 GB zipped) were not loaded in this run.
- The spec's scale target is a measured month at this size; there is no claim here about live
  throughput, which is a different path (Kafka, kdb) and will be measured on the server.

## Daily sources (live fetch)

| Source | Series | Rows in last 10 days | Latest |
|---|---|---|---|
| ECB | EURUSD, EURGBP, EURJPY, EURCHF | 6 each | 2026-12-21 (EURUSD 1.0707) |
| Bank of England | SONIA | 5 | 2026-12-18 (3.9863) |
| FRED | UST 2y, 10y, 30y, SOFR | not run | the `FRED_API_KEY` secret is not set yet |
