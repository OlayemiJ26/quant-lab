#!/usr/bin/env bash
# Saves real responses from every Phase 2 data source into ./samples-phase2, so parsers are
# written against real formats. Run in CI (the build sandbox cannot reach these sites); the
# workflow uploads the folder as an artifact. Public sources only, no keys.
set -uo pipefail
OUT=samples-phase2
mkdir -p "$OUT"
UA="Mozilla/5.0 (quant-lab daily loader)"
get() { # name url [extra curl args...]
  local name=$1 url=$2; shift 2
  echo "=== $name === $(date -u +%T) $url"
  curl --max-time 90 -sSL -A "$UA" -o "$OUT/$name" -w "http %{http_code}, %{size_download} bytes, %{content_type}\n" "$@" "$url"
  file "$OUT/$name" | sed 's/^/    /'
  case "$name" in *.zip|*.xlsx|*.xls) ;; *) head -c 1500 "$OUT/$name"; echo;; esac
}

echo "##### US Treasury par yield curve (XML feed)"
get treasury_par_202512.xml "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value_month=202512"

echo "##### TreasuryDirect FedInvest security prices"
get fedinvest_form.html "https://www.treasurydirect.gov/GA-FI/FedInvest/selectSecurityPriceDate"
get fedinvest_20251201.csv "https://www.treasurydirect.gov/GA-FI/FedInvest/securityPriceDetail" \
  --data "priceDateDay=01&priceDateMonth=12&priceDateYear=2025&fileType=csv&csv=CSV+FORMAT"
get fedinvest_20251201_b.html "https://www.treasurydirect.gov/GA-FI/FedInvest/securityPriceDetail" \
  --data "priceDate.month=12&priceDate.day=1&priceDate.year=2025&submit=Show+Prices"

echo "##### Bank of England yield curves"
get boe_yield_curves_page.html "https://www.bankofengland.co.uk/statistics/yield-curves"
grep -oE 'href="[^"]+\.(zip|xlsx|xls)"' "$OUT/boe_yield_curves_page.html" | sort -u | head -40
get boe_latest_yield_curve_data.zip "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/latest-yield-curve-data.zip"
unzip -l "$OUT/boe_latest_yield_curve_data.zip" 2>&1 | head -30
python3 - "$OUT/boe_latest_yield_curve_data.zip" <<'EOF' || true
import sys, zipfile, io
try:
    import openpyxl
except ImportError:
    import subprocess; subprocess.run([sys.executable, "-m", "pip", "install", "-q", "openpyxl"]); import openpyxl
z = zipfile.ZipFile(sys.argv[1])
for name in z.namelist():
    if "OIS" not in name.upper() and "GLC" not in name.upper():
        continue
    print("-----", name)
    try:
        wb = openpyxl.load_workbook(io.BytesIO(z.read(name)), read_only=True, data_only=True)
    except Exception as e:
        print("  cannot open:", e); continue
    for ws in wb.worksheets:
        print("  sheet", repr(ws.title), ws.max_row, "x", ws.max_column)
        for r, row in enumerate(ws.iter_rows(values_only=True)):
            if r < 7 or r in (ws.max_row - 2, ws.max_row - 1):
                print("   ", r, [c for c in row[:12]])
            if r > 8 and r < ws.max_row - 3:
                continue
EOF

echo "##### ECB yield curves and EUR short rate"
ECB=https://data-api.ecb.europa.eu/service/data
get ecb_svensson_aaa.csv "$ECB/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.BETA0+BETA1+BETA2+BETA3+TAU1+TAU2?startPeriod=2025-12-01&endPeriod=2025-12-05&format=csvdata"
get ecb_spot_aaa.csv "$ECB/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_3M+SR_1Y+SR_2Y+SR_5Y+SR_10Y+SR_30Y?startPeriod=2025-12-01&endPeriod=2025-12-05&format=csvdata"
get ecb_estr.csv "$ECB/EST/B.EU000A2X2A25.WT?startPeriod=2025-12-01&endPeriod=2025-12-05&format=csvdata"

echo "##### New York Fed SOFR"
get nyfed_sofr.json "https://markets.newyorkfed.org/api/rates/secured/sofr/search.json?startDate=2025-12-01&endDate=2025-12-05"

ls -l "$OUT"
