"""The API against an in-memory store: live and replay snapshots, history, errors."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from qcore.data import Bar, BarInterval, DailyObservation, Quote, Venue
from qlab_services.api.app import REPLAY_MIN_AGE_S, ApiDeps, create_app, service_alerts
from qlab_services.api.overview import OverviewConfig, iso_ns, parse_as_of
from qlab_services.api.store import MemoryStore, hourly_from_bars

S = 10**9
MIN, HOUR, DAY = 60 * S, 3600 * S, 86400 * S
T = 1_766_404_800 * S  # 2025-12-22 12:00 UTC, a Monday
NOW = T + 3 * HOUR  # the test clock: replays up to NOW - 10 min are allowed


def bar(sym: str, start: int, close: float, interval: BarInterval = BarInterval.M1) -> Bar:
    return Bar(Venue.BINANCE, sym, interval, start, close, close, close, close, 1.0, close, 1)


def market() -> MemoryStore:
    # BTC: a minute bar every 10 minutes for 31 days, price drifting up, then flat.
    bars = [bar("BTCUSDT", T - i * 10 * MIN, 100_000.0 - i) for i in range(1, 31 * 144)]
    bars.append(bar("BTCUSDT", T, 99_000.0))  # closes at T + 1 min
    daily = [
        DailyObservation("SOFR", date(2025, 12, 18), 3.66, "fred", T - 3 * DAY),
        DailyObservation("SOFR", date(2025, 12, 19), 3.64, "fred", T - 2 * DAY),
        DailyObservation("SOFR", date(2025, 12, 19), 3.62, "fred", T + HOUR),  # revised later
        DailyObservation("EURUSD.ECB", date(2025, 12, 19), 1.07, "ecb", T - 2 * DAY),
        DailyObservation("EURUSD.ECB", date(2025, 12, 18), 1.0, "ecb", T - 3 * DAY),
    ]
    return MemoryStore(bars, daily)


CFG = OverviewConfig(
    pairs=["BTCUSDT", "ETHUSDT"], rates={"SOFR": "SOFR"}, fx={"EURUSD.ECB": "EUR/USD"}
)


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(ApiDeps(store=market(), overview=CFG, clock_ns=lambda: NOW)))


def test_health_and_version(client: TestClient) -> None:
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/version").json()["qcore"] == "0.1.0"


def test_replay_snapshot_figures(client: TestClient) -> None:
    body = client.get("/v1/snapshot", params={"as_of": iso_ns(T + MIN)}).json()
    assert body["mode"] == "replay" and body["as_of"] == "2025-12-22T12:01:00.000000000Z"
    btc, eth = body["crypto"]
    assert btc["last"] == 99_000.0 and btc["last_bar_end_ns"] == T + MIN
    # 1h before as-of is T-59 min, when the bar starting at T-60 min (index 6) closed.
    assert btc["change_1h"] == pytest.approx(99_000 / 99_994 - 1)
    assert eth["last"] is None
    sofr = body["rates"][0]
    assert sofr["value"] == 3.64 and sofr["change"] == pytest.approx(-2.0)  # revision unseen
    eur = body["fx"][0]
    assert eur["change"] == pytest.approx(7.0) and eur["change_unit"] == "pct"
    kinds = {(a["subject"], a["kind"]) for a in body["alerts"]}
    assert ("ETHUSDT", "no_data") in kinds
    assert ("SOFR", "not_published") not in kinds  # Friday's SOFR is due Monday


def test_the_bar_still_open_at_as_of_is_not_used(client: TestClient) -> None:
    body = client.get("/v1/snapshot", params={"as_of": str(T + MIN - 1)}).json()
    assert body["crypto"][0]["last"] == 99_999.0  # the bar that ended at T - 9 min


def test_replay_is_repeatable(client: TestClient) -> None:
    a = client.get("/v1/snapshot", params={"as_of": iso_ns(T)}).json()
    b = client.get("/v1/snapshot", params={"as_of": iso_ns(T)}).json()
    fresh = TestClient(create_app(ApiDeps(store=market(), overview=CFG, clock_ns=lambda: NOW)))
    assert a == b == fresh.get("/v1/snapshot", params={"as_of": iso_ns(T)}).json()


def test_replay_too_recent_and_bad_times_are_refused(client: TestClient) -> None:
    recent = iso_ns(NOW - (REPLAY_MIN_AGE_S - 1) * S)
    assert client.get("/v1/snapshot", params={"as_of": recent}).status_code == 400
    assert client.get("/v1/snapshot", params={"as_of": "yesterday"}).status_code == 400


def test_live_snapshot_uses_the_clock_and_service_alerts() -> None:
    ops = {
        "services": {
            "ingest": {
                "status": "degraded",
                "details": {
                    "binance": {"connected": False, "reconnects": 3},
                    "coinbase": {"connected": True},
                },
            }
        }
    }
    c = TestClient(
        create_app(ApiDeps(store=market(), overview=CFG, clock_ns=lambda: NOW, ops=lambda: ops))
    )
    body = c.get("/v1/snapshot").json()
    assert body["mode"] == "live" and body["as_of_ns"] == NOW
    subjects = {a["subject"] for a in body["alerts"] if a["kind"] == "service"}
    assert subjects == {"ingest", "ingest/binance"}
    assert c.get("/v1/ops").json() == ops


def test_history_bars_and_limits(client: TestClient) -> None:
    body = client.get(
        "/v1/history/bars",
        params={"symbol": "btcusdt", "start": iso_ns(T - HOUR), "end": iso_ns(T + MIN)},
    ).json()
    assert [b["start_ns"] for b in body["bars"]] == [
        T - 60 * MIN + 10 * MIN * i for i in range(6)
    ] + [T]
    too_long = {"symbol": "BTCUSDT", "start": iso_ns(T - 8 * DAY), "end": iso_ns(T)}
    assert client.get("/v1/history/bars", params=too_long).status_code == 400
    bad = {"symbol": "BTCUSDT", "start": iso_ns(T), "end": iso_ns(T + MIN), "venue": "ftx"}
    assert client.get("/v1/history/bars", params=bad).status_code == 400
    assert (
        client.get(
            "/v1/history/bars", params={**bad, "venue": "binance", "interval": "5m"}
        ).status_code
        == 422
    )


def test_history_daily_all_prints_or_as_known(client: TestClient) -> None:
    q = {"series": "SOFR", "start": "2025-12-01", "end": "2025-12-31"}
    every = client.get("/v1/history/daily", params=q).json()["observations"]
    assert [o["value"] for o in every] == [3.66, 3.64, 3.62]
    known = client.get("/v1/history/daily", params={**q, "as_of": iso_ns(T)}).json()
    assert [o["value"] for o in known["observations"]] == [3.66, 3.64]


def test_unconfigured_parts_say_so(client: TestClient) -> None:
    hourly = {"symbol": "BTCUSDT", "start": "2025-12-01", "end": "2025-12-01"}
    assert client.get("/v1/history/trades/hourly", params=hourly).status_code == 503
    assert client.get("/v1/ops").status_code == 503


def test_hourly_closes_take_the_hours_last_bar() -> None:
    bars = [
        bar("BTCUSDT", T + 59 * MIN, 2.0),
        bar("BTCUSDT", T, 1.0),
        bar("BTCUSDT", T + HOUR, 3.0),
    ]
    assert hourly_from_bars(bars) == {"BTCUSDT": [(T + HOUR, 2.0), (T + 2 * HOUR, 3.0)]}


def test_parse_as_of() -> None:
    assert parse_as_of("2025-12-22T12:00:00Z") == T
    assert parse_as_of("2025-12-22T13:00:00+01:00") == T
    assert parse_as_of("2025-12-22T12:00:00") == T
    assert parse_as_of(str(T)) == T


def test_service_alerts_ignore_healthy_services() -> None:
    assert service_alerts({"services": {"archiver": {"status": "ok"}}}) == []
    (a,) = service_alerts({"services": {"archiver": {"status": "unreachable"}}})
    assert a["severity"] == "critical"


def test_store_down_is_503() -> None:
    from qlab_services.api.store import StoreUnavailableError

    class Down(MemoryStore):
        def bars(self, *a: object, **k: object) -> list[Bar]:
            raise StoreUnavailableError("kdb rdb at kdb-rdb:5010: connection refused")

    c = TestClient(create_app(ApiDeps(store=Down(), overview=CFG, clock_ns=lambda: NOW)))
    resp = c.get("/v1/snapshot")
    assert resp.status_code == 503 and "connection refused" in resp.json()["detail"]


def test_changes_work_when_as_of_is_not_on_a_whole_minute() -> None:
    # Bars every minute for 25 hours; as-of 32.5 s past a minute, as in live mode.
    bars = [bar("BTCUSDT", T - i * MIN, 100.0 + i) for i in range(1, 25 * 60)]
    c = TestClient(
        create_app(
            ApiDeps(store=MemoryStore(bars), overview=CFG, clock_ns=lambda: T + 32_500_000_000)
        )
    )
    btc = c.get("/v1/snapshot").json()["crypto"][0]
    assert btc["last"] == 101.0  # the bar that started at T - 1 min
    # 24h before as-of, the latest closed bar started at T - 24h - 1 min: close 100 + 1441.
    assert btc["change_24h"] == pytest.approx(101.0 / 1541.0 - 1)
    assert btc["change_1h"] == pytest.approx(101.0 / 161.0 - 1)
    # Volume still counts only bars that started within the last 24 hours.
    assert btc["volume_24h"] == pytest.approx(sum(100.0 + i for i in range(1, 1440)))


def test_live_quotes_give_mid_spread_and_age() -> None:
    def quote(sym: str, uid: int, bid: float, ask: float, at: int) -> Quote:
        return Quote(Venue.BINANCE, sym, uid, bid, 1.0, ask, 2.0, at - 5_000_000, at)

    store = MemoryStore(
        quotes=[
            quote("BTCUSDT", 1, 99.0, 101.0, NOW - 2 * S),
            quote("BTCUSDT", 2, 100.0, 100.2, NOW - 300_000_000),
            quote("SOLUSDT", 7, 9.0, 9.1, NOW - S),
        ]
    )
    c = TestClient(create_app(ApiDeps(store=store, overview=CFG, clock_ns=lambda: NOW)))
    body = c.get("/v1/live/quotes").json()
    (btc,) = body["quotes"]  # SOL is not in this config's pairs; ETH has no quote
    assert (btc["bid"], btc["ask"], btc["age_ms"]) == (100.0, 100.2, 300)
    assert btc["mid"] == pytest.approx(100.1)
    assert btc["spread_bps"] == pytest.approx(0.2 / 100.1 * 1e4)


def test_quote_rows_with_no_exchange_time() -> None:
    """Binance's best bid/offer has no exchange time: a null that may arrive either way."""
    from qlab_services.api.store import quote_from_row
    from qlab_services.kdb_handler.columns import Q_EPOCH_OFFSET_NS, Q_NULL

    row = {
        "sym": "BTCUSDT",
        "updateId": 7,
        "bid": 49728.98,
        "bidSize": 1.5,
        "ask": 49728.99,
        "askSize": 2.0,
        "time": NOW - Q_EPOCH_OFFSET_NS,
    }
    for null in (0, None, Q_NULL):  # 0: what the kdb query sends for a missing time
        q = quote_from_row(Venue.BINANCE, {**row, "exchTime": null})
        assert q.exchange_ts_ns is None and q.ingest_ts_ns == NOW
    with_time = quote_from_row(Venue.BINANCE, {**row, "exchTime": NOW - Q_EPOCH_OFFSET_NS - S})
    assert with_time.exchange_ts_ns == NOW - S


def test_kdb_store_sends_one_request_at_a_time_per_connection() -> None:
    """Overlapping requests on one kdb connection break it, so calls must not overlap."""
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    from qlab_services.api.store import KdbStore

    class FakeConn:
        def __init__(self) -> None:
            self.busy, self.overlaps, self.calls = threading.Lock(), 0, 0

        def __call__(self, *_: object) -> int:
            if not self.busy.acquire(blocking=False):
                self.overlaps += 1
                return 0
            time.sleep(0.002)
            self.calls += 1
            self.busy.release()
            return 1

    conn = FakeConn()

    class Store(KdbStore):
        def _connect(self, host: str, port: int) -> FakeConn:
            return conn

    store = Store(("rdb", 1), ("hdb", 2))
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: store._call("rdb", "f"), range(40)))
    assert (conn.overlaps, conn.calls) == (0, 40)
