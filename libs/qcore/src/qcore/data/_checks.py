"""Validation rules shared by the market data records (trades, quotes, bars)."""

from __future__ import annotations

import math
import re

# How far an exchange timestamp may run ahead of our own clock before we call it bad data.
# Exchange and server clocks are never perfectly in step; 5 s is generous for NTP-synced hosts.
MAX_CLOCK_SKEW_NS = 5_000_000_000

_SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,20}$")


class InvalidRecordError(ValueError):
    """Raised when a market data record fails validation; the message names the rule."""


def check_symbol(symbol: str) -> None:
    if not _SYMBOL_RE.match(symbol):
        raise InvalidRecordError(f"symbol {symbol!r} must be 2-20 upper-case letters or digits")


def check_positive(name: str, value: float) -> None:
    if not math.isfinite(value) or value <= 0:
        raise InvalidRecordError(f"{name} {value!r} must be a finite number above zero")


def check_timestamps(exchange_ts_ns: int | None, ingest_ts_ns: int) -> None:
    """Both times are ns since the epoch; the exchange time may be missing (None)."""
    if ingest_ts_ns <= 0 or (exchange_ts_ns is not None and exchange_ts_ns <= 0):
        raise InvalidRecordError("timestamps must be positive nanoseconds since the epoch")
    if exchange_ts_ns is not None and exchange_ts_ns > ingest_ts_ns + MAX_CLOCK_SKEW_NS:
        raise InvalidRecordError(
            f"exchange timestamp is more than {MAX_CLOCK_SKEW_NS / 1e9:.0f} s after it was received"
        )
