# 0012: Company facts as their own record; publication times for monthly and lagged sources

Date: 2027-01-01. Status: accepted.

## Context
Phase 3 adds three sources. Treasury's HQM corporate curve and Ken French's factor returns
are numbers by series and day, which ADR 0010's daily observation already carries. SEC EDGAR
company facts are not: each has a company, a concept, the tag the company used, a period
(start and end, or one balance date), a unit, a form and a filing date, and the same period
can be reported again in a later filing.

Replay shows only what was known at a moment (ADR 0011), so every value needs a publication
time. HQM and Ken French do not give one per value, and both publish with a lag.

## Options
1. Facts as daily observations with ids like `EDGAR.AAPL.Revenue.2026Q2`: no new record, but
   the period, form, tag and filing date are lost or packed into strings.
2. A `CompanyFact` record on its own topic, archived to Parquet, with no kdb table.
3. A `CompanyFact` record with a kdb table as well.

## Decision
Option 2.
- `CompanyFact` carries every field above, including the us-gaap tag, because companies use
  different tags for the same figure (P&G's cash includes restricted cash; Caterpillar moved
  from NetIncomeLoss to ProfitLoss in 2026). The loader takes, per concept, the tag with the
  most recent figures. A figure a company does not report (Johnson & Johnson's operating
  income) stays empty; it is never derived.
- Topic `md.fact.v1`, keyed by company; archive dataset `facts/source=edgar/ticker=<ticker>/`.
  No kdb table: nothing intraday reads filings, and the API reads them from the archive.
- Publication times, used by replay:
  - EDGAR: the end of the filing day, UTC, from the filing's own date.
  - HQM: monthly averages, dated at month end, known from the 7th of the next month at
    18:00 UTC (Treasury posted November 2026 on 2 December).
  - Ken French: rebuilt from CRSP a month or two after each month; a month is taken as
    known at the end of the second month after it.
  - Live loads use the load time when it is later than these.
- Synthetic CDS quotes are generated from a seed at request time, never stored, and named by
  code (`SYN-BBB1`), so none can be mistaken for loaded data or a real company.

## Consequences
- A new record means a new Avro schema, archive schema and tracker key, all tested; the kdb
  handler is unchanged, since it reads only its own topics.
- The HQM and Ken French rules are conservative: a replay may show a month later than it
  really appeared, never earlier.
- Twelve companies take 12 requests every six hours, far under SEC's 10 a second. The
  operator sets `EDGAR_USER_AGENT` (a name and contact, as SEC asks) in `.env`.
