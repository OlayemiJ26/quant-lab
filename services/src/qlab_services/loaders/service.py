"""The daily loader service: every hour, polls FRED, the ECB, the Bank of England, US
Treasury, the New York Fed and TreasuryDirect FedInvest, and sends new or revised values:
daily series to md.daily.v1 and Treasury prices to md.bond.v1."""

from __future__ import annotations

import http.cookiejar
import logging
import os
import signal
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta

from qcore.data import BondPrice, CompanyFact, DailyObservation
from qcore.data.calendars import US_GOVT
from qlab_runtime import HealthServer, HealthState, configure_logging
from qlab_services.bus.kafka import RecordConsumer, RecordProducer
from qlab_services.bus.topics import BONDS, DAILY, FACTS, ensure_topics
from qlab_services.loaders import credit_equity_sources as ce
from qlab_services.loaders import rates_sources as rs
from qlab_services.loaders import sources
from qlab_services.loaders.tracker import ChangeTracker

log = logging.getLogger("loaders")

LOOKBACK_DAYS = 10
POLL_S = 3600
HTTP_TIMEOUT_S = 90  # the Bank of England can take over 30 s to answer
BOND_DAYS = 5  # FedInvest business days fetched each run (one request set per day)


def fetch(req: sources.Request) -> str:
    with urllib.request.urlopen(
        urllib.request.Request(req.url, headers=req.headers), timeout=HTTP_TIMEOUT_S
    ) as resp:
        return str(resp.read().decode())


class HttpSession:
    """urllib with a cookie jar, for sources that need a session (FedInvest)."""

    def __init__(self, timeout_s: float = HTTP_TIMEOUT_S) -> None:
        jar = http.cookiejar.CookieJar()
        self._open = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar)).open
        self._timeout = timeout_s

    def get(self, url: str, headers: dict[str, str] | None = None) -> bytes:
        req = urllib.request.Request(url, headers=headers or {})
        with self._open(req, timeout=self._timeout) as resp:
            return bytes(resp.read())

    def post(self, url: str, data: dict[str, str], headers: dict[str, str] | None = None) -> bytes:
        body = urllib.parse.urlencode(data).encode()
        req = urllib.request.Request(url, data=body, headers=headers or {})
        with self._open(req, timeout=self._timeout) as resp:
            return bytes(resp.read())


def load_rates_once(
    session: rs.Session,
    now: datetime,
    lookback_days: int = LOOKBACK_DAYS,
    bond_days: int = BOND_DAYS,
) -> tuple[list[DailyObservation], list[BondPrice], dict[str, str]]:
    """Fetch the Phase 2 rates sources. One failing source never stops the others."""
    end = now.date()
    start = end - timedelta(days=lookback_days)
    loaded_ns = int(now.timestamp() * 1e9)
    daily: list[DailyObservation] = []
    bonds: list[BondPrice] = []
    errors: dict[str, str] = {}

    def attempt(name: str, call: Callable[[], None]) -> None:
        try:
            call()
        except Exception as err:
            errors[name] = f"{type(err).__name__}: {err}"
            log.warning("%s failed: %s", name, err)

    def treasury() -> None:
        for yyyymm in rs.months_between(start, end):
            body = session.get(rs.url(rs.TREASURY_XML, yyyymm=yyyymm), rs.UA)
            daily.extend(o for o in rs.parse_treasury_par(body, loaded_ns) if o.obs_date >= start)

    def ecb() -> None:
        for template in (rs.ECB_SVENSSON, rs.ECB_ZERO, rs.ECB_ESTR):
            daily.extend(
                rs.parse_ecb_curve(
                    session.get(rs.url(template, start=start, end=end), rs.UA), loaded_ns
                )
            )

    def nyfed() -> None:
        body = session.get(rs.url(rs.NYFED_SOFR, start=start, end=end), rs.UA)
        daily.extend(rs.parse_nyfed_sofr(body, loaded_ns))

    def boe() -> None:
        rows = rs.parse_boe_zip(session.get(rs.BOE_LATEST, rs.UA), loaded_ns)
        daily.extend(o for o in rows if o.obs_date >= start)

    def fedinvest() -> None:
        for day in recent_business_days(end, bond_days):
            try:
                body = rs.fedinvest_csv(session, day)
            except rs.NoPricesError:
                continue  # today before FedInvest posts, or a day it did not price
            bonds.extend(rs.parse_fedinvest(body, day, loaded_ns))

    for name, call in (
        ("treasury", treasury),
        ("ecb:curves", ecb),
        ("nyfed", nyfed),
        ("boe:curves", boe),
        ("fedinvest", fedinvest),
    ):
        attempt(name, call)
    return daily, bonds, errors


