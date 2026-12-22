"""Send only new or revised daily values.

Sources are polled every hour for the last few days, so most rows are values we already
sent. The tracker remembers the last value per (series, date) and lets through only first
prints and revisions. On start-up it is primed from the daily topic itself, so a restart does
not re-send everything with a new (later) publication time.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from qcore.data import DailyObservation


class ChangeTracker:
    def __init__(self) -> None:
        self._last: dict[tuple[str, date], float] = {}
        self.first_prints = 0
        self.revisions = 0

    def remember(self, obs: DailyObservation) -> None:
        self._last[(obs.series_id, obs.obs_date)] = obs.value

    def changed(self, observations: Iterable[DailyObservation]) -> list[DailyObservation]:
        out = []
        for obs in observations:
            key = (obs.series_id, obs.obs_date)
            previous = self._last.get(key)
            if previous == obs.value:
                continue
            if previous is None:
                self.first_prints += 1
            else:
                self.revisions += 1
            self._last[key] = obs.value
            out.append(obs)
        return out
