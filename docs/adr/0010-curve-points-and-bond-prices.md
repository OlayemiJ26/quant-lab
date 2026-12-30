# 0010: Curve points as daily observations; bond prices as their own record

Date: 2026-12-30. Status: accepted. Changes the Phase 2 spec, which planned three new topics.

## Context
Phase 2 brings five daily sources: Treasury par yields, ECB AAA curves (Svensson parameters
and zero rates) and €STR, the New York Fed's SOFR, Bank of England SONIA OIS and gilt zero
curves, and end-of-day prices for every Treasury security from TreasuryDirect FedInvest.

The spec had a topic each for curve points, curve parameters and bond prices. But a curve
point is one number for one series on one day, which is exactly what the Phase 1
`DailyObservation` record already carries, with its topic, kdb table, archive dataset,
change tracker and reload on restart (ADR 0009). A bond price is not: it has a CUSIP, a
security type, a coupon and maturity, and three prices.

## Options
1. Three new records and topics, as in the spec. Clear types, but three more schemas, kdb
   tables and archive datasets, all for rows of one number each.
2. Everything as `DailyObservation`, a bond's prices as series such as `912828YB0.EOD`. One
   pipeline, but coupon and maturity would be lost or packed into ids.
3. Curve points and parameters as `DailyObservation` with structured ids; bond prices as a
   new `BondPrice` record.

## Decision
Option 3.
- Series ids say what each number is: `UST.PAR.10Y`, `SONIA.ZERO.5Y`, `GILT.ZERO.18M`,
  `EURAAA.ZERO.10Y`, `EURAAA.SV.BETA0`, and the fixings `SOFR` and `ESTR`. Values are in
  percent, as each source publishes them. Tenors are written `1M` to `18M`, then `2Y`,
  `2Y6M` and so on.
- `BondPrice` (cusip, date, type, coupon in percent, maturity, buy, sell, end of day) goes
  on topic `md.bond.v1` (90 days), keyed by CUSIP, into kdb table `bondPrice` (keyed on
  cusip, date and publish time; saved at end of day partitioned by CUSIP) and archive
  dataset `bonds/source=fedinvest/year=YYYY/`.
- The SOFR fixing comes from the New York Fed rather than FRED. It is the publisher, and
  FRED's copy arrives a day later.
- A history backfill (`qlab_services.loaders.history`) writes the same archive layout from
  date ranges. Each value is stamped 18:00 UTC on its own day, so a replay shows it from
  the evening it became public, not from the day the backfill ran.

## Consequences
- The curve code reads its quotes from one table, filtered by series prefix.
- A new curve is a new prefix, not a new schema. The price is that the type lives in a
  string: parsers must keep to the naming above, and tests check it.
- Bonds add about 470 rows a day (bills, notes, bonds, TIPS and FRNs). That is small for
  kdb and Parquet. Partitioning the saved table by CUSIP keeps one security's history
  quick to read.
- FedInvest has no download interface, only a web form, so the loader works the form as a
  browser does (session cookie, form token, two posts). If the form changes, the bond
  loader fails on its own and the curve loaders carry on.
