# Quant Lab spec: Phase 1, data platform and dashboard shell

Dec 18, 2026 · @Olayemi Ayantunji

## Goal and scope

Phase 1 delivers a working dashboard on live data. It has a left-hand menu, a Markets overview page, a Data and ops page, and the data platform behind them: streaming feeds, a Kafka bus, a kdb time-series store and a Parquet history on S3. Every later section plugs into this.

**In scope**

- **Live feeds:** Binance spot trades and best bid/offer for about 10 crypto pairs, streamed without an API key.
- **Daily feeds:** US Treasury yields, SOFR, SONIA and major FX reference rates, loaded once a day for the Markets overview.
- **Bulk history:** Binance monthly trade archives for a few pairs, converted to Parquet. This is the measured scale test.
- **Platform:** Redpanda (Kafka-compatible) as the bus, KDB-X Community Edition as the intraday store, and S3-compatible object storage for Parquet.
- **Services:** an ingest service, a bar builder (1-second and 1-minute OHLCV plus VWAP), a Kafka-to-Parquet archiver, daily batch loaders, and a FastAPI service with snapshot, history and data-health endpoints.
- **`qcore` foundations:** market data schemas, the as-of snapshot object, calendars and day-count conventions, all with tests.
- **Dashboard shell:** a Next.js app with the left menu and the top bar (as-of time, scenario, book), Markets overview, Data and ops, and placeholder pages for later sections.
- **Live and replay:** a switch between live data and a recorded replay date, which is what the free Vercel version will run on.
- **Engineering:** Docker Compose for the whole stack, and GitHub Actions running `ruff`, `mypy`, `pytest` and the image builds.

**Out of scope for Phase 1:** pricing models, the positions book, risk, user log-in, full order-book depth, and live equity or rates ticks (no free source).

## Data acquisition

Phase 1 uses six free sources: two streamed, four bulk or daily. Only FRED needs an API key. Terms below were checked on 18 December 2026; raw data stays git-ignored and each source’s terms go into `data/SOURCES.md`.

