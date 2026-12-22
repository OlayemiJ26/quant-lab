// Number and time formatting for the dashboard. No imports, so `node --test` can load it.

const MINUS = "\u2212";

function signed(text: string, value: number): string {
  if (value > 0) return `+${text}`;
  if (value < 0) return `${MINUS}${text.replace("-", "")}`;
  return text;
}

/** Prices: 2 decimals from 10 up, 4 below (0.9821, 2.1840, 41.86, 96,412.50). */
export function price(v: number | null): string {
  if (v === null) return "–";
  const dp = Math.abs(v) >= 10 ? 2 : 4;
  return v.toLocaleString("en-GB", { minimumFractionDigits: dp, maximumFractionDigits: dp });
}

/** A fraction as a signed percentage: 0.0042 -> "+0.42%". */
export function pctFromFraction(v: number | null, dp = 2): string {
  return v === null ? "–" : pct(v * 100, dp);
}

/** Already in percent: 0.21 -> "+0.21%". */
export function pct(v: number | null, dp = 2): string {
  if (v === null) return "–";
  const r = Number(v.toFixed(dp));
  return signed(`${Math.abs(r).toFixed(dp)}%`, r);
}

/** Basis points, whole: 3.6 -> "+4"; zero shows "0". */
export function bp(v: number | null): string {
  if (v === null) return "–";
  const r = Math.round(v);
  return r === 0 ? "0" : signed(String(Math.abs(r)), r);
}

export function zscore(v: number | null): string {
  if (v === null) return "–";
  const r = Number(v.toFixed(1));
  return r === 0 ? "0.0" : signed(Math.abs(r).toFixed(1), r);
}

/** 2_410_000_000 -> "2.41bn", 612_400_000 -> "612m", 96_000 -> "96k". */
export function compact(v: number | null): string {
  if (v === null) return "–";
  const a = Math.abs(v);
  if (a >= 1e9) return `${(v / 1e9).toFixed(2)}bn`;
  if (a >= 1e6) return `${(v / 1e6).toFixed(a >= 1e7 ? 0 : 1)}m`;
  if (a >= 1e3) return `${(v / 1e3).toFixed(a >= 1e4 ? 0 : 1)}k`;
  return v.toFixed(0);
}

export function bytes(v: number | null | undefined): string {
  if (v === null || v === undefined) return "–";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let x = v;
  let i = 0;
  while (x >= 1024 && i < units.length - 1) {
    x /= 1024;
    i += 1;
  }
  return `${x.toFixed(x >= 100 || i === 0 ? 0 : 1)} ${units[i]}`;
}

export function rate(v: number | null): string {
  return v === null ? "–" : `${v.toFixed(2)}%`;
}

export function fxRate(v: number | null): string {
  return v === null ? "–" : v.toFixed(v >= 100 ? 2 : 4);
}

/** "2025-12-17" -> "17 Dec". */
export function shortDate(iso: string | null): string {
  if (iso === null) return "–";
  const d = new Date(`${iso}T00:00:00Z`);
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}

/** "2025-12-22T14:32:07.418123456Z" -> "14:32:07.418 UTC". */
export function clock(iso: string): string {
  const m = /T(\d{2}:\d{2}:\d{2})(?:\.(\d{1,3}))?/.exec(iso);
  if (m === null) return iso;
  return `${m[1]}.${(m[2] ?? "000").padEnd(3, "0")} UTC`;
}

/** Nanoseconds between two times as "0.4 s", "12 s", "5 min", "3 h". */
export function age(fromNs: number, toNs: number): string {
  const s = (toNs - fromNs) / 1e9;
  if (s < 0) return "0 s";
  if (s < 10) return `${s.toFixed(1)} s`;
  if (s < 120) return `${Math.round(s)} s`;
  if (s < 7200) return `${Math.round(s / 60)} min`;
  return `${Math.round(s / 3600)} h`;
}

export function ms(ns: number | null | undefined): string {
  if (ns === null || ns === undefined) return "–";
  return `${Math.round(ns / 1e6).toLocaleString("en-GB")} ms`;
}

/** The colour class for a signed move: up blue, down orange (readable for colour-blind users). */
export function tone(v: number | null): "up" | "down" | "flat" {
  if (v === null || v === 0) return "flat";
  return v > 0 ? "up" : "down";
}
