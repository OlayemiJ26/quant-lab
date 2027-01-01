# Phase 2 validation: rates and FX on a year of real data

Run on 1 January 2027 at commit `c2b02c5` plus the 35-pillar SONIA change, with
`uv run python tools/validate_phase2.py --archive <backfill>`. The raw figures are in
[validation.json](validation.json); the run took 191 s.

**Data.** 47,051 daily values and 27,357 Treasury prices, backfilled from the sources
themselves (`qlab_services.loaders.history`): Treasury par yields, ECB AAA curves and €STR,
New York Fed SOFR, Bank of England OIS curves and the SONIA fixing, ECB euro reference rates,
and 60 business days of FedInvest prices. 1 December 2025 to 31 December 2026.

## Acceptance criteria

| Criterion | Target | Measured | |
| --- | --- | --- | --- |
| Curves reprice their inputs, every day | 0.01 bp | Treasury 1.3e-11 bp over 272 days; SONIA 2e-11 bp over 266 days | Met |
| SONIA zero rates against the Bank of England's OIS curve, to 25 years | 1 bp at every pillar, 20+ days | 0.0000 bp at our 35 pillars on all 266 days; see the note below on points between pillars | Met |
| Our NSS fit against the ECB's own Svensson curve, 1 to 30 years | 2 bp | worst 0.94 bp (23 Jan 2026) over 275 days; none over 2 bp | Met |
| Treasury NSS fit error measured, not assumed | measured | RMSE on par yields: median 2.45 bp, 95th percentile 3.32 bp, worst 4.41 bp over 272 days | Met |
| Real Treasuries against QuantLib (351 notes and bonds, 30 Dec 2026) | 1e-8 per 100 | yield 1.5e-11 bp; accrued 1.1e-14; clean price from yield 4.1e-13 per 100 | Met |
| Key-rate DV01s add up to the parallel DV01 | within 1% | 54 SONIA swaps (1 to 25 years, at par and off par, both sides): worst 0.00018%; 4 Treasury bonds: worst 0.00012% | Met |
| Only data known at the as-of time is used | same numbers | 16 views (3 curves and EUR/USD on 4 dates) rebuilt from only the rows published by then: all 16 identical | Met |
| OIS par rates, Garman-Kohlhagen prices and Greeks against QuantLib; smile round trip; CIP | as spec | unit tests on every CI run (`libs/qcore/tests`, `services/tests/test_rates_api.py`) | Met |

### SONIA between pillars, and the one-month point

Comparing at every point the Bank publishes (monthly to 5 years, then every 6 months), not
only at our pillars: every maturity beyond one month stays within **0.53 bp on every day**.
The **one-month** point is over 1 bp on 16 of 266 days, worst **1.81 bp on 25 November 2026**.

The reason is a difference in method, not an error. The one-month swap ends on a business day
(on 25 November, a month on lands on Christmas Day, so the swap ends on 29 December), which
puts the Bank's one-month point before our first pillar. Our curve holds one rate flat over
that first stretch, while the Bank's fitted spline rises through it: on 25 November, 9 bp
between one and two months, as the market priced the next rate decision. The Bank publishes
nothing shorter than one month, so there is no market input to add there. With 33 pillars
(no 30-month and 42-month swaps) the 2½-year point was over 1 bp on 9 days too; adding those
two pillars fixed it.

### Notes

- The EUR NSS fit error is near zero (median 0.0 bp, worst 0.31 bp) because the ECB's zero
  rates are themselves from a Svensson fit: fitting the same model to them recovers it.
  Comparing against the ECB's published parameters is the real test, and it is in the table.
- Bumping only the pillars up to a swap's maturity (ADR 0011) changes the 7-year swap's
  key-rate total by £0.0008 on £10m, against bumping all pillars: the shortcut is exact to
  rounding.

## Speed

In-process on the build machine, warm caches, median of 15 calls (5 for the swap):

| Call | ms |
| --- | ---: |
| Rates, US Treasury (curve, fit, carry, flies, 351 bonds rich and cheap) | 110 |
| Rates, SONIA | 18 |
| Rates, EUR AAA | 6 |
| SONIA swap, 10 years, with key-rate DV01s | 710 |
| FX, EUR/USD (ladder, carry table, default option) | 82 |
| FX option, 1-year put | 19 |

The first Treasury view after start-up took 19 s, computing 60 days of bond spreads; the API
does this in the background when it starts (ADR 0011).
