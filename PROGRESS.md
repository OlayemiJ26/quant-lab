# Progress

Repo: `OlayemiJ26/quant-lab` (public). Last updated: 2026-12-21.

## Phases

| Phase | Scope | Est. part-time weeks | Spec | Build mode | Status |
| --- | --- | --- | --- | --- | --- |
| 1 | Data platform and dashboard shell | 5 | [signed off 2026-12-21](docs/specs/phase-1.md) | Hybrid | In progress: milestone 4 in review |
| 2 | Rates and FX | 6 | Not started | Not chosen | Not started |
| 3 | Equities and vol, Credit, Commodities | 8 | Not started | Not chosen | Not started |
| 4 | Portfolio book and Research lab | 7 | Not started | Not chosen | Not started |
| 5 | Risk (incl. XVA), AI analyst, landing page | 9 | Not started | Not chosen | Not started |

Phase gates: (1) live stack and shell running, first recording; (2) pricers pass reference and QuantLib tests; (3) every pricer revalues through `qcore.risk`; (4) walk-forward backtests with costs, saved runs.

## Phase 1 milestones

Hybrid build: **pair-built** = `qcore.data` (schemas, snapshot, calendars, day counts), the bar builder's maths, trade de-duplication. **Full-built** = Docker, Kafka plumbing, loaders, API, UI, CI.

| # | Milestone | Mode | Status |
| --- | --- | --- | --- |
| 1 | Repo skeleton, Compose stubs, CI, this file | Full | Done: PR #1, CI green (Python, web, images) |
| 2 | `qcore.data`: schemas, snapshot, calendars, day counts | Pair | Done: PR #2 (Trade, Quote, Bar, DailyObservation, Snapshot, calendars, day counts; 91 tests) |
| 3 | Streaming: ingest, Redpanda topics, bar builder | Hybrid | Done: PR #3. Live exchange feeds untested until milestone 8 |
| 4 | Storage: kdb handler, end-of-day write-down, archiver; rebuild open bars on restart (ADR 0006) | Full | In review: PR #4 |
| 5 | Bulk and daily loaders, scale test | Full | Next |
| 6 | API: snapshot, history, health; live and replay | Full | Not started |
| 7 | Dashboard shell: menu, top bar, two pages, placeholders | Full | Not started |
| 8 | Deploy to Phase A server, recording, replay snapshot | Full | Not started |

## Open items

- [ ] KDB-X Community licence from the KX Developer Center (owner) - needed by milestone 4. Goes in `.env` as `KDB_LICENSE_B64`.
- [ ] FRED API key (owner) - needed by milestone 5. Goes in `.env` as `FRED_API_KEY`.
- [ ] Phase A server: provider, region (UK/EU) and size - Claude proposes options and costs before milestone 8; nothing bought without the owner's go-ahead.
- [ ] Pin image versions for Redpanda and SeaweedFS after the first pull on the server.

## Deferred by design

- US calendars (Fed vs bond market, e.g. Good Friday): Phase 2, with SOFR and Treasuries.
- ACT/ACT ICMA and 30/360 end-of-February rules: when bonds and swaps need them.

## Decisions

See `docs/adr/`. 0001 monorepo and stack; 0002 Redpanda; 0003 KDB-X only in Phase 1; 0004 SeaweedFS for S3; 0005 Avro with schema registry; 0006 bar builder delivery and restarts; 0007 storage layout and delivery.

## Milestone 5: daily loaders, bulk archive, scale test (22 Dec 2026)

- Daily loaders for ECB and Bank of England fetched live; FRED waits for the `FRED_API_KEY` secret.
- Our bars match Binance's 1-minute klines exactly for BTCUSDT on 2025-12-01 (1,440 bars).
- Scale test: 169,048,376 November 2025 trades loaded to Parquet at about 893k rows/s on a 4-CPU
  GitHub runner; a full-month VWAP query took 1.51 s. Details: results/phase-1/m5-data-checks.md.
- Next: milestone 6, the API.

## Milestone 6: API (22 Dec 2026)

- `GET /v1/snapshot` serves Markets overview live or replayed; replays at least 10 minutes old
  are repeatable (tested) and cached.
- History endpoints for bars (kdb), daily series (every print or as known) and hourly bars from
  the Parquet archive; `/v1/ops` for the Data and ops page.
- Overview maths in `qcore.markets`: price changes, 1-hour z-score, daily changes, alerts.
- kdb now measures exchange-to-arrival latency; the HDB fills missing tables on reload.
- Next: milestone 7, the dashboard shell.
