"""Builds the Markets overview snapshot from a store, at one as-of time."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from qcore.data import BarInterval, Venue
from qcore.data.calendars import TARGET, UK, WEEKDAYS, Calendar
from qcore.markets import (
    Alert,
    crypto_row,
    daily_alerts,
    daily_row,
    latest_known_by_date,
    price_alerts,
)
from qcore.markets.overview import DAY_NS, HOUR_NS
from qlab_services.api.store import MarketStore

MINUTE_NS = 60 * 10**9
DAILY_LOOKBACK_DAYS = 14
REFERENCE_SLACK_NS = 15 * MINUTE_NS

DEFAULT_PAIRS = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "XRPUSDT",
    "BNBUSDT",
    "ADAUSDT",
    "DOGEUSDT",
    "AVAXUSDT",
    "LINKUSDT",
    "LTCUSDT",
]
RATES = {
    "UST2Y": "US Treasury 2Y",
    "UST10Y": "US Treasury 10Y",
    "UST30Y": "US Treasury 30Y",
    "SOFR": "SOFR",
    "SONIA": "SONIA",
}
FX = {
    "EURUSD.ECB": "EUR/USD",
    "EURGBP.ECB": "EUR/GBP",
    "EURJPY.ECB": "EUR/JPY",
    "EURCHF.ECB": "EUR/CHF",
}
# (calendar, publication lag in business days). US series use weekdays only for now.
CALENDARS: dict[str, tuple[Calendar, int]] = {
    "UST2Y": (WEEKDAYS, 1),
    "UST10Y": (WEEKDAYS, 1),
    "UST30Y": (WEEKDAYS, 1),
    "SOFR": (WEEKDAYS, 1),
    "SONIA": (UK, 1),
    **{s: (TARGET, 0) for s in FX},
}


@dataclass(frozen=True)
class OverviewConfig:
    venue: Venue = Venue.BINANCE
    pairs: list[str] = field(default_factory=lambda: list(DEFAULT_PAIRS))
    rates: dict[str, str] = field(default_factory=lambda: dict(RATES))
    fx: dict[str, str] = field(default_factory=lambda: dict(FX))
    calendars: dict[str, tuple[Calendar, int]] = field(default_factory=lambda: dict(CALENDARS))


def iso_ns(ns: int) -> str:
    """UTC ISO 8601 with all nine digits, e.g. 2025-12-22T12:00:00.000000000Z."""
    secs, frac = divmod(ns, 10**9)
    return datetime.fromtimestamp(secs, UTC).strftime("%Y-%m-%dT%H:%M:%S") + f".{frac:09d}Z"


def _alert(a: Alert) -> dict[str, Any]:
    return {
        "kind": a.kind.value,
        "severity": a.severity,
        "subject": a.subject,
        "message": a.message,
    }


def build_overview(
    store: MarketStore, cfg: OverviewConfig, as_of_ns: int, mode: str
) -> dict[str, Any]:
    # Bars known at as-of are those whose minute had ended: start <= as_of - 1 minute.
    known_end = as_of_ns - MINUTE_NS + 1
    # Read a little more than 24 hours: the 24h reference is the last bar that closed at or
    # before as-of minus 24h, which starts up to a minute (or a short feed gap) earlier.
    minute = store.bars(
        cfg.venue, cfg.pairs, BarInterval.M1, as_of_ns - DAY_NS - REFERENCE_SLACK_NS, known_end
    )
    hourly = store.hourly_closes(cfg.venue, cfg.pairs, as_of_ns - 31 * DAY_NS - HOUR_NS, known_end)
    by_sym: dict[str, list[Any]] = {s: [] for s in cfg.pairs}
    for b in minute:
        by_sym.setdefault(b.symbol, []).append(b)
    crypto = [crypto_row(s, by_sym[s], hourly.get(s, []), as_of_ns) for s in cfg.pairs]

    as_of_date = datetime.fromtimestamp(as_of_ns // 10**9, UTC).date()
    obs = store.daily(
        list(cfg.rates) + list(cfg.fx),
        as_of_date - timedelta(days=DAILY_LOOKBACK_DAYS),
        as_of_date,
        as_of_ns,
    )
    known = latest_known_by_date(obs, as_of_ns)
    rates = [daily_row(s, known.get(s, []), "bp") for s in cfg.rates]
    fx = [daily_row(s, known.get(s, []), "pct") for s in cfg.fx]

    alerts = price_alerts(crypto, as_of_ns) + daily_alerts(rates + fx, as_of_date, cfg.calendars)

    def daily_json(rows: list[Any], labels: dict[str, str]) -> list[dict[str, Any]]:
        out = []
        for r in rows:
            d = asdict(r)
            d["label"] = labels[r.series_id]
            for k in ("obs_date", "previous_date"):
                d[k] = None if d[k] is None else d[k].isoformat()
            out.append(d)
        return out

    return {
        "as_of_ns": as_of_ns,
        "as_of": iso_ns(as_of_ns),
        "mode": mode,
        "venue": cfg.venue.value,
        "crypto": [asdict(r) for r in crypto],
        "rates": daily_json(rates, cfg.rates),
        "fx": daily_json(fx, cfg.fx),
        "fx_note": "ECB euro foreign exchange reference rates: for information only",
        "alerts": [_alert(a) for a in alerts],
    }


def parse_as_of(text: str) -> int:
    """ISO 8601 (``Z`` or an offset; naive means UTC) or integer nanoseconds."""
    if text.isdigit():
        return int(text)
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp()) * 10**9 + dt.microsecond * 1000


def parse_date(text: str) -> date:
    return date.fromisoformat(text)
