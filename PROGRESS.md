# Progress

Repo: `OlayemiJ26/quant-lab` (public). Last updated: 2027-01-01.

## Phases

| Phase | Scope | Est. part-time weeks | Spec | Build mode | Status |
| --- | --- | --- | --- | --- | --- |
| 1 | Data platform and dashboard shell | 5 | [signed off 2026-12-21](docs/specs/phase-1.md) | Hybrid | Done 2026-12-27: deployed, measured, recorded copy on Vercel |
| 2 | Rates and FX | 6 | [signed off 2026-12-30](docs/specs/phase-2.md) | Full | Done 2027-01-01: validated on a year of real data, video, recorded copy |
| 3 | Credit, Equities and vol | 7 | [signed off 2027-01-01](docs/specs/phase-3.md) | Full | Built 2027-01-01: PRs #19 to #25 in review; validated, video, recorded copy |
| 3b | Commodities | 3 | Not started | Not chosen | Not started |
| 4 | Portfolio book and Research lab | 7 | Not started | Not chosen | Not started |
| 5 | Risk (incl. XVA), AI analyst, landing page | 9 | Not started | Not chosen | Not started |

Phase gates: (1) live stack and shell running, first recording; (2) pricers pass reference and QuantLib tests; (3) every pricer revalues through `qcore.risk`; (4) walk-forward backtests with costs, saved runs.

## Phase 1 milestones

Hybrid build: **pair-built** = `qcore.data` (schemas, snapshot, calendars, day counts), the bar builder's maths, trade de-duplication. **Full-built** = Docker, Kafka plumbing, loaders, API, UI, CI.

| # | Milestone | Mode | Status |
| --- | --- | --- | --- |
| 1 | Repo skeleton, Compose stubs, CI, this file | Full | Done: PR #1, CI green (Python, web, images) |
| 2 | `qcore.data`: schemas, snapshot, calendars, day counts | Pair | Done: PR #2 (Trade, Quote, Bar, DailyObservation, Snapshot, calendars, day counts; 91 tests) |
| 3 | Streaming: ingest, Redpanda topics, bar builder | Hybrid | Done: PR #3. Live feeds verified on the server in milestone 8 |
| 4 | Storage: kdb handler, end-of-day write-down, archiver; rebuild open bars on restart (ADR 0006) | Full | Done: PR #4, CI green including real kdb |
| 5 | Bulk and daily loaders, scale test | Full | Done: PR #5 (bars match Binance klines; 169m trades at ~893k rows/s) |
| 6 | API: snapshot, history, health; live and replay | Full | Done: merged via PR #9 |
| 7 | Dashboard shell: menu, top bar, two pages, placeholders | Full | Done: merged via PR #9 |
| 8 | Deploy to Phase A server, recording, replay snapshot | Full | Done: PRs #10 to #13; live on Vercel as a recorded copy |

## Phase 2 milestones

Full build, chosen 2026-12-30. Decisions at sign-off: USD side uses the Treasury curve plus SOFR fixings, with SONIA swaps as the swap showcase (no free USD swap quotes); FX option vols default to realised vol from ECB fixings, with user-set smile inputs labelled on screen; the Vercel copy is refreshed by an export at the end of the phase.

| # | Milestone | Status |
| --- | --- | --- |
| 1 | Daily loaders and storage: Treasury, FedInvest, BoE curves, ECB curves and €STR, NY Fed SOFR | Done: merged via PR #17 (ADR 0010; history backfill) |
| 2 | Curve object and bootstrappers | Done: merged via PR #16 (checked against QuantLib) |
| 3 | NSS fit, bond pricer, rich and cheap | Done: merged via PR #16 (checked against QuantLib) |
| 4 | Swap pricer, DV01, key rates, carry and roll-down, butterflies | Done: merged via PR #16 (checked against QuantLib) |
| 5 | FX forwards, Garman-Kohlhagen, smile, carry | Done: merged via PR #16 (checked against QuantLib) |
| 6 | API routers and the Rates and FX pages | Done: PR #18 (ADR 0011) |
| 7 | Validation results, docs, video, Vercel | Done: PR #18 (results/phase-2/validation.md, projects/02-rates-fx/) |

## Phase 3 milestones

Full build. Spec: [docs/specs/phase-3.md](docs/specs/phase-3.md).

