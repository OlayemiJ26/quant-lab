# Credit, Equities and vol

A corporate spread curve, CDS pricing on hazard curves, equity factors and fundamentals,
volatility surfaces with arbitrage checks, and option pricers from closed form to Monte Carlo
and finite differences, inside the Quant Lab dashboard. Phase 3 of the programme. Every
figure on this page was measured, and every synthetic input is labelled as synthetic.

**Try it:** [Credit](https://quant-lab-lilac.vercel.app/credit) and [Equities and vol](https://quant-lab-lilac.vercel.app/equities)
on the recorded copy (as of 31 December 2026).
**Watch it:** [67-second walkthrough](https://quant-lab-lilac.vercel.app/media/quant-lab-phase3-credit-equities.mp4)

[![The Credit page](../../docs/media/phase3-credit.jpg)](https://quant-lab-lilac.vercel.app/media/quant-lab-phase3-credit-equities.mp4)

## What it does

**Credit.**
- The high-quality corporate curve, Treasury's HQM, against our Treasury zero curve at each
  month end, giving the high-grade spread by maturity. The spread history runs for as long as
  the archive holds Treasury curves; the corporate yield history goes back to 2020.
- Eight synthetic CDS names, AA to B. Their par spreads are scaled from that day's HQM spread
  curve. Each gets a hazard curve under the ISDA standard model, its 5-year upfront for the
  standard coupon, its survival curve and its 5-year default probability.
- A CDS pricer gives the par spread, upfront, clean price, protection and premium legs,
  CS01, key-rate CS01, REC01, jump to default and the coupon schedule.

**Equities.**
- Fama-French five factors and momentum over one year, three years or since 2020. For each:
  annual return, volatility, return over volatility and maximum drawdown, plus growth of 1
  and a correlation matrix.
- Trailing-twelve-month fundamentals for twelve large US companies, from SEC filings:
  revenue, growth, margins, cash, debt, net debt and equity.

**Vol.**
- A synthetic index, SYN-IDX, with option quotes generated each day from known Heston
  parameters, plus noise and a bid-ask spread.
- A raw SVI smile is fitted per expiry, and the surface is checked for butterfly, wing and
  calendar arbitrage. The Heston calibration is shown next to the true parameters.
- The option pricer handles European, American, barrier and Asian options under
  Black-Scholes or Heston, by formula, Monte Carlo or Crank-Nicolson. It shows standard
  errors, the variance cut from control variates and a convergence chart.

**Replay.** A past moment uses only what had been published by then. An HQM month counts as
known from the 7th of the following month, a filing from its filing day, and a Ken French
month from the end of the second month after it.

## Why it matters

A credit desk turns quoted spreads into default probabilities and risk, and asks how
sensitive a book is to each point of a curve. An equity desk knows its factor exposures and
the numbers behind the companies it holds. A vol desk fits surfaces that must not allow free
money, and prices what the surface cannot price directly. Each of those jobs rests on a model
checked against an independent reference. Here the reference is QuantLib, a closed form, or,
for the calibration, parameters known in advance.

## The maths

- **Hazard curves and CDS.** The ISDA standard model (CDS2015 dates):
  - piecewise-flat hazard rates, bootstrapped one quote at a time;
  - protection integrated over the union of curve nodes, with the model's Taylor expansion
    near zero;
  - accrual on default with the half-day bias;
  - the rebate and upfront settled three business days after the trade.

  Each curve node sits one day after its contract's last payment, as in QuantLib, so a later
  quote cannot move an earlier contract.
- **Black-Scholes.** Prices, Greeks and an implied-vol solver that works on the
  out-of-the-money side, where there is no intrinsic value to cancel out.
- **SVI.** The quasi-explicit fit: for each choice of m and sigma, the smile is linear in
  three numbers, and all active constraint sets are solved at once. The fit:
  - keeps the wing slopes within Roger Lee's bound;
  - floors sigma so the fit cannot chase one noisy quote;
  - penalises any negative value of Durrleman's function.

  The calendar check compares total variance between neighbouring expiries.
- **Heston.** Lewis's single integral with the "little Heston trap" characteristic function,
  on a Gauss-Legendre grid sized from both decay rates. Heston's 1993 form is kept, to show it
  failing at long expiries. The calibration is least squares on vega-scaled price errors.
- **Monte Carlo.**
  - Exact GBM paths; antithetic variates; control variates (discounted stock for Europeans,
    the geometric Asian's closed form for arithmetic Asians).
  - A Brownian-bridge correction for continuously monitored barriers.
  - Longstaff-Schwartz for Americans, with the exercise rule fitted and priced on independent
    paths.
  - Full-truncation Euler for Heston.
- **Finite differences.** Crank-Nicolson on log-spot with Rannacher start-up steps; early
  exercise by projection; the barrier on the grid's edge; knock-ins by in-out parity.

## Data

| Source | What | Terms |
|---|---|---|
| US Treasury HQM | Corporate spot rates, monthly averages | Public domain |
| SEC EDGAR company facts | Revenue, income, cash, debt, equity, shares, as filed | Public; contact set in the user agent |
| Kenneth French Data Library | Daily factor returns | Copyrighted: only derived figures are shown or recorded |
| Synthetic | CDS par spreads (SYN-AA1 ... SYN-B1), the SYN-IDX option surface | Ours; labelled everywhere they appear |

No free source publishes single-name CDS quotes or equity implied vols. ICE BofA spreads may
not be reproduced, and Deribit is for personal use only. `data/SOURCES.md` records each
source's terms.

## Design decisions

- **Company facts get their own record** (ADR 0012). A filing has a period, a form, a tag
  and a filing date, and can restate an earlier figure. Per concept, the tag with the most
  recent figures wins, because companies switch tags. A figure a company does not report
  stays empty.
- **Synthetic data is anchored to real data.** CDS spreads scale from the day's real HQM
  curve. The vol surface comes from known parameters, so the calibration can be scored.
- **CDS discounting on the Treasury curve**, not USD OIS, because no free USD swap quotes
  exist. This was decided at sign-off and is stated on the page.
- **HQM compounding checked, not assumed.** Par yields rebuilt from the spot curve match
  Treasury's own par yields to 0.27 bp on a semi-annual basis, against 6 bp annual and
  continuous.

## Validation

[`results/phase-3/validation.md`](../../results/phase-3/validation.md), measured on the
archive:

| Check | Result | Acceptance |
|---|---|---|
| CDS vs QuantLib `IsdaCdsEngine` | 1,200 contracts on 25 days of real Treasury curves: NPV within 1e-15 of notional | |
| Bootstrap repricing | every quote within 7e-13 bp | 0.01 bp |
| Implied vol round trip | 1,332 cases within 1.1e-12 | 1e-10 |
| Heston vs QuantLib analytic engine | 360 prices, 1 week to 20 years, within 1.1e-13 | 1e-8 |
| Noise-free Heston calibration | every parameter within 9e-13 of the truth, 30 days | 1e-4 |
| Noisy calibration | 0.14 vol points median error, against 0.15 of noise | measured |
| SVI arbitrage | 0 smiles and 0 days flagged in 30 days of surfaces | pass |
| Monte Carlo | within 3 standard errors in 99.7% of 1,000 runs; error halves per 4x paths | 3 SE, 1/sqrt(N) |
| Control variates | variance cut 15x (European) and 880x (arithmetic Asian) | measured |
| Crank-Nicolson | American within 1e-4 of QuantLib FD; barriers within 3.4e-5 of its analytic engine | |

## CI/CD

Every pull request runs:
- ruff, mypy and pytest, including the QuantLib comparisons and the Credit and Equities API
  tests on committed real samples;
- the web tests and build;
- the real-kdb job.

The recorded copy on Vercel builds from `main`.

## How AI was used

Built with Claude as a full build, one reviewed pull request per milestone. The maths was
written test first against QuantLib and closed forms. The comparisons found three real
problems, which were fixed:
- the bootstrap's node placement;
- a Heston integration range too short when the vol of variance is large;
- short-expiry SVI fits that chased noisy quotes.

## Limitations

- The CDS names and the vol surface are synthetic. The pages show working maths, not
  market levels for real firms.
- CDS discounting is on the Treasury curve, not OIS.
- The spread history is as long as the archive's Treasury history, which starts in December
  2025.
- There is no equity price data, so no valuation ratios.
- Some companies' figures are missing under the tags read. Exxon Mobil's EDGAR facts end
  with its filing of May 2026.
- Longstaff-Schwartz gives a lower bound. American prices on the page come from finite
  differences.

## How to run it

```bash
uv sync --all-packages
uv run python -m qlab_services.loaders.history --start 2025-12-01 --end 2026-12-31 --out data/archive
uv run python tools/dev_api.py --archive data/archive          # API on :8000
cd web && API_URL=http://localhost:8000 npm run dev             # pages on :3000
uv run python tools/validate_phase3.py --archive data/archive  # rewrites results/phase-3/
```

The backfill asks SEC for company facts; set `EDGAR_USER_AGENT` (a name and contact) in
`.env` first.
