"""The bar record: a summary of all trades in one symbol over one fixed time window."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import IntEnum

from qcore.data._checks import InvalidRecordError, check_positive, check_symbol
from qcore.data.trades import Venue

# Relative slack when checking that VWAP lies inside [low, high]: floating-point division
# can land a hair outside when every trade has the same price.
_VWAP_REL_TOL = 1e-12


class BarInterval(IntEnum):
    """Bar length, in nanoseconds."""

    S1 = 1_000_000_000
    M1 = 60_000_000_000


class InvalidBarError(InvalidRecordError):
    """Raised when a bar fails validation; the message says which rule failed."""


@dataclass(frozen=True, slots=True)
class Bar:
    """OHLCV bar built from trades whose exchange time is in ``[start_ns, end_ns)``.

    Attributes:
        venue: Venue the trades came from.
        symbol: Canonical symbol, e.g. ``"BTCUSDT"``.
        interval: Bar length.
        start_ns: Start of the window, ns since the epoch; a whole multiple of ``interval``.
        open: Price of the first trade in the window (lowest trade id).
        high: Highest trade price.
        low: Lowest trade price.
        close: Price of the last trade in the window (highest trade id).
        volume: Sum of trade quantities, in the base currency (BTC for ``BTCUSDT``).
        quote_volume: Sum of price x quantity, in the quote currency (USDT).
        trade_count: Number of trades; at least 1, since empty windows produce no bar.

    Raises:
        InvalidBarError: if any field breaks a rule in ``__post_init__``.
    """

    venue: Venue
    symbol: str
    interval: BarInterval
    start_ns: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float
    trade_count: int

    def __post_init__(self) -> None:
        try:
            check_symbol(self.symbol)
            if self.start_ns <= 0 or self.start_ns % self.interval != 0:
                raise InvalidRecordError(
                    f"start_ns {self.start_ns} must be a positive multiple of the interval"
                )
            for name in ("open", "high", "low", "close", "volume", "quote_volume"):
                check_positive(name, getattr(self, name))
            if self.trade_count < 1:
                raise InvalidRecordError("trade_count must be at least 1")
            if (
                not self.low
                <= min(self.open, self.close)
                <= max(self.open, self.close)
                <= self.high
            ):
                raise InvalidRecordError(
                    f"prices out of order: need low <= open, close <= high, got "
                    f"O={self.open} H={self.high} L={self.low} C={self.close}"
                )
            slack = _VWAP_REL_TOL * self.high
            if not self.low - slack <= self.vwap <= self.high + slack:
                raise InvalidRecordError(
                    f"vwap {self.vwap} lies outside [low, high]: volumes are inconsistent"
                )
        except InvalidRecordError as err:
            raise InvalidBarError(str(err)) from None

    @property
    def end_ns(self) -> int:
        """End of the window (exclusive): ``start_ns + interval``."""
        return self.start_ns + self.interval

    @property
    def vwap(self) -> float:
        """Volume-weighted average price: quote_volume / volume."""
        return self.quote_volume / self.volume

    @property
    def log_return(self) -> float:
        """ln(close / open): the price change inside the bar, as a log return."""
        return math.log(self.close / self.open)
