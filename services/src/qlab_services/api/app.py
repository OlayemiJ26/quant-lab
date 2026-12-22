"""The Quant Lab API.

    GET /health                       this service's own health
    GET /v1/snapshot[?as_of=...]      Markets overview at one moment, live or replay
    GET /v1/history/bars              1-second or 1-minute bars from kdb
    GET /v1/history/daily             daily series, every print or as known at a time
    GET /v1/history/trades/hourly     hourly bars computed from the Parquet trade archive
    GET /v1/ops                       Data and ops: health, lag, kdb memory, storage

Live mode uses the current time; replay mode takes ``as_of``. A replay must be at least
``REPLAY_MIN_AGE_S`` old so late rows can no longer arrive, which makes it repeatable, and
replay answers are cached.
"""

from __future__ import annotations

import os
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

import qcore
from qcore.data import BarInterval, Venue
from qcore.markets import Alert, AlertKind
from qlab_services.api.overview import (
    OverviewConfig,
    build_overview,
    iso_ns,
    parse_as_of,
    parse_date,
)
from qlab_services.api.parquet import ParquetHistory
from qlab_services.api.store import MarketStore, StoreUnavailableError

REPLAY_MIN_AGE_S = 600
REPLAY_CACHE = 64
MAX_BARS = {BarInterval.S1: 6 * 3600, BarInterval.M1: 7 * 24 * 60}
INTERVALS = {"1s": BarInterval.S1, "1m": BarInterval.M1}


@dataclass
class ApiDeps:
    store: MarketStore
    overview: OverviewConfig = field(default_factory=OverviewConfig)
    history: ParquetHistory | None = None
    ops: Callable[[], dict[str, Any]] | None = None
    clock_ns: Callable[[], int] = time.time_ns
    # Set only by tools/dev_api.py: every snapshot then says its data is made up.
    synthetic: bool = False


def service_alerts(ops: dict[str, Any]) -> list[dict[str, Any]]:
    """Live only: a service that is down or degraded, or a feed that is disconnected."""
    out = []
    for name, h in (ops.get("services") or {}).items():
        status = h.get("status")
        if status not in ("ok", "stub"):
            out.append(
                Alert(
                    AlertKind.SERVICE,
                    "critical" if status != "degraded" else "warning",
                    name,
                    f"status {status}",
                )
            )
        for feed in ("binance", "coinbase"):
            d = (h.get("details") or {}).get(feed)
            if isinstance(d, dict) and d.get("connected") is False:
                out.append(
                    Alert(
                        AlertKind.SERVICE,
                        "warning",
                        f"{name}/{feed}",
                        f"feed disconnected, {d.get('reconnects', 0)} reconnects",
                    )
                )
    return [
        {"kind": a.kind.value, "severity": a.severity, "subject": a.subject, "message": a.message}
        for a in out
    ]


