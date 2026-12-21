"""Quant Lab shared library.

Modules arrive phase by phase (see PROGRESS.md):

- ``qcore.data``: market data schemas, the as-of snapshot, calendars, day counts (Phase 1).
- ``qcore.curves``, ``qcore.instruments``, ``qcore.models``: pricing (Phases 2-3).
- ``qcore.book``, ``qcore.risk``, ``qcore.signals``, ``qcore.portfolio``: Phases 4-5.
"""

__version__ = "0.1.0"
