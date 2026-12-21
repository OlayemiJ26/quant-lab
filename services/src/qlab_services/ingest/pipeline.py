"""What happens to each raw feed message: convert, validate, de-duplicate, send on."""

from __future__ import annotations

import logging
import random
from collections.abc import Callable
from dataclasses import dataclass

from qcore.data import InvalidRecordError, Quote, Trade
from qcore.stream import DedupeResult, TradeDeduplicator
from qlab_services.bus.topics import QUOTES, TRADES

log = logging.getLogger(__name__)

Parser = Callable[[str | bytes, int], Trade | Quote | None]
Sink = Callable[[str, Trade | Quote], None]


@dataclass
class FeedStats:
    """Counters for one feed, shown on the Data and ops page."""

    messages: int = 0
    trades: int = 0
    quotes: int = 0
    rejected: int = 0  # converted but failed validation
    unparsed: int = 0  # not shaped as documented
    duplicates: int = 0
    too_old: int = 0
    reconnects: int = 0
    connected: bool = False
    last_message_ns: int = 0


class FeedPipeline:
    def __init__(self, parse: Parser, sink: Sink, dedupe: TradeDeduplicator, stats: FeedStats):
        self.parse = parse
        self.sink = sink
        self.dedupe = dedupe
        self.stats = stats

    def handle(self, raw: str | bytes, now_ns: int) -> None:
        s = self.stats
        s.messages += 1
        s.last_message_ns = now_ns
        try:
            record = self.parse(raw, now_ns)
        except InvalidRecordError as err:  # check first: it is also a ValueError
            s.rejected += 1
            log.warning("rejected record: %s", err)
            return
        except (KeyError, ValueError, TypeError) as err:
            s.unparsed += 1
            log.warning("unparseable message (%s): %.200r", err, raw)
            return
        if record is None:
            return
        if isinstance(record, Trade):
            verdict = self.dedupe.check(record)
            if verdict is DedupeResult.DUPLICATE:
                s.duplicates += 1
                return
            if verdict is DedupeResult.TOO_OLD:
                s.too_old += 1
                return
            s.trades += 1
            self.sink(TRADES.name, record)
        else:
            s.quotes += 1
            self.sink(QUOTES.name, record)


def backoff_delay(
    attempt: int, base_s: float = 1.0, cap_s: float = 30.0, rng: random.Random | None = None
) -> float:
    """Wait before reconnect attempt ``attempt`` (0, 1, 2, ...): 1, 2, 4 ... up to 30 s,
    each with up to 25% random jitter so many clients do not retry in lockstep."""
    delay = min(cap_s, base_s * 2**attempt)
    return delay * (1 + 0.25 * (rng or random).random())
