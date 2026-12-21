"""The trade record: one executed trade on one venue, after normalisation.

Every feed (Binance, Coinbase, archive files) is converted into this one shape before
anything else sees it, so the bar builder, kdb and Parquet never deal with venue quirks.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from enum import StrEnum

# How far an exchange timestamp may run ahead of our own clock before we call it bad data.
# Exchange and server clocks are never perfectly in step; 5 s is generous for NTP-synced hosts.
MAX_CLOCK_SKEW_NS = 5_000_000_000

_SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,20}$")


class Venue(StrEnum):
    BINANCE = "binance"
    COINBASE = "coinbase"


class Side(StrEnum):
    """The aggressor: the side that crossed the spread and caused the trade."""

    BUY = "buy"
    SELL = "sell"


class InvalidTradeError(ValueError):
    """Raised when a trade fails validation; the message says which rule failed."""


@dataclass(frozen=True, slots=True)
class Trade:
    """One executed trade.

    Attributes:
        venue: Where it traded.
        symbol: Canonical symbol, upper case with no separator, e.g. ``"BTCUSDT"``.
        trade_id: The venue's own id for the trade; unique per venue and symbol.
        price: Price per unit, in the quote currency (USDT for ``BTCUSDT``).
        quantity: Units of the base currency traded (BTC for ``BTCUSDT``).
        side: The aggressor side.
        exchange_ts_ns: When the venue says it traded, nanoseconds since 1970-01-01 UTC.
        ingest_ts_ns: When our ingest service received it, same units.

    Raises:
        InvalidTradeError: if any field breaks a rule in ``__post_init__``.
    """

    venue: Venue
    symbol: str
    trade_id: int
    price: float
    quantity: float
    side: Side
    exchange_ts_ns: int
    ingest_ts_ns: int

    def __post_init__(self) -> None:
        if not _SYMBOL_RE.match(self.symbol):
            raise InvalidTradeError(
                f"symbol {self.symbol!r} must be 2-20 upper-case letters or digits"
            )
        if self.trade_id < 0:
            raise InvalidTradeError(f"trade_id {self.trade_id} must be non-negative")
        for name in ("price", "quantity"):
            value = getattr(self, name)
            if not math.isfinite(value) or value <= 0:
                raise InvalidTradeError(f"{name} {value!r} must be a finite number above zero")
        if self.exchange_ts_ns <= 0 or self.ingest_ts_ns <= 0:
            raise InvalidTradeError("timestamps must be positive nanoseconds since the epoch")
        if self.exchange_ts_ns > self.ingest_ts_ns + MAX_CLOCK_SKEW_NS:
            raise InvalidTradeError(
                "exchange timestamp is more than "
                f"{MAX_CLOCK_SKEW_NS / 1e9:.0f} s after it was received"
            )

    @property
    def notional(self) -> float:
        """Value traded in the quote currency: price x quantity."""
        return self.price * self.quantity

    @property
    def key(self) -> tuple[Venue, str, int]:
        """Identity of the trade. Two records with the same key are the same trade."""
        return (self.venue, self.symbol, self.trade_id)
