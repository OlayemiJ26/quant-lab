# Quant Lab spec: Phase 2, Rates and FX

Dec 27, 2026 · @Olayemi Ayantunji · signed off Dec 30, 2026 (full build)

## Goal and scope

Phase 2 turns the Rates and FX menu items into working desk tools: build US, UK and euro curves every day, price bonds, swaps, FX forwards and FX options from them, and show where value and risk sit. The curves built here are the ones Credit, Portfolio and Risk will price with later.

**In scope**

- **Curves:** a US Treasury curve, a sterling SONIA OIS curve and a euro AAA government curve, each bootstrapped to zero rates and discount factors, with forward rates and a Nelson-Siegel-Svensson (NSS) fit.
- **Bonds:** price every US Treasury note and bond off the fitted curve, show yield, duration and convexity, and rank them rich or cheap against the curve.
- **Swaps:** price SONIA overnight index swaps (OIS) at any tenor, with par rate, PV and DV01.
- **Rates analytics:** carry and roll-down by tenor, curve spreads and butterflies with z-scores against their history, and key-rate DV01 for any bond or swap.
- **FX:** forwards and forward points from covered interest parity on the curves above, Garman-Kohlhagen option pricing with Greeks, delta-quoted smiles (ATM, risk reversal, butterfly), and a carry table across USD, EUR and GBP.
- **Validation:** every pricer checked against closed forms, round-trips and QuantLib, and every curve checked against the central bank's own published curve.
- **Data:** five new daily loaders feeding the Phase 1 platform; the dashboard's top bar (as-of date) drives both pages, live or replay.
- **Engineering:** two new API routers, two new dashboard pages, ADRs, docs and an updated Vercel recorded copy.

**Out of scope for Phase 2:** a live USD SOFR swap curve from market quotes (no free source: see Data acquisition), cross-currency basis, FX implied volatility from the market, inflation-linked bonds, the positions book (Phase 4) and full VaR (Phase 5). A paid server is not needed: all Phase 2 data is daily.

## Data acquisition

Phase 2 adds five free daily sources, none needing a key, and keeps the Phase 1 ones (FRED, ECB FX, BoE SONIA). Terms were checked on 27 December 2026; raw files stay git-ignored, only derived curves and prices go into the recorded copy, and each source's terms go into `data/SOURCES.md`.

