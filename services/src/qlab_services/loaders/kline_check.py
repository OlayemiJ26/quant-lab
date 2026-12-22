"""Acceptance check: our 1-minute bars, built from Binance's archived trades, against
Binance's own 1-minute klines for the same day.

    python -m qlab_services.loaders.kline_check --pair BTCUSDT --day 2025-12-01

Trades go through the same Trade record and BarBuilder used live. Prices and counts must
match exactly. Volumes are compared by relative difference: Binance adds exact decimals, we
add 64-bit floats with fsum, so tiny differences (around 1e-15) are expected and reported.
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path
from typing import Any

import pyarrow as pa

from qcore.data import Bar, BarInterval, Side, Trade, Venue
from qcore.stream import BarBuilder
from qlab_services.loaders.binance_archive import (
    KLINE_COLUMNS,
    TRADE_COLUMNS,
    TRADE_TYPES,
    download,
    klines_url,
    read_csv_batches,
    to_ns,
    trades_url,
)


def bars_from_trades(zip_path: Path, pair: str) -> tuple[list[Bar], int]:
    builder = BarBuilder(BarInterval.M1, lateness_ns=0)
    bars: list[Bar] = []
    n = 0
    for batch in read_csv_batches(zip_path, TRADE_COLUMNS, TRADE_TYPES):
        times = to_ns(batch.column("time")).to_pylist()
        ids = batch.column("trade_id").to_pylist()
        prices = batch.column("price").to_pylist()
        qtys = batch.column("qty").to_pylist()
        makers = batch.column("is_buyer_maker").to_pylist()
        for tid, p, q, ts, maker in zip(ids, prices, qtys, times, makers, strict=True):
            t = Trade(Venue.BINANCE, pair, tid, p, q, Side.SELL if maker else Side.BUY, ts, ts)
            bars.extend(builder.add(t))
            n += 1
    bars.extend(builder.advance(10**20))
    return bars, n


def read_klines(zip_path: Path) -> list[dict[str, float]]:
    types = {c: pa.float64() for c in KLINE_COLUMNS}
    types.update(open_time=pa.int64(), close_time=pa.int64(), trade_count=pa.int64())
    rows: list[dict[str, float]] = []
    for batch in read_csv_batches(zip_path, KLINE_COLUMNS, types):
        start = to_ns(batch.column("open_time")).to_pylist()
        cols = {
            c: batch.column(c).to_pylist()
            for c in ("open", "high", "low", "close", "volume", "quote_volume", "trade_count")
        }
        for i, s in enumerate(start):
            rows.append({"start_ns": s, **{c: v[i] for c, v in cols.items()}})
    return rows


def compare(ours: list[Bar], theirs: list[dict[str, float]]) -> dict[str, Any]:
    by_start = {b.start_ns: b for b in ours}
    price_mismatch = count_mismatch = missing = 0
    max_vol_rel = max_qvol_rel = 0.0
    for k in theirs:
        b = by_start.get(int(k["start_ns"]))
        if b is None:
            if k["trade_count"]:
                missing += 1
            continue
        if (b.open, b.high, b.low, b.close) != (k["open"], k["high"], k["low"], k["close"]):
            price_mismatch += 1
        if b.trade_count != k["trade_count"]:
            count_mismatch += 1
        max_vol_rel = max(max_vol_rel, abs(b.volume - k["volume"]) / k["volume"])
        max_qvol_rel = max(
            max_qvol_rel, abs(b.quote_volume - k["quote_volume"]) / k["quote_volume"]
        )
    return {
        "klines": len(theirs),
        "our_bars": len(ours),
        "missing_bars": missing,
        "extra_bars": len(ours) - (len(theirs) - missing),
        "price_mismatches": price_mismatch,
        "trade_count_mismatches": count_mismatch,
        "max_volume_rel_diff": max_vol_rel,
        "max_quote_volume_rel_diff": max_qvol_rel,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pair", default="BTCUSDT")
    p.add_argument("--day", default="2025-12-01")
    p.add_argument("--metrics", default="kline-check.json")
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        t0 = time.perf_counter()
        bars, n_trades = bars_from_trades(download(trades_url(a.pair, a.day), work), a.pair)
        build_s = time.perf_counter() - t0
        result = compare(bars, read_klines(download(klines_url(a.pair, a.day), work)))
    result.update(pair=a.pair, day=a.day, trades=n_trades, build_s=round(build_s, 1))
    print(json.dumps(result, indent=2))
    Path(a.metrics).write_text(json.dumps(result, indent=2))
    ok = (
        result["missing_bars"]
        == result["extra_bars"]
        == result["price_mismatches"]
        == result["trade_count_mismatches"]
        == 0
        and float(result["max_volume_rel_diff"]) < 1e-9
        and float(result["max_quote_volume_rel_diff"]) < 1e-9
    )
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
