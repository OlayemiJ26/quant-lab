"""The as-of snapshot: everything the dashboard shows, frozen at one moment in time.

Every panel asks for the same snapshot, so they all agree on the time. In replay mode the
snapshot is rebuilt from stored data and must contain only what was known at ``as_of_ns``:
nothing published, received or completed after that moment (no lookahead).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from qcore.data.bars import Bar, BarInterval
from qcore.data.daily import DailyObservation
from qcore.data.quotes import Quote
from qcore.data.trades import Venue

QuoteKey = tuple[Venue, str]
BarKey = tuple[Venue, str, BarInterval]


class SnapshotMode(StrEnum):
    LIVE = "live"
    REPLAY = "replay"


@dataclass(frozen=True, slots=True)
class Snapshot:
    """Latest known market state at ``as_of_ns``. Build it with :meth:`build`."""

    as_of_ns: int
    mode: SnapshotMode
    quotes: Mapping[QuoteKey, Quote]
    bars: Mapping[BarKey, Bar]
    daily: Mapping[str, DailyObservation]

    @classmethod
    def build(
        cls,
        as_of_ns: int,
        mode: SnapshotMode,
        quotes: Iterable[Quote] = (),
        bars: Iterable[Bar] = (),
        daily: Iterable[DailyObservation] = (),
    ) -> Snapshot:
        """Pick, for each key, the newest record that was known at ``as_of_ns``.

        "Known" means: a quote we had received (``ingest_ts_ns``), a bar whose window
        had closed (``end_ns``), a daily value that had been published
        (``published_ts_ns``). Inputs may arrive in any order.
        """
        if as_of_ns <= 0:
            raise ValueError("as_of_ns must be positive nanoseconds since the epoch")

        latest_quotes: dict[QuoteKey, Quote] = {}
        for q in quotes:
            if q.ingest_ts_ns > as_of_ns:
                continue
            key = (q.venue, q.symbol)
            held = latest_quotes.get(key)
            if held is None or (q.ingest_ts_ns, q.update_id) > (held.ingest_ts_ns, held.update_id):
                latest_quotes[key] = q

        latest_bars: dict[BarKey, Bar] = {}
        for b in bars:
            if b.end_ns > as_of_ns:
                continue  # window still open at as_of: the bar was not final yet
            bar_key = (b.venue, b.symbol, b.interval)
            held_bar = latest_bars.get(bar_key)
            if held_bar is None or b.start_ns > held_bar.start_ns:
                latest_bars[bar_key] = b

        latest_daily: dict[str, DailyObservation] = {}
        for d in daily:
            if d.published_ts_ns > as_of_ns:
                continue
            held_obs = latest_daily.get(d.series_id)
            # Newest date wins; for the same date, the later publication is a revision.
            if held_obs is None or (d.obs_date, d.published_ts_ns) > (
                held_obs.obs_date,
                held_obs.published_ts_ns,
            ):
                latest_daily[d.series_id] = d

        return cls(
            as_of_ns=as_of_ns,
            mode=mode,
            quotes=MappingProxyType(latest_quotes),
            bars=MappingProxyType(latest_bars),
            daily=MappingProxyType(latest_daily),
        )

    def quote_age_ns(self, venue: Venue, symbol: str) -> int | None:
        """How old the latest quote is at ``as_of_ns``, or ``None`` if there is none.

        The Data and ops page and the stale-data alerts use this.
        """
        q = self.quotes.get((venue, symbol))
        return None if q is None else self.as_of_ns - q.ingest_ts_ns
