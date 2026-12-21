# Quant Lab

A multi-asset trading and risk workstation, built as a portfolio. One dashboard with sections on a left-hand menu (Markets overview, Rates, Credit, FX, Equities and vol, Commodities, Research lab, Portfolio, Risk), one shared pricing library (`qcore`) and one real-time data platform (Redpanda, KDB-X, Parquet on S3).

> **Status:** Phase 1, milestone 1 (repo skeleton). Nothing below is a measured result yet. See [`PROGRESS.md`](PROGRESS.md).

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

## How this was built

Built with AI assistance (Claude). Core maths and data-handling functions are pair-built one function at a time and reviewed before commit; plumbing (Docker, API routes, UI) is built in reviewed milestones. Each section's docs record which was which.