| # | Milestone | Status |
| --- | --- | --- |
| 1 | Loaders and storage: Treasury HQM, Ken French factors, SEC EDGAR facts; synthetic CDS quotes | Built: ADR 0012; PR #19 |
| 2 | Hazard-rate bootstrap and the ISDA CDS engine, against QuantLib | Built: legs, par spread and upfront match IsdaCdsEngine to 1e-15 of notional; bootstrap matches PiecewiseFlatHazardRate to 1e-12; in review |
| 3 | Black-Scholes, implied vol, SVI and the arbitrage checks | Built: Greeks match QuantLib to 1e-10; implied vol round trips to 1e-10; SVI recovers known parameters to 1e-6; the checks catch Vogt's butterfly smile and a crossed calendar; in review |
| 4 | Heston pricing and calibration; synthetic vol surface | Built: prices within 1.1e-12 of QuantLib's analytic engine out to 20 years; the 1993 form shown failing at long expiries; noise-free calibration recovers the true parameters to 1e-12; in review |
| 5 | Monte Carlo and finite differences; American, barrier and Asian options | Built: MC within 3 standard errors of closed forms and QuantLib; standard error halves with 4x paths; control variates cut variance 3x (European) and 500x (Asian); CN barriers within 1e-4 of QuantLib's analytic engine; American within 2e-4 of QuantLib FD; in review |
| 6 | API and the Credit and Equities and vol pages | Built: /v1/credit, /v1/credit/cds, /v1/equities, /v1/vol/surface, /v1/vol/price; both pages live on the archive; SVI fit now enforces Lee's wing bound and Durrleman's condition (no flagged smile in 60 days of surfaces); in review |
| 7 | Validation, docs, video, recorded copy | Built: results/phase-3/validation.md; projects/03-credit-equities; 67-second video; Credit, Equities and vol in the recorded copy; in review |

## Open items

- Bank of England yield curves: permission to show them on the public site (request form at bankofengland.co.uk/legal). Until then SONIA, the sterling pairs and the swap pricer appear only in the live stack, not in the recorded copy or the video (`tools/export_replay.py --include-boe` adds them).
- Next: merge PRs #19 to #25 in order; then the profile landing page (stage 7) and Phase 3b, Commodities.

- [x] KDB-X Community licence: in `.env` and the CI secret `KDB_LICENSE_B64`.
- [x] FRED API key: in `.env` and the CI secret `FRED_API_KEY`.
- [x] Phase A server: Hetzner CPX52, Helsinki; used 22-27 Dec 2026, then deleted.
- [ ] Pin image versions for Redpanda and SeaweedFS after the first pull on the server.

## Deferred by design

- US calendars (Fed vs bond market, e.g. Good Friday): Phase 2, with SOFR and Treasuries.
- ACT/ACT ICMA and 30/360 end-of-February rules: when bonds and swaps need them.

## Decisions

See `docs/adr/`. 0001 monorepo and stack; 0002 Redpanda; 0003 KDB-X only in Phase 1; 0004 SeaweedFS for S3; 0005 Avro with schema registry; 0006 bar builder delivery and restarts; 0007 storage layout and delivery; 0008 API snapshot and history; 0009 reload today after an RDB restart; 0010 curve points and bond prices; 0011 Rates and FX pages computed on request.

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

## Milestone 7: dashboard shell (22 Dec 2026)

- Left menu with all nine sections in the guide's order plus Data and ops; later sections open a
  placeholder naming the phase that builds them.
- Top bar: Live / Replay switch with a UTC time picker; the as-of lives in the URL, so every panel
  and every page follows it.
- Markets overview (crypto, rates, FX with a GBP/USD cross, alerts) and Data and ops (latency,
  message rate, kdb memory, storage, feeds, consumer lag, loaders, services), polling every 5 s live.
- The browser reaches the API only through the web server's /api/q/v1/... route.
- `tools/dev_api.py` runs the API on synthetic data for UI work; screens show a synthetic banner.
- Fixed: the 24h change was blank whenever as-of fell between whole minutes (found on screen).
- Next: milestone 8, the server (options and costs first), the recording and the replay snapshot.

## Milestone 8: deployment (done, 27 Dec 2026)

- Server: Hetzner Cloud CPX52 (12 vCPU, 24 GB, 480 GB), Helsinki, Ubuntu 24.04, billed hourly.
  CX53 and CAX41 were out of stock. Connectivity check passed for all 12 outside sources.
- Hardened: key-only SSH as a non-root user, ufw and Hetzner firewall SSH only, every stack port
  bound to 127.0.0.1 (screens reached through an SSH tunnel).
- First live run found a bug: the kdb handler never subscribed to md.daily.v1, so rates and FX
  stayed empty. Fixed, with a test that every kdb table has a topic feeding it.
- Added a Live mid-price column (latest best bid/offer, 1.5 s refresh, live mode only).
- Out-of-memory kills on 25 and 26 Dec lost those days from kdb before they reached disk.
  Fixed by capping Redpanda's memory and hardening end of day (retry, one day at a time).
  The lost days were rebuilt from the Parquet archive with a new backfill tool
  (`stack.sh backfill`), which is what the archive is for.
- Tools ready: measure_server.py (results write-up) and export_replay.py (Vercel copy).
- Measured over 30 minutes on 27 Dec: results/phase-1/m8-server.md.
- Recorded 24 hours (97 snapshots) for the static copy on Vercel: quant-lab-lilac.vercel.app.
- Walkthrough video: quant-lab-lilac.vercel.app/media/quant-lab-walkthrough.mp4. Server deleted afterwards.
