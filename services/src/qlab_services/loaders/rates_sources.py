"""Phase 2 daily sources for the rates curves and Treasury prices, and their parsers.

Curve points and model parameters are single numbers per day, so they travel as daily
observations with structured series ids (ADR 0010):

    UST.PAR.10Y       US Treasury par yield, percent (treasury)
    SONIA.ZERO.5Y     Bank of England OIS zero rate, percent (boe)
    GILT.ZERO.10Y     Bank of England nominal gilt zero rate, percent (boe)
    EURAAA.ZERO.10Y   ECB AAA euro government zero rate, percent (ecb)
    EURAAA.SV.BETA0   ECB Svensson parameter: betas in percent, taus in years (ecb)
    SOFR, ESTR        overnight fixings, percent (nyfed, ecb)

Tenors are whole years as "10Y", otherwise months as "18M" (and "6W" for Treasury's
six-week bill). Treasury prices are their own record, ``BondPrice``.

Every source publishes no release time in its file, so each value carries the time we
loaded it: never earlier than reality, so a replay can never see a value too soon.
"""

from __future__ import annotations

import csv
import io
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterable
from datetime import UTC, date, datetime
from typing import Protocol

from qcore.data import BondPrice, DailyObservation, SecurityType

UA = {"User-Agent": "Mozilla/5.0 (quant-lab daily loader)"}  # some sites reject bare clients


class Session(Protocol):
    """HTTP with a cookie jar: FedInvest needs a session and a form token."""

    def get(self, url: str, headers: dict[str, str] | None = None) -> bytes: ...
    def post(
        self, url: str, data: dict[str, str], headers: dict[str, str] | None = None
    ) -> bytes: ...


def _known(day: date, loaded_ns: int) -> bool:
    """A value dated after the moment we loaded it cannot be real: skip it, keep the rest."""
    return datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp() * 1e9 <= loaded_ns


def tenor_label(months: float) -> str:
    """12 -> "1Y", 18 -> "18M", 1.5 -> "6W" (Treasury's 1.5-month bill)."""
    if abs(months - 1.5) < 1e-9:
        return "6W"
    m = round(months)
    if abs(months - m) > 1e-3:
        raise ValueError(f"no tenor label for {months} months")
    return f"{m // 12}Y" if m % 12 == 0 and m >= 12 else f"{m}M"


# --- US Treasury par yields --------------------------------------------------------------

TREASURY_XML = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
    "?data=daily_treasury_yield_curve&field_tdr_date_value_month={yyyymm}"
)
_TREASURY_FIELDS = {  # XML field -> months
    "BC_1MONTH": 1, "BC_1_5MONTH": 1.5, "BC_2MONTH": 2, "BC_3MONTH": 3, "BC_4MONTH": 4,
    "BC_6MONTH": 6, "BC_1YEAR": 12, "BC_2YEAR": 24, "BC_3YEAR": 36, "BC_5YEAR": 60,
    "BC_7YEAR": 84, "BC_10YEAR": 120, "BC_20YEAR": 240, "BC_30YEAR": 360,
}  # fmt: skip
_NS = {
    "a": "http://www.w3.org/2005/Atom",
    "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
    "d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
}


def parse_treasury_par(body: bytes, loaded_ns: int) -> list[DailyObservation]:
    """Treasury's Atom feed: one entry per day, one element per tenor, percent."""
    out = []
    for props in ET.fromstring(body).iterfind(".//m:properties", _NS):
        day_el = props.find("d:NEW_DATE", _NS)
        if day_el is None or not day_el.text:
            continue
        day = date.fromisoformat(day_el.text[:10])
        if not _known(day, loaded_ns):
            continue
        for field, months in _TREASURY_FIELDS.items():
            el = props.find(f"d:{field}", _NS)
            if el is None or not el.text or el.get(f"{{{_NS['m']}}}null") == "true":
                continue
            out.append(
                DailyObservation(
                    f"UST.PAR.{tenor_label(months)}", day, float(el.text), "treasury", loaded_ns
                )
            )
    return out


# --- New York Fed SOFR -------------------------------------------------------------------

NYFED_SOFR = (
    "https://markets.newyorkfed.org/api/rates/secured/sofr/search.json"
    "?startDate={start}&endDate={end}"
)


