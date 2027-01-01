"""Where the API reads market data from.

``MarketStore`` is what the snapshot and history endpoints need. ``KdbStore`` reads today's
rows from the RDB and earlier days from the HDB; ``MemoryStore`` holds records in lists (tests,
and the static replay copy for the Vercel build).

Time ranges are half-open, ``[start_ns, end_ns)``, on bar *start* time. A bar is known at
as-of once its window has closed, so callers ask for starts below ``as_of - interval + 1``.
"""

from __future__ import annotations

import contextlib
import logging
import math
import threading
from collections.abc import Iterable, Sequence
from datetime import date, timedelta
from typing import Any, Protocol

from qcore.data import (
    Bar,
    BarInterval,
    BondPrice,
    DailyObservation,
    InvalidRecordError,
    Quote,
    SecurityType,
    Venue,
)
from qlab_services.kdb_handler.columns import Q_EPOCH_OFFSET_NS, Q_NULL

log = logging.getLogger(__name__)

HOUR_NS = 3600 * 10**9
Q_EPOCH = date(2000, 1, 1)
TABLE = {BarInterval.S1: "bar1s", BarInterval.M1: "bar1m"}


class MarketStore(Protocol):
    def bars(
        self,
        venue: Venue,
        symbols: Sequence[str],
        interval: BarInterval,
        start_ns: int,
        end_ns: int,
    ) -> list[Bar]: ...

    def hourly_closes(
        self, venue: Venue, symbols: Sequence[str], start_ns: int, end_ns: int
    ) -> dict[str, list[tuple[int, float]]]:
        """Per symbol, (hour end, close of the hour's last 1-minute bar) for bars in range."""
        ...

    def daily(
        self, series: Sequence[str] | None, start: date, end: date, known_at_ns: int | None
    ) -> list[DailyObservation]:
        """Every print for obs dates in ``[start, end]``, published at or before
        ``known_at_ns`` when given."""
        ...

    def latest_quotes(self, venue: Venue, symbols: Sequence[str]) -> list[Quote]:
        """The most recent quote received for each symbol: live mode only, never replayed."""
        ...

    def bonds(self, start: date, end: date, known_at_ns: int | None) -> list[BondPrice]:
        """Every Treasury price for obs dates in ``[start, end]``, published at or before
        ``known_at_ns`` when given."""
        ...


def hourly_from_bars(bars: Iterable[Bar]) -> dict[str, list[tuple[int, float]]]:
    """The same aggregation the kdb query does, for stores without one."""
    last: dict[tuple[str, int], Bar] = {}
    for b in bars:
        key = (b.symbol, b.start_ns - b.start_ns % HOUR_NS)
        held = last.get(key)
        if held is None or b.start_ns > held.start_ns:
            last[key] = b
    out: dict[str, list[tuple[int, float]]] = {}
    for (sym, hour), b in sorted(last.items()):
        out.setdefault(sym, []).append((hour + HOUR_NS, b.close))
    return out


