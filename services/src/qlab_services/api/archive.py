"""Read the daily and bonds datasets of the Parquet archive back into records.

The live API reads curves and bond prices from kdb. This reader serves the same records
from the archive layout the archiver and the history backfill write, on S3 or a local
folder: for development without the stack, for tests on real history, and for exporting
the recorded copy. Both datasets are small (tens of thousands of rows a year), so they are
read whole into a ``MemoryStore``.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.fs as pafs
import pyarrow.parquet as pq

from qcore.data import BondPrice, CompanyFact, DailyObservation, SecurityType
from qlab_services.api.store import MemoryStore


def _files(fs: pafs.FileSystem, root: str, dataset: str) -> list[str]:
    infos = fs.get_file_info(
        pafs.FileSelector(f"{root}/{dataset}", recursive=True, allow_not_found=True)
    )
    return sorted(
        i.path for i in infos if i.type == pafs.FileType.File and i.path.endswith(".parquet")
    )


def _read(fs: pafs.FileSystem, path: str) -> dict[str, list[object]]:
    # Partition folders (source=..., year=...) also name columns stored in the file, so read
    # the file alone, without hive partitioning, and turn times into plain nanoseconds.
    t = pq.read_table(path, filesystem=fs, partitioning=None)
    cols = {}
    for name in t.column_names:
        col = t.column(name)
        if pa.types.is_timestamp(col.type):
            col = col.cast(pa.int64())
        elif pa.types.is_dictionary(col.type):
            col = col.cast(pa.string())
        cols[name] = col.to_pylist()
    return cols


def daily_records(fs: pafs.FileSystem, root: str) -> list[DailyObservation]:
    out: list[DailyObservation] = []
    for path in _files(fs, root, "daily"):
        c = _read(fs, path)
        out.extend(
            DailyObservation(s, d, v, src, p)  # type: ignore[arg-type]
            for s, d, v, src, p in zip(
                c["series_id"],
                c["obs_date"],
                c["value"],
                c["source"],
                c["published_time"],
                strict=True,
            )
        )
    return out


def bond_records(fs: pafs.FileSystem, root: str) -> list[BondPrice]:
    out: list[BondPrice] = []
    for path in _files(fs, root, "bonds"):
        c = _read(fs, path)
        for i in range(len(c["cusip"])):
            out.append(
                BondPrice(
                    cusip=c["cusip"][i],  # type: ignore[arg-type]
                    obs_date=c["obs_date"][i],  # type: ignore[arg-type]
                    security_type=SecurityType(str(c["security_type"][i])),
                    coupon=c["coupon"][i],  # type: ignore[arg-type]
                    maturity=c["maturity"][i],  # type: ignore[arg-type]
                    buy=c["buy"][i],  # type: ignore[arg-type]
                    sell=c["sell"][i],  # type: ignore[arg-type]
                    end_of_day=c["end_of_day"][i],  # type: ignore[arg-type]
                    source=c["source"][i],  # type: ignore[arg-type]
                    published_ts_ns=c["published_time"][i],  # type: ignore[arg-type]
                )
            )
    return out


def fact_records(fs: pafs.FileSystem, root: str) -> list[CompanyFact]:
    """Company facts from SEC filings (the ``facts`` dataset; ADR 0012)."""
    out: list[CompanyFact] = []
    for path in _files(fs, root, "facts"):
        c = _read(fs, path)
        for i in range(len(c["cik"])):
            out.append(
                CompanyFact(
                    cik=str(c["cik"][i]),
                    ticker=str(c["ticker"][i]),
                    concept=str(c["concept"][i]),
                    tag=str(c["tag"][i]),
                    start=c["start"][i],  # type: ignore[arg-type]
                    end=c["end"][i],  # type: ignore[arg-type]
                    value=float(c["value"][i]),  # type: ignore[arg-type]
                    unit=str(c["unit"][i]),
                    form=str(c["form"][i]),
                    filed=c["filed"][i],  # type: ignore[arg-type]
                    accession=str(c["accession"][i]),
                    source=str(c["source"][i]),
                    published_ts_ns=int(c["published_time"][i]),  # type: ignore[call-overload]
                )
            )
    return out


def archive_store(fs: pafs.FileSystem, root: str) -> MemoryStore:
    """Every daily value and bond price under ``root``, in memory."""
    return MemoryStore(daily=daily_records(fs, root), bonds=bond_records(fs, root))


def local_archive_store(folder: str | Path) -> MemoryStore:
    return archive_store(pafs.LocalFileSystem(), str(Path(folder).resolve()))


class CachedFacts:
    """Company facts from the archive, read at most once per ``ttl_s``. If a read fails, the
    last good list is kept (empty before the first), and the page shows no fundamentals
    rather than an error."""

    def __init__(self, fs: pafs.FileSystem, root: str, ttl_s: float = 3600.0):
        self.fs, self.root, self.ttl_s = fs, root, ttl_s
        self._facts: list[CompanyFact] = []
        self._at = float("-inf")
        self._lock = threading.Lock()

    def __call__(self) -> list[CompanyFact]:
        with self._lock:
            if time.monotonic() - self._at >= self.ttl_s:
                try:
                    self._facts = fact_records(self.fs, self.root)
                except Exception:
                    logging.getLogger(__name__).exception("reading company facts failed")
                self._at = time.monotonic()
            return self._facts
