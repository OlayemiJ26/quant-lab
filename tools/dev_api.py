"""Run the API on made-up data, to work on the dashboard without the stack.

    uv run python tools/dev_api.py      # then, in web/: API_URL=http://localhost:8000 npm run dev
    uv run python tools/dev_api.py --archive data/archive   # Rates and FX from real history

With --archive, the Rates and FX pages read real curves and bond prices from a Parquet
archive written by the history backfill (qlab_services.loaders.history); crypto stays
made up. Without it those pages say rates data is not configured.

Prices are random walks and the ops figures are invented. Every snapshot carries
"synthetic": true and the dashboard shows a banner saying so. Never use this for results.
"""

from __future__ import annotations

import math
import random
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import uvicorn

from qcore.data import Bar, BarInterval, DailyObservation, Quote, Venue
from qlab_services.api.app import ApiDeps, create_app
from qlab_services.api.overview import DEFAULT_PAIRS, OverviewConfig
from qlab_services.api.store import MemoryStore

S = 10**9
MIN = 60 * S
START = {
    "BTCUSDT": 90_000.0,
    "ETHUSDT": 3_000.0,
    "SOLUSDT": 180.0,
    "XRPUSDT": 2.0,
    "BNBUSDT": 650.0,
    "ADAUSDT": 0.8,
    "DOGEUSDT": 0.3,
    "AVAXUSDT": 35.0,
    "LINKUSDT": 20.0,
    "LTCUSDT": 100.0,
}


def bars(now_ns: int, days: int = 31) -> list[Bar]:
    rng = random.Random(7)
    first = now_ns - now_ns % MIN - days * 1440 * MIN
    out = []
    for sym in DEFAULT_PAIRS:
        price = START[sym]
        for i in range(days * 1440):
            shock = rng.gauss(0, 0.0009) + (
                0.004 if sym == "SOLUSDT" and i > days * 1440 - 40 else 0
            )
            new = price * math.exp(shock)
            hi, lo = max(price, new) * 1.0002, min(price, new) * 0.9998
            vol = rng.uniform(0.5, 2.0) * 1e6 / START[sym]
            out.append(
                Bar(
                    Venue.BINANCE,
                    sym,
                    BarInterval.M1,
                    first + i * MIN,
                    price,
                    hi,
                    lo,
                    new,
                    vol,
                    vol * (price + new) / 2,
                    rng.randint(50, 500),
                )
            )
            price = new
    return out


def daily(now_ns: int) -> list[DailyObservation]:
    rng = random.Random(11)
    base = {
        "UST2Y": ("fred", 3.9),
        "UST10Y": ("fred", 4.2),
        "UST30Y": ("fred", 4.6),
        "SOFR": ("fred", 3.65),
        "SONIA": ("boe", 3.97),
        "EURUSD.ECB": ("ecb", 1.07),
        "EURGBP.ECB": ("ecb", 0.84),
        "EURJPY.ECB": ("ecb", 173.0),
        "EURCHF.ECB": ("ecb", 0.93),
    }
    today = datetime.fromtimestamp(now_ns / S, UTC).date()
    out = []
    for series, (source, v) in base.items():
        for back in range(14, 0, -1):
            day = today - timedelta(days=back)
            if day.weekday() >= 5:
                continue
            v *= math.exp(rng.gauss(0, 0.002))
            # ECB publishes the same afternoon; FRED and the BoE the next day.
            published = datetime(day.year, day.month, day.day, 15, tzinfo=UTC) + timedelta(
                days=0 if source == "ecb" else 1
            )
            out.append(
                DailyObservation(series, day, round(v, 4), source, int(published.timestamp()) * S)
            )
    return out


def ops() -> dict[str, object]:
    now = time.time_ns()
    feed = {
        "connected": True,
        "msgs_per_s": 840,
        "last_message_ns": now - 120_000_000,
        "reconnects": 1,
    }
    return {
        "synthetic": True,
        "services": {
            "ingest": {
                "status": "ok",
                "details": {
                    "delivered": 1_200_000,
                    "binance": feed,
                    "coinbase": {**feed, "msgs_per_s": 27, "reconnects": 0},
                },
            },
            "bar-builder": {"status": "ok", "details": {"bars_sent": 86_400}},
            "kdb-handler": {"status": "ok", "details": {"rows_sent": 1_150_000}},
            "archiver": {
                "status": "ok",
                "details": {"files_written": 168, "rows_written": 980_000},
            },
            "loaders": {
                "status": "degraded",
                "details": {
                    "last_run_ns": now - 1_200 * S,
                    "next_run_ns": now + 2_400 * S,
                    "rows_by_source": {"ecb": 24, "boe": 5},
                    "errors": {"fred": "FRED_API_KEY not set"},
                },
            },
        },
        "consumer_lag": {
            "kdb-handler": {"topics": {"md.trades.v1": 12, "md.quotes.v1": 9}},
            "bar-builder": {"topics": {"md.trades.v1": 4}},
            "archiver": {"topics": {"md.trades.v1": 1_880, "md.quotes.v1": 1_214}},
        },
        "kdb": {
            "rows": {"trade": 1_150_000, "quote": 900_000, "bar1m": 14_400},
            "memHeap": 2_900_000_000,
            "memCap": 16 * 1024**3,
            "latency": {"count": 10_000, "p50": 95_000_000, "p95": 184_000_000, "p99": 260_000_000},
        },
        "storage": {"bytes": 1_547_298_580, "files": 912},
    }


class TickingStore(MemoryStore):
    """Quotes that move a little on every request, around each pair's latest bar close."""

    def __init__(self, bars: list[Bar], daily: list[DailyObservation]):
        super().__init__(bars, daily)
        self._mid = {}
        for b in bars:
            self._mid[b.symbol] = b.close
        self._rng = random.Random(3)
        self._uid = 0

    def latest_quotes(self, venue: Venue, symbols: Sequence[str]) -> list[Quote]:
        now = time.time_ns()
        out = []
        for sym in symbols:
            if sym not in self._mid:
                continue
            if self._rng.random() < 0.7:  # not every pair ticks on every poll
                self._mid[sym] *= math.exp(self._rng.gauss(0, 0.0004))
            mid, half = self._mid[sym], self._mid[sym] * 0.00005
            self._uid += 1
            out.append(Quote(venue, sym, self._uid, mid - half, 1.0, mid + half, 1.0, now, now))
        return out


if __name__ == "__main__":
    now = time.time_ns()
    store = TickingStore(bars(now), daily(now))
    import argparse

    from qlab_services.api.archive import local_archive_store
    from qlab_services.api.rates import RatesService

    p = argparse.ArgumentParser()
    p.add_argument("--archive", help="Parquet archive folder with daily/ and bonds/")
    p.add_argument("--port", type=int, default=8000)
    a = p.parse_args()
    rates = None
    facts = None
    if a.archive:
        import pyarrow.fs as pafs

        from qlab_services.api.archive import CachedFacts

        rates = RatesService(local_archive_store(a.archive))
        rates.warm(time.time_ns())
        facts = CachedFacts(pafs.LocalFileSystem(), str(Path(a.archive).resolve()))
    deps = ApiDeps(
        store=store, overview=OverviewConfig(), ops=ops, synthetic=True, rates=rates, facts=facts
    )
    uvicorn.run(create_app(deps), host="127.0.0.1", port=a.port)
