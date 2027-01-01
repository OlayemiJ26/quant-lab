# Recorded samples

A few real lines from each source, captured by `tools/capture_samples.sh` in CI on 2026-12-22,
used as test fixtures so parsers are checked against real formats. Kept tiny on purpose; see
`data/SOURCES.md` for each source's terms (ECB: reuse with attribution; Bank of England:
Open Government Licence; Binance: public data downloads).

## Phase 2 (captured 2026-12-30)

| File | What |
| --- | --- |
| `treasury/par_yield_curve_2025-12.xml` | Treasury par yields for December 2025 (Atom XML) |
| `fedinvest/prices_2025-12-01.head.csv` | A few FedInvest rows of each type: bills, notes, bonds, TIPS, FRNs |
| `ecb/yc_svensson_aaa_2025-12-01_05.csv`, `ecb/yc_spot_aaa_2025-12-01_05.csv` | ECB AAA curve: Svensson parameters and zero rates, 1 to 5 December 2025 |
| `ecb/estr_2025-12-01_05.csv` | €STR, same days |
| `nyfed/sofr_2025-12-01_05.json` | SOFR, same days |

Bank of England curve workbooks are not here: their terms do not allow republishing without
permission. `services/tests/boe_synthetic.py` builds a workbook in the same layout from
made-up numbers instead.

## Phase 3 (captured 2027-01-01)

| File | What |
| --- | --- |
| `treasury/hqm_spot_24_28.xls` | Treasury's HQM corporate spot rates, monthly averages, January 2024 to November 2026 |
| `edgar/aapl_companyfacts_2025_26.json` | Apple's EDGAR company facts, trimmed to the loader's concepts and periods ending from June 2025 |

Ken French files are not here: they are copyrighted. `services/tests/test_credit_equity_sources.py`
builds one in the same layout from made-up numbers.
