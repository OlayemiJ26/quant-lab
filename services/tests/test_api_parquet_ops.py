from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.fs as pafs
import pyarrow.parquet as pq
import pytest

from qlab_services.api.ops import Cached, parse_health_urls, storage_used
from qlab_services.api.parquet import ParquetHistory

S = 10**9
H = 3600 * S
T = 1_764_547_200 * S  # 2025-12-01 00:00 UTC


def write(root: Path, source: str, day: str, rows: list[tuple[int, int, float, float]]) -> None:
    d = root / source / "venue=binance" / "symbol=BTCUSDT" / f"date={day}" / "hour=00"
    d.mkdir(parents=True, exist_ok=True)
    ids, times, prices, qtys = zip(*rows, strict=True)
    pq.write_table(
        pa.table(
            {
                "exchange_time": pa.array(times, pa.timestamp("ns", tz="UTC")),
                "trade_id": pa.array(ids, pa.int64()),
                "price": prices,
                "quantity": qtys,
            }
        ),
        d / "part-0.parquet",
    )


def test_hourly_bars_from_trades(tmp_path: Path) -> None:
    write(
        tmp_path,
        "trades_archive",
        "2025-12-01",
        [
            (3, T + 10 * S, 101.0, 1.0),
            (1, T + 1 * S, 100.0, 2.0),
            (2, T + 5 * S, 99.0, 1.0),
            (4, T + H + 1, 105.0, 0.5),
        ],
    )
    bars = ParquetHistory(pafs.LocalFileSystem(), str(tmp_path)).hourly(
        "binance", "BTCUSDT", date(2025, 12, 1), date(2025, 12, 1)
    )
    first, second = bars
    assert (first.start_ns, first.open, first.high, first.low, first.close) == (
        T,
        100.0,
        101.0,
        99.0,
        101.0,
    )
    assert (first.volume, first.quote_volume, first.trade_count) == (4.0, 400.0, 3)
    assert (second.start_ns, second.close, second.source) == (T + H, 105.0, "trades_archive")


def test_archive_preferred_and_split_hours_joined(tmp_path: Path) -> None:
    day2 = T + 24 * H
    write(tmp_path, "trades_archive", "2025-12-01", [(1, T, 1.0, 1.0)])
    write(tmp_path, "trades", "2025-12-01", [(1, T, 999.0, 1.0)])  # ignored: archive has it
    write(tmp_path, "trades", "2025-12-02", [(9, day2 - 2 * S, 5.0, 1.0)])
    write(tmp_path, "trades", "2025-12-03", [(10, day2 - 1 * S, 6.0, 1.0)])  # filed late
    bars = ParquetHistory(pafs.LocalFileSystem(), str(tmp_path)).hourly(
        "binance", "BTCUSDT", date(2025, 12, 1), date(2025, 12, 3)
    )
    assert [b.close for b in bars] == [1.0, 6.0]
    assert (bars[1].open, bars[1].trade_count, bars[1].source) == (5.0, 2, "trades")
    with pytest.raises(ValueError):
        ParquetHistory(pafs.LocalFileSystem(), str(tmp_path)).hourly(
            "binance", "BTCUSDT", date(2025, 12, 1), date(2026, 1, 15)
        )


def test_storage_used(tmp_path: Path) -> None:
    write(tmp_path, "trades", "2025-12-01", [(1, T, 1.0, 1.0)])
    (tmp_path / "daily").mkdir()
    (tmp_path / "daily" / "x.parquet").write_bytes(b"12345")
    used = storage_used(pafs.LocalFileSystem(), str(tmp_path))
    assert used["files"] == 2 and used["by_dataset"]["daily"] == 5
    assert used["bytes"] == sum(used["by_dataset"].values())


def test_health_urls_and_cache() -> None:
    assert parse_health_urls("a=http://a/health, b=http://b/health,") == {
        "a": "http://a/health",
        "b": "http://b/health",
    }
    with pytest.raises(ValueError):
        parse_health_urls("nope")
    now = [0.0]
    calls = []

    def fn() -> int:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("kafka down")
        return len(calls)

    cached = Cached(fn, ttl_s=5, clock=lambda: now[0])
    assert cached() == 1 and cached() == 1
    now[0] = 5.0
    assert cached() == {"error": "kafka down"}
    now[0] = 10.0
    assert cached() == 3
