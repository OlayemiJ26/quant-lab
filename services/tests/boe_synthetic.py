"""A synthetic workbook in the Bank of England yield-curve layout, for tests.

The real spreadsheets are for personal and internal non-commercial use under the Bank's
website terms, so they are not committed (see data/SOURCES.md). This builds the same
layout (sheet names, the "months:" / "years:" maturity rows with the Bank's tiny drift in
months, the "#VALUE!" row, one row per day) with made-up numbers from a formula, so a test
knows every expected value exactly.
"""

from __future__ import annotations

import io
from datetime import date, datetime, timedelta

import openpyxl

SHORT_MONTHS = list(range(1, 61))  # 1 to 60 months
LONG_YEARS = [y / 2 for y in range(1, 81)]  # 0.5 to 40 years


def short_rate(day_index: int, months: int) -> float:
    return 4.0 + 0.01 * months + 0.001 * day_index


def long_rate(day_index: int, years: float) -> float:
    return 4.5 + 0.02 * years + 0.001 * day_index


def business_days(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def workbook(start: date = date(2026, 12, 1), n_days: int = 13) -> bytes:
    days = business_days(start, n_days)
    wb = openpyxl.Workbook()
    info = wb.active
    info.title = "info"
    info.append(["Synthetic workbook in the Bank of England OIS curve layout (test data)"])

    short = wb.create_sheet("3. spot, short end")
    short.append([None, "spot curve, short end"])
    short.append(["Maturity"])
    short.append(["months:", *[m * 1.00000004 for m in SHORT_MONTHS]])
    short.append(["years:", *[m / 12 for m in SHORT_MONTHS]])
    short.append(["#VALUE!"])
    for i, d in enumerate(days):
        short.append([datetime(d.year, d.month, d.day), *[short_rate(i, m) for m in SHORT_MONTHS]])

    long = wb.create_sheet("4. spot curve")
    long.append([None, "spot curve"])
    long.append([None])
    long.append(["Maturity"])
    long.append(["years:", *LONG_YEARS])
    long.append(["#VALUE!"])
    for i, d in enumerate(days):
        row = [long_rate(i, y) for y in LONG_YEARS]
        if i == 0:
            row[-1] = None  # the Bank leaves cells empty where a curve stops
        long.append([datetime(d.year, d.month, d.day), *row])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
