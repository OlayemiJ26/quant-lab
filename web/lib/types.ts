// Shapes returned by the Quant Lab API (services/src/qlab_services/api).

export type Mode = "live" | "replay";

export interface CryptoRow {
  symbol: string;
  last: number | null;
  last_bar_end_ns: number | null;
  change_1h: number | null;
  change_24h: number | null;
  zscore_1h: number | null;
  volume_24h: number | null;
}

export interface DailyRow {
  series_id: string;
  label: string;
  obs_date: string | null;
  value: number | null;
  previous_date: string | null;
  change: number | null;
  change_unit: "bp" | "pct";
  source: string | null;
  published_ts_ns: number | null;
}

export interface Alert {
  kind: "stale_price" | "no_data" | "large_move" | "not_published" | "service";
  severity: "info" | "warning" | "critical";
  subject: string;
  message: string;
}

export interface Snapshot {
  as_of_ns: number;
  as_of: string;
  mode: Mode;
  venue: string;
  crypto: CryptoRow[];
  rates: DailyRow[];
  fx: DailyRow[];
  fx_note: string;
  alerts: Alert[];
  synthetic?: boolean;
}

export interface ServiceHealth {
  service?: string;
  status: string;
  error?: string;
  details?: Record<string, unknown>;
}

export interface Ops {
  synthetic?: boolean;
  recorded_at?: string;
  services: Record<string, ServiceHealth>;
  consumer_lag: Record<string, { topics?: Record<string, number>; total?: number; error?: string }>;
  kdb: {
    error?: string;
    rows?: Record<string, number>;
    memHeap?: number;
    memUsed?: number;
    memCap?: number;
    latency?: { count: number; p50: number | null; p95: number | null; p99: number | null };
  };
  storage: { error?: string; bytes?: number; files?: number; by_dataset?: Record<string, number> };
}

export interface LiveQuote {
  symbol: string;
  bid: number;
  ask: number;
  mid: number;
  spread_bps: number;
  received_ns: number;
  age_ms: number;
}

export interface LiveQuotes {
  as_of_ns: number;
  quotes: LiveQuote[];
}