class MemoryStore:
    def __init__(
        self,
        bars: Iterable[Bar] = (),
        daily: Iterable[DailyObservation] = (),
        quotes: Iterable[Quote] = (),
        bonds: Iterable[BondPrice] = (),
    ):
        # Keyed like the kdb tables, so a repeated record replaces itself.
        self._bars = {(b.venue, b.symbol, b.interval, b.start_ns): b for b in bars}
        self._daily = {(d.series_id, d.obs_date, d.published_ts_ns): d for d in daily}
        self._quotes: dict[tuple[Venue, str], Quote] = {}
        self._bonds = {(b.cusip, b.obs_date, b.published_ts_ns): b for b in bonds}
        for q in quotes:  # the last one received wins, as in the RDB's latestQuote
            self._quotes[(q.venue, q.symbol)] = q

    def latest_quotes(self, venue: Venue, symbols: Sequence[str]) -> list[Quote]:
        return [self._quotes[(venue, s)] for s in symbols if (venue, s) in self._quotes]

    def bars(
        self,
        venue: Venue,
        symbols: Sequence[str],
        interval: BarInterval,
        start_ns: int,
        end_ns: int,
    ) -> list[Bar]:
        wanted = set(symbols)
        return sorted(
            (
                b
                for (v, s, i, t), b in self._bars.items()
                if v == venue and s in wanted and i == interval and start_ns <= t < end_ns
            ),
            key=lambda b: (b.symbol, b.start_ns),
        )

    def hourly_closes(
        self, venue: Venue, symbols: Sequence[str], start_ns: int, end_ns: int
    ) -> dict[str, list[tuple[int, float]]]:
        return hourly_from_bars(self.bars(venue, symbols, BarInterval.M1, start_ns, end_ns))

    def daily(
        self, series: Sequence[str] | None, start: date, end: date, known_at_ns: int | None
    ) -> list[DailyObservation]:
        wanted = None if series is None else set(series)
        return sorted(
            (
                d
                for d in self._daily.values()
                if (wanted is None or d.series_id in wanted)
                and start <= d.obs_date <= end
                and (known_at_ns is None or d.published_ts_ns <= known_at_ns)
            ),
            key=lambda d: (d.series_id, d.obs_date, d.published_ts_ns),
        )

    def bonds(self, start: date, end: date, known_at_ns: int | None) -> list[BondPrice]:
        return sorted(
            (
                b
                for b in self._bonds.values()
                if start <= b.obs_date <= end
                and (known_at_ns is None or b.published_ts_ns <= known_at_ns)
            ),
            key=lambda b: (b.obs_date, b.cusip, b.published_ts_ns),
        )


# q functions sent with each call. Times go both ways as raw longs (ns since 2000) and are
# cast in q, the same rule as the feed handler. The HDB versions put the date constraint
# first, so q reads only the partitions in range; a table with no partitions yet gives ().
_Q_BARS = """{[hdb;t;v;s;a;b]
  $[not t in tables[]; ();
    hdb; select time:"j"$time, sym, open, high, low, close, volume, quoteVolume, trades
         from t where date within "d"$"p"$(a;b), venue=v, sym in s, time>="p"$a, time<"p"$b;
    select time:"j"$time, sym, open, high, low, close, volume, quoteVolume, trades
         from 0!value t where venue=v, sym in s, time>="p"$a, time<"p"$b]}"""

_Q_HOURLY = """{[hdb;v;s;a;b]
  $[not `bar1m in tables[]; ();
    [r:$[hdb;
      select sym, time, close from bar1m
        where date within "d"$"p"$(a;b), venue=v, sym in s, time>="p"$a, time<"p"$b;
      select sym, time, close from 0!bar1m where venue=v, sym in s, time>="p"$a, time<"p"$b];
     0!select close:last close by sym, hour:"j"$0D01:00:00 xbar time from `time xasc r]]}"""

_Q_DAILY = """{[hdb;s;d0;d1;p]
  $[not `daily in tables[]; ();
    [r:$[hdb; select from daily where date<="d"$"p"$p, obsDate within "d"$(d0;d1);
              select from 0!daily where obsDate within "d"$(d0;d1)];
     r:select from r where published<="p"$p;
     if[count s; r:select from r where series in s];
     select series, obsDate:"j"$obsDate, published:"j"$published, val, source from r]]}"""

_Q_BONDS = """{[hdb;d0;d1;p]
  $[not `bondPrice in tables[]; ();
    [r:$[hdb; select from bondPrice where date<="d"$"p"$p, obsDate within "d"$(d0;d1);
              select from 0!bondPrice where obsDate within "d"$(d0;d1)];
     r:select from r where published<="p"$p;
     select cusip, obsDate:"j"$obsDate, published:"j"$published, secType, coupon,
       maturity:"j"$maturity, buy, sell, eod, source from r]]}"""

_Q_LATEST = """{[v;s]
  $[not `latestQuote in tables[]; ();
    select sym, time:"j"$time, exchTime:0^"j"$exchTime, updateId, bid, bidSize, ask, askSize
      from 0!latestQuote where venue=v, sym in s]}"""

