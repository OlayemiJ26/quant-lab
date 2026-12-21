"""The daily observation: one published value of a daily series (a yield, a fixing, an FX rate)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime

from qcore.data._checks import InvalidRecordError

_SERIES_RE = re.compile(r"^[A-Z0-9_.]{2,40}$")


class InvalidDailyError(InvalidRecordError):
    """Raised when a daily observation fails validation."""


@dataclass(frozen=True, slots=True)
class DailyObservation:
    """One value of a daily series, with when it became known.

    Attributes:
        series_id: Our id for the series, e.g. ``"UST10Y"``, ``"SOFR"``, ``"EURUSD.ECB"``.
        obs_date: The date the value is for.
        value: The value; may be negative (some yields are), but must be a real number.
        source: Who published it, e.g. ``"fred"``, ``"ecb"``, ``"boe"``.
        published_ts_ns: When it was published (or, if unknown, when we first loaded it).
            This, not ``obs_date``, decides when a replay may see the value.
    """

    series_id: str
    obs_date: date
    value: float
    source: str
    published_ts_ns: int

    def __post_init__(self) -> None:
        if not _SERIES_RE.match(self.series_id):
            raise InvalidDailyError(f"series_id {self.series_id!r} must be 2-40 of A-Z 0-9 _ .")
        if not math.isfinite(self.value):
            raise InvalidDailyError(f"value {self.value!r} must be a real number")
        if not self.source:
            raise InvalidDailyError("source must not be empty")
        day_start = datetime(self.obs_date.year, self.obs_date.month, self.obs_date.day, tzinfo=UTC)
        if self.published_ts_ns < int(day_start.timestamp()) * 1_000_000_000:
            raise InvalidDailyError(
                f"{self.series_id} for {self.obs_date} cannot be published before that day began"
            )
