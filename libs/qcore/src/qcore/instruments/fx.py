"""FX forwards from two discount curves, realised volatility and carry.

**Covered interest parity.** Holding a currency earns its interest rate, so the price
today of delivering one unit of foreign currency at T, in domestic currency, is
S x D_for / D_dom. Spot itself settles two business days after trade (T+2), so outright
forwards are measured from the spot date:

    F(T) = S x [D_for(T) / D_for(spot)] / [D_dom(T) / D_dom(spot)]

Forward points are (F - S) x 10,000 for pairs quoted to four decimals. Real forwards also
carry a cross-currency basis (a premium for dollars in the swap market); it is not
modelled, so these points are the parity value, not a dealer quote.

**Realised vol** is the annualised standard deviation of daily log changes, using 252
trading days a year. **Carry** of a long position in currency A funded in B is the
difference of their rates over the horizon; carry / vol is the usual risk-adjusted view.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date

import numpy as np

from qcore.curves.curve import DiscountCurve
from qcore.data.calendars import Calendar


def spot_date(trade_date: date, calendar: Calendar, lag: int = 2) -> date:
    """Spot settlement: ``lag`` business days after trade on the joint calendar."""
    return calendar.add_business_days(trade_date, lag)


def forward_outright(
    spot: float, dom: DiscountCurve, foreign: DiscountCurve, spot_day: date, delivery: date
) -> float:
    """Outright forward for ``delivery``, parity value on the two curves."""
    growth_for = foreign.df_at(delivery) / foreign.df_at(spot_day)
    growth_dom = dom.df_at(delivery) / dom.df_at(spot_day)
    return spot * growth_for / growth_dom


def forward_points(spot: float, forward: float, pip: float = 1e-4) -> float:
    """(forward - spot) in pips; ``pip`` is 0.0001 for EUR/USD, 0.01 for USD/JPY."""
    return (forward - spot) / pip


def realised_vol(fixings: Sequence[float], periods_per_year: int = 252) -> float:
    """Annualised volatility of daily log changes in ``fixings`` (oldest first)."""
    x = np.asarray(fixings, dtype=float)
    if x.size < 3 or np.any(x <= 0):
        raise ValueError("need at least three positive fixings")
    r = np.diff(np.log(x))
    return float(np.std(r, ddof=1) * math.sqrt(periods_per_year))


def carry(rate_long: float, rate_funding: float) -> float:
    """Annual carry of holding one currency funded in another: the rate difference."""
    return rate_long - rate_funding
