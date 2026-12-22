"""The Markets overview figures, computed from bars and daily observations.

Everything here is a pure function of its inputs and an as-of time, so a replay of the same
moment gives the same numbers. Nothing here reads a clock.

Definitions (shown on the page as tooltips):

* **Last price**: close of the latest 1-minute bar that had closed by as-of.
* **1h / 24h change**: last price over the close of the bar that closed at or before
  as-of minus 1 hour (or 24 hours), minus one.
* **1h z-score**: the latest 1-hour log return divided by the standard deviation of hourly log
  returns over the previous 30 days (hours that ended before the latest hour started). The
  mean is taken as zero, the usual choice for short-horizon returns. Needs 24 hourly returns.
* **24h volume**: sum of quote volume (USDT) of the 1-minute bars inside the last 24 hours.
* **Daily change**: latest value minus the previous date's value, both as known at as-of
  (revisions published after as-of are ignored). Rates in basis points, FX in percent.
"""

from __future__ import annotations

import bisect
import itertools
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from qcore.data.bars import Bar
from qcore.data.calendars import Calendar
from qcore.data.daily import DailyObservation

NS = 1_000_000_000
HOUR_NS = 3600 * NS
DAY_NS = 24 * HOUR_NS
MIN_HOURLY_RETURNS = 24


@dataclass(frozen=True, slots=True)
class CryptoRow:
    symbol: str
    last: float | None
    last_bar_end_ns: int | None
    change_1h: float | None
    change_24h: float | None
    zscore_1h: float | None
    volume_24h: float | None


def _close_at(ends: Sequence[int], closes: Sequence[float], t_ns: int) -> float | None:
    """Close of the latest bar ending at or before ``t_ns``."""
    i = bisect.bisect_right(ends, t_ns)
    return closes[i - 1] if i else None


def hourly_zscore(hourly_closes: Sequence[tuple[int, float]], as_of_ns: int) -> float | None:
    """z-score of the latest 1-hour return against the 30 days of hourly returns before it.

    ``hourly_closes`` is (hour end, close) pairs, any order. Only hours that ended by as-of
    count. Returns ``None`` when there are fewer than ``MIN_HOURLY_RETURNS`` past returns, or
    they have no spread.
    """
    known = sorted((t, c) for t, c in hourly_closes if t <= as_of_ns and c > 0)
    if len(known) < 2:
        return None
    rets = [
        (t1, math.log(c1 / c0))
        for (t0, c0), (t1, c1) in itertools.pairwise(known)
        if t1 - t0 == HOUR_NS  # a gap means the return spans more than an hour
    ]
    if not rets or rets[-1][0] != known[-1][0]:
        return None
    latest_end, latest = rets[-1]
    window_start = latest_end - HOUR_NS - 30 * DAY_NS
    past = [r for t, r in rets[:-1] if t > window_start]
    if len(past) < MIN_HOURLY_RETURNS:
        return None
    sd = math.sqrt(math.fsum(r * r for r in past) / len(past))
    return latest / sd if sd > 0 else None


def crypto_row(
    symbol: str,
    minute_bars: Iterable[Bar],
    hourly_closes: Sequence[tuple[int, float]],
    as_of_ns: int,
) -> CryptoRow:
    """One row of the crypto table from the symbol's 1-minute bars and hourly closes."""
    bars = sorted((b for b in minute_bars if b.end_ns <= as_of_ns), key=lambda b: b.end_ns)
    if not bars:
        return CryptoRow(
            symbol, None, None, None, None, hourly_zscore(hourly_closes, as_of_ns), None
        )
    ends = [b.end_ns for b in bars]
    closes = [b.close for b in bars]
    last = closes[-1]

    def change(back_ns: int) -> float | None:
        ref = _close_at(ends, closes, as_of_ns - back_ns)
        return None if ref is None else last / ref - 1.0

    day_start = as_of_ns - DAY_NS
    volume = math.fsum(b.quote_volume for b in bars if b.start_ns >= day_start)
    return CryptoRow(
        symbol=symbol,
        last=last,
        last_bar_end_ns=ends[-1],
        change_1h=change(HOUR_NS),
        change_24h=change(DAY_NS),
        zscore_1h=hourly_zscore(hourly_closes, as_of_ns),
        volume_24h=volume,
    )


