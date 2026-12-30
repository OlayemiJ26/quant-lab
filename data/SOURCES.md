# Data sources and terms

Raw data is never committed (see `.gitignore`). Only small recorded samples for tests live in `data/samples/`, and only where the source's terms allow it. Terms were checked on the date shown; re-check before each phase.

| Source | Used for | Key | Terms checked | Notes |
| --- | --- | --- | --- | --- |
| [Binance spot WebSocket, market-data endpoint](https://developers.binance.com/en/docs/products/spot/web-socket-streams) | Live trades and best bid/offer | None | 2026-12-18 | Market data only. 5 client messages/s per connection; 300 connections per 5 min per IP; answer server pings. Some endpoints are restricted by region: host in the UK or EU. |
| [Coinbase Exchange public feed](https://docs.cdp.coinbase.com/exchange/websocket-feed) | Fallback live stream | None | 2026-12-18 | Public market data needs no log-in. |
| [Binance public data archive](https://github.com/binance/binance-public-data/) | Bulk history, scale test | None | 2026-12-18 | Verify each file's CHECKSUM. |
| [FRED API](https://fred.stlouisfed.org/docs/api/terms_of_use.html) | Treasury yields, SONIA copy | Free | 2026-12-18 | Wholesale downloading is barred: pull only the series listed in the loader. Some series carry their own copyright. |
| [ECB Data Portal](https://data.ecb.europa.eu/help/api/data) | Euro reference rates | None | 2026-12-18 | Information only, not dealing rates. Published about 16:00 CET on TARGET days. |
| [Bank of England database](https://www.bankofengland.co.uk/markets/sonia-benchmark/sonia-key-features-and-policies) | SONIA | None | 2026-12-18 | UK Open Government Licence. |
| [US Treasury daily par yield curve](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve) | Treasury par yields, 1M to 30Y | None | 2026-12-30 | US government work, not copyrighted. Published after the close on US government bond market days. |
| [TreasuryDirect FedInvest prices](https://www.treasurydirect.gov/GA-FI/FedInvest/selectSecurityPriceDate) | End-of-day prices for every Treasury bill, note, bond, TIPS and FRN | None | 2026-12-30 | US government work. A web form, not an API: the loader asks for one day per request, with a pause. Coupons arrive as decimals (0.0425), stored as percent. |
| [New York Fed reference rates](https://www.newyorkfed.org/privacy/termsofuse) | SOFR fixing | None | 2026-12-30 | Reuse and redistribution allowed for personal or business use. Every page or file that shows SOFR must carry the notice below. Not affiliated with the New York Fed. |
| [ECB Data Portal: yield curves and €STR](https://data.ecb.europa.eu/help/api/data) | AAA euro curve (Svensson parameters, zero rates 3M to 30Y), €STR | None | 2026-12-30 | Reuse allowed free of charge with the source named ("Source: ECB"). Information only. |
| [Bank of England yield curves](https://www.bankofengland.co.uk/statistics/yield-curves) | SONIA OIS and nominal gilt zero curves | None | 2026-12-30 | Website terms, not the database's Open Government Licence: download for personal or internal non-commercial use. Republishing needs the Bank's permission, which it says it usually gives for non-commercial use. Inputs include Bloomberg and Tradeweb data. So no real workbook is committed (tests build a synthetic one), and UK curves appear on the public site only once permission is granted. |

## Notices shown with the data

- SOFR: "SOFR data is subject to the Terms of Use posted at newyorkfed.org. The New York Fed is not responsible for publication of the SOFR by this site, does not sanction or endorse any particular republication, and has no liability for your use."
- SONIA fixing: "SONIA is published by the Bank of England."
- ECB: "Source: ECB."
