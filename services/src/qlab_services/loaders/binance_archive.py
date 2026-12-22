"""Bulk loader for Binance's public trade archive, and the Phase 1 scale test.

    python -m qlab_services.loaders.binance_archive --pairs BTCUSDT --month 2025-11 \
        --out /tmp/archive --metrics results.json

Files come from data.binance.vision as zipped CSV with no header row (columns below) and a
.CHECKSUM file. Spot timestamps are microseconds from 2025-01-01 and milliseconds before, so
the unit is detected from the values. CSV is parsed and converted with Arrow in large
batches (no per-row Python), validated, and written as Parquet partitioned by date and hour.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import time
import urllib.request
import zipfile
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.dataset as ds

BASE_URL = "https://data.binance.vision/data/spot"
TRADE_COLUMNS = ["trade_id", "price", "qty", "quote_qty", "time", "is_buyer_maker", "is_best_match"]
TRADE_TYPES = {
    "trade_id": pa.int64(),
    "price": pa.float64(),
    "qty": pa.float64(),
    "quote_qty": pa.float64(),
    "time": pa.int64(),
    "is_buyer_maker": pa.bool_(),
    "is_best_match": pa.bool_(),
}
KLINE_COLUMNS = [
    "open_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "close_time",
    "quote_volume",
    "trade_count",
    "taker_buy_volume",
    "taker_buy_quote_volume",
    "ignore",
]


def trades_url(pair: str, period: str) -> str:
    """``period`` is ``YYYY-MM`` (monthly file) or ``YYYY-MM-DD`` (daily file)."""
    kind = "monthly" if len(period) == 7 else "daily"
    return f"{BASE_URL}/{kind}/trades/{pair}/{pair}-trades-{period}.zip"


def klines_url(pair: str, day: str, interval: str = "1m") -> str:
    return f"{BASE_URL}/daily/klines/{pair}/{interval}/{pair}-{interval}-{day}.zip"


def download(url: str, dest: Path, timeout_s: float = 600) -> Path:
    path = dest / url.rsplit("/", 1)[1]
    with urllib.request.urlopen(url, timeout=timeout_s) as resp, path.open("wb") as out:
        while chunk := resp.read(8 << 20):
            out.write(chunk)
    return path


def verify_checksum(zip_path: Path, checksum_text: str) -> None:
    """The .CHECKSUM file holds '<sha256>  <file name>'."""
    expected = checksum_text.split()[0].lower()
    h = hashlib.sha256()
    with zip_path.open("rb") as f:
        while chunk := f.read(8 << 20):
            h.update(chunk)
    if h.hexdigest() != expected:
        raise ValueError(f"checksum mismatch for {zip_path.name}")


def to_ns(times: pa.Array) -> pa.Array:
    """Binance spot times: microseconds from 2025, milliseconds before. Detect per batch."""
    biggest = pc.max(times).as_py()
    factor = 1_000 if biggest is not None and biggest >= 10**15 else 1_000_000
    return pc.multiply(times, factor)


def read_csv_batches(
    zip_path: Path, columns: list[str], types: dict[str, pa.DataType], block_mb: int = 64
) -> Iterator[pa.RecordBatch]:
    with zipfile.ZipFile(zip_path) as zf:
        member = zf.namelist()[0]
        with zf.open(member) as peek:
            first = peek.readline().decode(errors="replace")
        has_header = not first[:1].isdigit()
        with zf.open(member) as f:
            reader = pacsv.open_csv(
                f,
                read_options=pacsv.ReadOptions(
                    column_names=columns,
                    block_size=block_mb << 20,
                    skip_rows=1 if has_header else 0,
                ),
                convert_options=pacsv.ConvertOptions(column_types=types),
            )
            yield from reader


def convert_trades(batch: pa.RecordBatch, pair: str) -> tuple[pa.Table, int]:
    """Archive rows -> our trade columns, plus date/hour partition keys. Returns rejects."""
    t = pa.Table.from_batches([batch])
    ok = pc.and_(pc.greater(t["price"], 0), pc.greater(t["qty"], 0))
    ok = pc.and_(ok, pc.is_finite(t["price"]))
    kept = t.filter(ok)
    rejected = t.num_rows - kept.num_rows
    when = pc.cast(to_ns(kept["time"]), pa.timestamp("ns", tz="UTC"))
    out = pa.table(
        {
            "exchange_time": when,
            "venue": pa.array(["binance"] * kept.num_rows).dictionary_encode(),
            "symbol": pa.array([pair] * kept.num_rows).dictionary_encode(),
            "trade_id": kept["trade_id"],
            "price": kept["price"],
            "quantity": kept["qty"],
            "quote_quantity": kept["quote_qty"],
            # is_buyer_maker: the buyer was resting, so the seller was the aggressor
            "side": pc.if_else(kept["is_buyer_maker"], "sell", "buy"),
            "date": pc.strftime(when, format="%Y-%m-%d"),
            "hour": pc.strftime(when, format="%H"),
        }
    )
    return out, rejected


@dataclass
class LoadMetrics:
    pair: str
    period: str
    zip_bytes: int = 0
    rows: int = 0
    rejected: int = 0
    download_s: float = 0.0
    convert_write_s: float = 0.0
    parquet_bytes: int = 0
    parquet_files: int = 0
    rows_per_s: float = 0.0
    query_s: float = 0.0
    query_rows: int = 0
    query_vwap: float = 0.0
    machine: dict[str, object] = field(default_factory=dict)


def machine_info() -> dict[str, object]:
    mem = None
    if Path("/proc/meminfo").exists():
        first = Path("/proc/meminfo").read_text().splitlines()[0]
        mem = round(int(first.split()[1]) / 1024 / 1024, 1)
    return {
        "cpus": os.cpu_count(),
        "memory_gb": mem,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "pyarrow": pa.__version__,
    }


def load(pair: str, period: str, out_dir: Path, work: Path) -> LoadMetrics:
    m = LoadMetrics(pair, period, machine=machine_info())
    t0 = time.perf_counter()
    zip_path = download(trades_url(pair, period), work)
    checksum = urllib.request.urlopen(trades_url(pair, period) + ".CHECKSUM", timeout=60)
    verify_checksum(zip_path, checksum.read().decode())
    m.download_s = time.perf_counter() - t0
    m.zip_bytes = zip_path.stat().st_size

    target = out_dir / "trades_archive" / "venue=binance" / f"symbol={pair}"
    t0 = time.perf_counter()
    for i, batch in enumerate(read_csv_batches(zip_path, TRADE_COLUMNS, TRADE_TYPES)):
        table, rejected = convert_trades(batch, pair)
        m.rows += table.num_rows
        m.rejected += rejected
        ds.write_dataset(
            table,
            target,
            format="parquet",
            partitioning=ds.partitioning(
                pa.schema([("date", pa.string()), ("hour", pa.string())]), flavor="hive"
            ),
            basename_template=f"part-{period}-{i:05d}-{{i}}.parquet",
            existing_data_behavior="overwrite_or_ignore",
            file_options=ds.ParquetFileFormat().make_write_options(compression="zstd"),
        )
    m.convert_write_s = time.perf_counter() - t0
    zip_path.unlink()
    m.rows_per_s = m.rows / m.convert_write_s if m.convert_write_s else 0.0
    files = list(target.rglob("*.parquet"))
    m.parquet_files = len(files)
    m.parquet_bytes = sum(f.stat().st_size for f in files)

    # The spec's query test: one symbol, one month, VWAP over every trade, from Parquet.
    t0 = time.perf_counter()
    dataset = ds.dataset(target, format="parquet", partitioning="hive")
    month = dataset.to_table(
        columns=["price", "quantity"], filter=pc.starts_with(ds.field("date"), period[:7])
    )
    notional = pc.sum(pc.multiply(month["price"], month["quantity"])).as_py()
    volume = pc.sum(month["quantity"]).as_py()
    m.query_s = time.perf_counter() - t0
    m.query_rows = month.num_rows
    m.query_vwap = notional / volume if volume else 0.0
    return m


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pairs", default="BTCUSDT")
    p.add_argument("--month", default="2025-11")
    p.add_argument("--out", default="/tmp/archive")
    p.add_argument("--work", default="/tmp")
    p.add_argument("--metrics", default="scale-test.json")
    a = p.parse_args()
    results = []
    for pair in a.pairs.split(","):
        m = load(pair.strip().upper(), a.month, Path(a.out), Path(a.work))
        results.append(asdict(m))
        print(json.dumps(results[-1], indent=2), flush=True)
    Path(a.metrics).write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
