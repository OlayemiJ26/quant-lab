"""Backfill rates history into the Parquet archive, without the live platform.

The live loader looks back ten days. Z-scores and rich-cheap need months of history, so this
fetches a date range from each Phase 2 source once and writes it in the archiver's own
layout (``daily/source=.../series=.../year=YYYY/``, ``bonds/source=fedinvest/year=YYYY/``),
to a local folder or to S3. The API reads that layout whichever way it was written.

    python -m qlab_services.loaders.history --start 2025-12-01 --end 2026-12-24 --out data/archive
    python -m qlab_services.loaders.history --bond-days 60 ...   # FedInvest: one day per request

Each day's values carry a load time of 18:00 UTC on that day (after every source has
published), so a replay of history sees each value from the evening it became public, not
from the day of the backfill. FedInvest is asked one day at a time, with a pause between
requests, to stay polite.
"""

from __future__ import annotations

import argparse
import io
import logging
import re
import time
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pyarrow.parquet as pq

from qcore.data import BondPrice, CompanyFact, DailyObservation
from qcore.data.calendars import US_GOVT
from qlab_services.archiver.layout import partition_dir, to_table
from qlab_services.loaders import credit_equity_sources as ce
from qlab_services.loaders import rates_sources as rs
from qlab_services.loaders import sources as phase1
from qlab_services.loaders.service import HttpSession

log = logging.getLogger("history")

BOE_ARCHIVES = {
    "SONIA": "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/oisddata.zip",
    "GILT": "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/glcnominalddata.zip",
}
EVENING_UTC = 18


def evening_ns(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, EVENING_UTC, tzinfo=UTC).timestamp() * 1e9)


def stamped(rows: Iterable[DailyObservation]) -> list[DailyObservation]:
    """Each value as published on the evening of its own day."""
    return [
        DailyObservation(o.series_id, o.obs_date, o.value, o.source, evening_ns(o.obs_date))
        for o in rows
    ]


def boe_history(session: rs.Session, start: date, end: date) -> list[DailyObservation]:
    """The archive workbooks whose year range overlaps [start, end], plus the current month."""
    far = evening_ns(end) + 1
    out: list[DailyObservation] = []
    for curve, url in BOE_ARCHIVES.items():
        with zipfile.ZipFile(io.BytesIO(session.get(url, rs.UA))) as z:
            for name in z.namelist():
                years = [int(y) for y in re.findall(r"(?<!\d)(\d{4})(?!\d)", name)]
                last = years[-1] if "present" not in name else end.year
                if years and years[0] <= end.year and last >= start.year:
                    out.extend(rs.parse_boe_workbook(z.read(name), curve, far))
    out.extend(rs.parse_boe_zip(session.get(rs.BOE_LATEST, rs.UA), far))
    return [o for o in out if start <= o.obs_date <= end]


def fetch_history(
    session: rs.Session, start: date, end: date, bond_days: int, pause_s: float = 1.0
) -> tuple[list[DailyObservation], list[BondPrice], dict[str, str]]:
    far = evening_ns(end) + 1  # parse with a load time after the range: nothing is skipped
    daily: list[DailyObservation] = []
    bonds: list[BondPrice] = []
    errors: dict[str, str] = {}

    def attempt(name: str, call: Callable[[], None]) -> None:
        try:
            call()
        except Exception as err:
            errors[name] = f"{type(err).__name__}: {err}"
            log.warning("%s failed: %s", name, err)

    def treasury() -> None:
        for yyyymm in rs.months_between(start, end):
            body = session.get(rs.url(rs.TREASURY_XML, yyyymm=yyyymm), rs.UA)
            daily.extend(o for o in rs.parse_treasury_par(body, far) if start <= o.obs_date <= end)

    def ecb() -> None:
        for template in (rs.ECB_SVENSSON, rs.ECB_ZERO, rs.ECB_ESTR):
            body = session.get(rs.url(template, start=start, end=end), rs.UA)
            daily.extend(rs.parse_ecb_curve(body, far))

    def nyfed() -> None:
        daily.extend(
            rs.parse_nyfed_sofr(
                session.get(rs.url(rs.NYFED_SOFR, start=start, end=end), rs.UA), far
            )
        )

    def boe() -> None:
        daily.extend(boe_history(session, start, end))

    def fixings() -> None:
        # Phase 1 sources: ECB euro reference rates (the FX page) and the SONIA fixing.
        ecb = phase1.ecb_request(start, end)
        daily.extend(phase1.parse_ecb(session.get(ecb.url, {**rs.UA, **ecb.headers}).decode(), far))
        boe = phase1.boe_request(start, end)
        daily.extend(phase1.parse_boe(session.get(boe.url, {**rs.UA, **boe.headers}).decode(), far))

    def fedinvest() -> None:
        day = end if US_GOVT.is_business_day(end) else US_GOVT.add_business_days(end, -1)
        for _ in range(bond_days):
            try:
                body = rs.fedinvest_csv(session, day)
                ns = evening_ns(day)
                bonds.extend(
                    replace(b, published_ts_ns=ns) for b in rs.parse_fedinvest(body, day, far)
                )
            except rs.NoPricesError:
                log.info("no FedInvest prices for %s", day)
            day = US_GOVT.add_business_days(day, -1)
            time.sleep(pause_s)

    for name, call in (
        ("treasury", treasury),
        ("ecb", ecb),
        ("nyfed", nyfed),
        ("boe", boe),
        ("fixings", fixings),
        ("fedinvest", fedinvest),
    ):
        attempt(name, call)
    return stamped(daily), bonds, errors