def parse_nyfed_sofr(body: bytes, loaded_ns: int) -> list[DailyObservation]:
    return [
        DailyObservation(
            "SOFR",
            date.fromisoformat(r["effectiveDate"]),
            float(r["percentRate"]),
            "nyfed",
            loaded_ns,
        )
        for r in json.loads(body)["refRates"]
        if r.get("type") == "SOFR"
        and r.get("percentRate") is not None
        and _known(date.fromisoformat(r["effectiveDate"]), loaded_ns)
    ]


# --- ECB yield curves and EUR short rate ------------------------------------------------

_ECB = "https://data-api.ecb.europa.eu/service/data"
ECB_SVENSSON = (
    _ECB + "/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.BETA0+BETA1+BETA2+BETA3+TAU1+TAU2"
    "?startPeriod={start}&endPeriod={end}&format=csvdata"
)
ECB_ZERO_TENORS = ("3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y")
ECB_ZERO = (
    _ECB + "/YC/B.U2.EUR.4F.G_N_A.SV_C_YM." + "+".join(f"SR_{t}" for t in ECB_ZERO_TENORS)
    + "?startPeriod={start}&endPeriod={end}&format=csvdata"
)  # fmt: skip
ECB_ESTR = _ECB + "/EST/B.EU000A2X2A25.WT?startPeriod={start}&endPeriod={end}&format=csvdata"


def parse_ecb_curve(body: bytes, loaded_ns: int) -> list[DailyObservation]:
    """ECB csvdata for YC (Svensson parameters or spot rates) or EST (the EUR short rate)."""
    out = []
    for row in csv.DictReader(io.StringIO(body.decode("utf-8"))):
        if not row.get("OBS_VALUE"):
            continue
        day = date.fromisoformat(row["TIME_PERIOD"])
        if not _known(day, loaded_ns):
            continue
        value = float(row["OBS_VALUE"])
        if row["KEY"].startswith("EST."):
            series = "ESTR"
        else:
            kind = row["DATA_TYPE_FM"]  # BETA0..TAU2, or SR_10Y
            series = f"EURAAA.ZERO.{kind[3:]}" if kind.startswith("SR_") else f"EURAAA.SV.{kind}"
        out.append(DailyObservation(series, day, value, "ecb", loaded_ns))
    return out


# --- Bank of England OIS and gilt curves (spreadsheets) ---------------------------------

BOE_LATEST = "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/latest-yield-curve-data.zip"
BOE_FILES = {"OIS daily data": "SONIA", "GLC Nominal daily data": "GILT"}
BOE_SHORT_MONTHS = (1, 2, 3, 4, 5, 6, 9, 12, 18)  # from the short-end sheet; the rest half-yearly


def _boe_sheet(ws: object, short: bool) -> dict[date, dict[float, float]]:
    """{day: {months: percent}} from a "spot" sheet; maturity row is 'months:' or 'years:'."""
    rows = list(ws.iter_rows(values_only=True))  # type: ignore[attr-defined]
    header = next(r for r in rows if r and r[0] in ("months:", "years:"))
    scale = 1.0 if header[0] == "months:" else 12.0
    maturities = [None if c is None else round(float(c) * scale, 3) for c in header[1:]]
    out: dict[date, dict[float, float]] = {}
    for r in rows:
        if not r or not isinstance(r[0], datetime):
            continue
        out[r[0].date()] = {
            m: float(v)
            for m, v in zip(maturities, r[1:], strict=False)
            if m is not None and isinstance(v, int | float)
        }
    return out


def parse_boe_workbook(xlsx: bytes, curve: str, loaded_ns: int) -> list[DailyObservation]:
    """One Bank of England workbook ("3. spot, short end" and "4. spot curve" sheets)."""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(xlsx), read_only=True, data_only=True)
    short = next(ws for ws in wb.worksheets if ws.title.lower().startswith("3. spot"))
    long = next(ws for ws in wb.worksheets if ws.title.lower().startswith("4. spot"))
    by_day = _boe_sheet(short, True)
    long_by_day = _boe_sheet(long, False)
    out = []
    for day in sorted(set(by_day) | set(long_by_day)):
        if not _known(day, loaded_ns):
            continue
        points = {m: v for m, v in by_day.get(day, {}).items() if round(m) in BOE_SHORT_MONTHS}
        for m, v in long_by_day.get(day, {}).items():
            if m >= 24 and m % 6 == 0:  # 2 years and beyond, every six months
                points[m] = v
        for m, v in sorted(points.items()):
            out.append(DailyObservation(f"{curve}.ZERO.{tenor_label(m)}", day, v, "boe", loaded_ns))
    return out


