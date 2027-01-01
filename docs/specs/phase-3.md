# Quant Lab spec: Phase 3, Credit and Equities and vol

Jan 1, 2027 · @Olayemi Ayantunji · signed off Jan 1, 2027 (full build)

## Goal and scope

Phase 3 turns the Credit and Equities and vol menu items into working desk tools: a real corporate credit spread curve, CDS pricing on hazard-rate curves, equity factor and fundamentals views, volatility surfaces with no-arbitrage checks, and option pricers from closed form to Monte Carlo and finite differences. Commodities, planned for Phase 3, moves to its own phase next so these two can ship first.

**In scope**

- **Credit spreads (real):** the US Treasury’s High Quality Market (HQM) corporate bond curve against our own Treasury curve, giving a monthly AA/A corporate spread curve from 6 months to 30 years, with its history and z-scores.
- **CDS (synthetic quotes, real maths):** hazard-rate bootstrap and ISDA standard model pricing for a set of invented names, labelled synthetic: par spreads, upfront at 100 and 500 bp coupons, survival curves, CS01, recovery sensitivity and jump to default.
- **Equities (real):** Fama-French five factors plus momentum, daily (cumulative returns, rolling volatility and correlations), and reported fundamentals for about a dozen large US companies from SEC EDGAR.
- **Volatility (synthetic surface, real maths):** implied vols, a raw SVI fit per expiry with butterfly and calendar arbitrage checks, and Heston calibration. The surface is generated from known Heston parameters plus noise, so calibration is tested against a known truth.
- **Option pricers:** Black-Scholes and Heston; European, American, barrier and Asian options; analytic, Monte Carlo (antithetic and control variates) and Crank-Nicolson finite differences, with standard errors and convergence shown.
- **Validation:** every pricer checked against QuantLib and closed forms; real data checked against the source’s own published figures.
- **Engineering:** new loaders on the Phase 1 platform, API routers, two dashboard pages, ADRs, docs, a video and an updated recorded copy.

**Out of scope for Phase 3:** real single-name CDS quotes and real option quotes (no free source that allows publishing: see Data acquisition), rating-level index spreads (ICE BofA terms forbid reproduction), single-stock price charts (no free daily prices with publishing rights), Commodities (next phase), the positions book (Phase 4) and VaR (Phase 5).

**Decisions to sign off** (each is written out under Milestones):

1. Scope: Credit and Equities and vol now; Commodities next as its own phase.
2. Credit spreads from Treasury HQM (public) rather than ICE BofA (no reproduction).
3. CDS quotes and the equity vol surface synthetic and labelled; Deribit’s real crypto options not used, as its data is for personal use only.
4. CDS discounted on our Treasury curve (no free USD swap curve), stated on the page.

## Data acquisition

Three new free sources can be published; the rest of what these pages need has no free source that allows publishing, so it is synthetic and labelled. Terms checked on 1 January 2027.

