from datetime import date

import pyarrow.parquet as pq
from pyarrow import fs

from qcore.data import Bar, BarInterval, DailyObservation, Quote, Side, Trade, Venue
from qlab_services.archiver.buffers import ArchiveBuffers
from qlab_services.archiver.layout import file_name, partition_dir

S = 10**9
H = 3600 * S
T0 = 1_766_313_000 * S  # 2025-12-21 10:30:00 UTC


def trade(tid: int, ingest: int) -> Trade:
    return Trade(Venue.BINANCE, "BTCUSDT", tid, 100.0 + tid, 1.0, Side.BUY, ingest - S, ingest)


def make(tmp_path, **kw) -> ArchiveBuffers:
    return ArchiveBuffers(fs.LocalFileSystem(), str(tmp_path), **kw)


def test_layout_files_raw_data_by_receive_hour() -> None:
    assert partition_dir("trades", trade(1, T0)) == (
        "trades/venue=binance/symbol=BTCUSDT/date=2025-12-21/hour=10"
    )
    assert file_name(3, 1234) == "part-03-00000000000000001234.parquet"


def test_hour_is_written_after_it_ends_plus_grace(tmp_path) -> None:
    b = make(tmp_path)
    for i in range(3):
        b.add("md.trades.v1", trade(i, T0 + i * S), kafka_partition=0, offset=100 + i)
    assert b.flush_due(T0 + 29 * 60 * S + 5 * 60 * S) == 0  # 11:00 + 4 min: still open
    assert b.flush_due(11 * H + (T0 - T0 % H - 10 * H) + 5 * 60 * S) == 1
    path = (
        f"{tmp_path}/trades/venue=binance/symbol=BTCUSDT/date=2025-12-21/hour=10/"
        "part-00-00000000000000000100.parquet"
    )
    table = pq.read_table(path)
    assert table.num_rows == 3
    assert table.column("trade_id").to_pylist() == [0, 1, 2]
    assert str(table.schema.field("exchange_time").type) == "timestamp[ns, tz=UTC]"


def test_offsets_are_safe_only_once_rows_are_in_files(tmp_path) -> None:
    b = make(tmp_path)
    b.add("md.trades.v1", trade(1, T0), 0, 100)
    b.add("md.trades.v1", trade(2, T0 + H), 0, 101)  # next hour, still open
    assert b.safe_offsets() == {("md.trades.v1", 0): 100}  # nothing written yet
    b.flush_due(T0 - T0 % H + H + 6 * 60 * S)  # 11:06: the 10:00 hour is due
    assert b.safe_offsets() == {("md.trades.v1", 0): 101}
    b.flush_all()
    assert b.safe_offsets() == {("md.trades.v1", 0): 102}


def test_big_buffer_is_written_early_as_an_extra_part(tmp_path) -> None:
    b = make(tmp_path, max_rows=2)
    for i in range(5):
        b.add("md.trades.v1", trade(i, T0), 0, i)
    b.flush_all()
    assert b.files_written == 3 and b.rows_written == 5


def test_rewriting_the_same_offsets_overwrites_the_same_file(tmp_path) -> None:
    for _ in range(2):  # e.g. a crash before the offset was committed
        b = make(tmp_path)
        b.add("md.trades.v1", trade(1, T0), 0, 500)
        b.flush_all()
    files = list((tmp_path / "trades").rglob("*.parquet"))
    assert len(files) == 1


def test_quotes_and_bars_have_their_own_datasets(tmp_path) -> None:
    b = make(tmp_path)
    b.add("md.quotes.v1", Quote(Venue.BINANCE, "BTCUSDT", 1, 1.0, 1.0, 2.0, 1.0, None, T0), 0, 0)
    b.add(
        "md.bars.1m.v1",
        Bar(Venue.BINANCE, "BTCUSDT", BarInterval.M1, T0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1),
        0,
        0,
    )
    b.flush_all()
    quotes = pq.read_table(next((tmp_path / "quotes").rglob("*.parquet")))
    bars = pq.read_table(next((tmp_path / "bars_1m").rglob("*.parquet")))
    assert quotes.column("exchange_time").to_pylist() == [None]
    assert bars.column("interval_s").to_pylist() == [60]


def test_daily_series_are_filed_by_source_series_and_year(tmp_path) -> None:
    b = make(tmp_path)
    b.add("md.daily.v1", DailyObservation("SONIA", date(2025, 12, 1), 3.9702, "boe", T0), 0, 7)
    b.flush_all()
    (path,) = list((tmp_path / "daily").rglob("*.parquet"))
    assert "daily/source=boe/series=SONIA/year=2025" in str(path)
    table = pq.read_table(path)
    assert table.column("obs_date").to_pylist() == [date(2025, 12, 1)]
