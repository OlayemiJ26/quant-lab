"use client";

import { useState } from "react";

import { ticks } from "@/lib/ratesTypes";
import { SERIES } from "./LineChart";

/** One signed measure by category: bars grow from a zero line, hover shows the value. */
export function BarChart({ bars, format, unit, ariaLabel }: {
  bars: { label: string; value: number }[];
  format: (v: number) => string;
  unit: string;
  ariaLabel: string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 720;
  const H = 200;
  const M = { top: 12, right: 12, bottom: 30, left: 64 };
  const iw = W - M.left - M.right;
  const ih = H - M.top - M.bottom;
  const vals = bars.map((b) => b.value);
  const lo = Math.min(0, ...vals);
  const hi = Math.max(0, ...vals);
  const yt = ticks(lo, hi, 4);
  const y0 = Math.min(lo, yt[0] ?? lo);
  const y1 = Math.max(hi, yt[yt.length - 1] ?? hi);
  const sy = (v: number) => M.top + (1 - (v - y0) / (y1 - y0 || 1)) * ih;
  const slot = iw / Math.max(bars.length, 1);
  const bw = Math.max(Math.min(slot - 2, 28), 2); // 2px gap between neighbours
  return (
    <div className="chart">
      <p className="muted small chart-unit">{unit}</p>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={ariaLabel}>
        {yt.map((t) => (
          <g key={t}>
            <line x1={M.left} x2={M.left + iw} y1={sy(t)} y2={sy(t)} className={t === 0 ? "zero" : "grid"} />
            <text x={M.left - 8} y={sy(t) + 4} className="tick" textAnchor="end">{format(t)}</text>
          </g>
        ))}
        {bars.map((b, k) => {
          const x = M.left + k * slot + (slot - bw) / 2;
          const top = sy(Math.max(b.value, 0));
          const h = Math.max(Math.abs(sy(b.value) - sy(0)), 1);
          return (
            <g key={b.label}>
              <rect x={x} y={top} width={bw} height={h} rx={Math.min(4, bw / 2)} fill={SERIES[0]}
                    opacity={hover === null || hover === k ? 1 : 0.55} />
              {(bars.length <= 12 || k % Math.ceil(bars.length / 12) === 0) && (
                <text x={x + bw / 2} y={H - M.bottom + 16} className="tick" textAnchor="middle">{b.label}</text>
              )}
              <rect x={M.left + k * slot} y={M.top} width={slot} height={ih} fill="transparent"
                    onPointerEnter={() => setHover(k)} onPointerLeave={() => setHover(null)} />
            </g>
          );
        })}
      </svg>
      {hover !== null && (
        <div className="tip" style={{ left: `${((M.left + (hover + 0.5) * slot) / W) * 100}%` }}>
          <span className="strong">{bars[hover].label}</span> <span className="mono">{format(bars[hover].value)}</span>
        </div>
      )}
    </div>
  );
}
