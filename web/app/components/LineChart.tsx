"use client";

import { useId, useMemo, useState } from "react";

import { ticks } from "@/lib/ratesTypes";

// Chart colours: the reference palette's dark steps for blue, orange and aqua, checked with
// the dataviz validator on the panel colour (#161b22): all pairs pass for normal and
// colour-blind vision. Every line also carries a direct label, so colour is never alone.
export const SERIES = ["#338ced", "#e76624", "#00a888"] as const;

export interface Line { name: string; xs: number[]; ys: number[]; color: string; dashed?: boolean }
export interface Dots { name: string; points: { x: number; y: number; label: string }[] }

const W = 720;
const H = 300;
const M = { top: 16, right: 132, bottom: 34, left: 48 };

/** Lines over a shared x axis, optional dots, a crosshair with every series' value. */
export function LineChart({ lines, dots, xLabel, yUnit, xFormat, yFormat, ariaLabel, fromZero = true }: {
  lines: Line[];
  dots?: Dots;
  xLabel: string;
  yUnit: string;
  xFormat: (x: number) => string;
  yFormat: (y: number) => string;
  ariaLabel: string;
  fromZero?: boolean; // start the x axis at 0 (maturities) or at the data (strikes)
}) {
  const clip = useId();
  const [hover, setHover] = useState<number | null>(null);
  const { x0, x1, y0, y1 } = useMemo(() => {
    const xs = lines.flatMap((l) => l.xs).concat(dots?.points.map((p) => p.x) ?? []);
    const ys = lines.flatMap((l) => l.ys).concat(dots?.points.map((p) => p.y) ?? []);
    const lo = Math.min(...ys);
    const hi = Math.max(...ys);
    const pad = (hi - lo) * 0.08 || 0.1;
    return { x0: fromZero ? 0 : Math.min(...xs), x1: Math.max(...xs), y0: lo - pad, y1: hi + pad };
  }, [lines, dots, fromZero]);
  const iw = W - M.left - M.right;
  const ih = H - M.top - M.bottom;
  const sx = (x: number) => M.left + ((x - x0) / (x1 - x0 || 1)) * iw;
  const sy = (y: number) => M.top + (1 - (y - y0) / (y1 - y0 || 1)) * ih;
  const yt = ticks(y0, y1, 5).filter((t) => t >= y0 && t <= y1);
  const xt = ticks(x0, x1, 6).filter((t) => t >= x0 && t <= x1);
  const base = lines[0];
  const i = hover;

  // Direct labels at the right-hand ends, nudged apart so they do not collide.
  const ends = lines
    .map((l) => ({ name: l.name, color: l.color, y: sy(l.ys[l.ys.length - 1]) }))
    .sort((a, b) => a.y - b.y);
  for (let k = 1; k < ends.length; k++) ends[k].y = Math.max(ends[k].y, ends[k - 1].y + 14);

  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const x = x0 + ((e.clientX - r.left) / r.width) * (x1 - x0);
    let best = 0;
    base.xs.forEach((v, k) => { if (Math.abs(v - x) < Math.abs(base.xs[best] - x)) best = k; });
    setHover(best);
  };

  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={ariaLabel}>
        <defs>
          <clipPath id={clip}><rect x={M.left} y={M.top} width={iw} height={ih} /></clipPath>
        </defs>
        {yt.map((t) => (
          <g key={`y${t}`}>
            <line x1={M.left} x2={M.left + iw} y1={sy(t)} y2={sy(t)} className="grid" />
            <text x={M.left - 8} y={sy(t) + 4} className="tick" textAnchor="end">{yFormat(t)}</text>
          </g>
        ))}
        {xt.map((t) => (
          <text key={`x${t}`} x={sx(t)} y={H - M.bottom + 18} className="tick" textAnchor="middle">
            {xFormat(t)}
          </text>
        ))}
        <text x={M.left + iw / 2} y={H - 4} className="tick" textAnchor="middle">{xLabel}</text>
        <text x={12} y={M.top + 4} className="tick">{yUnit}</text>
        <g clipPath={`url(#${clip})`}>
          {lines.map((l) => (
            <polyline key={l.name} fill="none" stroke={l.color} strokeWidth={2}
                      strokeDasharray={l.dashed ? "6 4" : undefined} strokeLinejoin="round"
                      points={l.xs.map((x, k) => `${sx(x)},${sy(l.ys[k])}`).join(" ")} />
          ))}
          {dots?.points.map((p) => (
            <circle key={p.label} cx={sx(p.x)} cy={sy(p.y)} r={4.5} className="dot" />
          ))}
        </g>
        {ends.map((e) => (
          <text key={e.name} x={M.left + iw + 8} y={e.y + 4} className="end-label">
            <tspan fill={e.color}>■</tspan> {e.name}
          </text>
        ))}
        {i !== null && (
          <g pointerEvents="none">
            <line x1={sx(base.xs[i])} x2={sx(base.xs[i])} y1={M.top} y2={M.top + ih} className="cross" />
            {lines.map((l) => (
              <circle key={l.name} cx={sx(l.xs[i])} cy={sy(l.ys[i])} r={4} fill={l.color} className="ring" />
            ))}
          </g>
        )}
        <rect x={M.left} y={M.top} width={iw} height={ih} fill="transparent"
              onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
      </svg>
      {i !== null && (
        <div className="tip" style={{ left: `${(sx(base.xs[i]) / W) * 100}%` }}>
          <div className="strong">{xFormat(base.xs[i])}</div>
          {lines.map((l) => (
            <div key={l.name}><span style={{ color: l.color }}>■</span> {l.name} <span className="mono">{yFormat(l.ys[i])}</span></div>
          ))}
        </div>
      )}
      {dots && (
        <p className="legend small muted"><span className="dot-key" aria-hidden /> {dots.name}</p>
      )}
    </div>
  );
}