| Source | What it gives | Frequency | Terms and limits (checked 27 Dec 2026) | Fallback |
| --- | --- | --- | --- | --- |
| [US Treasury daily interest rate XML feed](https://home.treasury.gov/treasury-daily-interest-rate-xml-feed) | Par yields at 13 tenors, 1 month to 30 years; bill rates | Daily, after the US close | US government data, plain GET requests by year or month. Treasury fits the par curve with a monotone convex spline on bid prices of the newest issues ([methodology](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=real)) | FRED constant-maturity series (already loaded) |
| [TreasuryDirect FedInvest prices](https://www.treasurydirect.gov/govt/rates/rates_fip.htm) | End-of-day buy, sell and valuation prices for every marketable Treasury, by CUSIP | Daily, after 13:00 ET | US government data. Endpoint and file layout to be confirmed in milestone 1 | Price only the on-the-run issues implied by the par curve |
| [Bank of England yield curves](https://www.bankofengland.co.uk/statistics/yield-curves) | Fitted sterling OIS curve (to 25 years) and nominal gilt curve, spot and forward | Daily; archive updated by the 2nd working day of each month | Spreadsheets only, not an API. Published under the Bank's terms; storing the data is covered in its [FAQ](https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/frequently-asked-questions-yield-curves.pdf) | BoE database SONIA and 5, 10, 20-year gilt yields |
| [ECB euro area yield curves](https://data.ecb.europa.eu/methodology/yield-curves) | Svensson parameters plus spot, forward and par rates, AAA and all-issuer curves; €STR from the same portal | Daily at 12:00 CET on TARGET days | Data portal API, no key. The ECB says the curves are not meant for price quotes or finding trading opportunities, so the page shows them as a reference and says so | Bundesbank yield curve estimates |
| [New York Fed Markets Data API](https://www.newyorkfed.org/markets/reference-rates/sofr) | SOFR, SOFR averages and SOFR index | Daily, about 08:00 ET | Licence to use, copy and distribute with the attribution line in the [terms of use](https://www.newyorkfed.org/privacy/termsofuse.html) | FRED SOFR series (already loaded) |

**What has no free source, and how Phase 2 handles it**

- **USD SOFR swap quotes.** CME data on its website is [view only](https://cmegroup.com/trading/interest-rates/sofr-strip-rates.html), and ICE swap rates [need a licence](https://www.ice.com/report-partial/disclaimer/180/sofr). Sterling swaps are priced off real market-implied rates (the BoE OIS curve) instead.
- **FX implied volatility.** No free source for FX option vols. The option pricer is real; its default vol is the realised vol of ECB rates, and smile inputs are user-set and labelled as such on screen.
- **Cross-currency basis.** Not modelled. FX forwards follow covered interest parity exactly, which overstates or understates real forward points by the basis; the page says so.

## What gets built

The maths lives in `qcore`, written once and tested against references; the services and pages only call it.

| Module | What it holds | Key maths | Checked against |
| --- | --- | --- | --- |
| `qcore.curves` | Discount curve object, interpolation, bootstrappers for Treasury par yields and SONIA OIS, forward rates, NSS fitting | Sequential bootstrap; log-linear interpolation of discount factors; NSS least squares | Each input repriced to 0.01 bp; BoE OIS curve; ECB's published Svensson parameters; QuantLib |
| `qcore.instruments` | Fixed-rate bond, OIS swap, FX forward, European FX option | Cash-flow schedules with real calendars and day counts (from Phase 1) | QuantLib prices and accrued interest |
| `qcore.models` | Garman-Kohlhagen; delta conventions; smile from ATM, risk reversal and butterfly | Closed-form option prices and Greeks; delta-to-strike conversion | Put-call parity; QuantLib; Greeks against finite differences |
| `qcore.risk` | DV01, key-rate DV01, carry and roll-down, spread and butterfly z-scores, FX Greeks in money terms | Bump-and-revalue on the curve's inputs | Key-rate DV01s add up to the parallel DV01; hand-worked examples |

Bootstrap, for a par instrument with coupon c and accrual fractions τ:

$$D(t_n) = \frac{1 - c \sum_{i=1}^{n-1} \tau_i D(t_i)}{1 + c\,\tau_n}$$

Nelson-Siegel-Svensson zero curve:

$$y(t) = \beta_0 + \beta_1 \frac{1-e^{-t/\tau_1}}{t/\tau_1} + \beta_2 \left(\frac{1-e^{-t/\tau_1}}{t/\tau_1} - e^{-t/\tau_1}\right) + \beta_3 \left(\frac{1-e^{-t/\tau_2}}{t/\tau_2} - e^{-t/\tau_2}\right)$$

Covered interest parity and Garman-Kohlhagen:

$$F(t) = S \, \frac{D_{\text{for}}(t)}{D_{\text{dom}}(t)}, \qquad C = D_{\text{dom}}(t)\,[F\,N(d_1) - K\,N(d_2)], \quad d_{1,2} = \frac{\ln(F/K) \pm \tfrac12\sigma^2 t}{\sigma\sqrt{t}}$$

**Carry and roll-down** for a bond held for a horizon h: the income earned minus the funding cost, plus the price gain from rolling down an unchanged curve to a shorter maturity. **Key-rate DV01:** bump one curve input by 1 bp, rebuild the curve, reprice; the sum over all inputs should match a parallel 1 bp bump to within 1%.

## Architecture and data model

Phase 2 reuses the Phase 1 platform as it stands and adds three topics, three kdb tables and two API routers. Nothing in the live crypto path changes.

```mermaid
flowchart LR
  SRC[Daily sources: Treasury, FedInvest, BoE, ECB, NY Fed] --> LD[Daily loaders]
  LD --> K[Redpanda: md.curve.v1, md.bond.v1, md.curveparams.v1]
  K --> ST[kdb curve and bond tables; Parquet on S3]
  ST --> Q[qcore: curves, instruments, models, risk]
  Q --> API[FastAPI /v1/rates, /v1/fx]
  API --> WEB[Rates and FX pages; Vercel recorded copy]
  V[Validation in CI: QuantLib, BoE and ECB curves] -. checks .-> Q
```

| Topic | kdb table | One row is | Main columns |
| --- | --- | --- | --- |
| `md.curve.v1` | `curvePoint` | One published rate on one curve, one day | date, curve, kind (par, zero, forward), tenor, rate, source |
| `md.bond.v1` | `bondPrice` | One Treasury's end-of-day price | date, CUSIP, coupon, maturity, buy, sell, end-of-day price |
| `md.curveparams.v1` | `curveParams` | One published model fit | date, curve, model, β0 to β3, τ1, τ2 |
| `md.daily.v1` (existing) | `daily` | One fixing | SOFR, €STR, SONIA, as today |

Design choices recorded as ADRs: discount-factor interpolation, day-count and calendar conventions per curve, CIP without basis, and the USD swap decision.

## Expected output

Two new pages join the dashboard, in the same layout and top bar as Phase 1. Mockups (illustrative numbers): Rates and FX on the design canvas.

| Page | Panel | What the user sees and does |
| --- | --- | --- |
| Rates | Curve switch and headline tiles | Picks US Treasury, SONIA OIS or EUR AAA; sees 2-year and 10-year yields, 2s10s with its z-score, and the NSS fit error |
| Rates | Curve chart | Par inputs as dots, the NSS zero curve and the forward curve, 3 months to 30 years |
| Rates | SONIA swap pricer | Enters notional, tenor and fixed rate; gets par rate, PV, DV01 and a key-rate DV01 bar chart that adds up to the DV01 |
| Rates | Rich and cheap | Treasuries ranked by spread to the fitted curve, with z-score and a Rich, Fair or Cheap tag |
| Rates | Carry, roll-down and butterflies | 3-month carry plus roll-down by tenor; 2s5s10s and 5s10s30s with 1-year z-scores |
| FX | Pair switch and tiles | EUR/USD, GBP/USD or EUR/GBP; ECB spot, 1-year forward, rate gap and realised vol |
| FX | Forward ladder | 1 month to 2 years: each currency's zero rate, the outright forward and forward points |
| FX | Option pricer | Notional, expiry, strike and vol in; premium, delta, gamma and vega out |
| FX | Smile | Vol by delta from ATM, risk reversal and butterfly inputs, marked user-set |
| FX | Carry table | Carry, realised vol and carry-to-vol for each pair |

## Acceptance criteria

**Curves**

- [ ] Every curve reprices each of its inputs to within 0.01 bp, every day loaded.
- [ ] Our SONIA zero rates match the BoE's published OIS spot curve to within 1 bp at every pillar to 25 years, over at least 20 business days.
- [ ] Our NSS fit to the ECB AAA curve gives spot rates within 2 bp of the curve from the ECB's own Svensson parameters, 1 to 30 years.
- [ ] The Treasury NSS fit error (RMSE on par yields) is measured and written into the results, not assumed.

**Pricers**

- [ ] Bond clean price, accrued interest and yield match QuantLib to 1e-8 per 100 face for a set of real Treasuries.
- [ ] OIS swap par rates and PVs match QuantLib on the same curve to 0.01 bp.
- [ ] Garman-Kohlhagen prices match QuantLib to 1e-10, put-call parity holds to 1e-10, and each Greek matches a finite-difference estimate.
- [ ] Smile: ATM, 25-delta risk reversal and butterfly inputs convert to strikes and back to the same vols.

**Analytics**

- [ ] Key-rate DV01s sum to the parallel DV01 within 1% for every bond and swap tested.
- [ ] Carry and roll-down, spreads and butterflies use only data known at the as-of date (replay shows the same numbers as live did that day).
- [ ] FX forwards satisfy covered interest parity exactly on our curves, and the page states that cross-currency basis is not modelled.

**Product**

- [ ] Rates and FX pages work in live and replay, and on the Vercel recorded copy, with at least 20 business days of history.
- [ ] Every number on screen traces to a loader run or a `qcore` call; synthetic or user-set inputs are labelled on screen.
- [ ] CI runs all of the above tests; ADRs record each design choice; `projects/` docs and a 60-second Rates and FX video are published.

## Milestones and decisions taken

About six part-time weeks, full build, each milestone ending in a pull request with CI green.

| # | Milestone | Weeks |
| --- | --- | --- |
| 1 | Daily loaders and storage | 0 to 1 |
| 2 | Curve object and bootstrappers | 1 to 2 |
| 3 | NSS fit, bonds, rich and cheap | 2 to 3 |
| 4 | DV01, key rates, carry, butterflies, SONIA swaps | 3 to 4 |
| 5 | FX forwards, options, smile, carry | 3.5 to 4.5 |
| 6 | API routers and the two pages | 4.5 to 5.5 |
| 7 | Validation, docs, video, Vercel | 5.5 to 6 |

**Decisions taken at sign-off**

1. **USD swaps:** the USD side uses the Treasury curve plus SOFR fixings; sterling SONIA swaps are the swap showcase, priced off real market-implied rates.
2. **FX option vols:** realised vol from ECB fixings as the default, with user-set ATM, risk reversal and butterfly, labelled on screen.
3. **Vercel copy:** a new recorded copy is exported at the end of the phase, as in Phase 1.
