import hashlib
import zipfile
from pathlib import Path

import pyarrow as pa
import pytest

from qcore.data import Bar, BarInterval, Venue
from qlab_services.loaders.binance_archive import (
    TRADE_COLUMNS,
    TRADE_TYPES,
    convert_trades,
    klines_url,
    read_csv_batches,
    to_ns,
    trades_url,
    verify_checksum,
)
from qlab_services.loaders.kline_check import compare

SAMPLE = Path(__file__).parents[2] / "data/samples/binance/BTCUSDT-trades-2025-12-01.head.csv"


def zipped(tmp_path: Path, text: str, name: str = "BTCUSDT-trades-2025-12-01.csv") -> Path:
    path = tmp_path / (name.removesuffix(".csv") + ".zip")
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(name, text)
    return path


def test_urls() -> None:
    assert trades_url("BTCUSDT", "2025-11").endswith(
        "/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-11.zip"
    )
    assert trades_url("BTCUSDT", "2025-12-01").endswith(
        "/spot/daily/trades/BTCUSDT/BTCUSDT-trades-2025-12-01.zip"
    )
    assert klines_url("BTCUSDT", "2025-12-01").endswith(
        "/spot/daily/klines/BTCUSDT/1m/BTCUSDT-1m-2025-12-01.zip"
    )


def test_real_sample_converts(tmp_path: Path) -> None:
    (batch,) = list(
        read_csv_batches(zipped(tmp_path, SAMPLE.read_text()), TRADE_COLUMNS, TRADE_TYPES)
    )
    table, rejected = convert_trades(batch, "BTCUSDT")
    assert (table.num_rows, rejected) == (5, 0)
    assert table["trade_id"][0].as_py() == 5584277049
    assert str(table["exchange_time"][0].as_py()) == "2025-12-01 00:00:00.180386+00:00"
    assert table["side"].to_pylist() == ["buy"] * 4 + ["sell"]  # isBuyerMaker True -> sell
    assert (table["date"][0].as_py(), table["hour"][0].as_py()) == ("2025-12-01", "00")


def test_header_row_is_detected_and_skipped(tmp_path: Path) -> None:
    text = ",".join(TRADE_COLUMNS) + "\n" + SAMPLE.read_text()
    rows = sum(
        b.num_rows for b in read_csv_batches(zipped(tmp_path, text), TRADE_COLUMNS, TRADE_TYPES)
    )
    assert rows == 5


def test_time_unit_detected_ms_before_2025_us_after() -> None:
    assert to_ns(pa.array([1_764_547_200_180_386])).to_pylist() == [1_764_547_200_180_386_000]
    assert to_ns(pa.array([1_700_000_000_123])).to_pylist() == [1_700_000_000_123_000_000]


def test_bad_rows_are_rejected(tmp_path: Path) -> None:
    text = SAMPLE.read_text() + "5584277054,0.00000000,0.1,0.0,1764547200250959,True,True\n"
    (batch,) = list(read_csv_batches(zipped(tmp_path, text), TRADE_COLUMNS, TRADE_TYPES))
    table, rejected = convert_trades(batch, "BTCUSDT")
    assert (table.num_rows, rejected) == (5, 1)


def test_checksum(tmp_path: Path) -> None:
    path = zipped(tmp_path, SAMPLE.read_text())
    good = hashlib.sha256(path.read_bytes()).hexdigest()
    verify_checksum(path, f"{good}  {path.name}")
    with pytest.raises(ValueError, match="checksum mismatch"):
        verify_checksum(path, f"{'0' * 64}  {path.name}")


def test_compare_flags_mismatches() -> None:
    start = 1_764_547_200 * 10**9
    ours = [Bar(Venue.BINANCE, "BTCUSDT", BarInterval.M1, start, 1.0, 2.0, 1.0, 2.0, 3.0, 4.5, 2)]
    exact = [
        {
            "start_ns": start,
            "open": 1.0,
            "high": 2.0,
            "low": 1.0,
            "close": 2.0,
            "volume": 3.0,
            "quote_volume": 4.5,
            "trade_count": 2,
        }
    ]
    assert compare(ours, exact)["price_mismatches"] == 0
    off = [{**exact[0], "close": 1.5, "trade_count": 3}]
    r = compare(ours, off)
    assert (r["price_mismatches"], r["trade_count_mismatches"]) == (1, 1)
