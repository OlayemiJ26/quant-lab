"""The trade record: one executed trade on one venue, after normalisation.

Every feed (Binance, Coinbase, archive files) is converted into this one shape before
anything else sees it, so the bar builder, kdb and Parquet never deal with venue quirks.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from qcore.data._checks import (
    MAX_CLOCK_SKEW_NS,
    InvalidRecordError,
    check_positive,
    check_symbol,
    check_timestamps,
)

__all__ = ["MAX_CLOCK_SKEW_NS", "InvalidTradeError", "Side", "Trade", "Venue"]


class Venue(StrEnum):
    BINANCE = "binance"
    COINBASE = "coinbase"


class Side(StrEnum):
    """The aggressor: the side that crossed the spread and caused the trade."""

    BUY = "buy"
    SELL = "sell"


class InvalidTradeError(InvalidRecordError):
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
        try:
            check_symbol(self.symbol)
            if self.trade_id < 0:
                raise InvalidRecordError(f"trade_id {self.trade_id} must be non-negative")
            check_positive("price", self.price)
            check_positive("quantity", self.quantity)
            check_timestamps(self.exchange_ts_ns, self.ingest_ts_ns)
        except InvalidRecordError as err:
            raise InvalidTradeError(str(err)) from None

    @property
    def notional(self) -> float:
        """Value traded in the quote currency: price x quantity."""
        return self.price * self.quantity

    @property
    def key(self) -> tuple[Venue, str, int]:
        """Identity of the trade. Two records with the same key are the same trade."""
        return (self.venue, self.symbol, self.trade_id)
