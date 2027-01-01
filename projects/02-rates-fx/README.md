# Rates and FX

Curves, bonds, swaps, FX forwards and options on a year of real market data, inside the
Quant Lab dashboard. Phase 2 of the programme; every figure on this page was measured.

**Try it:** [Rates](https://quant-lab-lilac.vercel.app/rates) and [FX](https://quant-lab-lilac.vercel.app/fx)
on the recorded copy (as of 31 December 2026).
**Watch it:** [60-second walkthrough](https://quant-lab-lilac.vercel.app/media/quant-lab-phase2-rates-fx.mp4)

[![The Rates page](../../docs/media/phase2-rates.jpg)](https://quant-lab-lilac.vercel.app/media/quant-lab-phase2-rates-fx.mp4)

## What it does

**Rates.** Three curves: US Treasury, sterling SONIA OIS and the ECB's AAA euro government
curve. For each: an exact bootstrapped curve, a Nelson-Siegel-Svensson (NSS) fit, zero and
forward rates, the 2s10s spread and two butterflies with one-year z-scores, and three-month
carry and roll-down by tenor. 300 Treasury notes and bonds are priced off the fitted curve
and ranked rich to cheap by the z-score of their spread. A SONIA swap pricer gives the par
rate, PV, DV01 and key-rate DV01s for any tenor to 25 years.

**FX.** EUR/USD, GBP/USD and EUR/GBP: ECB spot, a forward ladder to two years by covered
interest parity, a carry-to-vol table, and a Garman-Kohlhagen option pricer with Greeks in
money terms and a volatility smile from ATM, 25-delta risk reversal and butterfly.

**Replay.** Any past moment shows only what had been published by then, so the numbers a
user saw on a day can be reproduced exactly.

## Why it matters

This is the daily toolkit of a rates or FX desk: where the curve is, what it implies for
forwards, which bonds look cheap against it, what a position carries and how it moves when
rates move. Each number here is built from public data and checked against an independent
reference (QuantLib, the Bank of England's own curve, the ECB's own fit), which is what a
desk quant is asked to do before anyone trades on a model.

## The maths

- **Bootstrap** (`qcore.curves.bootstrap`): solves one discount factor per input in maturity
  order, with log-linear discount factors between pillars (flat forwards), so each curve
  reprices its inputs exactly. Treasury par yields are semi-annual bonds; SONIA swaps use
  their market conventions (spot start, annual, ACT/365F, UK calendar, modified following).
- **NSS** (`qcore.curves.nss`): six parameters, fitted by least squares over a grid of decay
  times: to par yields for Treasuries, to zero rates for SONIA and EUR.
- **Bonds** (`qcore.instruments.bond`): street convention (ACT/ACT ICMA, T+1), yield from
  price, duration, convexity, and the spread of a bond's yield over the curve's yield for the
  same cash flows, which is the rich and cheap measure.
- **Risk** (`qcore.risk.rates`): DV01 by bumping the input quotes and rebuilding the curve;
  key-rate DV01 by bumping one input at a time, which adds up to the parallel DV01.
- **FX** (`qcore.instruments.fx`, `qcore.models.garman_kohlhagen`): forwards by covered
  interest parity from spot date, Garman-Kohlhagen prices and Greeks, spot and forward deltas,
  the delta-neutral ATM strike, and a smile through the 25-delta put, ATM and 25-delta call.

## Data

All free and public; terms checked on 30 December 2026 and recorded in
[`data/SOURCES.md`](../../data/SOURCES.md).

| Source | What |
| --- | --- |
| US Treasury | Daily par yield curve, 1 month to 30 years |
| TreasuryDirect FedInvest | End-of-day prices for every Treasury security |
| ECB Data Portal | AAA euro curve (Svensson parameters and zero rates), €STR, euro reference rates |
| New York Fed | SOFR |
| Bank of England | SONIA OIS and gilt curves; the SONIA fixing |

The Bank of England's yield-curve spreadsheets may be used for personal and non-commercial
purposes, but republishing them needs the Bank's permission. So the public recorded copy
leaves out SONIA, the sterling pairs and the swap pricer; they run on the live server.
Values are stored in percent as published, with the time each was loaded, so replay can ask
what was known when.

## Design decisions

- [ADR 0010](../../docs/adr/0010-curve-points-and-bond-prices.md): curve points reuse the
  daily observation record with structured series ids; only bond prices get a new record,
  topic, kdb table and archive dataset.
- [ADR 0011](../../docs/adr/0011-rates-and-fx-pages-computed-on-request.md): pages are
  computed on request from stored inputs, so live and replay run the same code; repeated work
  is cached by its inputs; a swap's key rates bump only the pillars up to its maturity, which
  is exact and 3 to 10 times faster.
- USD is discounted on the Treasury curve (there are no free USD swap quotes), and FX option
  vols default to realised vol of ECB fixings (there is no free source of implied vols). Both
  are stated on the pages.

## Validation

Full results: [`results/phase-2/validation.md`](../../results/phase-2/validation.md). Measured
over 1 December 2025 to 31 December 2026:

- Curves reprice their inputs to 1e-11 bp, every day.
- Our euro fit is within 0.94 bp of the ECB's own Svensson curve on every day (target 2 bp).
- Our SONIA curve matches the Bank of England's at every pillar, and within 0.53 bp at every
  published point beyond one month; the one-month point differs by up to 1.8 bp on 16 days,
  explained in the results.
- 351 real Treasuries: yield, accrued and price match QuantLib to 1e-11 bp and 1e-12 per 100.
- Key-rate DV01s add up to the DV01 to within 0.0002% for 54 swaps and 4 bonds.
- 16 views rebuilt from only the data published by their date came out identical.

## CI/CD

Every pull request runs ruff, mypy and pytest (including the QuantLib comparisons and the
Rates and FX tests on committed real samples), the web tests and build, and a real-kdb job
that stores and reads bond prices through end of day. The recorded copy on Vercel builds
from `main`.

## How AI was used

Built with Claude in reviewed milestones (full build). The maths was written test first,
against QuantLib and closed forms; each milestone was reviewed as a pull request before
merging. Claude also ran the backfill, found and fixed the bugs its checks exposed (a coupon
read as a decimal, one-day swap stubs, 16 SONIA pillars being too few) and wrote this page.

## Limitations

- Government curves are not the curves dealers fund on, and cross-currency basis is not
  modelled, so forward points differ from market points.
- The option smile's shape is user-set; only the ATM level comes from data (realised vol).
- Sterling views are live-server only until the Bank of England grants permission.
- The SONIA curve's first month is flat; the Bank publishes nothing shorter to build from.

## How to run it

```bash
uv sync --all-packages
uv run python -m qlab_services.loaders.history --start 2025-12-01 --end 2026-12-31 --out data/archive
uv run python tools/dev_api.py --archive data/archive          # API on :8000, real rates data
cd web && API_URL=http://localhost:8000 npm run dev             # pages on :3000
uv run python tools/validate_phase2.py --archive data/archive  # rewrites results/phase-2/
```

The backfill takes about three minutes and writes about 3 MB of Parquet (kept out of git).
