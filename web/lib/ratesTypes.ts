// Shapes of /v1/rates, /v1/rates/swap, /v1/fx and /v1/fx/option, and chart helpers.
// No imports, so `node --test` can load it.

export interface CurveInput { tenor: string; years: number; rate: number }

export interface RatesView {
  curve: "UST" | "SONIA" | "EURAAA";
  name: string;
  date: string;
  mode: "live" | "replay";
  as_of: string;
  tiles: {
    two_year: number; ten_year: number; rate_kind: string;
    s2s10_bp: number; s2s10_zscore: number | null; s2s10_history_points: number;
    nss_rmse_bp: number;
  };
  chart: {
    times: number[]; nss_zero: number[]; nss_forward: number[]; curve_zero: number[];
    inputs: CurveInput[]; input_kind: string;
    reference_zero?: number[]; reference_name?: string;
  };
  fit: { max_reprice_error_bp: number; residuals_bp: { tenor: string; bp: number }[] | null };
  carry: {
    horizon_months: number; funding_rate: number; funding_from: string;
    rows: { tenor: string; carry_bp: number; roll_bp: number; total_bp: number }[];
  };
  flies: { name: string; legs: string[]; value_bp: number; zscore: number | null; history_points: number }[];
  rich_cheap: null | {
    date: string | null; days_of_history?: number; rule?: string; note?: string;
    rows: {
      cusip: string; type: string; coupon: number; maturity: string; price: number; yield: number;
      spread_bp: number; zscore: number | null; history_points: number; tag: "Rich" | "Fair" | "Cheap" | null;
    }[];
  };
  notices: string[];
}

export interface SwapResult {
  date: string; tenor: string; notional: number; pay_fixed: boolean;
  fixed_rate: number; par_rate: number; pv: number; dv01: number;
  key_rate_dv01: { tenor: string; dv01: number }[]; key_rate_sum: number; convention: string;
}

export interface OptionResult {
  pair: string; kind: "call" | "put"; expiry: string; expiry_date: string; delivery_date: string;
  years: number; notional: number; notional_ccy: string; premium_ccy: string;
  spot: number; forward: number; strike: number; strike_is_atm: boolean;
  vol_pct: number; vol_from: string; premium: number; premium_pips: number; premium_pct_of_notional: number;
  greeks: { spot_delta: number; forward_delta: number; gamma_per_1pct: number; vega_per_vol_point: number; theta_per_day: number };
  smile: {
    atm_pct: number; rr25_pct: number; bf25_pct: number; atm_from: string; rr_bf_from: string;
    pillars: { label: string; strike: number; vol_pct: number }[];
    curve: { strike: number; vol_pct: number }[];
  };
}

export interface FxView {
  pair: "EURUSD" | "GBPUSD" | "EURGBP"; base: string; quote: string;
  fixing_date: string; spot_date: string; curves: Record<string, string>;
  mode: "live" | "replay"; as_of: string;
  tiles: {
    spot: number; forward_1y: number; points_1y: number; rate_gap_1y_bp: number;
    realised_vol: Record<"1M" | "3M" | "1Y", number | null>;
  };
  ladder: { tenor: string; delivery: string; rate_base: number; rate_quote: number; outright: number; points: number }[];
  carry: { pair: string; position: string; carry_pct: number; realised_vol_3m_pct: number | null; carry_to_vol: number | null }[];
  option: OptionResult;
  notices: string[];
}

/** "Nice" axis ticks: steps of 1, 2 or 5 times a power of ten, from the step at or below
 *  `lo` up to the last step at or below `hi`. */
export function ticks(lo: number, hi: number, target = 5): number[] {
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return [];
  if (hi === lo) { hi = lo + 1; lo = lo - 1; }
  const raw = (hi - lo) / target;
  const p = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * p).find((s) => raw <= s) ?? 10 * p;
  const out: number[] = [];
  for (let v = Math.floor(lo / step) * step; v <= hi + step * 1e-9; v += step) {
    out.push(Number(v.toFixed(10)));
  }
  return out;
}

/** The tag for a bond's spread z-score, as the API applies it. */
export function tagClass(tag: string | null): string {
  return tag === "Cheap" ? "good" : tag === "Rich" ? "warn" : "info";
}

/** 10_000_000 -> "10,000,000"; negatives with a true minus sign. */
export function money(v: number, dp = 0): string {
  const s = Math.abs(v).toLocaleString("en-GB", { minimumFractionDigits: dp, maximumFractionDigits: dp });
  return v < 0 ? `\u2212${s}` : s;
}
