import math
from datetime import date

import pytest

from qcore.data import Bar, BarInterval, DailyObservation, Venue
from qcore.data.calendars import UK, WEEKDAYS
from qcore.markets import (
    AlertKind,
    crypto_row,
    daily_alerts,
    daily_row,
    hourly_zscore,
    latest_known_by_date,
    price_alerts,
)
from qcore.markets.overview import DAY_NS, HOUR_NS, NS

T = 1_766_404_800 * NS  # 2025-12-22 12:00 UTC, an hour boundary
MIN = 60 * NS


def bar(start: int, close: float, qv: float = 10.0) -> Bar:
    return Bar(
        Venue.BINANCE,
        "BTCUSDT",
        BarInterval.M1,
        start,
        close,
        close,
        close,
        close,
        qv / close,
        qv,
        1,
    )


def alternating_hours(n: int, step: float) -> list[tuple[int, float]]:
    """Hourly closes whose log returns alternate +step, -step: RMS exactly ``step``."""
    out, c = [], 100.0
    for i in range(n + 1):
        out.append((T - (n - i) * HOUR_NS, c))
        c *= math.exp(step if i % 2 == 0 else -step)
    return out


def test_zscore_is_latest_return_over_past_rms() -> None:
    closes = alternating_hours(48, 0.01)  # 48 returns of +-1 %
    latest = closes[-1][1] * math.exp(0.05)  # then a +5 % hour
    closes.append((T + HOUR_NS, latest))
    assert hourly_zscore(closes, T + HOUR_NS) == pytest.approx(5.0)


def test_zscore_needs_a_day_of_history_and_ignores_the_future() -> None:
    closes = alternating_hours(10, 0.01)
    assert hourly_zscore(closes, T) is None  # only 9 past returns
    full = alternating_hours(48, 0.01)
    future = [*full, (T + HOUR_NS, 1e9)]
    assert hourly_zscore(future, T) == hourly_zscore(full, T)


def test_zscore_is_none_if_the_latest_hour_is_missing() -> None:
    closes = alternating_hours(48, 0.01)
    del closes[-2]  # a gap just before the latest close
    assert hourly_zscore(closes, T) is None


def test_crypto_row_changes_and_volume() -> None:
    bars = [
        bar(T - DAY_NS - MIN, 80.0),
        bar(T - HOUR_NS - MIN, 90.0),
        bar(T - MIN, 99.0),
        bar(T, 500.0),
    ]  # the last one has not closed at T
    row = crypto_row("BTCUSDT", bars, [], T)
    assert row.last == 99.0 and row.last_bar_end_ns == T
    assert row.change_1h == pytest.approx(99 / 90 - 1)
    assert row.change_24h == pytest.approx(99 / 80 - 1)
    assert row.volume_24h == pytest.approx(20.0)  # the bar starting 24h+1m ago is out
    assert row.zscore_1h is None


def test_crypto_row_with_no_bars() -> None:
    row = crypto_row("ETHUSDT", [], [], T)
    assert row.last is None and row.change_1h is None and row.volume_24h is None


def test_revisions_after_as_of_are_not_seen() -> None:
    d = date(2025, 12, 18)
    first = DailyObservation("SOFR", d, 3.66, "fred", T - DAY_NS)
    revised = DailyObservation("SOFR", d, 3.65, "fred", T + NS)
    older = DailyObservation("SOFR", date(2025, 12, 17), 3.70, "fred", T - 2 * DAY_NS)
    known = latest_known_by_date([revised, first, older], T)
    assert [o.value for o in known["SOFR"]] == [3.66, 3.70]
    assert latest_known_by_date([revised, first, older], T + NS)["SOFR"][0].value == 3.65


def test_daily_rows_in_bp_and_pct() -> None:
    a = DailyObservation("UST10Y", date(2025, 12, 18), 4.15, "fred", T)
    b = DailyObservation("UST10Y", date(2025, 12, 17), 4.12, "fred", T)
    assert daily_row("UST10Y", [a, b], "bp").change == pytest.approx(3.0)
    x = DailyObservation("EURUSD.ECB", date(2025, 12, 18), 1.10, "ecb", T)
    y = DailyObservation("EURUSD.ECB", date(2025, 12, 17), 1.00, "ecb", T)
    assert daily_row("EURUSD.ECB", [x, y], "pct").change == pytest.approx(10.0)
    assert daily_row("SONIA", [], "bp").value is None
    with pytest.raises(ValueError):
        daily_row("SONIA", [], "percent")


def test_price_alerts() -> None:
    fresh = crypto_row("BTCUSDT", [bar(T - MIN, 99.0)], [], T)
    stale = crypto_row("ETHUSDT", [bar(T - 20 * MIN, 99.0)], [], T)
    empty = crypto_row("SOLUSDT", [], [], T)
    kinds = [(a.subject, a.kind) for a in price_alerts([fresh, stale, empty], T)]
    assert kinds == [("ETHUSDT", AlertKind.STALE_PRICE), ("SOLUSDT", AlertKind.NO_DATA)]


def test_daily_alerts_use_the_calendar_and_lag() -> None:
    # Monday 22 Dec 2025: with a 1-day lag, Thursday's SONIA is due; Friday's is not yet.
    mon = date(2025, 12, 22)
    on_time = daily_row(
        "SONIA", [DailyObservation("SONIA", date(2025, 12, 18), 3.97, "boe", T)], "bp"
    )
    assert daily_alerts([on_time], mon, {"SONIA": (UK, 1)}) == []
    late = daily_row("SONIA", [DailyObservation("SONIA", date(2025, 12, 17), 3.97, "boe", T)], "bp")
    (alert,) = daily_alerts([late], mon, {"SONIA": (UK, 1)})
    assert alert.kind == AlertKind.NOT_PUBLISHED and "2025-12-18" in alert.message
    # After Christmas: 29 Dec is a Monday; 25 and 26 Dec are UK holidays, so the 24th is due.
    xmas = daily_row(
        "SONIA", [DailyObservation("SONIA", date(2025, 12, 24), 3.9, "boe", T + 10 * DAY_NS)], "bp"
    )
    assert daily_alerts([xmas], date(2025, 12, 29), {"SONIA": (UK, 1)}) == []
    none = daily_row("UST2Y", [], "bp")
    assert daily_alerts([none], mon, {"UST2Y": (WEEKDAYS, 1)})[0].kind == AlertKind.NO_DATA
