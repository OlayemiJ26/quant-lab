# Quant Lab: programme guide

Dec 18, 2026 · @Olayemi Ayantunji

## Summary

Quant Lab is a portfolio built as one multi-asset workstation: a single dashboard with connected sections on a left-hand menu, one shared pricing library and one real-time data platform, that shows I can do the job of a quant developer, quant strategist or AI engineer at a bank, hedge fund or asset manager.

It is designed for a multi-asset market player: a portfolio manager or trader who holds rates, credit, FX, equity, volatility and commodity positions in one book. Each section is deep enough for a specialist, and all of them share the same market snapshot, positions, scenarios and pricers, so a change in one place shows up everywhere it matters.

- **Who it is for:** hiring managers and recruiters (the landing page and a two-minute walkthrough video of the dashboard), technical interviewers (the GitHub repo), and me (every line is something I can explain).
- **What makes it different:** it is one connected system, not a set of separate demos. A curve built in Rates prices the FX forwards, the CDS and the swaps in the book; the book feeds Risk; Risk limits flow back to the Portfolio page. That is how real front-office platforms work, and it is the main message.
- **Status:** planning stage. Nothing is built yet; the first piece is the real-time market data platform and the dashboard shell, because every section draws on them.
- **Where it lives:** one public GitHub monorepo, one web dashboard, a profile landing page, and short videos of the live system running.

## Positioning

The portfolio targets four role families from next year, and each project is chosen to send at least one of their signals. A day job at Bloomberg (including BQuant work) gives the market context; this portfolio adds evidence of building and owning systems end to end.

| Role family | What hiring teams look for | Where the dashboard shows it |
| --- | --- | --- |
| Quant developer | Production Python, streaming data, time-series databases (kdb/q), testing, CI/CD, system design | Data platform, Data and ops page, `qcore` library, one shared book and scenario store, ADRs for every design choice |
| Quant strategist (desk quant) | Pricing models, curves, Greeks, risk tools traders actually use | Rates, Credit, FX, Equities and vol, Commodities, XVA inside Risk |
| Quant researcher | Signals, statistics, honest backtests, portfolio construction | Research lab, Portfolio optimiser, documented bias controls |
| AI engineer / AI consultant | LLM agents with tools, MCP servers, evaluation, explaining models to business users | AI analyst docked on every page, AI-assisted build notes for every section |

The common thread is business framing: every section opens with the question a multi-asset desk asks there and what the screen changes for them, before any maths.

## Dashboard sections

The dashboard has nine sections on its left-hand menu, plus an AI analyst docked on every page and a Data and ops page for the platform itself. Each section is a deep tool in its own right, and each one reads from and feeds the others.

```mermaid
flowchart LR
  subgraph Menu[Left menu]
    MO[Markets overview]:::sel
    R[Rates]
    C[Credit]
    FX[FX]
    EV[Equities and vol]
    CO[Commodities]
    RL[Research lab]
    PF[Portfolio]
    RK[Risk]
    DO[Data and ops]
  end
  subgraph Main[Page]
    TB[Top bar: as-of time, scenario, book]
    P[Section panels]
    AI[AI analyst, docked]
  end
  Menu --> Main
  classDef sel stroke-width:3px
```

The top bar sets the context every page uses: which moment in the market, which stress scenario, which book. Panels are labels only here; the real screens get mocked up with example numbers in each section’s spec.

| Section | What a multi-asset user does there | Depth: key maths and tools | Reads from | Feeds |
| --- | --- | --- | --- | --- |
| Markets overview | Morning check across asset classes: moves, curves, vol, spreads, alerts | Cross-asset heatmap, z-scored moves, data-quality flags | Data platform | Every section, through one as-of snapshot |
| Rates | Build SOFR, SONIA, Treasury and gilt curves; price swaps and bonds; find relative value | Multi-curve bootstrap with OIS discounting, Nelson-Siegel-Svensson, carry and roll-down, butterflies, key-rate DV01 | Market data | FX, Credit, Portfolio, Risk |
| Credit | Build hazard curves, price CDS, watch index spreads | Hazard-rate bootstrap, ISDA-style CDS pricing, CS01 | Rates curves | Portfolio, Risk |
| FX | Price forwards and options, read smiles, compare carry | Covered interest parity, Garman-Kohlhagen, delta-quoted smiles | Rates curves, vol models | Portfolio, Risk |
| Equities and vol | Fit volatility surfaces, price vanilla and exotic options | Implied vol, SVI with no-arbitrage checks, Heston calibration, Monte Carlo and finite-difference pricers | Market data | Portfolio, Risk |
| Commodities | Read futures curves, roll yield, seasonality and positioning | Term structure, roll yield, seasonal decomposition, COT positioning | Market data | Research lab, Portfolio, Risk |
| Research lab | Test signals, screen for pairs and relative value, send trade ideas to the book | Walk-forward and purged cross-validation, transaction costs, cointegration, regime filters | All market sections | Portfolio |
| Portfolio | Hold one multi-asset book, rebalance it, explain its P&L | Mean-variance, Black-Litterman, risk parity, HRP; P&L attribution by risk factor | Every pricer, Research lab | Risk |
| Risk | See total exposure, VaR and expected shortfall, stress scenarios and counterparty risk | Historical, parametric and Monte Carlo VaR, VaR backtests, shared stress scenarios, Hull-White exposure, CVA/DVA/FVA | Portfolio book, every pricer | Portfolio (limits), AI analyst |
| AI analyst (docked) | Ask in plain English, such as “what is driving today’s VaR?” | Tool-using agent over `qcore` through an MCP server, evaluation set, every number from a tool call | Every section | Notes and reports |

