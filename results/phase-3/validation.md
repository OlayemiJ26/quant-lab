# Phase 3 validation

Run 2027-01-01T18:46:36+00:00 at commit `fdd84a8` in 150.2 s, on the archive's
272 Treasury days (2025-12-01 to 2026-12-31).
Produced by `tools/validate_phase3.py`; the raw figures are in `validation.json`.

## HQM compounding

Par yields rebuilt from the HQM spot curve under each convention, against Treasury's own
HQM par yields (5Y, 10Y):

| Convention | Months | Mean error (bp) | Max error (bp) |
|---|---|---|---|
| semiannual | 46 | 0.27 | 0.5 |
| annual | 46 | 5.84 | 8.32 |
| continuous | 46 | 6.09 | 9.03 |

Best: **semiannual**, which the spread calculation uses. par = 2(1 - D_n) / sum D_i with semi-annual coupons; Treasury publishes par yields rounded to 0.01%, so about 0.5 bp of error is rounding.

## CDS (ISDA standard model) against QuantLib

1200 contracts (8 synthetic names, 6 tenors, on 25 days: every tenth
Treasury day that has an HQM month to scale from):
largest NPV difference 1.04e-15 per unit notional, largest par
spread difference 1.89e-11 bp, largest bootstrap repricing error
6.94e-13 bp (acceptance: 0.01 bp).

## Black-Scholes and Heston

- Implied vol round trip, 1332 cases with vega at least 0.01 per unit vol (a vol point moves the price by 1e-4 on spot 100): largest vol error
  1.06e-12 (acceptance 1e-10). Including 1452 cases down to
  vega 1e-6, where one binary digit of the premium moves the vol by more than that, the
  largest is 5.48e-09.
- Heston against QuantLib's analytic engine, 360 prices (1 week to 20 years, 12 random
  parameter sets): largest error 1.14e-13 (acceptance 1e-8).

## Calibration and arbitrage on the synthetic surface

Over 30 days x 10 expiries:
- noise-free calibration recovers all five Heston parameters to 8.9e-13 (acceptance 1e-4);
- with 0.15 vol points of noise, the fit error is 0.1426
  vol points (median), 0.1677 at most;
- SVI smiles failing the butterfly or wing checks: 0;
  days failing the calendar check: 0.

## Monte Carlo and finite differences

- European call within 3 standard errors of the formula in 99.70% of
  1000 seeds (theory: 99.73%).
- Standard error ratio for each fourfold increase in paths: [1.994, 1.994, 1.998] (theory: 2).
- Variance cut: 14.7x for a European (antithetic
  and control), 879.7x for an arithmetic Asian
  (geometric control).
- Crank-Nicolson, 12 cases: American within 0.000101 of QuantLib's FD engine, barriers
  within 3.43e-05 of its analytic engine.

## Replay

Values stamped earlier than their publication rule allows: HQM 0,
factors 0, filings 0.
Company facts loaded: AAPL 548, AMZN 591, CAT 495, GOOGL 408, JNJ 378, KO 477, META 542, MSFT 500, NVDA 563, PG 594, WMT 553, XOM 282.
