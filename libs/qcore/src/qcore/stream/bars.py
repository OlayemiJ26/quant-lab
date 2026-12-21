"""Build OHLCV bars from a stream of trades.

Trades are bucketed by their exchange time into windows ``[start, start + interval)``.
A window is closed, and its bar emitted, once we are sure no more trades will arrive for
it: when the latest time seen has passed the window's end by ``lateness_ns``. Trades that
arrive after their window has closed are counted as late and dropped.

Sums use ``math.fsum``, which rounds only once at the end, so the same trades give the
same bar whatever order they arrive in. That is what lets a bar rebuilt from history
match the bar built live, number for number.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from qcore.data.bars import Bar, BarInterval
from qcore.data.trades import Trade, Venue

DEFAULT_LATENESS_NS = 2_000_000_000  # 2 s


@dataclass
class _Window:
    trade_ids: list[int] = field(default_factory=list)
    prices: list[float] = field(default_factory=list)
    quantities: list[float] = field(default_factory=list)


@dataclass
class _KeyState:
    windows: dict[int, _Window] = field(default_factory=dict)  # start_ns -> trades
    watermark_ns: int = 0  # latest exchange time seen for this key
    closed_until_ns: int = 0  # every window ending at or before this is closed


class BarBuilder:
    """Turns trades into bars for one interval, for any number of (venue, symbol) keys.

    Args:
        interval: Bar length (1 s or 1 min).
        lateness_ns: How long after a window ends we keep it open for stragglers.

    Call :meth:`add` for each trade and :meth:`advance` on a timer, so quiet symbols still
    close their bars. Both return the bars they closed, oldest first.
    """

    def __init__(self, interval: BarInterval, lateness_ns: int = DEFAULT_LATENESS_NS) -> None:
        if lateness_ns < 0:
            raise ValueError("lateness_ns must not be negative")
        self.interval = interval
        self.lateness_ns = lateness_ns
        self.late_count = 0
        self._keys: dict[tuple[Venue, str], _KeyState] = {}

    def add(self, trade: Trade) -> list[Bar]:
        key = (trade.venue, trade.symbol)
        state = self._keys.setdefault(key, _KeyState())
        ts = trade.exchange_ts_ns
        start = ts - ts % self.interval

        if start + self.interval <= state.closed_until_ns:
            self.late_count += 1
            return []

        window = state.windows.setdefault(start, _Window())
        window.trade_ids.append(trade.trade_id)
        window.prices.append(trade.price)
        window.quantities.append(trade.quantity)
        state.watermark_ns = max(state.watermark_ns, ts)
        return self._close(key, state, state.watermark_ns)

    def advance(self, now_ns: int) -> list[Bar]:
        """Close every window, for every key, that ended at least ``lateness_ns`` before now."""
        bars: list[Bar] = []
        for key, state in self._keys.items():
            bars.extend(self._close(key, state, now_ns))
        return bars

    def _close(self, key: tuple[Venue, str], state: _KeyState, now_ns: int) -> list[Bar]:
        cutoff = now_ns - self.lateness_ns  # windows ending at or before this are final
        if cutoff <= state.closed_until_ns:
            return []
        bars = [
            self._make_bar(key, start, state.windows.pop(start))
            for start in sorted(state.windows)
            if start + self.interval <= cutoff
        ]
        state.closed_until_ns = cutoff - cutoff % self.interval
        return bars

    def _make_bar(self, key: tuple[Venue, str], start: int, w: _Window) -> Bar:
        first = w.trade_ids.index(min(w.trade_ids))
        last = w.trade_ids.index(max(w.trade_ids))
        return Bar(
            venue=key[0],
            symbol=key[1],
            interval=self.interval,
            start_ns=start,
            open=w.prices[first],
            high=max(w.prices),
            low=min(w.prices),
            close=w.prices[last],
            volume=math.fsum(w.quantities),
            quote_volume=math.fsum(p * q for p, q in zip(w.prices, w.quantities, strict=True)),
            trade_count=len(w.trade_ids),
        )
