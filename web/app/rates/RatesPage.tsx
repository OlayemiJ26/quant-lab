"use client";

import { useState } from "react";

import { STATIC } from "@/lib/dataMode";
import { bp, shortDate, zscore } from "@/lib/format";
import { type RatesView, type SwapResult, money, tagClass } from "@/lib/ratesTypes";
import { useAsOf } from "../components/asOf";
import { BarChart } from "../components/BarChart";
import { LineChart, SERIES } from "../components/LineChart";
import { Notice, Panel } from "../components/Panel";
import { TopBar } from "../components/TopBar";
import { useApi } from "../components/useApi";

const CURVES = [
  { key: "UST", label: "US Treasury" },
  { key: "SONIA", label: "SONIA OIS" },
  { key: "EURAAA", label: "EUR AAA" },
] as const;

const years = (t: number) => (t === 0 ? "0" : t < 1 ? `${Math.round(t * 12)}M` : `${t}Y`);
const pct2 = (v: number | null) => (v === null ? "–" : `${v.toFixed(2)}%`);
const pct3 = (v: number | null) => (v === null ? "–" : `${v.toFixed(3)}%`);

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="tile">
      <div className="muted small">{label}</div>
      <div className="big mono">{value}</div>
      {sub && <div className="muted small">{sub}</div>}
    </div>
  );
}