def create_app(deps: ApiDeps) -> FastAPI:
    app = FastAPI(title="Quant Lab API", version="0.2.0")
    started = time.time()
    replays: OrderedDict[int, dict[str, Any]] = OrderedDict()

    @app.exception_handler(StoreUnavailableError)
    def store_down(_: Request, err: StoreUnavailableError) -> JSONResponse:
        return JSONResponse({"detail": f"data store unavailable: {err}"}, status_code=503)

    def as_of_or_400(text: str) -> int:
        try:
            return parse_as_of(text)
        except ValueError as err:
            raise HTTPException(400, f"as_of: {err}") from err

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "service": "api",
            "status": "ok",
            "uptime_s": round(time.time() - started, 1),
            "details": {"qcore": qcore.__version__, "replay_cached": len(replays)},
        }

    @app.get("/version")
    def version() -> dict[str, str]:
        return {"api": app.version, "qcore": qcore.__version__}

    @app.get("/v1/snapshot")
    def snapshot(as_of: str | None = None) -> dict[str, Any]:
        now = deps.clock_ns()
        if as_of is None:
            body = build_overview(deps.store, deps.overview, now, "live")
            body["synthetic"] = deps.synthetic
            if deps.ops is not None:
                body["alerts"] += service_alerts(deps.ops())
            return body
        t = as_of_or_400(as_of)
        if t > now - REPLAY_MIN_AGE_S * 10**9:
            raise HTTPException(
                400,
                f"replay as_of must be at least {REPLAY_MIN_AGE_S // 60} "
                "minutes in the past; omit it for live",
            )
        if t not in replays:
            replays[t] = build_overview(deps.store, deps.overview, t, "replay")
            replays[t]["synthetic"] = deps.synthetic
            if len(replays) > REPLAY_CACHE:
                replays.popitem(last=False)
        replays.move_to_end(t)
        return replays[t]

    @app.get("/v1/live/quotes")
    def live_quotes() -> dict[str, Any]:
        """Best bid and offer now, for the overview's Live column. Live only: quotes are not
        part of a replay, whose prices come from closed bars."""
        now = deps.clock_ns()
        quotes = deps.store.latest_quotes(deps.overview.venue, deps.overview.pairs)
        return {
            "as_of_ns": now,
            "quotes": [
                {
                    "symbol": q.symbol,
                    "bid": q.bid_price,
                    "ask": q.ask_price,
                    "mid": q.mid,
                    "spread_bps": q.spread_bps,
                    "received_ns": q.ingest_ts_ns,
                    "age_ms": max(0, (now - q.ingest_ts_ns) // 1_000_000),
                }
                for q in quotes
            ],
        }

    @app.get("/v1/history/bars")
    def history_bars(
        symbol: str,
        start: str,
        end: str,
        venue: str = "binance",
        interval: str = Query("1m", pattern="^(1s|1m)$"),
    ) -> dict[str, Any]:
        iv = INTERVALS[interval]
        a, b = as_of_or_400(start), as_of_or_400(end)
        if b <= a:
            raise HTTPException(400, "end must be after start")
        if (b - a) // iv.value > MAX_BARS[iv]:
            raise HTTPException(400, f"at most {MAX_BARS[iv]} {interval} bars per request")
        try:
            v = Venue(venue)
        except ValueError as err:
            raise HTTPException(400, f"unknown venue {venue!r}") from err
        bars = deps.store.bars(v, [symbol.upper()], iv, a, b)
        return {
            "symbol": symbol.upper(),
            "venue": v.value,
            "interval": interval,
            "bars": [
                {
                    **{
                        k: getattr(x, k)
                        for k in (
                            "start_ns",
                            "open",
                            "high",
                            "low",
                            "close",
                            "volume",
                            "quote_volume",
                            "trade_count",
                        )
                    },
                    "vwap": x.vwap,
                }
                for x in bars
            ],
        }

    @app.get("/v1/history/daily")
    def history_daily(
        series: str, start: str, end: str, as_of: str | None = None
    ) -> dict[str, Any]:
        try:
            d0, d1 = parse_date(start), parse_date(end)
        except ValueError as err:
            raise HTTPException(400, str(err)) from err
        if d1 < d0 or d1 - d0 > timedelta(days=3660):
            raise HTTPException(400, "end must be on or after start, at most ten years")
        known_at = None if as_of is None else as_of_or_400(as_of)
        obs = deps.store.daily([series], d0, d1, known_at)
        return {
            "series": series,
            "as_of": None if known_at is None else iso_ns(known_at),
            "observations": [
                {
                    "obs_date": o.obs_date.isoformat(),
                    "value": o.value,
                    "source": o.source,
                    "published_ns": o.published_ts_ns,
                }
                for o in obs
            ],
        }

    @app.get("/v1/history/trades/hourly")
    def history_trades_hourly(
        symbol: str, start: str, end: str, venue: str = "binance"
    ) -> dict[str, Any]:
        if deps.history is None:
            raise HTTPException(503, "Parquet history is not configured")
        try:
            bars = deps.history.hourly(venue, symbol.upper(), parse_date(start), parse_date(end))
        except ValueError as err:
            raise HTTPException(400, str(err)) from err
        return {"symbol": symbol.upper(), "venue": venue, "bars": [asdict(b) for b in bars]}

    @app.get("/v1/ops")
    def ops() -> dict[str, Any]:
        if deps.ops is None:
            raise HTTPException(503, "ops collector is not configured")
        return deps.ops()

    return app


def app_from_env() -> FastAPI:
    """The app as run in Docker Compose, configured from the environment."""
    from qlab_services.api.ops import (
        Cached,
        consumer_lag,
        fetch_health,
        parse_health_urls,
        storage_used,
    )
    from qlab_services.api.store import KdbStore
    from qlab_services.archiver.service import s3_filesystem

    os.environ.setdefault("PYKX_UNLICENSED", "true")
    kdb = KdbStore(
        (os.environ.get("KDB_HOST", "kdb-rdb"), int(os.environ.get("KDB_PORT", "5010"))),
        (os.environ.get("KDB_HDB_HOST", "kdb-hdb"), int(os.environ.get("KDB_HDB_PORT", "5012"))),
    )
    s3, bucket = s3_filesystem()  # no bucket call until a request needs it
    pairs = [p.strip().upper() for p in os.environ.get("STREAM_PAIRS", "").split(",") if p]
    cfg = OverviewConfig(pairs=pairs) if pairs else OverviewConfig()
    urls = parse_health_urls(os.environ.get("QLAB_HEALTH_URLS", ""))
    bootstrap = os.environ.get("KAFKA_BOOTSTRAP", "redpanda:9092")
    storage = Cached(lambda: storage_used(s3, bucket), ttl_s=300)

    def kdb_stats() -> dict[str, Any]:
        try:
            return kdb.stats()
        except Exception as err:
            return {"error": str(err)}

    def collect() -> dict[str, Any]:
        return {
            "services": fetch_health(urls),
            "consumer_lag": consumer_lag(bootstrap),
            "kdb": kdb_stats(),
            "storage": storage(),
        }

    return create_app(
        ApiDeps(
            store=kdb,
            overview=cfg,
            history=ParquetHistory(s3, bucket),
            ops=Cached(collect, ttl_s=5),
        )
    )
