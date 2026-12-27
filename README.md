# Quant Lab

A multi-asset trading and risk workstation, built as a portfolio. One dashboard with sections on a left-hand menu (Markets overview, Rates, Credit, FX, Equities and vol, Commodities, Research lab, Portfolio, Risk), one shared pricing library (`qcore`) and one real-time data platform (Redpanda, KDB-X, Parquet on S3).

**Try it:** [quant-lab-lilac.vercel.app](https://quant-lab-lilac.vercel.app), a recorded copy of 24 hours on the live server (Live/Replay switch at the top right).
**Watch it:** [77-second walkthrough](https://quant-lab-lilac.vercel.app/media/quant-lab-walkthrough.mp4)

[![Markets overview, live](docs/media/walkthrough-poster.jpg)](https://quant-lab-lilac.vercel.app/media/quant-lab-walkthrough.mp4)

> **Status:** Phase 1 complete (data platform and dashboard shell), deployed and measured on a
> 12-vCPU server: exchange-to-kdb latency p95 about 0.7 s at a typical 160 messages a second.
> See [`results/phase-1/m8-server.md`](results/phase-1/m8-server.md) and [`PROGRESS.md`](PROGRESS.md).
> Phases 2 to 5 (rates, credit, FX, vol, portfolio and risk tools) come next.

- Programme guide: [`docs/programme-guide.md`](docs/programme-guide.md)
- Phase 1 spec: [`docs/specs/phase-1.md`](docs/specs/phase-1.md)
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

Design notes: [ADR 0008](docs/adr/0008-api-snapshot-and-history.md).

## How this was built

Built with AI assistance (Claude). Core maths and data-handling functions are pair-built one function at a time and reviewed before commit; plumbing (Docker, API routes, UI) is built in reviewed milestones. Each section's docs record which was which.
