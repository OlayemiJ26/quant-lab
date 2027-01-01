"""The FX page: spot, forwards, the option pricer, the smile and the carry table.

Three pairs, quoted as market convention (units of the second currency per one of the
first): EUR/USD, GBP/USD, EUR/GBP. Spot is the ECB euro reference rate (GBP/USD is EUR/USD
divided by EUR/GBP on the same day). Each currency is discounted on a Phase 2 curve:

    USD  US Treasury curve (no free USD swap quotes: a decision taken at sign-off)
    GBP  SONIA OIS curve built from the Bank of England's fitted curve
    EUR  ECB AAA government curve

Forwards follow covered interest parity on those curves exactly. Cross-currency basis is
not modelled, and government curves are not the curves dealers fund on, so forward points
differ from market points; the page says so. Option vols default to realised volatility
of ECB fixings; smile quotes are user-set and labelled as such: there is no free source of
FX implied volatility.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from qcore.curves import DiscountCurve, Tenor, add_tenor
from qcore.data.calendars import TARGET, UK, BusinessDayConvention, Calendar
from qcore.instruments.fx import carry, forward_outright, forward_points, realised_vol, spot_date
from qcore.models.garman_kohlhagen import (
    GKInputs,
    OptionType,
    Smile,
    SmileQuotes,
    atm_dns_strike,
    greeks,
    price,
)
from qlab_services.api.rates import CURVES, RatesService, latest_known

CURRENCY_CURVE = {"USD": "UST", "GBP": "SONIA", "EUR": "EURAAA"}
PAIRS = {"EURUSD": ("EUR", "USD"), "GBPUSD": ("GBP", "USD"), "EURGBP": ("EUR", "GBP")}
LADDER = ("1M", "2M", "3M", "6M", "9M", "1Y", "18M", "2Y")
VOL_WINDOWS = {"1M": 21, "3M": 63, "1Y": 252}
PIP = 1e-4
# Illustrative smile shape, used until the user sets their own. Not market data.
DEFAULT_RR25 = -0.005
DEFAULT_BF25 = 0.002

NOTICES = [
    "Spot: ECB euro reference rates (Source: ECB), about 14:15 CET; information only, "
    "not dealing rates.",
    "Forwards: covered interest parity on government (USD, EUR) and OIS (GBP) curves. "
    "Cross-currency basis is not modelled, so points differ from market points.",
    "No free source of FX implied volatility: option vols default to realised vol of ECB "
    "fixings, and smile quotes are user-set.",
]


def pair_fixings(by_series: dict[tuple[str, date], float], pair: str) -> dict[date, float]:
    usd = {d: v for (s, d), v in by_series.items() if s == "EURUSD.ECB"}
    gbp = {d: v for (s, d), v in by_series.items() if s == "EURGBP.ECB"}
    if pair == "EURUSD":
        return usd
    if pair == "EURGBP":
        return gbp
    return {d: usd[d] / gbp[d] for d in usd if d in gbp}


def calendar_for(pair: str) -> Calendar:
    return TARGET if pair.startswith("EUR") else UK


@dataclass(frozen=True)
class PairMarket:
    pair: str
    base: str  # the foreign currency (one unit of it is priced)
    quote: str  # the domestic currency (prices are in it)
    fixing_date: date
    spot: float
    spot_day: date
    dom: DiscountCurve
    foreign: DiscountCurve
    curve_dates: dict[str, str]
    fixings: list[float]  # oldest first, up to the fixing date

    def growth(self, curve: DiscountCurve, day: date) -> float:
        """Discount factor from the spot date to ``day``."""
        return curve.df_at(day) / curve.df_at(self.spot_day)

    def zero(self, curve: DiscountCurve, day: date) -> float:
        """Continuously compounded rate from spot to ``day``, ACT/365F."""
        t = (day - self.spot_day).days / 365
        return -math.log(self.growth(curve, day)) / t

    def delivery(self, tenor: str) -> date:
        cal = calendar_for(self.pair)
        return cal.adjust(
            add_tenor(self.spot_day, Tenor.parse(tenor)), BusinessDayConvention.MODIFIED_FOLLOWING
        )

    def forward(self, day: date) -> float:
        return forward_outright(self.spot, self.dom, self.foreign, self.spot_day, day)

    def vol(self, window: str) -> float | None:
        n = VOL_WINDOWS[window]
        x = self.fixings[-(n + 1) :]
        return realised_vol(x) if len(x) >= n // 2 else None


def _r(x: float | None, nd: int = 6) -> float | None:
    return None if x is None or not math.isfinite(x) else round(float(x), nd)


class FxService:
    def __init__(self, rates: RatesService):
        self.rates = rates

    def market(self, pair: str, as_of_ns: int) -> PairMarket:
        if pair not in PAIRS:
            raise ValueError(f"unknown pair {pair!r}; one of {', '.join(PAIRS)}")
        base, quote = PAIRS[pair]
        end = datetime.fromtimestamp(as_of_ns / 1e9, tz=UTC).date()
        obs = self.rates.store.daily(
            ["EURUSD.ECB", "EURGBP.ECB"], end - timedelta(days=400), end, as_of_ns
        )
        fix = pair_fixings(latest_known(obs), pair)
        if not fix:
            raise LookupError(f"no {pair} fixing known at this time")
        day = max(fix)
        cal = calendar_for(pair)
        curves = {}
        dates = {}
        for ccy in (base, quote):
            build = self.rates.build(self.rates.inputs(CURRENCY_CURVE[ccy], as_of_ns))
            curves[ccy] = build.curve
            dates[ccy] = f"{CURVES[CURRENCY_CURVE[ccy]].name}, {build.day.isoformat()}"
        return PairMarket(
            pair, base, quote, day, fix[day], spot_date(day, cal), curves[quote], curves[base],
            dates, [fix[d] for d in sorted(fix)],
        )  # fmt: skip

    def view(self, pair: str, as_of_ns: int) -> dict[str, Any]:
        m = self.market(pair, as_of_ns)
        ladder = []
        for tenor in LADDER:
            d = m.delivery(tenor)
            fwd = m.forward(d)
            ladder.append(
                {
                    "tenor": tenor,
                    "delivery": d.isoformat(),
                    "rate_base": _r(m.zero(m.foreign, d) * 100, 4),
                    "rate_quote": _r(m.zero(m.dom, d) * 100, 4),
                    "outright": _r(fwd, 6),
                    "points": _r(forward_points(m.spot, fwd, PIP), 2),
                }
            )
        one_year = m.delivery("1Y")
        gap = (m.zero(m.dom, one_year) - m.zero(m.foreign, one_year)) * 1e4
        return {
            "pair": pair,
            "base": m.base,
            "quote": m.quote,
            "fixing_date": m.fixing_date.isoformat(),
            "spot_date": m.spot_day.isoformat(),
            "curves": m.curve_dates,
            "tiles": {
                "spot": _r(m.spot),
                "forward_1y": _r(m.forward(one_year)),
                "points_1y": _r(forward_points(m.spot, m.forward(one_year), PIP), 2),
                "rate_gap_1y_bp": _r(gap, 2),
                "realised_vol": {
                    w: _r(None if (v := m.vol(w)) is None else v * 100, 3) for w in VOL_WINDOWS
                },
            },
            "ladder": ladder,
            "carry": self.carry_table(as_of_ns),
            "option": self.option(pair, as_of_ns),
            "notices": NOTICES,
        }

    def carry_table(self, as_of_ns: int) -> list[dict[str, Any]]:
        rows = []
        for pair in PAIRS:
            try:
                m = self.market(pair, as_of_ns)
            except LookupError:
                continue
            d = m.delivery("3M")
            c = carry(m.zero(m.foreign, d), m.zero(m.dom, d))  # long the base, funded in the quote
            v = m.vol("3M")
            rows.append(
                {
                    "pair": pair,
                    "position": f"long {m.base}, funded in {m.quote}",
                    "carry_pct": _r(c * 100, 3),
                    "realised_vol_3m_pct": _r(None if v is None else v * 100, 3),
                    "carry_to_vol": _r(None if not v else c / v, 3),
                }
            )
        return rows

    def option(
        self,
        pair: str,
        as_of_ns: int,
        expiry: str = "3M",
        strike: float | None = None,
        vol: float | None = None,
        kind: str = "call",
        notional: float = 1_000_000.0,
        atm: float | None = None,
        rr25: float | None = None,
        bf25: float | None = None,
    ) -> dict[str, Any]:
        """A European option on ``notional`` units of the base currency, premium in the
        quote currency. Vols are decimals; ``vol`` None uses the smile at the strike."""
        m = self.market(pair, as_of_ns)
        t_exp = Tenor.parse(expiry)
        if t_exp.months is None and t_exp.unit != "W":
            raise ValueError("expiry must be weeks, months or years, such as 1W, 3M, 1Y")
        cal = calendar_for(pair)
        expiry_day = cal.adjust(add_tenor(m.fixing_date, t_exp), BusinessDayConvention.FOLLOWING)
        delivery = spot_date(expiry_day, cal)
        t = (expiry_day - m.fixing_date).days / 365
        df_dom, df_for = m.growth(m.dom, delivery), m.growth(m.foreign, delivery)
        forward = m.spot * df_for / df_dom
        realised = m.vol("3M") or 0.08
        user_atm = atm is not None
        smile_quotes = SmileQuotes(
            atm if atm is not None else realised,
            DEFAULT_RR25 if rr25 is None else rr25,
            DEFAULT_BF25 if bf25 is None else bf25,
        )
        smile = Smile.from_quotes(smile_quotes, forward, t)
        k = strike if strike is not None else atm_dns_strike(forward, smile_quotes.atm, t)
        sigma = vol if vol is not None else smile.vol(k)
        ot = OptionType(kind)
        x = GKInputs(m.spot, k, t, df_dom, df_for, sigma)
        rd, rf = -math.log(df_dom) / t, -math.log(df_for) / t
        p = price(ot, x)
        g = greeks(ot, x, rd, rf)
        lo, hi = min(smile.strikes.values()), max(smile.strikes.values())
        width = hi - lo
        grid = [lo - 0.25 * width + i * 1.5 * width / 40 for i in range(41)]
        return {
            "pair": pair,
            "kind": ot.value,
            "expiry": expiry,
            "expiry_date": expiry_day.isoformat(),
            "delivery_date": delivery.isoformat(),
            "years": _r(t, 6),
            "notional": notional,
            "notional_ccy": m.base,
            "premium_ccy": m.quote,
            "spot": _r(m.spot),
            "forward": _r(forward),
            "strike": _r(k),
            "strike_is_atm": strike is None,
            "vol_pct": _r(sigma * 100, 4),
            "vol_from": "user-set" if vol is not None else "smile at the strike",
            "premium": round(p * notional, 2),
            "premium_pips": _r(p / PIP, 2),
            "premium_pct_of_notional": _r(p / m.spot * 100, 4),
            "greeks": {
                "spot_delta": round(g.spot_delta * notional, 2),  # base currency units
                "forward_delta": _r(g.forward_delta, 6),
                "gamma_per_1pct": round(
                    g.gamma * notional * m.spot / 100, 2
                ),  # delta change, base units
                "vega_per_vol_point": round(g.vega * notional / 100, 2),  # quote currency
                "theta_per_day": round(g.theta * notional / 365, 2),  # quote currency
            },
            "smile": {
                "atm_pct": _r(smile_quotes.atm * 100, 4),
                "rr25_pct": _r(smile_quotes.rr25 * 100, 4),
                "bf25_pct": _r(smile_quotes.bf25 * 100, 4),
                "atm_from": "user-set" if user_atm else "realised vol, 3 months of ECB fixings",
                "rr_bf_from": "user-set"
                if rr25 is not None or bf25 is not None
                else "illustrative default, not market data",
                "pillars": [
                    {"label": lab, "strike": _r(smile.strikes[lab]), "vol_pct": _r(v * 100, 4)}
                    for lab, v in sorted(smile.pillars.items(), key=lambda kv: smile.strikes[kv[0]])
                ],
                "curve": [
                    {"strike": _r(s), "vol_pct": _r(smile.vol(s) * 100, 4)} for s in grid if s > 0
                ],
            },
        }