FAR_FUTURE_NS = 4_000_000_000 * 10**9  # year 2096: "no as-of limit"


class StoreUnavailableError(RuntimeError):
    """kdb could not be reached or refused the query; the API answers 503."""


def _rows(result: Any) -> list[dict[str, Any]]:
    """A q table converted with .py() is a dict of columns; () is an empty list."""
    cols = result.py()
    if not cols:
        return []
    names = list(cols)
    return [dict(zip(names, vals, strict=True)) for vals in zip(*cols.values(), strict=True)]


def _ns(q_long: int) -> int:
    return q_long + Q_EPOCH_OFFSET_NS


def _optional_ns(value: Any) -> int | None:
    """A q time that may be missing (Binance quotes never have an exchange time). Queries
    fill a missing time with 0 in q (``0^``), because the conversion's own null markers vary;
    0 can never be a real time, so it means None. The null marker is accepted too."""
    if not isinstance(value, int) or value in (0, Q_NULL):
        return None
    return _ns(value)


def quote_from_row(venue: Venue, r: dict[str, Any]) -> Quote:
    return Quote(
        venue,
        str(r["sym"]),
        int(r["updateId"]),
        float(r["bid"]),
        float(r["bidSize"]),
        float(r["ask"]),
        float(r["askSize"]),
        _optional_ns(r["exchTime"]),
        _ns(int(r["time"])),
    )


