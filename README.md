# Quant Lab

A multi-asset trading and risk workstation, built as a portfolio. One dashboard with sections on a left-hand menu (Markets overview, Rates, Credit, FX, Equities and vol, Commodities, Research lab, Portfolio, Risk), one shared pricing library (`qcore`) and one real-time data platform (Redpanda, KDB-X, Parquet on S3).

**Try it:** [quant-lab-lilac.vercel.app](https://quant-lab-lilac.vercel.app), a recorded copy (Live/Replay switch at the top right): [Markets overview](https://quant-lab-lilac.vercel.app), [Rates](https://quant-lab-lilac.vercel.app/rates), [FX](https://quant-lab-lilac.vercel.app/fx), [Data and ops](https://quant-lab-lilac.vercel.app/ops).

| | Phase | Watch | Read |
| --- | --- | --- | --- |
| 1 | Real-time data platform and dashboard shell | [77-second walkthrough](https://quant-lab-lilac.vercel.app/media/quant-lab-walkthrough.mp4) | [results](results/phase-1/m8-server.md) |
| 2 | Rates and FX: curves, bonds, swaps, FX forwards and options | [60-second walkthrough](https://quant-lab-lilac.vercel.app/media/quant-lab-phase2-rates-fx.mp4) | [project page](projects/02-rates-fx/README.md), [validation](results/phase-2/validation.md) |
| 3 | Credit, equities and vol: spread curve, CDS, factors, fundamentals, vol surfaces, option pricers | [67-second walkthrough](https://quant-lab-lilac.vercel.app/media/quant-lab-phase3-credit-equities.mp4) | [project page](projects/03-credit-equities/README.md), [validation](results/phase-3/validation.md) |

[![The Rates page](docs/media/phase2-rates.jpg)](https://quant-lab-lilac.vercel.app/media/quant-lab-phase2-rates-fx.mp4)

> **Status:** Phases 1 to 3 complete.
> - **Phase 1**, the data platform, was deployed and measured on a 12-vCPU server:
>   exchange-to-kdb latency p95 about 0.7 s at a typical 160 messages a second.
> - **Phase 2**, Rates and FX, was validated on a year of real data. Curves reprice their
>   inputs to 1e-11 bp, the euro fit is within 0.94 bp of the ECB's own, and 351 real
>   Treasuries match QuantLib to 1e-11 bp.
> - **Phase 3**, Credit, Equities and vol: 1,200 CDS contracts match QuantLib's ISDA engine
>   to 1e-15 of notional, Heston prices match QuantLib to 1e-13, and the calibration recovers
>   known parameters to 1e-12. CDS names and the vol surface are synthetic and labelled so.
>
> Commodities (Phase 3b), then portfolio and risk (Phases 4 and 5), come next.
> See [`PROGRESS.md`](PROGRESS.md).

- Programme guide: [`docs/programme-guide.md`](docs/programme-guide.md)
- Specs: [Phase 1](docs/specs/phase-1.md), [Phase 2](docs/specs/phase-2.md), [Phase 3](docs/specs/phase-3.md)
- Design decisions: [`docs/adr/`](docs/adr/)
- Data sources and their terms: [`data/SOURCES.md`](data/SOURCES.md)

## Repository layout

```
libs/qcore/           shared library: market data schemas, snapshot, curves, pricers, risk
libs/qlab_runtime/    service plumbing: config, logging, health endpoint
services/             one folder per service (ingest, bar_builder, kdb_handler, archiver, loaders, api)
web/                  Next.js dashboard
infra/                Docker Compose and service config
docs/                 programme guide, specs, ADRs
data/                 source notes and small recorded samples (raw data is git-ignored)
results/              outputs of measured runs, one folder per phase
```

## Running locally

Requirements: Docker with Compose, Python 3.11+ with [uv](https://docs.astral.sh/uv/), Node 22.

```bash
cp .env.example .env            # fill in keys later; never commit .env
docker compose -f infra/compose.yaml up --build
```

The KDB-X service needs a free Community Edition licence from KX and is off by default:

```bash
docker compose -f infra/compose.yaml --profile kdb up --build
```

Python checks, as CI runs them:

```bash
uv sync --all-packages
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest
```

## Dashboard

`docker compose -f infra/compose.yaml --profile kdb up --build`, then open http://localhost:3000.
To work on the screens without the stack: `uv run python tools/dev_api.py`, then in `web/`
run `API_URL=http://localhost:8000 npm run dev`. That API serves synthetic data and the pages say so.

## API

Once the stack is up, interactive docs are at http://localhost:8000/docs.

| Endpoint | What it returns |
|---|---|
| `GET /v1/snapshot` | Markets overview now: crypto moves, rates, FX, alerts |
| `GET /v1/snapshot?as_of=2026-12-18T14:00:00Z` | The same, replayed exactly as known at that moment |
| `GET /v1/history/bars?symbol=BTCUSDT&start=...&end=...&interval=1m` | 1-second or 1-minute bars from kdb |
| `GET /v1/history/daily?series=SOFR&start=2026-12-01&end=2026-12-31` | Every print of a daily series; add `as_of` for what was known then |
| `GET /v1/history/trades/hourly?symbol=BTCUSDT&start=2025-11-01&end=2025-11-30` | Hourly bars computed from the Parquet trade archive |
| `GET /v1/ops` | Data and ops: service health, consumer lag, kdb memory and latency, storage |
| `GET /v1/rates?curve=UST` | Rates page for one curve (`UST`, `SONIA`, `EURAAA`); add `as_of` to replay |
| `GET /v1/rates/swap?tenor=10Y&fixed_rate=4.2&side=receive` | SONIA swap: par rate, PV, DV01, key-rate DV01s |
| `GET /v1/fx?pair=EURUSD` | FX page for one pair (`EURUSD`, `GBPUSD`, `EURGBP`) |
| `GET /v1/fx/option?pair=EURUSD&expiry=1Y&kind=put&strike=1.10` | Garman-Kohlhagen price, Greeks and smile |
| `GET /v1/credit` | HQM spread curve and history, synthetic CDS names with hazard curves |
| `GET /v1/credit/cds?name=SYN-BB1&tenor_months=60&side=sell` | ISDA-model CDS: par spread, upfront, CS01, REC01, jump to default |
| `GET /v1/equities?window=3Y` | Factor returns and correlations; TTM fundamentals from SEC filings |
| `GET /v1/vol/surface` | Synthetic SYN-IDX surface: SVI fits, arbitrage checks, Heston calibration |
| `GET /v1/vol/price?style=barrier&method=mc` | European, American, barrier or Asian option by formula, MC or FD |

Design notes: [ADR 0008](docs/adr/0008-api-snapshot-and-history.md), [ADR 0011](docs/adr/0011-rates-and-fx-pages-computed-on-request.md).

## How this was built

Built with AI assistance (Claude). Core maths and data-handling functions are pair-built one function at a time and reviewed before commit; plumbing (Docker, API routes, UI) is built in reviewed milestones. Each section's docs record which was which.