Three things are shared across all sections, and they are what make it one system: the **market snapshot** (live, or a replay date, one as-of time for every page), the **positions book** (one multi-asset portfolio every page can price), and the **scenario set** (a stress such as “rates +100bp, oil −20%” defined once and applied everywhere).

```mermaid
flowchart TB
  S[Market snapshot: live or replay, one as-of time] --> Rates & Credit & FX & EV[Equities and vol] & Commodities
  Rates & Credit & FX & EV & Commodities --> Q[qcore pricers and risk]
  Q --> RL[Research lab] & PB[Portfolio book] & RK[Risk]
  RL -- ideas --> PB
  PB -- book --> RK
  RK -- limits --> PB
  RL & PB & RK --> AI[AI analyst via MCP]
```

A demo walkthrough follows this loop: a move shows on Markets overview, Rates rebuilds the curve, a hedge idea from the Research lab goes into the book, and Risk shows the new VaR and stress results against limits.

## Shared library: qcore

`qcore` is one Python package behind every section, so each pricer is written, tested and validated once, and a number on one page always matches the same number on another. It also holds the shared book, snapshot and scenario objects. Its interfaces are typed and documented clearly enough for an AI agent to call them, which is what the AI analyst depends on.

| Module | What it holds | Used by sections |
| --- | --- | --- |
| `qcore.data` | Market data schemas, the as-of snapshot, loaders for kdb/QuestDB/Parquet, calendars, day counts | All |
| `qcore.curves` | Discount and forward curves, multi-curve bootstrapping, interpolation, parametric fits | Rates, Credit, FX, Risk |
| `qcore.instruments` | Bonds, swaps, FX forwards, CDS, futures, options as typed objects | All market sections, Portfolio, Risk |
| `qcore.models` | Black-Scholes, Garman-Kohlhagen, SVI, Heston, Hull-White, hazard-rate models | Credit, FX, Equities and vol, Risk |
| `qcore.numerics` | Root finding, Monte Carlo (antithetic and control variates), finite-difference solvers | Equities and vol, Risk |
| `qcore.book` | Positions, trades, P&L attribution, the shared scenario set | Portfolio, Risk, Research lab, AI analyst |
| `qcore.risk` | Greeks and bump-and-revalue, DV01/CS01, VaR/ES, stress runs, exposure simulation | All market sections, Portfolio, Risk |
| `qcore.signals` | Feature and signal library, backtest engine, cost models, performance stats | Research lab, Commodities |
| `qcore.portfolio` | Optimisers and constraint handling | Portfolio |

Every pricer ships with reference tests: closed-form values, put-call parity, textbook examples, Monte Carlo converging to the analytic price, curve round-trips, and a cross-check against QuantLib where it has the instrument.

## System architecture

Data flows one way: live and bulk sources land in Kafka and the stores, `qcore` turns them into prices and risk, and the API, MCP server and web app present the results.

```mermaid
flowchart TB
  LF[Live feeds: Binance, Coinbase] --> IN[Ingest services]
  BS[Bulk and daily sources: archives, FRED, ECB, BoE] --> BL[Batch loaders]
  IN --> K[Redpanda / Kafka topics]
  K --> KDB[KDB-X: intraday]
  K -- archive --> S3[Parquet on S3]
  BL --> S3
  KDB & S3 --> Q[qcore shared library]
  Q --> API[FastAPI services] & MCP[MCP server]
  API & MCP --> WEB[Next.js dashboard: live on server, replay on Vercel]
```

Kafka topics can be replayed, so any demo can be re-run from recorded data; the same replay is what powers the free Vercel version.

## Build order and effort

The data platform and an empty dashboard shell come first, so every later section plugs into a working app. Rates comes next because its curves price FX, Credit and XVA; the book and research follow once there are instruments to hold; Risk, XVA and the AI analyst come last because they sit on top of everything.

See the phase table in `PROGRESS.md` for the build order and status.

Efforts are rough part-time estimates alongside the day job, to be revised once phase 1 shows the real pace. Going deeper adds about four weeks over the earlier plan of separate projects. Each phase ends at a gate with the dashboard still working, so there is always a current version to show.

