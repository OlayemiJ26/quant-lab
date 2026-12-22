"""Hourly bars computed from trades stored as Parquet (the archive and the live archiver).

For each day the bulk archive (``trades_archive``) is used if it holds that day, otherwise
the live archiver's ``trades``: the two would double count if both were read.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.fs as pafs

SOURCES = ("trades_archive", "trades")
MAX_DAYS = 31


@dataclass(frozen=True, slots=True)
class HourBar:
    start_ns: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float
    trade_count: int
    source: str


class ParquetHistory:
    def __init__(self, filesystem: pafs.FileSystem, root: str):
        self.fs, self.root = filesystem, root.rstrip("/")

    def _day_dir(self, source: str, venue: str, symbol: str, day: date) -> str | None:
        path = f"{self.root}/{source}/venue={venue}/symbol={symbol}/date={day.isoformat()}"
        return path if self.fs.get_file_info(path).type == pafs.FileType.Directory else None

    def hourly(self, venue: str, symbol: str, start: date, end: date) -> list[HourBar]:
        """Hourly OHLCV for every hour with trades, dates ``start`` to ``end`` inclusive."""
        if end < start or (end - start).days >= MAX_DAYS:
            raise ValueError(f"date range must be 1 to {MAX_DAYS} days")
        out: list[HourBar] = []
        day = start
        while day <= end:
            for source in SOURCES:
                path = self._day_dir(source, venue, symbol, day)
                if path is not None:
                    out.extend(self._hours(path, source))
                    break
            day += timedelta(days=1)
        return merge_split_hours(out)

    def _hours(self, path: str, source: str) -> list[HourBar]:
        t = ds.dataset(path, filesystem=self.fs, format="parquet").to_table(
            columns=["exchange_time", "trade_id", "price", "quantity"]
        )
        if t.num_rows == 0:
            return []
        t = t.sort_by([("exchange_time", "ascending"), ("trade_id", "ascending")])
        t = t.append_column("hour", pc.floor_temporal(t["exchange_time"], unit="hour"))
        t = t.append_column("notional", pc.multiply(t["price"], t["quantity"]))
        g = t.group_by("hour", use_threads=False).aggregate(
            [
                ("price", "first"),
                ("price", "max"),
                ("price", "min"),
                ("price", "last"),
                ("quantity", "sum"),
                ("notional", "sum"),
                ("price", "count"),
            ]
        )
        hours = pc.cast(g["hour"], pa.int64()).to_pylist()
        cols = [
            g[c].to_pylist()
            for c in (
                "price_first",
                "price_max",
                "price_min",
                "price_last",
                "quantity_sum",
                "notional_sum",
                "price_count",
            )
        ]
        return sorted(
            (
                HourBar(h, o, hi, lo, c, v, qv, n, source)
                for h, o, hi, lo, c, v, qv, n in zip(hours, *cols, strict=True)
            ),
            key=lambda b: b.start_ns,
        )


def merge_split_hours(bars: list[HourBar]) -> list[HourBar]:
    """Join an hour that appears twice in a row.

    The live archiver files trades by the time we received them, so a trade made just before
    midnight can sit in the next day's folder and its hour then appears in both days.
    """
    out: list[HourBar] = []
    for b in bars:
        prev = out[-1] if out else None
        if prev is not None and prev.start_ns == b.start_ns:
            out[-1] = HourBar(
                prev.start_ns,
                prev.open,
                max(prev.high, b.high),
                min(prev.low, b.low),
                b.close,
                prev.volume + b.volume,
                prev.quote_volume + b.quote_volume,
                prev.trade_count + b.trade_count,
                prev.source,
            )
        else:
            out.append(b)
    return out