def recent_business_days(end: date, n: int) -> list[date]:
    """The last ``n`` US bond-market business days up to ``end``, oldest first."""
    day = end if US_GOVT.is_business_day(end) else US_GOVT.add_business_days(end, -1)
    out = [day]
    while len(out) < n:
        out.append(US_GOVT.add_business_days(out[-1], -1))
    return sorted(out)


def load_once(
    fetcher: Callable[[sources.Request], str], fred_key: str | None, now: datetime
) -> tuple[list[DailyObservation], dict[str, str]]:
    """Fetch every source for the last LOOKBACK_DAYS. Returns observations and errors."""
    end = now.date()
    start = end - timedelta(days=LOOKBACK_DAYS)
    loaded_ns = int(now.timestamp() * 1e9)
    out: list[DailyObservation] = []
    errors: dict[str, str] = {}

    def attempt(name: str, call: Callable[[], list[DailyObservation]]) -> None:
        try:
            out.extend(call())
        except Exception as err:  # one bad source must not stop the others
            errors[name] = f"{type(err).__name__}: {err}"
            log.warning("%s failed: %s", name, err)

    def fred(series: str, key: str) -> Callable[[], list[DailyObservation]]:
        return lambda: sources.parse_fred(
            fetcher(sources.fred_request(series, key, start, end)), series, loaded_ns
        )

    if fred_key:
        for fred_series in sources.FRED_SERIES:
            attempt(f"fred:{fred_series}", fred(fred_series, fred_key))
    else:
        errors["fred"] = "FRED_API_KEY not set"
    attempt("ecb", lambda: sources.parse_ecb(fetcher(sources.ecb_request(start, end)), loaded_ns))
    attempt("boe", lambda: sources.parse_boe(fetcher(sources.boe_request(start, end)), loaded_ns))
    return out, errors


def prime(tracker: ChangeTracker, bootstrap: str, registry: str, topic: str = DAILY.name) -> int:
    """Read a topic from the start so values already sent are not sent again."""
    consumer = RecordConsumer(
        bootstrap, registry, group=f"loaders-prime-{time.time_ns()}", topic=topic
    )
    seen, idle = 0, 0
    while idle < 5:  # five empty polls in a row: caught up
        polled = consumer.poll(1.0)
        if polled is None:
            idle += 1
            continue
        idle = 0
        record, _ = polled
        if isinstance(record, DailyObservation | BondPrice | CompanyFact):
            tracker.remember(record)
            seen += 1
    consumer.close()
    return seen


def rows_by_source(
    observations: Iterable[DailyObservation | BondPrice | CompanyFact],
) -> dict[str, int]:
    """For the Data and ops loaders table."""
    out: dict[str, int] = {}
    for o in observations:
        out[o.source] = out.get(o.source, 0) + 1
    return out


HQM_EVERY_S = 6 * 3600  # monthly data: a few checks a day find a new month within hours
FRENCH_EVERY_S = 24 * 3600
EDGAR_EVERY_S = 6 * 3600


def edgar_headers() -> dict[str, str]:
    """SEC asks automated clients to say who they are (name and contact). The operator sets
    EDGAR_USER_AGENT in .env; without it a generic name is sent."""
    return {"User-Agent": os.environ.get("EDGAR_USER_AGENT", "quant-lab research loader")}