## Data acquisition

All data comes from free public sources, and where no free source exists (CDS quotes, live equity options) the data is synthetic and labelled synthetic wherever it appears. Raw data stays out of the repo; only derived or permitted snapshots are published, with each source’s terms recorded in `data/SOURCES.md`.

| Asset class | Primary free source | What it gives | Gaps and fallback | Terms checked |
| --- | --- | --- | --- | --- |
| Crypto (streaming) | [Binance market-data WebSocket](https://developers.binance.com/docs/binance-spot-api-docs/faqs/market_data_only) | Live trades and order-book updates, no API key | Coinbase public feed as fallback | Yes, 18 Dec 2026 |
| Crypto (bulk history) | [Binance public data archive](https://github.com/binance/binance-public-data/) | Daily and monthly files of trades, aggregated trades and klines; futures data too | The large-volume source for the scale tests | Yes, 18 Dec 2026 |
| Rates | FRED, US Treasury daily yield curve, Bank of England curves | Treasury yields, SOFR, gilt curves | Swap quotes are thin: build swap curves from SOFR futures and published fixings | At spec stage |
| FX | ECB reference rates, FRED | Daily fixings for major pairs | No free FX tick stream: use daily data plus crypto stablecoin pairs for live demos | At spec stage |
| Equities | Ken French data library, SEC EDGAR, a free daily price source | Factor returns, fundamentals, daily prices | Survivorship bias in free price data must be stated | At spec stage |
| Options | Deribit public API | Crypto option quotes for a real vol surface | Equity options: synthetic surface, labelled | At spec stage |
| Credit | FRED corporate spread indices | Index-level credit spreads | Single-name CDS: synthetic quotes, labelled | At spec stage |
| Commodities | EIA API, CFTC Commitments of Traders | Energy prices and inventories, positioning | Full futures curves are scarce for free | At spec stage |

Provider limits change often, so each section’s spec re-checks the current free-tier terms and dates the check.

## Deployment and the scale story

The system runs for real on a small paid server first, is recorded running, and is then served free on Vercel from those recordings, so a recruiter always sees it working without me paying for a server forever.

1. **Phase A, live:** one small cloud server runs the full stack under Docker Compose: Redpanda (Kafka-compatible), KDB-X Community Edition and/or QuestDB, S3-compatible storage, the FastAPI services and the Next.js app.
2. **Record:** a two-minute walkthrough of the whole dashboard following one market move through to Risk, plus a short clip and screenshots per section, all on live data.
3. **Phase B, replay:** the public site on Vercel serves recorded snapshots in “replay mode”, so visitors can click through every section of the same dashboard, with the videos embedded on the landing page.
4. **CI/CD throughout:** GitHub Actions runs lint, type checks and tests on every pull request, builds the images and deploys.

KDB-X Community Edition is free for personal and commercial use but [caps q at 16 GB of RAM](https://code.kx.com/licensing/usage-restrictions.html), which sizes the Phase A server and is stated on the site.

**How scale is described.** Measured results and design targets are always stated separately. The planned wording is: “Designed to scale horizontally: date- and symbol-partitioned Parquet on S3, stateless consumers, replayable Kafka topics. Tested on \[N\] GB of Binance trade archives at \[X\] messages per second on one server.” N and X are filled in only from an actual run, with the run’s output kept in the repo. Nothing has been measured yet.

## Standards and honesty rules

The portfolio is built to survive a technical interview, so every claim on the site must be backed by something in the repo.

- **Numbers come from runs.** Every latency, throughput, backtest or accuracy figure comes from a real run, with its output saved under `results/<section>/`.
- **Backtests are guarded.** Walk-forward or purged cross-validation, transaction costs included, lookahead and survivorship bias addressed, caveats on the page.
- **Maths is cross-checked.** Reference tests and QuantLib comparisons for every pricer; a wrong pricer is worse than none.
- **Data licences are respected.** Raw data is git-ignored; synthetic data is labelled wherever it is shown.
- **No employer material.** BQuant work is described in my own words, with no Bloomberg code, data, internal screenshots or client information unless permission is confirmed.
- **Engineering:** Python 3.11+ with type hints, `ruff`, `mypy` and `pytest`; one FastAPI router and one Next.js route per section, sharing one component library; architecture decision records for every design choice.
- **Understood, not just generated.** AI tools help write the code, and each section’s docs say how. The core maths is built function by function with me, so I can explain every line.

## Questions for a recruiter’s feedback

1. Do these four role families make sense together, or should the portfolio lead with one?
2. Does one connected multi-asset dashboard land better with your clients than a set of separate projects?
3. Which sections would a hiring manager open first, and which should the walkthrough video show?
4. What would they need to see in the first 30 seconds of the dashboard?
5. Is anything missing that your clients ask about (for example C++, low-latency work, or a specific asset class)?
