"""One reported figure from a company's SEC filing, as EDGAR's XBRL company facts give it."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime

from qcore.data._checks import InvalidRecordError

_CIK_RE = re.compile(r"^\d{10}$")


class InvalidFactError(InvalidRecordError):
    """Raised when a company fact fails validation."""


@dataclass(frozen=True, slots=True)
class CompanyFact:
    """A figure a company reported, for one period, in one filing.

    Attributes:
        cik: SEC company id, 10 digits with leading zeros, e.g. ``"0000320193"``.
        ticker: the trading symbol we know the company by, e.g. ``"AAPL"``.
        concept: our name for the figure, e.g. ``"OperatingIncome"``.
        tag: the us-gaap tag the company reported it under, e.g. ``"OperatingIncomeLoss"``;
            companies differ (P&G's cash includes restricted cash), so the tag travels with it.
        start: first day of the period for flows (revenue, income); ``None`` for a balance
            on one day (cash, debt).
        end: last day of the period, or the balance date.
        value: the reported number, in ``unit``.
        unit: ``"USD"``, ``"shares"`` and so on.
        form: the filing type, e.g. ``"10-Q"`` or ``"10-K"``.
        filed: the day the filing was made public.
        accession: the filing's accession number.
        source: who published it, e.g. ``"edgar"``.
        published_ts_ns: when it became known: the end of the filing day, UTC, for backfills;
            when we first loaded it, for live loads, if later.
    """

    cik: str
    ticker: str
    concept: str
    tag: str
    start: date | None
    end: date
    value: float
    unit: str
    form: str
    filed: date
    accession: str
    source: str
    published_ts_ns: int

    def __post_init__(self) -> None:
        if not _CIK_RE.match(self.cik):
            raise InvalidFactError(f"cik {self.cik!r} must be 10 digits")
        if not self.ticker or not self.concept or not self.tag or not self.unit or not self.form:
            raise InvalidFactError("ticker, concept, tag, unit and form must not be empty")
        if not math.isfinite(self.value):
            raise InvalidFactError(f"{self.concept} value {self.value!r} must be finite")
        if self.start is not None and self.start > self.end:
            raise InvalidFactError(f"{self.concept}: start {self.start} after end {self.end}")
        if self.filed < self.end:
            raise InvalidFactError(
                f"{self.concept}: filed {self.filed} before the period ended {self.end}"
            )
        filed_start = datetime(self.filed.year, self.filed.month, self.filed.day, tzinfo=UTC)
        if self.published_ts_ns < int(filed_start.timestamp()) * 1_000_000_000:
            raise InvalidFactError(
                f"{self.concept} cannot be known before it was filed on {self.filed}"
            )

    @property
    def months(self) -> int | None:
        """Length of a flow's period in whole months (3 for a quarter, 12 for a year)."""
        if self.start is None:
            return None
        return round(((self.end - self.start).days + 1) / 30.44)