def load_credit_equity_once(
    session: rs.Session, now: datetime, last_run: dict[str, float]
) -> tuple[list[DailyObservation], list[CompanyFact], dict[str, str]]:
    """Fetch the Phase 3 sources that are due: Treasury HQM, Ken French, SEC EDGAR."""
    loaded_ns = int(now.timestamp() * 1e9)
    t = now.timestamp()
    daily: list[DailyObservation] = []
    facts: list[CompanyFact] = []
    errors: dict[str, str] = {}

    def due(name: str, every: float) -> bool:
        return t - last_run.get(name, 0.0) >= every

    def run(name: str, every: float, call: Callable[[], None]) -> None:
        if not due(name, every):
            return
        try:
            call()
            last_run[name] = t
        except Exception as err:
            errors[name] = f"{type(err).__name__}: {err}"
            log.warning("%s failed: %s", name, err)

    def hqm() -> None:
        yy0 = 24 + (now.year - 2024) // 5 * 5
        url = ce.HQM_SPOT.format(yy0=yy0 % 100, yy1=(yy0 + 4) % 100)
        daily.extend(ce.parse_hqm(session.get(url, rs.UA), loaded_ns))

    def french() -> None:
        since = now.date() - timedelta(days=120)
        for url in (ce.FRENCH_5F, ce.FRENCH_MOM):
            daily.extend(ce.parse_french(session.get(url, rs.UA), since, loaded_ns))

    def edgar() -> None:
        since = now.date().replace(year=now.year - 2)
        for ticker, cik in ce.COMPANIES.items():
            body = session.get(ce.EDGAR_FACTS.format(cik=cik), edgar_headers())
            facts.extend(ce.parse_companyfacts(body, ticker, since, loaded_ns))
            time.sleep(0.2)  # well under SEC's 10 requests a second

    run("treasury:hqm", HQM_EVERY_S, hqm)
    run("kenfrench", FRENCH_EVERY_S, french)
    run("edgar", EDGAR_EVERY_S, edgar)
    return daily, facts, errors


def main() -> None:
    configure_logging("loaders", os.environ.get("LOG_LEVEL", "INFO"))
    health = HealthState(service="loaders")
    HealthServer(health, port=int(os.environ.get("HEALTH_PORT", "8000"))).start()
    bootstrap = os.environ.get("KAFKA_BOOTSTRAP", "redpanda:9092")
    registry = os.environ.get("SCHEMA_REGISTRY_URL", "http://redpanda:8081")
    ensure_topics(bootstrap)
    producer = RecordProducer(bootstrap, registry)
    tracker = ChangeTracker()
    known = (
        prime(tracker, bootstrap, registry)
        + prime(tracker, bootstrap, registry, BONDS.name)
        + prime(tracker, bootstrap, registry, FACTS.name)
    )
    log.info("primed with %d known values", known)
    session = HttpSession()
    phase3_runs: dict[str, float] = {}

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        now = datetime.now(UTC)
        observations, errors = load_once(fetch, os.environ.get("FRED_API_KEY"), now)
        rates, bonds, rate_errors = load_rates_once(session, now)
        credit, facts, credit_errors = load_credit_equity_once(session, now, phase3_runs)
        observations += rates + credit
        errors |= rate_errors | credit_errors
        new = tracker.changed(observations)
        new_bonds = tracker.changed(bonds)
        new_facts = tracker.changed(facts)
        for fact in new_facts:
            producer.send(FACTS.name, fact)
        for obs in new:
            producer.send(DAILY.name, obs)
        for bond in new_bonds:
            producer.send(BONDS.name, bond)
        producer.flush()
        log.info(
            "loaded %d rows and %d bond prices, sent %d and %d new or revised",
            len(observations),
            len(bonds),
            len(new),
            len(new_bonds),
        )
        run_ns = time.time_ns()
        health.set(
            "ok" if not errors else "degraded",
            sent=len(new),
            errors=errors,
            last_run_ns=run_ns,
            next_run_ns=run_ns + POLL_S * 1_000_000_000,
            rows_by_source=rows_by_source([*observations, *bonds, *facts]),
            new_by_source=rows_by_source([*new, *new_bonds, *new_facts]),
            first_prints=tracker.first_prints,
            revisions=tracker.revisions,
        )
        stop.wait(POLL_S)
