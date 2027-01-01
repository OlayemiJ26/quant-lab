"""Send only new or revised daily values, bond prices and company facts.

Sources are polled every hour for the last few days, so most rows are values we already
sent. The tracker remembers the last value per (series, date) and lets through only first
prints and revisions. On start-up it is primed from the daily topic itself, so a restart does
not re-send everything with a new (later) publication time.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import TypeVar

from qcore.data import BondPrice, CompanyFact, DailyObservation

Record = TypeVar("Record", DailyObservation, BondPrice, CompanyFact)
Any3 = DailyObservation | BondPrice | CompanyFact


def _key(r: Any3) -> tuple[str, date] | tuple[str, str, date | None, date, str]:
    if isinstance(r, DailyObservation):
        return (r.series_id, r.obs_date)
    if isinstance(r, CompanyFact):  # one figure per period per filing
        return (r.cik, r.concept, r.start, r.end, r.accession)
    return (r.cusip, r.obs_date)


def _value(r: Any3) -> tuple[float | None, ...]:
    if isinstance(r, DailyObservation | CompanyFact):
        return (r.value,)
    return (r.buy, r.sell, r.end_of_day)


class ChangeTracker:
    def __init__(self) -> None:
        self._last: dict[tuple[object, ...], tuple[float | None, ...]] = {}
        self.first_prints = 0
        self.revisions = 0

    def remember(self, record: Any3) -> None:
        self._last[_key(record)] = _value(record)

    def changed(self, observations: Iterable[Record]) -> list[Record]:
        out = []
        for obs in observations:
            key = _key(obs)
            previous = self._last.get(key)
            if previous == _value(obs):
                continue
            if previous is None:
                self.first_prints += 1
            else:
                self.revisions += 1
            self._last[key] = _value(obs)
            out.append(obs)
        return out