export function RatesPage() {
  const { mode, query } = useAsOf();
  const [curve, setCurve] = useState<(typeof CURVES)[number]["key"]>("UST");
  const sep = query ? "&" : "?";
  const view = useApi<RatesView>(`v1/rates${query}${sep}curve=${curve}`);
  const v = view.data;

  return (
    <>
      <TopBar title="Rates" asOfIso={v?.as_of ?? null} />
      <div className="switch inline" role="group" aria-label="Curve">
        {CURVES.filter((c) => !(STATIC && c.key === "SONIA")).map((c) => (
          <button key={c.key} type="button" className={curve === c.key ? "on" : ""}
                  aria-pressed={curve === c.key} onClick={() => setCurve(c.key)}>{c.label}</button>
        ))}
      </div>
      {view.error && <Notice kind="error">Rates unavailable: {view.error}</Notice>}
      {view.loading && !v && <Notice>Loading the curve…</Notice>}
      {mode === "replay" && v && !STATIC && (
        <Notice>Replay: only values published by {v.as_of.replace("T", " ").slice(0, 16)} UTC are used.</Notice>
      )}
      {v && (
        <>
          <div className="tiles">
            <Tile label={`2-year ${v.tiles.rate_kind}`} value={pct3(v.tiles.two_year)} sub={`${v.name}, ${shortDate(v.date)}`} />
            <Tile label={`10-year ${v.tiles.rate_kind}`} value={pct3(v.tiles.ten_year)} sub={`${v.name}, ${shortDate(v.date)}`} />
            <Tile label="2s10s" value={`${bp(v.tiles.s2s10_bp)} bp`}
                  sub={v.tiles.s2s10_zscore === null ? "z-score needs 20 days of history"
                    : `z-score ${zscore(v.tiles.s2s10_zscore)} over ${v.tiles.s2s10_history_points} days`} />
            <Tile label="NSS fit error" value={`${v.tiles.nss_rmse_bp.toFixed(2)} bp`}
                  sub={`RMSE on ${v.chart.input_kind === "par yield" ? "par yields" : "zero rates"}`} />
          </div>

          <div className="row">
            <Panel title="Curve" flex="2 1 640px" table={false}
                   note={`${v.chart.input_kind}s as dots · zero and forward continuously compounded`}>
              <LineChart
                ariaLabel={`${v.name} curve on ${v.date}: NSS zero and forward rates from 3 months to ${v.chart.times.at(-1)} years`}
                xLabel="Maturity (years)" yUnit="%" xFormat={years} yFormat={(y) => y.toFixed(2)}
                lines={[
                  { name: "NSS zero", xs: v.chart.times, ys: v.chart.nss_zero, color: SERIES[0] },
                  { name: "NSS forward", xs: v.chart.times, ys: v.chart.nss_forward, color: SERIES[1] },
                  ...(v.chart.reference_zero
                    ? [{ name: "ECB fit", xs: v.chart.times, ys: v.chart.reference_zero, color: SERIES[2], dashed: true }]
                    : []),
                ]}
                dots={{
                  name: `Market ${v.chart.input_kind}s${v.curve === "SONIA" ? " (read off the Bank of England's OIS curve)" : ""}`,
                  points: v.chart.inputs.map((p) => ({ x: p.years, y: p.rate, label: p.tenor })),
                }}
              />
              <p className="muted small">
                {v.fit.max_reprice_error_bp === 0
                  ? "The exact curve reprices every input exactly."
                  : `The exact curve reprices every input to within ${v.fit.max_reprice_error_bp.toExponential(1)} bp.`}
                {v.chart.reference_name && " The ECB's own fit is dashed; ours should lie on it."}
              </p>
            </Panel>
            <Panel title="Butterflies" flex="1 1 300px"
                   note="2 × belly − wings, bp; z-score over the last year">
              <table className="t">
                <thead><tr><th scope="col">Fly</th><th scope="col" className="r">Level</th><th scope="col" className="r">z</th></tr></thead>
                <tbody>
                  {v.flies.map((f) => (
                    <tr key={f.name}>
                      <th scope="row">{f.name}</th>
                      <td className="n">{bp(f.value_bp)}</td>
                      <td className={`n ${f.zscore !== null && Math.abs(f.zscore) >= 2 ? "hot" : ""}`}>{zscore(f.zscore)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
          </div>

          <div className="row">
            <Panel title={`Carry and roll-down, ${v.carry.horizon_months} months`} flex="1 1 420px"
                   note={`par bond at each tenor, funded at ${pct2(v.carry.funding_rate)} (${v.carry.funding_from})`}>
              <table className="t">
                <thead>
                  <tr><th scope="col">Tenor</th><th scope="col" className="r">Carry</th>
                      <th scope="col" className="r">Roll-down</th><th scope="col" className="r">Total (bp)</th></tr>
                </thead>
                <tbody>
                  {v.carry.rows.map((r) => (
                    <tr key={r.tenor}>
                      <th scope="row">{r.tenor}</th>
                      <td className="n">{r.carry_bp.toFixed(1)}</td>
                      <td className="n">{r.roll_bp.toFixed(1)}</td>
                      <td className="n strong">{r.total_bp.toFixed(1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
            {STATIC ? (
              <Panel title="SONIA swap pricer" flex="2 1 560px" table={false}>
                <p className="muted small">
                  The SONIA curve and swap pricer run on the live server. They are built from the Bank of
                  England's yield-curve spreadsheets, which are not republished in this recorded copy.
                </p>
              </Panel>
            ) : (
              <SwapPricer query={query} />
            )}
          </div>

          {v.rich_cheap && <RichCheap rc={v.rich_cheap} />}
          <div className="sources small muted">{v.notices.map((n) => <p key={n}>{n}</p>)}</div>
        </>
      )}
    </>
  );
}

function SwapPricer({ query }: { query: string }) {
  const [form, setForm] = useState({ tenor: "10Y", notional: "10000000", fixed: "", side: "pay" });
  const [sent, setSent] = useState(form);
  const params = new URLSearchParams({ tenor: sent.tenor, notional: sent.notional, side: sent.side });
  if (sent.fixed) params.set("fixed_rate", sent.fixed);
  const sep = query ? "&" : "?";
  const swap = useApi<SwapResult>(`v1/rates/swap${query}${sep}${params.toString()}`);
  const s = swap.data;
  return (
    <Panel title="SONIA swap pricer" flex="2 1 560px" table={false}
           note="spot start, priced off the SONIA curve">
      <form className="form" onSubmit={(e) => { e.preventDefault(); setSent(form); }}>
        <label>Tenor
          <select value={form.tenor} disabled={STATIC} onChange={(e) => setForm({ ...form, tenor: e.target.value })}>
            {["1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "25Y"].map((t) => <option key={t}>{t}</option>)}
          </select>
        </label>
        <label>Notional (GBP)
          <input inputMode="numeric" value={form.notional} disabled={STATIC}
                 onChange={(e) => setForm({ ...form, notional: e.target.value.replace(/[^0-9]/g, "") })} />
        </label>
        <label>Fixed rate (%)
          <input inputMode="decimal" placeholder="par" value={form.fixed} disabled={STATIC}
                 onChange={(e) => setForm({ ...form, fixed: e.target.value.replace(/[^0-9.-]/g, "") })} />
        </label>
        <label>We
          <select value={form.side} disabled={STATIC} onChange={(e) => setForm({ ...form, side: e.target.value })}>
            <option value="pay">pay fixed</option><option value="receive">receive fixed</option>
          </select>
        </label>
        <button type="submit" disabled={STATIC}>Price</button>
      </form>
      {swap.error && <Notice kind="error">{swap.error}</Notice>}
      {s && (
        <>
          <div className="figures">
            <div><span className="muted small">Par rate</span><span className="mono">{s.par_rate.toFixed(4)}%</span></div>
            <div><span className="muted small">Fixed rate</span><span className="mono">{s.fixed_rate.toFixed(4)}%</span></div>
            <div><span className="muted small">PV (GBP)</span><span className="mono">{money(s.pv)}</span></div>
            <div><span className="muted small">DV01 (GBP)</span><span className="mono">{money(s.dv01)}</span></div>
          </div>
          <BarChart
            ariaLabel={`Key-rate DV01 of the ${s.tenor} swap by curve pillar`}
            unit="GBP per bp" format={(x) => money(x)}
            bars={s.key_rate_dv01.map((k) => ({ label: k.tenor, value: k.dv01 }))}
          />
          <p className="muted small">
            Key-rate DV01s (each input rate down 1 bp on its own) add up to {money(s.key_rate_sum)}, against a
            parallel DV01 of {money(s.dv01)}. Positive means the position gains when rates fall. {s.convention}.
          </p>
        </>
      )}
    </Panel>
  );
}

function RichCheap({ rc }: { rc: NonNullable<RatesView["rich_cheap"]> }) {
  const [all, setAll] = useState(false);
  const rows = all ? rc.rows : [...rc.rows.slice(0, 8), ...rc.rows.slice(-8)];
  return (
    <Panel title="Rich and cheap Treasuries" flex="1 1 100%"
           note={rc.date ? `${rc.rows.length} notes and bonds, 1 to 30 years, prices of ${shortDate(rc.date)} · ${rc.days_of_history} days of history` : rc.note}>
      <div className="scroll">
        <table className="t">
          <thead>
            <tr>
              <th scope="col">CUSIP</th><th scope="col" className="r">Coupon</th><th scope="col">Maturity</th>
              <th scope="col" className="r">Price</th><th scope="col" className="r">Yield</th>
              <th scope="col" className="r" title="Market yield minus the fitted curve's yield for the same cash flows">Spread (bp)</th>
              <th scope="col" className="r">z</th><th scope="col">Tag</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, k) => (
              <tr key={r.cusip} className={!all && k === 8 ? "gap-above" : undefined}>
                <th scope="row" className="mono">{r.cusip}</th>
                <td className="n">{r.coupon.toFixed(3)}%</td>
                <td>{r.maturity}</td>
                <td className="n">{r.price.toFixed(4)}</td>
                <td className="n">{r.yield.toFixed(3)}%</td>
                <td className="n">{r.spread_bp.toFixed(1)}</td>
                <td className="n">{zscore(r.zscore)}</td>
                <td>{r.tag ? <span className={`pill ${tagClass(r.tag)}`}>{r.tag}</span> : <span className="muted">–</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="pad muted small">
        {all ? "All bonds, cheapest first." : "The 8 cheapest and 8 richest against the curve."}{" "}
        <button type="button" className="link" onClick={() => setAll((a) => !a)}>{all ? "Show fewer" : `Show all ${rc.rows.length}`}</button>
        {rc.rule && <> · {rc.rule}.</>}
      </p>
    </Panel>
  );
}