class KdbStore:
    """Reads the RDB (today) and the HDB (earlier days) over IPC."""

    def __init__(self, rdb: tuple[str, int], hdb: tuple[str, int], timeout_s: float = 10.0):
        self._addr = {"rdb": rdb, "hdb": hdb}
        self._timeout = timeout_s
        self._conns: dict[str, Any] = {}
        # FastAPI runs each request in its own thread, and a kdb connection carries one
        # request at a time: two at once mix their messages and break it (seen on the server
        # as "Bad file descriptor" when the snapshot and live-price polls overlapped).
        self._locks = {"rdb": threading.Lock(), "hdb": threading.Lock()}

    def _connect(self, host: str, port: int) -> Any:
        import pykx as kx

        return kx.SyncQConnection(host, port, timeout=self._timeout)

    def _call(self, which: str, fn: str, *args: Any) -> Any:
        host, port = self._addr[which]
        with self._locks[which]:
            conn = self._conns.get(which)
            try:
                if conn is None:
                    conn = self._conns[which] = self._connect(host, port)
                return conn(fn, *args)
            except Exception as err:
                self._conns.pop(which, None)
                if conn is not None:
                    with contextlib.suppress(Exception):
                        conn.close()
                raise StoreUnavailableError(f"kdb {which} at {host}:{port}: {err}") from err

    def _both(self, fn: str, *args: Any) -> list[dict[str, Any]]:
        import pykx as kx

        hdb = _rows(self._call("hdb", fn, kx.BooleanAtom(True), *args))
        rdb = _rows(self._call("rdb", fn, kx.BooleanAtom(False), *args))
        return hdb + rdb

    def bars(
        self,
        venue: Venue,
        symbols: Sequence[str],
        interval: BarInterval,
        start_ns: int,
        end_ns: int,
    ) -> list[Bar]:
        import pykx as kx

        rows = self._both(
            _Q_BARS,
            kx.SymbolAtom(TABLE[interval]),
            kx.SymbolAtom(venue.value),
            kx.SymbolVector(list(symbols)),
            start_ns - Q_EPOCH_OFFSET_NS,
            end_ns - Q_EPOCH_OFFSET_NS,
        )
        # The RDB copy wins if a day is in both (the moment end of day runs).
        by_key = {
            (str(r["sym"]), _ns(r["time"])): Bar(
                venue,
                str(r["sym"]),
                interval,
                _ns(r["time"]),
                r["open"],
                r["high"],
                r["low"],
                r["close"],
                r["volume"],
                r["quoteVolume"],
                r["trades"],
            )
            for r in rows
        }
        return [by_key[k] for k in sorted(by_key)]

    def hourly_closes(
        self, venue: Venue, symbols: Sequence[str], start_ns: int, end_ns: int
    ) -> dict[str, list[tuple[int, float]]]:
        import pykx as kx

        rows = self._both(
            _Q_HOURLY,
            kx.SymbolAtom(venue.value),
            kx.SymbolVector(list(symbols)),
            start_ns - Q_EPOCH_OFFSET_NS,
            end_ns - Q_EPOCH_OFFSET_NS,
        )
        # An hour split across the RDB and HDB cannot happen: end of day cuts at midnight.
        closes = {(str(r["sym"]), _ns(r["hour"]) + HOUR_NS): r["close"] for r in rows}
        out: dict[str, list[tuple[int, float]]] = {}
        for (sym, end), close in sorted(closes.items()):
            out.setdefault(sym, []).append((end, close))
        return out

    def daily(
        self, series: Sequence[str] | None, start: date, end: date, known_at_ns: int | None
    ) -> list[DailyObservation]:
        import pykx as kx

        as_of = FAR_FUTURE_NS if known_at_ns is None else known_at_ns
        rows = self._both(
            _Q_DAILY,
            kx.SymbolVector(list(series or [])),
            (start - Q_EPOCH).days,
            (end - Q_EPOCH).days,
            as_of - Q_EPOCH_OFFSET_NS,
        )
        seen: dict[tuple[str, date, int], DailyObservation] = {}
        for r in rows:
            obs = DailyObservation(
                str(r["series"]),
                Q_EPOCH + timedelta(days=r["obsDate"]),
                r["val"],
                str(r["source"]),
                _ns(r["published"]),
            )
            seen[(obs.series_id, obs.obs_date, obs.published_ts_ns)] = obs
        return [seen[k] for k in sorted(seen)]

    def bonds(self, start: date, end: date, known_at_ns: int | None) -> list[BondPrice]:
        as_of = FAR_FUTURE_NS if known_at_ns is None else known_at_ns
        rows = self._both(
            _Q_BONDS,
            (start - Q_EPOCH).days,
            (end - Q_EPOCH).days,
            as_of - Q_EPOCH_OFFSET_NS,
        )
        seen: dict[tuple[str, date, int], BondPrice] = {}
        for r in rows:
            buy = r["buy"]
            b = BondPrice(
                cusip=str(r["cusip"]),
                obs_date=Q_EPOCH + timedelta(days=r["obsDate"]),
                security_type=SecurityType(str(r["secType"])),
                coupon=r["coupon"],
                maturity=Q_EPOCH + timedelta(days=r["maturity"]),
                buy=None if buy is None or math.isnan(buy) else buy,
                sell=r["sell"],
                end_of_day=r["eod"],
                source=str(r["source"]),
                published_ts_ns=_ns(r["published"]),
            )
            seen[(b.cusip, b.obs_date, b.published_ts_ns)] = b
        return [seen[k] for k in sorted(seen)]

    def latest_quotes(self, venue: Venue, symbols: Sequence[str]) -> list[Quote]:
        import pykx as kx

        rows = _rows(
            self._call("rdb", _Q_LATEST, kx.SymbolAtom(venue.value), kx.SymbolVector(list(symbols)))
        )
        out = []
        for r in rows:
            try:
                out.append(quote_from_row(venue, r))
            except (InvalidRecordError, TypeError, ValueError) as err:
                # One bad row must not take the whole Live column down.
                log.warning("skipping latest quote for %s: %s", r.get("sym"), err)
        return out

    def stats(self) -> dict[str, Any]:
        raw = self._call("rdb", "{(.qlab.stats[]),enlist[`latency]!enlist .qlab.latency[]}[]").py()
        out: dict[str, Any] = {}
        for k, v in raw.items():
            if isinstance(v, dict):
                out[str(k)] = {str(a): (None if b == Q_NULL else b) for a, b in v.items()}
            else:
                out[str(k)] = v if isinstance(v, int | float) else str(v)
        return out

    def close(self) -> None:
        for conn in self._conns.values():
            with contextlib.suppress(Exception):
                conn.close()
        self._conns.clear()
