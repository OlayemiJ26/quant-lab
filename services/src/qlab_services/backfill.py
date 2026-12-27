"""Rebuild lost days of bars in the kdb HDB from the Parquet archive on S3.

kdb writes a day to disk only at midnight UTC, so a crash before then loses that day from
kdb. The archiver will already have filed every bar in S3, so this reads them back and
writes the day's partition directly. Today's tables in the RDB's memory are not touched,
and neither kdb process needs restarting. Running it twice on the same day is safe: the
partition is written again from scratch.

    python -m qlab_services.backfill 2026-12-24 2026-12-26 [--tables bar1m,bar1s] [--force]
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import UTC, date, datetime
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.fs as pafs

from qlab_services.kdb_handler.columns import Q_EPOCH_OFFSET_NS, to_q

log = logging.getLogger("backfill")

DATASETS = {"bar1m": "bars_1m", "bar1s": "bars_1s"}
DAY_NS = 86_400 * 10**9

# Run in the RDB, which owns the HDB's symbol file (.Q.en adds new symbols to it).
# The first chunk of a table creates the partition; later chunks are appended.
_Q_WRITE = """{[d;t;c;new]
  if[not t in `bar1s`bar1m; '`bars_only];
  if[d>=.qlab.today; '`past_days_only];
  c[`time]:"p"$c`time;
  p:` sv .Q.par[.qlab.hdbDir;d;t],`;
  x:.Q.en[.qlab.hdbDir] flip c;
  $[new; p set x; p upsert x];
  count x}"""

# Chunks arrive grouped by symbol, so the parted attribute (fast lookup by sym) holds.
_Q_FINISH = """{[d;t] p:` sv .Q.par[.qlab.hdbDir;d;t],`; @[p;`sym;`p#]; count get p}"""

# Asked of the RDB: whether the day's folder for the table exists in the HDB on disk.
_Q_HAS_DAY = """{[d;t] not ()~key ` sv .Q.par[.qlab.hdbDir;d;t],`}"""


def bar_columns_from_arrow(t: pa.Table, day: date) -> dict[str, Any]:
    """Columns for kdb's bar tables from one venue and symbol's archived bars.

    Keeps bars starting on ``day`` (UTC), sorted by start time. A bar redelivered by
    Kafka appears twice in the archive; the last copy is kept, as kdb's upsert would.
    """
    start = pc.cast(t["start_time"], pa.int64()).to_numpy()
    day_start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 10**9
    on_day = (start >= day_start) & (start < day_start + DAY_NS)
    idx = np.flatnonzero(on_day)
    order = idx[np.argsort(start[idx], kind="stable")]
    times = start[order]
    last = np.append(times[1:] != times[:-1], True) if len(times) else np.array([], bool)
    keep = order[last]

    def col(name: str, dtype: str) -> np.ndarray:
        values: np.ndarray = t[name].to_numpy(zero_copy_only=False)[keep].astype(dtype)
        return values

    return {
        "sym": [str(s) for s in col("symbol", "object")],
        "venue": [str(v) for v in col("venue", "object")],
        "time": start[keep] - Q_EPOCH_OFFSET_NS,
        "open": col("open", "float64"),
        "high": col("high", "float64"),
        "low": col("low", "float64"),
        "close": col("close", "float64"),
        "volume": col("volume", "float64"),
        "quoteVolume": col("quote_volume", "float64"),
        "trades": col("trade_count", "int64"),
    }


def day_dirs(fs: pafs.FileSystem, root: str, dataset: str, day: date) -> list[tuple[str, str, str]]:
    """(symbol, venue, path) of every archived folder for ``day``, sorted by symbol."""

    def subdirs(path: str, prefix: str) -> list[tuple[str, str]]:
        infos = fs.get_file_info(pafs.FileSelector(path, allow_not_found=True))
        return [
            (i.base_name.removeprefix(prefix), i.path)
            for i in infos
            if i.type == pafs.FileType.Directory and i.base_name.startswith(prefix)
        ]

    out = []
    for venue, vpath in subdirs(f"{root}/{dataset}", "venue="):
        for symbol, spath in subdirs(vpath, "symbol="):
            dpath = f"{spath}/date={day.isoformat()}"
            if fs.get_file_info(dpath).type == pafs.FileType.Directory:
                out.append((symbol, venue, dpath))
    return sorted(out)


def backfill_day(
    fs: pafs.FileSystem, root: str, rdb: Any, hdb: Any, day: date, table: str, force: bool
) -> int:
    import pykx as kx

    qd = kx.toq(day)
    if not force and bool(rdb(_Q_HAS_DAY, qd, kx.SymbolAtom(table)).py()):
        log.info("%s %s: already in the HDB, skipped (use --force to rewrite)", day, table)
        return 0
    groups = day_dirs(fs, root, DATASETS[table], day)
    if not groups:
        log.warning("%s %s: nothing in the archive", day, table)
        return 0
    written, new = 0, True
    for symbol, venue, path in groups:
        cols = bar_columns_from_arrow(
            ds.dataset(path, filesystem=fs, format="parquet").to_table(), day
        )
        if not len(cols["time"]):
            continue
        written += int(
            rdb(_Q_WRITE, qd, kx.SymbolAtom(table), to_q(cols), kx.BooleanAtom(new)).py()
        )
        new = False
        log.info("%s %s: %s %s, %d bars", day, table, venue, symbol, len(cols["time"]))
    if written:
        rdb(_Q_FINISH, qd, kx.SymbolAtom(table))
    log.info("%s %s: %d bars written", day, table, written)
    return written


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("days", nargs="+", type=date.fromisoformat, help="UTC dates, YYYY-MM-DD")
    p.add_argument("--tables", default="bar1m,bar1s", help="bar1m, bar1s or both")
    p.add_argument("--force", action="store_true", help="rewrite days already in the HDB")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    tables = [t.strip() for t in a.tables.split(",") if t.strip()]
    if bad := [t for t in tables if t not in DATASETS]:
        p.error(f"unknown table(s): {bad}")

    os.environ.setdefault("PYKX_UNLICENSED", "true")
    import pykx as kx

    from qlab_services.archiver.service import s3_filesystem

    fs, bucket = s3_filesystem()
    host = os.environ.get("KDB_HOST", "kdb-rdb")
    rdb = kx.SyncQConnection(host, int(os.environ.get("KDB_PORT", "5010")), timeout=120.0)
    hdb_host = os.environ.get("KDB_HDB_HOST", "kdb-hdb")
    hdb = kx.SyncQConnection(hdb_host, int(os.environ.get("KDB_HDB_PORT", "5012")), timeout=120.0)
    total = 0
    for day in sorted(set(a.days)):
        for table in tables:
            total += backfill_day(fs, bucket, rdb, hdb, day, table, a.force)
    if total:
        hdb("{.qlab.reload[]}")
        days = hdb("{-5#date}").py()
        log.info("HDB reloaded; latest days: %s", ", ".join(str(d) for d in days))
    return 0


if __name__ == "__main__":
    sys.exit(main())
