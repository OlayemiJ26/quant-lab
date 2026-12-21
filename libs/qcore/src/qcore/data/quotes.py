"""The quote record: the best bid and best offer on one venue at one moment."""

from __future__ import annotations

from dataclasses import dataclass

from qcore.data._checks import (
    InvalidRecordError,
    check_positive,
    check_symbol,
    check_timestamps,
)
from qcore.data.trades import Venue


class InvalidQuoteError(InvalidRecordError):
    """Raised when a quote fails validation; the message says which rule failed."""


@dataclass(frozen=True, slots=True)
class Quote:
    """Top of the order book: the best price someone will buy at and sell at.

    Attributes:
        venue: Where the quote is from.
        symbol: Canonical symbol, e.g. ``"BTCUSDT"``.
        update_id: The venue's sequence number for book updates; higher is newer.
        bid_price: Highest price a buyer is currently bidding.
        bid_size: Units available at the bid.
        ask_price: Lowest price a seller is currently offering.
        ask_size: Units available at the ask.
        exchange_ts_ns: Venue's time for the update, ns since the epoch, or ``None`` when the
            venue does not send one (Binance's best bid/offer stream sends none).
        ingest_ts_ns: When our ingest service received it.

    Raises:
        InvalidQuoteError: if any field breaks a rule in ``__post_init__``.
    """

    venue: Venue
    symbol: str
    update_id: int
    bid_price: float
    bid_size: float
    ask_price: float
    ask_size: float
    exchange_ts_ns: int | None
    ingest_ts_ns: int

    def __post_init__(self) -> None:
        try:
            check_symbol(self.symbol)
            if self.update_id < 0:
                raise InvalidRecordError(f"update_id {self.update_id} must be non-negative")
            check_positive("bid_price", self.bid_price)
            check_positive("bid_size", self.bid_size)
            check_positive("ask_price", self.ask_price)
            check_positive("ask_size", self.ask_size)
            if self.bid_price >= self.ask_price:
                raise InvalidRecordError(
                    f"crossed book: bid {self.bid_price} must be below ask {self.ask_price}"
                )
            check_timestamps(self.exchange_ts_ns, self.ingest_ts_ns)
        except InvalidRecordError as err:
            raise InvalidQuoteError(str(err)) from None

    @property
    def mid(self) -> float:
        """Halfway between bid and ask: the usual single 'price' of a quote."""
        return (self.bid_price + self.ask_price) / 2

    @property
    def spread(self) -> float:
        """Ask minus bid, in the quote currency: the cost of a round trip at the touch."""
        return self.ask_price - self.bid_price

    @property
    def spread_bps(self) -> float:
        """Spread as a fraction of mid, in basis points (1 bp = 0.01%)."""
        return self.spread / self.mid * 10_000

    @property
    def microprice(self) -> float:
        """Mid weighted by the sizes on the opposite side.

        ``(bid * ask_size + ask * bid_size) / (bid_size + ask_size)``. When far more is
        bid than offered, buyers are pushing, so the fair price leans towards the ask.
        """
        total = self.bid_size + self.ask_size
        return (self.bid_price * self.ask_size + self.ask_price * self.bid_size) / total