def latest_known_by_date(
    observations: Iterable[DailyObservation], as_of_ns: int
) -> dict[str, list[DailyObservation]]:
    """Per series, one observation per date (the latest print known at as-of), newest first."""
    best: dict[tuple[str, date], DailyObservation] = {}
    for o in observations:
        if o.published_ts_ns > as_of_ns:
            continue
        key = (o.series_id, o.obs_date)
        held = best.get(key)
        if held is None or o.published_ts_ns > held.published_ts_ns:
            best[key] = o
    out: dict[str, list[DailyObservation]] = {}
    for o in best.values():
        out.setdefault(o.series_id, []).append(o)
    for series in out.values():
        series.sort(key=lambda o: o.obs_date, reverse=True)
    return out


@dataclass(frozen=True, slots=True)
class DailyRow:
    series_id: str
    obs_date: date | None
    value: float | None
    previous_date: date | None
    change: float | None  # bp for rates, percent for FX
    change_unit: str
    source: str | None
    published_ts_ns: int | None


def daily_row(series_id: str, newest_first: Sequence[DailyObservation], unit: str) -> DailyRow:
    """``unit`` is ``"bp"`` (values in percent, change x100) or ``"pct"`` (relative change)."""
    if unit not in ("bp", "pct"):
        raise ValueError("unit must be 'bp' or 'pct'")
    if not newest_first:
        return DailyRow(series_id, None, None, None, None, unit, None, None)
    latest = newest_first[0]
    prev = newest_first[1] if len(newest_first) > 1 else None
    change = None
    if prev is not None:
        change = (
            (latest.value - prev.value) * 100.0
            if unit == "bp"
            else ((latest.value / prev.value - 1.0) * 100.0 if prev.value else None)
        )
    return DailyRow(
        series_id,
        latest.obs_date,
        latest.value,
        None if prev is None else prev.obs_date,
        change,
        unit,
        latest.source,
        latest.published_ts_ns,
    )


class AlertKind(StrEnum):
    STALE_PRICE = "stale_price"
    NO_DATA = "no_data"
    LARGE_MOVE = "large_move"
    NOT_PUBLISHED = "not_published"
    SERVICE = "service"


@dataclass(frozen=True, slots=True)
class Alert:
    kind: AlertKind
    severity: str  # "info", "warning" or "critical"
    subject: str
    message: str


def price_alerts(
    rows: Iterable[CryptoRow],
    as_of_ns: int,
    stale_after_ns: int = 5 * 60 * NS,
    zscore_limit: float = 3.0,
) -> list[Alert]:
    alerts: list[Alert] = []
    for r in rows:
        if r.last_bar_end_ns is None:
            alerts.append(
                Alert(
                    AlertKind.NO_DATA,
                    "warning",
                    r.symbol,
                    "no closed 1-minute bar in the last 24 hours",
                )
            )
            continue
        age = as_of_ns - r.last_bar_end_ns
        if age > stale_after_ns:
            alerts.append(
                Alert(
                    AlertKind.STALE_PRICE,
                    "warning",
                    r.symbol,
                    f"last bar closed {age // (60 * NS)} min before as-of",
                )
            )
        if r.zscore_1h is not None and abs(r.zscore_1h) >= zscore_limit:
            direction = "up" if r.zscore_1h > 0 else "down"
            alerts.append(
                Alert(
                    AlertKind.LARGE_MOVE,
                    "info",
                    r.symbol,
                    f"1h move {direction}, z-score {r.zscore_1h:+.1f}",
                )
            )
    return alerts


def daily_alerts(
    rows: Iterable[DailyRow], as_of_date: date, calendars: dict[str, tuple[Calendar, int]]
) -> list[Alert]:
    """Flag series whose latest date is older than expected.

    ``calendars`` maps series id to (calendar, publication lag in business days): a value for
    business day D is expected by the end of D + lag. Series not in the map are not checked.
    """
    alerts: list[Alert] = []
    for r in rows:
        if r.series_id not in calendars:
            continue
        cal, lag = calendars[r.series_id]
        # The newest business day whose value must be out by as-of.
        expected = cal.add_business_days(as_of_date, -(lag + 1))
        if r.obs_date is None:
            alerts.append(Alert(AlertKind.NO_DATA, "warning", r.series_id, "no values loaded"))
        elif r.obs_date < expected:
            alerts.append(
                Alert(
                    AlertKind.NOT_PUBLISHED,
                    "info",
                    r.series_id,
                    f"latest value is for {r.obs_date}; expected {expected}",
                )
            )
    return alerts
