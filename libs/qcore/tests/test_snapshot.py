from datetime import date

import pytest

from qcore.data import (
    Bar,
    BarInterval,
    DailyObservation,
    InvalidDailyError,
    Quote,
    Snapshot,
    SnapshotMode,
    Venue,
)

S = 1_000_000_000  # one second in ns
T0 = 1_766_313_000 * S  # 2025-12-21 10:30:00 UTC
DAY = date(2025, 12, 19)


def quote(ingest: int, update_id: int, bid: float = 100.0) -> Quote:
    return Quote(Venue.BINANCE, "BTCUSDT", update_id, bid, 1.0, bid + 0.5, 1.0, None, ingest)


def bar(start: int, close: float = 101.0) -> Bar:
    return Bar(
        Venue.BINANCE, "BTCUSDT", BarInterval.M1, start, 100.0, 102.0, 100.0, close, 4.0, 405.0, 3
    )


def obs(value: float, published: int, day: date = DAY) -> DailyObservation:
    return DailyObservation("SOFR", day, value, "fred", published)


def test_latest_quote_known_at_as_of_wins_regardless_of_input_order() -> None:
    q1, q2, q3 = quote(T0 + 1 * S, 1), quote(T0 + 2 * S, 2, 101.0), quote(T0 + 9 * S, 3)
    snap = Snapshot.build(T0 + 5 * S, SnapshotMode.REPLAY, quotes=[q3, q2, q1])
    assert snap.quotes[(Venue.BINANCE, "BTCUSDT")] is q2  # q3 arrived after as_of
    assert snap.quote_age_ns(Venue.BINANCE, "BTCUSDT") == 3 * S


def test_quote_received_exactly_at_as_of_is_included() -> None:
    q = quote(T0, 1)
    assert Snapshot.build(T0, SnapshotMode.LIVE, quotes=[q]).quotes


def test_same_receive_time_falls_back_to_update_id() -> None:
    older, newer = quote(T0, 10), quote(T0, 11, 101.0)
    snap = Snapshot.build(T0, SnapshotMode.LIVE, quotes=[newer, older])
    assert snap.quotes[(Venue.BINANCE, "BTCUSDT")] is newer


def test_bar_still_open_at_as_of_is_excluded() -> None:
    done, open_bar = bar(T0), bar(T0 + 60 * S, close=101.5)
    # as_of 10:31:30: the 10:31 bar ends at 10:32, so it is not final yet.
    snap = Snapshot.build(T0 + 90 * S, SnapshotMode.REPLAY, bars=[open_bar, done])
    assert snap.bars[(Venue.BINANCE, "BTCUSDT", BarInterval.M1)] is done


def test_daily_value_invisible_before_publication() -> None:
    sofr = obs(3.66, published=T0)
    assert Snapshot.build(T0 - 1, SnapshotMode.REPLAY, daily=[sofr]).daily == {}
    assert Snapshot.build(T0, SnapshotMode.REPLAY, daily=[sofr]).daily["SOFR"] is sofr


def test_revision_of_same_date_replaces_first_print() -> None:
    first, revised = obs(3.66, published=T0), obs(3.65, published=T0 + 3600 * S)
    assert (
        Snapshot.build(T0 + 60 * S, SnapshotMode.REPLAY, daily=[first, revised]).daily["SOFR"]
        is first
    )
    assert (
        Snapshot.build(T0 + 7200 * S, SnapshotMode.REPLAY, daily=[revised, first]).daily["SOFR"]
        is revised
    )


def test_newer_date_beats_older_date() -> None:
    old = obs(3.66, published=T0, day=date(2025, 12, 18))
    new = obs(3.67, published=T0 - S, day=date(2025, 12, 19))
    assert Snapshot.build(T0, SnapshotMode.LIVE, daily=[old, new]).daily["SOFR"] is new


def test_snapshot_cannot_be_modified() -> None:
    snap = Snapshot.build(T0, SnapshotMode.LIVE, quotes=[quote(T0, 1)])
    with pytest.raises(TypeError):
        snap.quotes[(Venue.COINBASE, "BTCUSD")] = quote(T0, 2)  # type: ignore[index]


def test_daily_value_cannot_predate_its_day() -> None:
    with pytest.raises(InvalidDailyError, match="before that day began"):
        obs(3.66, published=T0, day=date(2025, 12, 22))


def test_negative_yield_is_allowed() -> None:
    assert obs(-0.12, published=T0).value == -0.12
