"""Drop trades we have already seen.

Exchanges resend trades after a reconnect, and we may run two feeds for one market. Each
venue numbers its trades per symbol in increasing order, so for each (venue, symbol) we
keep the highest trade id seen and the set of ids inside a recent window below it.
"""

from __future__ import annotations

from collections import Counter
from enum import StrEnum

from qcore.data.trades import Trade, Venue


class DedupeResult(StrEnum):
    NEW = "new"  # first time seen: pass it on
    DUPLICATE = "duplicate"  # seen before: drop it
    TOO_OLD = "too_old"  # older than the window: cannot tell, so drop it and count it


class _SymbolState:
    __slots__ = ("max_id", "recent")

    def __init__(self) -> None:
        self.max_id = -1
        self.recent: set[int] = set()


class TradeDeduplicator:
    """Decides, trade by trade, whether each one is new.

    Args:
        window: How many trade ids below the highest one are remembered. A trade id more
            than ``window`` below the highest seen is reported ``TOO_OLD``. Memory stays
            bounded at about ``2 * window`` ids per symbol.
    """

    def __init__(self, window: int = 10_000) -> None:
        if window < 1:
            raise ValueError("window must be at least 1")
        self.window = window
        self.counts: Counter[DedupeResult] = Counter()
        self._state: dict[tuple[Venue, str], _SymbolState] = {}

    def check(self, trade: Trade) -> DedupeResult:
        """Classify ``trade`` and remember it if it is new."""
        state = self._state.setdefault((trade.venue, trade.symbol), _SymbolState())
        tid = trade.trade_id

        if tid <= state.max_id - self.window:
            result = DedupeResult.TOO_OLD
        elif tid in state.recent:
            result = DedupeResult.DUPLICATE
        else:
            result = DedupeResult.NEW
            state.recent.add(tid)
            if tid > state.max_id:
                state.max_id = tid
                if len(state.recent) > 2 * self.window:
                    floor = state.max_id - self.window
                    state.recent = {i for i in state.recent if i > floor}

        self.counts[result] += 1
        return result
