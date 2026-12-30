"""One end-of-day price for one US Treasury security, as TreasuryDirect FedInvest publishes it."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum

from qcore.data._checks import InvalidRecordError

_CUSIP_RE = re.compile(r"^[0-9A-Z]{9}$")


class InvalidBondPriceError(InvalidRecordError):
    """Raised when a bond price fails validation."""


class SecurityType(StrEnum):
    BILL = "bill"
    NOTE = "note"
    BOND = "bond"
    TIPS = "tips"
    FRN = "frn"


@dataclass(frozen=True, slots=True)
class BondPrice:
    """A Treasury's prices on one day, per 100 face, clean (accrued interest excluded).

    Attributes:
        cusip: the 9-character security id, e.g. ``"91282CMM0"``.
        obs_date: the day the prices are for.
        security_type: bill, note, bond, TIPS or floating-rate note.
        coupon: annual coupon in percent (4.25 for 4.25%); 0 for bills.
        maturity: the final payment date.
        buy, sell, end_of_day: FedInvest's buy and sell prices and its end-of-day price.
            ``buy`` is ``None`` when FedInvest gives 0 (no buy price that day).
        source: who published it, e.g. ``"fedinvest"``.
        published_ts_ns: when it became known (when we first loaded it, if not stated).
    """

    cusip: str
    obs_date: date
    security_type: SecurityType
    coupon: float
    maturity: date
    buy: float | None
    sell: float
    end_of_day: float
    source: str
    published_ts_ns: int

    def __post_init__(self) -> None:
        if not _CUSIP_RE.match(self.cusip):
            raise InvalidBondPriceError(f"cusip {self.cusip!r} must be 9 of 0-9 A-Z")
        for name in ("coupon", "sell", "end_of_day"):
            v = getattr(self, name)
            if not math.isfinite(v) or v < 0:
                raise InvalidBondPriceError(f"{name} {v!r} must be a non-negative number")
        if self.buy is not None and (not math.isfinite(self.buy) or self.buy <= 0):
            raise InvalidBondPriceError(f"buy {self.buy!r} must be positive or None")
        if self.end_of_day <= 0:
            raise InvalidBondPriceError("end_of_day must be positive")
        if self.maturity < self.obs_date:
            raise InvalidBondPriceError(f"{self.cusip} matured before {self.obs_date}")
        if not self.source:
            raise InvalidBondPriceError("source must not be empty")
        day_start = datetime(self.obs_date.year, self.obs_date.month, self.obs_date.day, tzinfo=UTC)
        if self.published_ts_ns < int(day_start.timestamp()) * 1_000_000_000:
            raise InvalidBondPriceError(
                f"{self.cusip} for {self.obs_date} cannot be published before that day began"
            )