def parse_boe_zip(body: bytes, loaded_ns: int) -> list[DailyObservation]:
    """The Bank of England's yield-curve zip: the OIS and nominal gilt workbooks inside."""
    out = []
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        for name in z.namelist():
            for prefix, curve in BOE_FILES.items():
                if name.startswith(prefix) and name.endswith(".xlsx"):
                    out.extend(parse_boe_workbook(z.read(name), curve, loaded_ns))
    return out


# --- TreasuryDirect FedInvest prices -----------------------------------------------------

FEDINVEST_FORM = "https://www.treasurydirect.gov/GA-FI/FedInvest/selectSecurityPriceDate"
FEDINVEST_DETAIL = "https://www.treasurydirect.gov/GA-FI/FedInvest/securityPriceDetail"
_TYPES = {
    "MARKET BASED BILL": SecurityType.BILL,
    "MARKET BASED NOTE": SecurityType.NOTE,
    "MARKET BASED BOND": SecurityType.BOND,
    "TIPS": SecurityType.TIPS,
    "MARKET BASED FRN": SecurityType.FRN,
}
_TOKEN = re.compile(rb'name="_csrf" value="([^"]+)"')


class NoPricesError(RuntimeError):
    """FedInvest has no prices for the day asked for (not posted yet, or a closed day)."""


def fedinvest_csv(session: Session, day: date) -> bytes:
    """Three steps, as a browser does: open the form (session cookie and a form token),
    ask for the day's prices, then ask for the same page as CSV."""
    form = session.get(FEDINVEST_FORM, UA)
    token = _TOKEN.search(form)
    if not token:
        raise RuntimeError("FedInvest form token not found")
    page = session.post(
        FEDINVEST_FORM,
        {"priceDate": day.isoformat(), "submit": "Show Prices", "_csrf": token.group(1).decode()},
        UA,
    )
    token = _TOKEN.search(page)
    if not token or b"securityPriceDetail" not in page:
        raise NoPricesError(f"FedInvest has no prices for {day}")
    return session.post(
        FEDINVEST_DETAIL,
        {
            "priceDateDay": str(day.day),
            "priceDateMonth": str(day.month),
            "priceDateYear": str(day.year),
            "fileType": "csv",
            "csv": "CSV FORMAT",
            "_csrf": token.group(1).decode(),
        },
        UA,
    )


def parse_fedinvest(body: bytes, day: date, loaded_ns: int) -> list[BondPrice]:
    """FedInvest CSV, no header: CUSIP, type, rate %, maturity, call date, buy, sell, end of day.

    The file does not carry its own date, so ``day`` is the date that was asked for.
    """
    if not _known(day, loaded_ns):
        return []
    out = []
    for row in csv.reader(io.StringIO(body.decode("latin-1"))):
        if len(row) < 8 or row[1] not in _TYPES:
            continue
        eod = float(row[7])
        if eod <= 0:
            continue
        buy = float(row[5])
        out.append(
            BondPrice(
                cusip=row[0].strip(),
                obs_date=day,
                security_type=_TYPES[row[1]],
                coupon=round(float(row[2]) * 100, 6),  # the file says 0.0425 for 4.25%
                maturity=datetime.strptime(row[3], "%m/%d/%Y").date(),
                buy=buy if buy > 0 else None,
                sell=float(row[6]),
                end_of_day=eod,
                source="fedinvest",
                published_ts_ns=loaded_ns,
            )
        )
    return out


def months_between(start: date, end: date) -> Iterable[str]:
    """YYYYMM for every month from ``start`` to ``end``, for Treasury's monthly feed."""
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield f"{y}{m:02d}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def url(template: str, **kw: object) -> str:
    return template.format(**{k: urllib.parse.quote(str(v)) for k, v in kw.items()})
