"""Phase 3 sources: the Treasury HQM corporate curve, Ken French factors and SEC EDGAR facts.

Each parser turns one downloaded file into records and never calls the network; the caller
fetches. Series ids follow ADR 0010:

    HQM.SPOT.<tenor>   HQM corporate spot rate, percent, monthly average, dated at month end
    FF.<factor>        Fama-French daily factor return, percent (MKTRF, SMB, HML, RMW, CMA, RF, MOM)

When each value became known matters for replay, so each parser also says when it was
published, or gives the earliest time it could have been known (``*_published_ns``):

- HQM: Treasury posts a month's averages early in the next month. Without a stated date we
  use the 7th calendar day of the next month, 18:00 UTC; live loads use the load time.
- Ken French: the files are rebuilt from CRSP a month or two after each month ends, with no
  date per row. A month is taken as known at the end of the second month after it (October
  rows: 31 December); live loads use the load time if that is earlier than the file's first
  appearance would allow (never earlier than the row's own date).
- EDGAR: each fact carries its filing date; known from the end of that day, UTC.
"""

from __future__ import annotations

import calendar
import csv
import io
import json
import zipfile
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from qcore.data import CompanyFact, DailyObservation
from qlab_services.loaders.rates_sources import tenor_label

HQM_SPOT = "https://home.treasury.gov/system/files/226/hqm_{yy0:02d}_{yy1:02d}.xls"
FRENCH_5F = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_5_Factors_2x3_daily_CSV.zip"
FRENCH_MOM = (
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Momentum_Factor_daily_CSV.zip"
)
EDGAR_FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

HQM_MAX_YEARS = 30.0  # the page stops at 30 years; Treasury's file runs to 100
FRENCH_COLUMNS = {
    "Mkt-RF": "MKTRF",
    "SMB": "SMB",
    "HML": "HML",
    "RMW": "RMW",
    "CMA": "CMA",
    "RF": "RF",
    "Mom": "MOM",
}

# About a dozen large US companies across sectors; CIKs from EDGAR. Berkshire and banks'
# odd statements are left out so every company reports the same concepts.
COMPANIES = {
    "AAPL": "0000320193",
    "MSFT": "0000789019",
    "GOOGL": "0001652044",
    "AMZN": "0001018724",
    "NVDA": "0001045810",
    "META": "0001326801",
    "XOM": "0000034088",
    "JNJ": "0000200406",
    "WMT": "0000104169",
    "PG": "0000080424",
    "KO": "0000021344",
    "CAT": "0000018230",
}

# Concept -> the us-gaap tags companies report it under. A company can switch tags (Caterpillar
# left NetIncomeLoss for ProfitLoss in 2026), so the tag with the most recent figures wins,
# earlier in the list on a tie; the tag is kept on every fact. JNJ and XOM report no operating
# income line, and XOM no diluted share count: those stay empty rather than being derived.
CONCEPTS: dict[str, tuple[str, ...]] = {
    "Revenue": (
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
    ),
    "OperatingIncome": ("OperatingIncomeLoss",),
    "NetIncome": ("NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"),
    "Cash": (
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ),
    "LongTermDebt": (
        "LongTermDebtNoncurrent",
        "LongTermDebt",
        "LongTermDebtAndCapitalLeaseObligations",
    ),
    "Equity": (
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ),
    "DilutedShares": ("WeightedAverageNumberOfDilutedSharesOutstanding",),
}


def _latest_end(entry: dict[str, Any]) -> str:
    return max((r["end"] for rows in entry["units"].values() for r in rows), default="")


FACT_FORMS = ("10-Q", "10-K", "10-Q/A", "10-K/A")
FACTS_SINCE = date(2018, 1, 1)


def _ns(t: datetime) -> int:
    return int(t.timestamp()) * 1_000_000_000


def month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def hqm_published_ns(month_end_day: date) -> int:
    nxt = month_end_day + timedelta(days=7)  # the 7th of the next month
    return _ns(datetime(nxt.year, nxt.month, nxt.day, 18, tzinfo=UTC))


def french_published_ns(day: date) -> int:
    y, m = day.year, day.month + 2
    if m > 12:
        y, m = y + 1, m - 12
    end = month_end(y, m)
    return _ns(datetime(end.year, end.month, end.day, 18, tzinfo=UTC))


def end_of_day_ns(day: date) -> int:
    return _ns(datetime(day.year, day.month, day.day, tzinfo=UTC)) + 86_399 * 1_000_000_000


_MONTHS = {m: i for i, m in enumerate(calendar.month_abbr) if m}


