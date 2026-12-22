#!/usr/bin/env bash
# Prints a few real lines from every Phase 1 data source, so parsers are written against
# real formats. Run in CI (the build sandbox cannot reach these sites). Never prints keys.
set -uo pipefail
D=2025-12-01
echo "=== BINANCE daily trades BTCUSDT $D === $(date -u +%T)"
curl --max-time 60 -sSfLO "https://data.binance.vision/data/spot/daily/trades/BTCUSDT/BTCUSDT-trades-$D.zip" &&
  curl --max-time 60 -sSfLO "https://data.binance.vision/data/spot/daily/trades/BTCUSDT/BTCUSDT-trades-$D.zip.CHECKSUM" &&
  { cat "BTCUSDT-trades-$D.zip.CHECKSUM"; sha256sum "BTCUSDT-trades-$D.zip"; ls -l "BTCUSDT-trades-$D.zip";
    unzip -p "BTCUSDT-trades-$D.zip" | head -5; echo "rows: $(unzip -p "BTCUSDT-trades-$D.zip" | wc -l)"; }
echo "=== BINANCE daily klines 1m BTCUSDT $D === $(date -u +%T)"
curl --max-time 60 -sSfLO "https://data.binance.vision/data/spot/daily/klines/BTCUSDT/1m/BTCUSDT-1m-$D.zip" &&
  { unzip -p "BTCUSDT-1m-$D.zip" | head -3; echo "rows: $(unzip -p "BTCUSDT-1m-$D.zip" | wc -l)"; }
echo "=== BINANCE monthly trades sizes (HEAD) === $(date -u +%T)"
for p in BTCUSDT ETHUSDT SOLUSDT; do
  printf '%s 2025-11: ' "$p"; curl --max-time 60 -sSfIL "https://data.binance.vision/data/spot/monthly/trades/$p/$p-trades-2025-11.zip" | grep -i '^content-length' | tail -1
done
echo "=== ECB EXR === $(date -u +%T)"
curl --max-time 60 -sSf "https://data-api.ecb.europa.eu/service/data/EXR/D.USD+GBP+JPY.EUR.SP00.A?startPeriod=2025-12-01&endPeriod=2025-12-03&format=csvdata" | head -5
echo "=== BOE SONIA (IADB) === $(date -u +%T)"
curl --max-time 60 -sSf -A "Mozilla/5.0 (quant-lab loader)" "https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom=01/Dec/2025&Dateto=05/Dec/2025&SeriesCodes=IUDSOIA&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N" | head -8
echo "=== FRED === $(date -u +%T)"
if [ -n "${FRED_API_KEY:-}" ]; then
  for s in DGS10 SOFR; do
    curl --max-time 60 -sSf "https://api.stlouisfed.org/fred/series/observations?series_id=$s&api_key=$FRED_API_KEY&file_type=json&observation_start=2025-12-01&observation_end=2025-12-05" | head -c 900; echo
  done
else
  echo "FRED_API_KEY secret not set: skipped"
fi
