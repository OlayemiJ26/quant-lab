from datetime import date

from qcore.data import Bar, BarInterval, Venue
from qlab_services.archiver.layout import to_table
from qlab_services.backfill import bar_columns_from_arrow
from qlab_services.kdb_handler.columns import Q_EPOCH_OFFSET_NS, bar_columns

S, MIN = 10**9, 60 * 10**9
DAY0 = 1_766_707_200 * S  # 2025-12-26 00:00 UTC


def bar(start: int, close: float) -> Bar:
    return Bar(
        Venue.BINANCE,
        "BTCUSDT",
        BarInterval.M1,
        start,
        close,
        close + 1,
        close - 1,
        close,
        2.0,
        2.0 * close,
        4,
    )


def test_matches_the_feed_handler_columns_sorted_and_deduplicated() -> None:
    a, b = bar(DAY0 + MIN, 11.0), bar(DAY0, 10.0)
    late_copy = bar(DAY0 + MIN, 11.5)  # redelivered: the last copy wins, as in kdb
    outside = [bar(DAY0 - MIN, 9.0), bar(DAY0 + 1440 * MIN, 12.0)]  # 25 Dec and 27 Dec
    got = bar_columns_from_arrow(to_table("bars", [a, *outside, b, late_copy]), date(2025, 12, 26))
    want = bar_columns([b, late_copy])
    assert list(got) == list(want)  # same columns, same order as the q schema
    for k in want:
        assert list(got[k]) == list(want[k]), k
    assert got["time"][0] == DAY0 - Q_EPOCH_OFFSET_NS


def test_empty_day() -> None:
    got = bar_columns_from_arrow(to_table("bars", [bar(DAY0, 5.0)]), date(2025, 12, 27))
    assert all(len(v) == 0 for v in got.values())
