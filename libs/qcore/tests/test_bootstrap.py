"""Bootstrapping: every quote repriced, textbook cases, and QuantLib's SONIA curve."""

import math
from datetime import date

import numpy as np
import pytest

from qcore.curves import (
    BootstrapError,
    Compounding,
    OISQuote,
    ParYieldQuote,
    Tenor,
    bootstrap,
)
from qcore.data.calendars import UK

REF = date(2025, 12, 1)
UST = {  # an illustrative par curve: tenor in years -> par yield
    1 / 12: 0.0410,
    0.25: 0.0405,
    0.5: 0.0398,
    1: 0.0385,
    2: 0.0372,
    3: 0.0368,
    5: 0.0375,
    7: 0.0389,
    10: 0.0408,
    20: 0.0465,
    30: 0.0470,
}
SONIA = {  # illustrative SONIA OIS par rates by tenor
    "1W": 0.0397,
    "1M": 0.0395,
    "3M": 0.0388,
    "6M": 0.0379,
    "1Y": 0.0365,
    "18M": 0.0357,
    "2Y": 0.0352,
    "3Y": 0.0350,
    "5Y": 0.0356,
    "7Y": 0.0366,
    "10Y": 0.0381,
    "15Y": 0.0398,
    "20Y": 0.0404,
    "25Y": 0.0401,
}


def sonia_quotes() -> list[OISQuote]:
    return [OISQuote(Tenor.parse(k), v, UK) for k, v in SONIA.items()]


def test_par_yield_curve_reprices_every_input() -> None:
    quotes = [ParYieldQuote(t, y) for t, y in UST.items()]
    curve = bootstrap(REF, quotes, "UST")
    assert max(abs(q.residual(curve)) for q in quotes) < 1e-12  # far inside 0.01 bp
    assert len(curve.times) == len(quotes)


def test_flat_par_yields_give_the_textbook_zero_curve() -> None:
    # Par yield y semi-annual at every tenor => zero rate y (semi-annual) at coupon dates.
    y = 0.05
    quotes = [ParYieldQuote(t, y) for t in (0.5, 1, 2, 3, 5, 10, 30)]
    curve = bootstrap(REF, quotes)
    for t in (0.5, 1.0, 2.0, 5.0, 10.0, 30.0):
        assert curve.zero_rate(t, Compounding.SEMIANNUAL) == pytest.approx(y, abs=1e-12)


def test_short_par_yields_are_single_payments() -> None:
    curve = bootstrap(REF, [ParYieldQuote(0.25, 0.04)])
    assert curve.df(0.25) == pytest.approx(1 / (1 + 0.04 * 0.25), abs=1e-15)


def test_ois_curve_reprices_every_swap() -> None:
    quotes = sonia_quotes()
    curve = bootstrap(REF, quotes, "SONIA")
    assert max(abs(q.residual(curve)) / q.annuity(curve) for q in quotes) < 1e-12  # rate terms


def test_ois_swap_of_a_year_or_less_has_one_payment() -> None:
    q = OISQuote(Tenor.parse("6M"), 0.04, UK)
    _, dates = q.dates(REF)
    assert dates == [date(2025, 12, 1), date(2026, 6, 1)]


def test_inconsistent_quotes_are_reported() -> None:
    # A 2Y par yield of 300% cannot be repriced with a sensible discount factor.
    with pytest.raises(BootstrapError):
        bootstrap(REF, [ParYieldQuote(1, 0.04), ParYieldQuote(2, 3.0)])
    with pytest.raises(BootstrapError):
        bootstrap(REF, [ParYieldQuote(1, 0.04), ParYieldQuote(1, 0.05)])


def test_sonia_curve_matches_quantlib() -> None:
    ql = pytest.importorskip("QuantLib")
    ql_ref = ql.Date(REF.day, REF.month, REF.year)
    ql.Settings.instance().evaluationDate = ql_ref
    index = ql.Sonia()
    helpers = [
        ql.OISRateHelper(0, ql.Period(k), ql.QuoteHandle(ql.SimpleQuote(v)), index)
        for k, v in SONIA.items()
    ]
    theirs = ql.PiecewiseLogLinearDiscount(ql_ref, helpers, ql.Actual365Fixed())
    theirs.enableExtrapolation()  # both extend the last segment's forward rate flat
    ours = bootstrap(REF, sonia_quotes(), "SONIA")
    for t, df in zip(ours.times, ours.dfs, strict=True):
        assert df == pytest.approx(theirs.discount(float(t)), abs=1e-12)
    # And between pillars, on a fine grid out to 30 years.
    grid = np.linspace(0.01, 30, 400)
    worst = max(abs(ours.df(float(t)) - theirs.discount(float(t))) for t in grid)
    assert worst < 1e-12
    zero_bp = abs(ours.zero_rate(12.3) - theirs.zeroRate(12.3, ql.Continuous).rate()) * 1e4
    assert zero_bp < 1e-6
    assert math.isclose(theirs.nodes()[-1][1], float(ours.dfs[-1]), abs_tol=1e-12)
