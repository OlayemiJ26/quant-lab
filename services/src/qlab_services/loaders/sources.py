"""Daily sources: what we fetch, and conversion of their responses to DailyObservation.

Publication time is not in any of these responses, so each observation carries the time we
loaded it. That is never earlier than reality, so a replay can never see a value too soon.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from datetime import date, datetime

from qcore.data import DailyObservation

# FRED series id -> our series id: Treasury constant-maturity yields, in percent. SOFR comes
# from its administrator, the New York Fed (rates_sources), not FRED's copy of it.
FRED_SERIES = {"DGS2": "UST2Y", "DGS10": "UST10Y", "DGS30": "UST30Y"}
# ECB reference rates: units of currency per 1 euro, quoted as EUR<CCY>.
ECB_CURRENCIES = ("USD", "GBP", "JPY", "CHF")
# Bank of England database code -> our series id.
BOE_SERIES = {"IUDSOIA": "SONIA"}


@dataclass(frozen=True)
class Request:
    source: str
    url: str
    headers: dict[str, str]


def fred_request(fred_series: str, api_key: str, start: date, end: date) -> Request:
    return Request(
        "fred",
        "https://api.stlouisfed.org/fred/series/observations"
        f"?series_id={fred_series}&api_key={api_key}&file_type=json"
        f"&observation_start={start:%Y-%m-%d}&observation_end={end:%Y-%m-%d}",
        {},
    )


def ecb_request(start: date, end: date) -> Request:
    return Request(
        "ecb",
        "https://data-api.ecb.europa.eu/service/data/EXR/"
        f"D.{'+'.join(ECB_CURRENCIES)}.EUR.SP00.A"
        f"?startPeriod={start:%Y-%m-%d}&endPeriod={end:%Y-%m-%d}&format=csvdata",
        {},
    )


def boe_request(start: date, end: date) -> Request:
    return Request(
        "boe",
        "https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp"
        f"?csv.x=yes&Datefrom={start:%d/%b/%Y}&Dateto={end:%d/%b/%Y}"
        f"&SeriesCodes={','.join(BOE_SERIES)}&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N",
        {"User-Agent": "Mozilla/5.0 (quant-lab daily loader)"},  # the site rejects bare clients
    )


def parse_fred(body: str, fred_series: str, loaded_ns: int) -> list[DailyObservation]:
    """FRED JSON: {"observations": [{"date": "2025-12-01", "value": "4.09"}, ...]}.
    A value of "." means no observation that day (e.g. a holiday)."""
    out = []
    for row in json.loads(body)["observations"]:
        if row["value"] == ".":
            continue
        out.append(
            DailyObservation(
                FRED_SERIES[fred_series],
                date.fromisoformat(row["date"]),
                float(row["value"]),
                "fred",
                loaded_ns,
            )
        )
    return out


def parse_ecb(body: str, loaded_ns: int) -> list[DailyObservation]:
    """ECB SDMX csvdata: one row per currency per day, value in OBS_VALUE."""
    out = []
    for row in csv.DictReader(io.StringIO(body)):
        if not row.get("OBS_VALUE"):
            continue
        out.append(
            DailyObservation(
                f"EUR{row['CURRENCY']}.ECB",
                date.fromisoformat(row["TIME_PERIOD"]),
                float(row["OBS_VALUE"]),
                "ecb",
                loaded_ns,
            )
        )
    return out


def parse_boe(body: str, loaded_ns: int) -> list[DailyObservation]:
    """Bank of England CSV: header DATE,<code>...; dates like '01 Dec 2025'."""
    reader = csv.DictReader(io.StringIO(body))
    out = []
    for row in reader:
        day = datetime.strptime(row["DATE"].strip(), "%d %b %Y").date()
        for code, series in BOE_SERIES.items():
            raw = (row.get(code) or "").strip()
            if raw:
                out.append(DailyObservation(series, day, float(raw), "boe", loaded_ns))
    return out
