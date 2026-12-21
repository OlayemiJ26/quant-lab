"""Streaming logic with no I/O: de-duplication and bar building.

Services feed records in and act on what comes out; everything here is plain Python so it
can be tested exactly, and replayed from stored data to give the same answers as live.
"""

from qcore.stream.bars import BarBuilder
from qcore.stream.dedupe import DedupeResult, TradeDeduplicator

__all__ = ["BarBuilder", "DedupeResult", "TradeDeduplicator"]