def parse_hqm(body: bytes, loaded_ns: int | None = None) -> list[DailyObservation]:
    """Treasury's HQM spot-rate spreadsheet (monthly averages, one column per month).

    Row 4 holds the year over its first month, row 5 the month names, and from row 7 one row
    per maturity (0.5 to 100 years) in column A. ``loaded_ns`` None = backfill stamps.
    """
    import xlrd  # the file is the old .xls format

    sheet = xlrd.open_workbook(file_contents=body).sheet_by_index(0)
    columns: list[tuple[int, date]] = []
    year = None
    for c in range(2, sheet.ncols):
        y = sheet.cell_value(3, c)
        if y not in ("", None):
            year = int(y)
        name = str(sheet.cell_value(4, c)).strip()[:3]
        if year is not None and name in _MONTHS:
            columns.append((c, month_end(year, _MONTHS[name])))
    out = []
    for r in range(5, sheet.nrows):
        maturity = sheet.cell_value(r, 0)
        if not isinstance(maturity, float) or maturity > HQM_MAX_YEARS:
            continue
        sid = "HQM.SPOT." + tenor_label(maturity * 12)
        for c, day in columns:
            v = sheet.cell_value(r, c)
            if not isinstance(v, float):
                continue  # a month not yet published
            published = (
                hqm_published_ns(day) if loaded_ns is None else max(loaded_ns, end_of_day_ns(day))
            )
            out.append(DailyObservation(sid, day, v, "treasury_hqm", published))
    return out


def _french_rows(body: bytes) -> Iterable[tuple[date, dict[str, float]]]:
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        text = z.read(z.namelist()[0]).decode("latin-1")
    header: list[str] | None = None
    for row in csv.reader(io.StringIO(text)):
        cells = [c.strip() for c in row]
        if not cells or not cells[0]:
            if len(cells) > 1 and cells[1]:
                header = cells[1:]  # ",Mkt-RF,SMB,..." or ",Mom"
            continue
        if header is None or not (len(cells[0]) == 8 and cells[0].isdigit()):
            continue
        day = date(int(cells[0][:4]), int(cells[0][4:6]), int(cells[0][6:]))
        yield day, {h: float(v) for h, v in zip(header, cells[1:], strict=False) if v}


def parse_french(body: bytes, since: date, loaded_ns: int | None = None) -> list[DailyObservation]:
    """A Ken French daily factor file (zipped CSV); returns in percent, as published."""
    out = []
    for day, values in _french_rows(body):
        if day < since:
            continue
        published = (
            french_published_ns(day) if loaded_ns is None else max(loaded_ns, end_of_day_ns(day))
        )
        for name, v in values.items():
            if name in FRENCH_COLUMNS:
                out.append(
                    DailyObservation("FF." + FRENCH_COLUMNS[name], day, v, "kenfrench", published)
                )
    return out


def parse_companyfacts(
    body: bytes, ticker: str, since: date = FACTS_SINCE, loaded_ns: int | None = None
) -> list[CompanyFact]:
    """EDGAR company facts JSON -> the concepts in ``CONCEPTS``, one record per period and
    filing (a figure restated in a later filing appears again, with that filing's date)."""
    doc = json.loads(body)
    cik = f"{int(doc['cik']):010d}"
    gaap = doc.get("facts", {}).get("us-gaap", {})
    out: list[CompanyFact] = []
    for name, tags in CONCEPTS.items():
        present = [t for t in tags if t in gaap]
        if not present:
            continue
        tag = max(present, key=lambda t: (_latest_end(gaap[t]), -tags.index(t)))
        for unit, rows in gaap[tag]["units"].items():
            seen: set[tuple[str | None, str, str]] = set()
            for row in rows:
                if row.get("form") not in FACT_FORMS:
                    continue
                end = date.fromisoformat(row["end"])
                if end < since:
                    continue
                key = (row.get("start"), row["end"], row["accn"])
                if key in seen:
                    continue
                seen.add(key)
                filed = date.fromisoformat(row["filed"])
                published = (
                    end_of_day_ns(filed)
                    if loaded_ns is None
                    else max(loaded_ns, end_of_day_ns(filed))
                )
                out.append(
                    CompanyFact(
                        cik=cik,
                        ticker=ticker,
                        concept=name,
                        tag=tag,
                        start=date.fromisoformat(row["start"]) if row.get("start") else None,
                        end=end,
                        value=float(row["val"]),
                        unit=unit,
                        form=row["form"],
                        filed=filed,
                        accession=row["accn"],
                        source="edgar",
                        published_ts_ns=published,
                    )
                )
            break  # one unit per concept (USD, or shares)
    return out