| Source | What it gives | Frequency | Key | Terms and limits (checked 18 Dec 2026) | Fallback |
| --- | --- | --- | --- | --- | --- |
| [Binance spot WebSocket, market-data endpoint](https://developers.binance.com/en/docs/products/spot/web-socket-streams) | Trades and best bid/offer (`@trade`, `@bookTicker`) for about 10 pairs | Real time | None | Market data only, no user data. 5 client messages per second per connection, 300 connections per 5 minutes per IP; the server pings every 20 seconds and the client must answer | Coinbase public feed |
| [Coinbase Exchange public feed](https://docs.cdp.coinbase.com/exchange/websocket-feed) | Ticker and trade matches for BTC-USD, ETH-USD and similar | Real time | None | Public market data needs no log-in | Binance recorded replay |
| [Binance public data archive](https://github.com/binance/binance-public-data/) | Monthly and daily trade, aggregated-trade and kline files with checksums | Daily and monthly files | None | Public downloads; checksums verified on load | Binance REST klines |
| [FRED API](https://fred.stlouisfed.org/docs/api/terms_of_use.html) | US Treasury yields, SOFR, SONIA (copied from the Bank of England) | Daily | Free key | [Bulk downloading is barred](https://news.research.stlouisfed.org/2024/06/weve-updated-our-terms-of-use-action-requested/): pull only the dozen series needed. Some series carry their own copyright, noted per series | US Treasury website |
| [ECB Data Portal](https://data.ecb.europa.eu/help/api/data) | Euro reference rates for about 30 currencies | Daily, published about 16:00 CET | None | [For information only](https://data.ecb.europa.eu/main-figures/ecb-interest-rates-and-exchange-rates/exchange-rates), not dealing rates; labelled that way on screen | FRED FX series |
| [Bank of England database](https://www.bankofengland.co.uk/markets/sonia-benchmark/sonia-key-features-and-policies) | SONIA and the SONIA compounded index | Daily, by 10:00 the next working day | None | Reuse under the UK Open Government Licence | FRED copy of SONIA |

Two hosting points follow from these terms:

- **Server location:** Binance restricts some endpoints by region, so the Phase A server should sit in the UK or EU. A first-day connectivity test confirms it before anything else is built.
- **CI never calls live feeds:** tests run on small recorded samples in the repo, so GitHub’s runners don’t depend on exchange access or rate limits.

## Architecture

Streams and daily series both land in Redpanda first. Three consumers read from it: the kdb feed handler, the bar builder (which writes bars back) and the archiver. The API reads kdb for recent data and Parquet for history.

```mermaid
flowchart TB
  BW[Binance WebSocket] --> IN[Ingest service]
  CB[Coinbase feed] --> IN
  DS[Daily and bulk sources] --> BL[Batch loaders]
  IN --> RP[Redpanda topics: trades, quotes, bars, daily, health]
  BL -- daily series --> RP
  BL -- bulk archives --> S3[S3 object store: Parquet]
  RP --> KH[kdb feed handler] --> KDB[KDB-X]
  RP --> BB[Bar builder] -- bars --> RP
  RP --> AR[Archiver] --> S3
  KDB & S3 --> API[FastAPI] --> WEB[Next.js dashboard]
```

Bulk Binance archives skip Kafka and go straight to Parquet. Every service runs in its own container under one Docker Compose file, with a health check the Data and ops page reads.

## Data model

The same records flow through all three stores: Kafka topics hold them for replay, kdb holds today’s and recent days for fast queries, and Parquet on S3 holds full history. Schemas are defined once in `qcore.data` and registered in Redpanda’s schema registry, so a field can’t change silently.

**Kafka topics** (6 partitions each, keyed by venue and symbol so one symbol stays in order)

| Topic | One record is | Key fields | Retention |
| --- | --- | --- | --- |
| `md.trades.v1` | One trade | venue, symbol, exchange time, ingest time, trade id, price, quantity, aggressor side | 7 days |
| `md.quotes.v1` | One best bid/offer update | venue, symbol, exchange time, ingest time, bid price and size, ask price and size | 7 days |
| `md.bars.1s.v1`, `md.bars.1m.v1` | One OHLCV bar | open, high, low, close, volume, VWAP, trade count | 30 days |
| `md.daily.v1` | One daily observation | series id, date, value, source, published time | 90 days |
| `ops.health.v1` | One service heartbeat | service, status, messages per second, last error | 7 days |

**kdb tables (KDB-X):** `trade`, `quote`, `bar1s`, `bar1m` and `daily`, with the same columns as the topics. Today’s data sits in memory; at end of day it is written to a date-partitioned on-disk database. The 16 GB memory cap sets how many symbols and days stay in memory, and the Data and ops page shows usage against that cap.

**Parquet on S3:** `raw/trades/venue=binance/symbol=BTCUSDT/date=2026-12-18/hour=14.parquet`, and the same pattern for quotes and bars. Hourly files, zstd compression, partitioned by date and symbol so a query reads only the files it needs. Bulk archive loads go to the same layout.

**The as-of snapshot:** `qcore.data.Snapshot` is one object holding the latest quotes, bars and daily series at a given time, in either live or replay mode. Every page asks the API for a snapshot, so all panels on the screen agree on the time.

## Expected output

At the end of Phase 1 the dashboard has two working pages, designed before the build. Every figure in the mock-ups is illustrative and labelled that way on screen; the built pages show live or replayed values only.

**Markets overview** answers “what moved, and can I trust the data?” in one glance:

- **Top bar:** a Live / Replay switch with the exact as-of time, plus greyed Scenario and Book controls marked for Phases 4 and 5.
- **Crypto table:** the 10 pairs with last price, 1-hour and 24-hour change, a z-score of the 1-hour move against 30 days, and 24-hour volume.
- **Rates and FX tables:** US 2Y, 10Y and 30Y Treasuries, SOFR and SONIA with daily changes in basis points; ECB euro reference rates, marked “for information only”.
- **Alerts:** large moves, feed switches and data not yet published, each linking to Data and ops.

**Data and ops** answers “is the platform healthy?” for an engineer:

- **Headline tiles:** p95 ingest-to-kdb latency against the 1-second target, messages per second, KDB-X memory against the 16 GB cap, and Parquet stored on S3.
- **Feeds and lag:** each live feed’s status, rate, time since last message and reconnects; consumer lag per topic for the kdb handler, bar builder and archiver.
- **Loaders:** each daily and bulk loader’s last run, rows loaded and next run.

The left menu lists all nine sections in the guide’s order, each later one tagged with the phase that builds it.

## Acceptance criteria

Phase 1 is done when every box below is ticked and its evidence is in the repo. Figures marked “target” are design targets; the measured values go in `results/phase-1/` and only those appear on the site.

**Platform**

- [ ] One `docker compose up` on a fresh server starts every service, and every health check passes.
- [ ] Trades for every configured pair reach kdb within 1 second of exchange time at the 95th percentile (target; measured and saved).
- [ ] Stopping the ingest service, or Binance’s 24-hour disconnect, leads to an automatic reconnect. The gap is flagged on the Data and ops page and no trade is stored twice (de-duplicated on trade id).
- [ ] For every archived hour, the Parquet row count equals the Kafka message count.

**Correctness**

- [ ] Bars built from the live stream match bars rebuilt from Parquet for the same day: OHLC and volume exactly, VWAP to 1e-9.
- [ ] 1-minute bars for a sample day match Binance’s own klines from the public archive.
- [ ] Daily values from FRED, the ECB and the Bank of England match each source’s website for three sample dates.
- [ ] The same replay date returns an identical snapshot every time it is requested.

**Scale test**

- [ ] A bulk load of Binance trade archives is converted to Parquet. The size loaded, rows per second and query times for a one-symbol, one-month read are saved with the hardware used.

**Dashboard**

- [ ] The left menu shows all nine sections; later ones open a placeholder saying which phase builds them.
- [ ] The top bar’s as-of control switches between live and a replay date, and every panel follows it.
- [ ] Markets overview shows live crypto moves, the daily rates and FX panels, and alerts for stale or missing data.
- [ ] Data and ops shows each feed’s status, messages per second, consumer lag, kdb memory against the 16 GB cap, and storage used.

**Engineering and docs**

- [ ] CI passes `ruff`, `mypy` (strict on `qcore`) and `pytest` on every pull request, using recorded samples only.
- [ ] No secrets in the repo: `.env.example` only.
- [ ] README, `data/SOURCES.md`, and ADRs for each choice in “Open decisions” below.
- [ ] A 60-second recording of the stack running live, and a replay snapshot ready for the Vercel build.

## Milestones and open decisions

Phase 1 is planned as eight milestones of about 5 part-time weeks in total. Each milestone ends with tests passing, a pull request and a review.

1. **Repo and skeleton:** monorepo layout, Docker Compose with every service stubbed, CI, `PROGRESS.md`.
2. **`qcore.data`:** schemas, the snapshot object, calendars and day counts, with tests.
3. **Streaming:** ingest service for Binance and Coinbase, Redpanda topics, the bar builder.
4. **Storage:** kdb feed handler and end-of-day write-down, Kafka-to-Parquet archiver.
5. **Bulk and daily loaders:** Binance archive loader plus the scale test; FRED, ECB and Bank of England loaders.
6. **API:** FastAPI snapshot, history and health endpoints, with live and replay modes.
7. **Dashboard shell:** left menu, top bar, Markets overview, Data and ops, placeholders.
8. **Deploy and record:** Phase A server, connectivity test, the 60-second recording, the replay snapshot for Vercel.

**Open decisions**

| Decision | Recommendation | Why |
| --- | --- | --- |
| Repo name and visibility | `quant-lab`, public from the start | Commit history is itself evidence of the work |
| KDB-X only, or KDB-X and QuestDB | KDB-X only in Phase 1; QuestDB covered in an ADR as the alternative | kdb is the skill banks and funds ask for; running two stores doubles the work |
| S3-compatible object store | A self-hosted open-source store such as SeaweedFS or Garage, licence confirmed in the ADR | [MinIO’s community edition is no longer maintained](https://github.com/minio/MinIO) and now ships as source code only |
| Message format | Avro with Redpanda’s schema registry | Typed, versioned records that older and newer services can both read |
| Pairs streamed | BTC, ETH, SOL, XRP, BNB, ADA, DOGE, AVAX, LINK and LTC against USDT | Liquid enough for steady flow, few enough for the memory cap |
| Server | UK or EU region, sized for the 16 GB kdb cap plus the other services | Providers and monthly costs compared before anything is bought |

Redpanda’s Community Edition is [free to use in production on up to 50 cores](https://docs.redpanda.com/current/get-started/licensing/overview), which this project stays well under.

**Decisions taken**

- Spec signed off on 21 December 2026, with the recommendations above.
- Repository `quant-lab`, public from the start.
- Build mode: hybrid. The core maths (`qcore.data`, the bar builder's maths, trade de-duplication) is
  pair-built one function at a time; the plumbing (Docker, Kafka, loaders, API, UI, CI) is built in
  reviewed milestones.
- API keys and licences (FRED, KDB-X) live in the server's `.env` and in encrypted CI secrets, never
  in the repository.
