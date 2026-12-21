# Data sources and terms

Raw data is never committed (see `.gitignore`). Only small recorded samples for tests live in `data/samples/`, and only where the source's terms allow it. Terms were checked on the date shown; re-check before each phase.

| Source | Used for | Key | Terms checked | Notes |
| --- | --- | --- | --- | --- |
| [Binance spot WebSocket, market-data endpoint](https://developers.binance.com/en/docs/products/spot/web-socket-streams) | Live trades and best bid/offer | None | 2026-12-18 | Market data only. 5 client messages/s per connection; 300 connections per 5 min per IP; answer server pings. Some endpoints are restricted by region: host in the UK or EU. |
| [Coinbase Exchange public feed](https://docs.cdp.coinbase.com/exchange/websocket-feed) | Fallback live stream | None | 2026-12-18 | Public market data needs no log-in. |
| [Binance public data archive](https://github.com/binance/binance-public-data/) | Bulk history, scale test | None | 2026-12-18 | Verify each file's CHECKSUM. |
| [FRED API](https://fred.stlouisfed.org/docs/api/terms_of_use.html) | Treasury yields, SOFR, SONIA copy | Free | 2026-12-18 | Wholesale downloading is barred: pull only the series listed in the loader. Some series carry their own copyright. |
| [ECB Data Portal](https://data.ecb.europa.eu/help/api/data) | Euro reference rates | None | 2026-12-18 | Information only, not dealing rates. Published about 16:00 CET on TARGET days. |
| [Bank of England database](https://www.bankofengland.co.uk/markets/sonia-benchmark/sonia-key-features-and-policies) | SONIA | None | 2026-12-18 | UK Open Government Licence. |