def fetch_credit_equity_history(
    session: rs.Session, start: date, end: date, pause_s: float = 0.2
) -> tuple[list[DailyObservation], list[CompanyFact], dict[str, str]]:
    """Phase 3 history: Treasury HQM months, Ken French days, SEC EDGAR filings in
    [start, end]. Each keeps the publication time its parser gives (see
    credit_equity_sources), not the evening stamp used for the daily rates."""
    daily: list[DailyObservation] = []
    facts: list[CompanyFact] = []
    errors: dict[str, str] = {}

    def attempt(name: str, call: Callable[[], None]) -> None:
        try:
            call()
        except Exception as err:
            errors[name] = f"{type(err).__name__}: {err}"
            log.warning("%s failed: %s", name, err)

    def hqm() -> None:
        first = 2024 - (2024 - start.year + 4) // 5 * 5  # the 5-year files that cover start
        for y0 in range(first, end.year + 1, 5):
            url = ce.HQM_SPOT.format(yy0=y0 % 100, yy1=(y0 + 4) % 100)
            daily.extend(
                o for o in ce.parse_hqm(session.get(url, rs.UA)) if start <= o.obs_date <= end
            )

    def french() -> None:
        for url in (ce.FRENCH_5F, ce.FRENCH_MOM):
            daily.extend(
                o for o in ce.parse_french(session.get(url, rs.UA), start) if o.obs_date <= end
            )

    def edgar() -> None:
        from qlab_services.loaders.service import edgar_headers

        for ticker, cik in ce.COMPANIES.items():
            body = session.get(ce.EDGAR_FACTS.format(cik=cik), edgar_headers())
            facts.extend(f for f in ce.parse_companyfacts(body, ticker, start) if f.filed <= end)
            time.sleep(pause_s)

    for name, call in (("treasury:hqm", hqm), ("kenfrench", french), ("edgar", edgar)):
        attempt(name, call)
    return daily, facts, errors


def write_archive(
    out: Path,
    daily: list[DailyObservation],
    bonds: list[BondPrice],
    facts: list[CompanyFact] | None = None,
) -> list[Path]:
    """One file per partition folder, named ``history.parquet`` (re-runs overwrite it)."""
    groups: dict[tuple[str, str], list[object]] = defaultdict(list)
    for o in daily:
        groups[("daily", partition_dir("daily", o))].append(o)
    for b in bonds:
        groups[("bonds", partition_dir("bonds", b))].append(b)
    for f in facts or []:
        groups[("facts", partition_dir("facts", f))].append(f)
    written = []
    for (dataset, folder), rows in sorted(groups.items()):
        path = out / folder / "history.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(to_table(dataset, rows), path)
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--start", type=date.fromisoformat, required=True)
    p.add_argument(
        "--end", type=date.fromisoformat, default=datetime.now(UTC).date() - timedelta(days=1)
    )
    p.add_argument(
        "--bond-days", type=int, default=60, help="FedInvest business days, newest first"
    )
    p.add_argument("--out", type=Path, default=Path("data/archive"))
    p.add_argument("--only", choices=("rates", "credit-equity"), help="one set of sources only")
    p.add_argument(
        "--credit-equity-start",
        type=date.fromisoformat,
        default=date(2020, 1, 1),
        help="Phase 3 sources go further back, for spread and factor history",
    )
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    session = HttpSession()
    daily: list[DailyObservation] = []
    bonds: list[BondPrice] = []
    facts: list[CompanyFact] = []
    errors: dict[str, str] = {}
    if a.only != "credit-equity":
        daily, bonds, errors = fetch_history(session, a.start, a.end, a.bond_days)
    if a.only != "rates":
        more, facts, more_errors = fetch_credit_equity_history(
            session, a.credit_equity_start, a.end
        )
        daily += more
        errors |= more_errors
    files = write_archive(a.out, daily, bonds, facts)
    log.info(
        "%d daily values, %d bond prices, %d company facts, %d files under %s",
        len(daily),
        len(bonds),
        len(facts),
        len(files),
        a.out,
    )
    for name, err in errors.items():
        log.error("%s: %s", name, err)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
