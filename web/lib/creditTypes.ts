// Shapes of /v1/credit, /v1/credit/cds, /v1/equities, /v1/vol/surface and /v1/vol/price.

export interface CreditCurvePoint {
  tenor: string; years: number; hqm_pct: number; treasury_pct: number; spread_bp: number;
}

export interface CdsName {
  code: string; rating: string; recovery: number; coupon_bp: number;
  spreads_bp: Record<string, number>;
  upfront_5y_pct: number; default_prob_5y_pct: number;
  survival: { years: number; prob: number }[];
  synthetic: true;
}

export interface CdsResult {
  name: string; rating: string; synthetic: true; side: string;
  trade_date: string; maturity: string; notional: number; coupon_bp: number; recovery: number;
  par_spread_bp: number; upfront_pct: number; upfront_amount: number; clean_price: number;
  value: number; accrued: number;
  legs: { protection: number; premium: number; accrual_on_default: number; rebate: number };
  risky_annuity: number;
  risk: { cs01: number; key_cs01: { tenor: string; cs01: number }[]; rec01: number; jump_to_default: number };
  coupons: { start: string; end: string; pay: string; year_fraction: number }[];
  discounting: string;
}

export interface CreditView {
  as_of: string; mode: string;
  hqm_month: string; treasury_day_for_spread: string; treasury_day_for_cds: string;
  curve: CreditCurvePoint[];
  history: { month: string; hqm_pct: Record<string, number>; spread_bp: Record<string, number> | null }[];
  names: CdsName[];
  cds: CdsResult;
  notices: string[];
}

export interface FactorStat {
  key: string; name: string;
  ann_return_pct: number | null; ann_vol_pct: number | null; ratio: number | null; max_drawdown_pct: number | null;
}

export interface Fundamentals {
  ticker: string; name: string;
  Revenue_ttm: number | null; OperatingIncome_ttm: number | null; NetIncome_ttm: number | null;
  ttm_basis?: string; revenue_growth_pct: number | null;
  operating_margin_pct: number | null; net_margin_pct: number | null;
  Cash: number | null; LongTermDebt: number | null; Equity: number | null; DilutedShares: number | null;
  net_debt: number | null; period_end: string | null; last_filed: string | null;
}

export interface EquitiesView {
  as_of: string; mode: string;
  factors: {
    window: string; first_day: string; last_day: string; days: number;
    factors: FactorStat[];
    growth: { dates: string[]; series: Record<string, (number | null)[]> };
    correlation: { keys: string[]; matrix: (number | null)[][] };
  };
  fundamentals: Fundamentals[];
  notices: string[];
}

export interface SmileFit {
  expiry: string; years: number; forward: number;
  quotes: { strike: number; k: number; mid: number; bid: number; ask: number; true: number; z: number }[];
  svi: Record<string, number>;
  svi_curve: { k: number; vol: number }[];
  rmse_vol_pct: number; butterfly_ok: boolean; min_g: number; wings_ok: boolean;
}

export interface VolSurface {
  as_of: string; mode: string;
  underlying: string; day: string; synthetic: true; spot: number; rate: number; div_yield: number;
  smiles: SmileFit[];
  calendar: { ok: boolean; worst_drop: number; range_k: [number, number] };
  heston: {
    fitted: Record<string, number>; true: Record<string, number>; rmse_vol_pct: number;
    rmse_by_expiry_pct: { expiry: string; rmse: number }[]; feller: number; evaluations: number; converged: boolean;
  };
  z_buckets: number[];
  notices: string[];
}

export interface VolPrice {
  underlying: string; synthetic: true; spot: number; strike: number; expiry_years: number;
  style: string; model: string; method: string; right: string; vol_pct: number; vol_from: string;
  price: number; std_error: number | null; reference: number | null; reference_from: string | null; variance_ratio?: number | null;
  greeks: Record<string, number | null> | null;
  convergence: { paths: number; price: number; std_error: number; error: number }[] | null;
  european?: number; barrier?: number; barrier_kind?: string; fixings?: number;
  geometric_closed_form?: number; plain_std_error?: number; note?: string;
}

/** Billions with one decimal, or a dash. */
export function bn(v: number | null): string {
  return v === null ? "–" : `${(v / 1e9).toFixed(1)}`;
}

/** Sequential blue (the palette's one-hue ramp), dark for low and light for high, on the dark
 *  panel: the lowest step sits nearest the surface. Returns fill and a readable ink. */
const RAMP = ["#0e3d7e", "#0f4a96", "#1757ac", "#1b64be", "#2370cd", "#257de0", "#338ced",
              "#519ced", "#6aabf1", "#84b9f3", "#9dc8f7", "#b6d5f8", "#cce3fd"];
export function sequential(v: number, lo: number, hi: number): { fill: string; ink: string } {
  const f = hi > lo ? Math.min(Math.max((v - lo) / (hi - lo), 0), 1) : 0.5;
  const i = Math.round(f * (RAMP.length - 1));
  return { fill: RAMP[i], ink: i >= 8 ? "#0d1117" : "#e6edf3" };
}

/** Diverging blue (positive) to red (negative) through the palette's dark neutral gray. */
function mix(a: string, b: string, t: number): string {
  const p = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const [x, y] = [p(a), p(b)];
  return `#${x.map((c, i) => Math.round(c + (y[i] - c) * t).toString(16).padStart(2, "0")).join("")}`;
}
export function diverging(v: number): string {
  const t = Math.min(Math.abs(v), 1);
  return v >= 0 ? mix("#383838", "#338ced", t) : mix("#383838", "#eb6263", t);
}