| Source | What it gives | Frequency | Key | Terms | On the public site | Fallback |
| --- | --- | --- | --- | --- | --- | --- |
| [US Treasury HQM corporate curve](https://home.treasury.gov/data/treasury-coupon-issues-and-corporate-bond-yield-curve/corporate-bond-yield-curve) | Spot rates, 0.5 to 100 years, for bonds rated AAA, AA or A; monthly averages since 1984 | Monthly, early in the next month | None | US government work | Yes | The same series on FRED (HQMCB\*) |
| [Kenneth R. French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html) | Fama-French five factors and momentum, daily since 1963 | Updated monthly to quarterly | None | Free for research, cited | Derived charts, cited; raw files not republished | None needed |
| [SEC EDGAR XBRL API](https://www.sec.gov/edgar/sec-api-documentation) | Reported financials (revenue, margins, debt, cash, shares) by company and period | As filed | None; a declared user agent, 10 requests a second at most | US government work | Yes | EDGAR’s nightly bulk file |
| Phase 2 Treasury curve | Discounting for CDS and the spread curve | Daily | None | US government work | Yes | None needed |
| Synthetic CDS quotes | Par spreads for invented names by rating, built from the HQM spread level plus a rating multiple and seeded noise | Daily, generated | None | Ours | Yes, labelled synthetic on every panel | None needed |
| Synthetic equity vol surface | Option quotes on an invented index, generated from known Heston parameters plus seeded noise and bid-ask | Daily, generated | None | Ours | Yes, labelled synthetic | None needed |

**Checked and not used:**

- **ICE BofA option-adjusted spreads on FRED** (index spreads by rating): FRED notes that reproduction in any form is prohibited without ICE’s written permission, and since April 2026 FRED keeps only three years of history.
- **Deribit options** (a real crypto vol surface): its membership terms say market data and derived data are for personal use only, so neither the quotes nor a surface fitted to them can be shown to others.
- **Free daily stock prices** (Yahoo, Stooq, Alpha Vantage, Tiingo free tiers): personal-use licences; no single-stock price charts until a source allows publishing.

**To do before building:** allow three more hosts under Settings, Capabilities so the sandbox can load them: `mba.tuck.dartmouth.edu`, `www.sec.gov` and `data.sec.gov`. EDGAR asks for a contact in the user agent: you set it in `.env` as `EDGAR_USER_AGENT`, never in code or chat.

## Expected output

Two new pages. The headline Credit number is real and already computed: in November 2026, high-grade corporates (AAA to A) paid 66 bp over Treasuries at 5 years and 91 bp at 10.

*Chart: High-grade corporates paid more the longer they ran: 32 bp at 1 year, 91 bp at 10 (US Treasury HQM spot rates (monthly average, November 2026) minus the Phase 2 Treasury zero curve averaged over the same 19 business days; both semi-annual. Computed 1 Jan 2027.)*

Spread, basis points\
The 20-year dip mirrors the Treasury curve's own 20-year hump, not the corporate curve.

**Credit page** (`/credit`)

| Panel | What it shows | Data | Label on screen |
| --- | --- | --- | --- |
| Tiles | 5-year and 10-year spreads, 2s10s slope of the spread curve, z-score against the last 3 years | HQM and Treasury, monthly | Real |
| Spread curve | HQM spot, Treasury zero and the spread between them, 6 months to 30 years | HQM and Treasury | Real |
| Spread history | 2, 5 and 10-year spreads by month since 2020 | HQM and Treasury | Real |
| CDS names | Par spreads at 1 to 10 years, upfront at 100 and 500 bp coupons, CS01, jump to default, for about eight invented names from AA to B | Generated from the HQM level by rating | Synthetic |
| CDS pricer | Pick a name, tenor, coupon, notional and recovery: upfront, accrued, PV, CS01, Rec01, survival and hazard curves | Synthetic quotes, Treasury discounting | Synthetic quotes, real maths |

**Equities and vol page** (`/equities`)

| Panel | What it shows | Data | Label on screen |
| --- | --- | --- | --- |
| Factors | Cumulative returns of market, size, value, profitability, investment and momentum; rolling 3-month volatility and correlations | Ken French, daily | Real, cited |
| Fundamentals | Revenue, growth, operating margin, net debt and cash for about 12 large US companies, last 8 quarters | SEC EDGAR | Real |
| Vol surface | Implied vol by strike and expiry as a heatmap, smiles by expiry, SVI fit with a pass or fail for butterfly and calendar arbitrage | Generated from known Heston parameters | Synthetic |
| Heston calibration | Fitted parameters against the true ones, fit error by expiry | Synthetic surface | Synthetic |
| Option pricer | European, American, barrier or Asian; Black-Scholes or Heston; analytic, Monte Carlo or finite differences: price, Greeks, standard error and a convergence chart | Synthetic surface or user inputs | Synthetic or user-set |

Mock-ups of both pages, with the figures above, go on the design canvas beside the Rates and FX boards once this spec is agreed. Figures there that are not from a run are marked illustrative.

## What gets built

Six new `qcore` modules carry the maths; the platform gains three loaders and two synthetic generators, and the API and web app each gain two pages’ worth of routes. Everything reuses the Phase 2 curves, archive layout and replay rules.

| Part | What it does | Checked against |
| --- | --- | --- |
| `qcore.credit.hazard` | Piecewise-flat hazard-rate curve bootstrapped from CDS par spreads; survival probabilities, default densities | Repricing every input quote |
| `qcore.credit.cds` | ISDA standard model: quarterly IMM dates, ACT/360, accrual on default, upfront and running conventions (100 and 500 bp coupons), CS01, Rec01, jump to default | QuantLib `IsdaCdsEngine` |
| `qcore.models.black_scholes` | Prices, Greeks and an implied-vol solver | Closed forms, put-call parity, QuantLib |
| `qcore.models.svi` | Raw SVI fit per expiry; butterfly (Durrleman) and calendar (total variance rising) checks | Known-parameter recovery; arbitrage tests on crafted bad surfaces |
| `qcore.models.heston` | Characteristic function pricing (the stable form) and calibration to a surface | QuantLib `AnalyticHestonEngine`; recovery of the true parameters |
| `qcore.numerics` | Monte Carlo with antithetic and control variates, Crank-Nicolson finite differences with early exercise | Analytic prices, QuantLib FD and barrier engines, convergence rates |
| Loaders | Treasury HQM (monthly spreadsheet), Ken French factors (daily zip), SEC EDGAR company facts (JSON) | The source’s own published figures |
| Synthetic generators | CDS quotes by rating and an equity option surface, from fixed seeds, every value flagged synthetic | Deterministic: the same seed gives the same data |
| API | `/v1/credit`, `/v1/credit/cds`, `/v1/equities`, `/v1/vol/surface`, `/v1/vol/price`, computed on request with as-of rules (ADR 0011) | Tests on committed samples |
| Pages | `/credit` and `/equities`, the same chart and table components as Rates and FX | Headless-browser checks, live and recorded copy |

**Data model.** HQM points and factor returns travel as daily observations with structured ids (`HQM.SPOT.5Y`, dated at month end and marked as monthly averages; `FF.HML`, `FF.MOM`), as ADR 0010 set out. Company facts get their own record (company, concept, period, value, unit, form, filing date) in a new archive dataset; an ADR will record the choice. Synthetic quotes are generated at request time from the seed, not stored, so nothing synthetic can be mistaken for loaded data.

## Acceptance criteria

Each criterion is measured and written into `results/phase-3/`; a miss is reported with its cause, as in Phase 2.

**Credit**

- [ ] The hazard curve reprices every CDS quote to within 0.01 bp.
- [ ] CDS upfront, PV, accrued and par spread match QuantLib’s ISDA engine to 1e-8 per unit notional, for standard contracts at 1 to 10 years and both coupons.
- [ ] Key-rate CS01s add up to the parallel CS01 within 1%.
- [ ] The HQM spread curve is computed for every month loaded, with both sides’ compounding stated and checked against Treasury’s own HQM par yields.
- [ ] Every synthetic number is labelled synthetic on screen and in the API.

**Volatility and option pricers**

- [ ] Implied vol round trips (price to vol to price) to 1e-10.
- [ ] Heston prices match QuantLib’s analytic Heston engine to 1e-8, including long expiries where the unstable form fails.
- [ ] Calibration to the noise-free synthetic surface recovers the true Heston parameters to 1e-4; with noise, the fit error is measured and shown.
- [ ] SVI fits pass the butterfly and calendar checks on the synthetic surface, and the checks catch arbitrage planted in a test surface.
- [ ] Monte Carlo prices fall within 3 standard errors of the analytic price, the error shrinks as one over the square root of the paths, and the control variate cuts the variance by a measured factor.
- [ ] Finite differences match QuantLib for American puts to 1e-3, and converge at second order in the grid.
- [ ] Barrier and Asian prices match QuantLib’s analytic engines (geometric Asian exactly; arithmetic within 3 standard errors).

**Equities**

- [ ] Factor returns compounded to years match the annual figures in the same Ken French files to rounding.
- [ ] EDGAR facts match the filed numbers for a sample of companies and periods.

**Product**

- [ ] Both pages work live, in replay and on the recorded copy; as-of rules hold (a view rebuilt from only the data published by its date comes out identical).
- [ ] CI runs all of the above; ADRs record each design choice; the `projects/` page, validation results and a 60-second video are published.

## Milestones and decisions to take

Seven milestones, each ending in a pull request with CI green, in this order (the maths before the pages that show it):

1. Loaders and storage: Treasury HQM, Ken French factors, SEC EDGAR facts; the two synthetic generators.
2. Credit maths: hazard-rate bootstrap and the ISDA CDS engine, against QuantLib.
3. Black-Scholes, implied vol, SVI and the arbitrage checks.
4. Heston pricing and calibration.
5. Monte Carlo and finite differences; American, barrier and Asian options.
6. API routes and the Credit and Equities and vol pages.
7. Validation results, docs, the 60-second video and the recorded copy.

Rough effort: about seven part-time weeks, on the Phase 2 pace.

**Decisions taken at sign-off** (1 January 2027, the recommended options):

1. **Scope:** Credit and Equities and vol now; Commodities as the next phase.
2. **Credit spreads:** Treasury HQM, public and monthly, high grade only. ICE BofA spreads are not used.
3. **Vol surface:** a synthetic surface from known Heston parameters, labelled. Deribit is not used.
4. **CDS discounting:** the Phase 2 Treasury curve, stated on the page.
5. **Build mode:** full build, one pull request per milestone.
