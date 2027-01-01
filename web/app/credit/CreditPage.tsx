"use client";

import { useState } from "react";

import { type CdsResult, type CreditView } from "@/lib/creditTypes";
import { STATIC } from "@/lib/dataMode";
import { money } from "@/lib/ratesTypes";
import { useAsOf } from "../components/asOf";
import { BarChart } from "../components/BarChart";
import { LineChart, SERIES } from "../components/LineChart";
import { Notice, Panel } from "../components/Panel";
import { TopBar } from "../components/TopBar";
import { useApi } from "../components/useApi";

const TENORS = ["1Y", "2Y", "3Y", "5Y", "7Y", "10Y"];
const HIST = ["2Y", "5Y", "10Y"];

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="tile">
      <div className="muted small">{label}</div>
      <div className="big mono">{value}</div>
      {sub && <div className="muted small">{sub}</div>}
    </div>
  );
}

const monthX = (iso: string) => Number(iso.slice(0, 4)) + (Number(iso.slice(5, 7)) - 0.5) / 12;
const monthLabel = (x: number) => {
  const y = Math.floor(x);
  const m = Math.min(11, Math.max(0, Math.floor((x - y) * 12)));
  return `${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m]} ${String(y).slice(2)}`;
};

export function CreditPage() {
  const { mode, query } = useAsOf();
  const view = useApi<CreditView>(`v1/credit${query}`);
  const v = view.data;
  const pt = (t: string) => v?.curve.find((c) => c.tenor === t);
  const withSpread = v?.history.filter((h) => h.spread_bp !== null) ?? [];
  return (
    <>
      <TopBar title="Credit" asOfIso={v?.as_of ?? null} />
      {view.error && <Notice kind="error">Credit unavailable: {view.error}</Notice>}
      {view.loading && !v && <Notice>Loading…</Notice>}
      {mode === "replay" && v && !STATIC && (
        <Notice>Replay: only values published by {v.as_of.replace("T", " ").slice(0, 16)} UTC are used.</Notice>
      )}
      {v && (
        <>
          <div className="tiles">
            <Tile label="High-grade spread, 5 years" value={`${pt("5Y")?.spread_bp.toFixed(0)} bp`}
                  sub={`HQM ${pt("5Y")?.hqm_pct.toFixed(2)}% − Treasury ${pt("5Y")?.treasury_pct.toFixed(2)}%`} />
            <Tile label="High-grade spread, 10 years" value={`${pt("10Y")?.spread_bp.toFixed(0)} bp`} />
            <Tile label="High-grade spread, 30 years" value={`${pt("30Y")?.spread_bp.toFixed(0)} bp`} />
            <Tile label="HQM month" value={monthLabel(monthX(v.hqm_month)).replace(" ", " 20")} sub={`monthly average; Treasury curve of ${v.treasury_day_for_spread}`} />
          </div>

          <div className="row">
            <Panel title="Corporate and Treasury curves" flex="1 1 460px" table={false}
                   note="spot rates, semi-annual">
              <LineChart
                ariaLabel="High-quality corporate spot rates (HQM) and US Treasury zero rates by maturity, 1 to 30 years"
                xLabel="Years" yUnit="rate %" xFormat={(x) => `${x}Y`} yFormat={(y) => y.toFixed(2)}
                lines={[
                  { name: "HQM corporate", xs: v.curve.map((c) => c.years), ys: v.curve.map((c) => c.hqm_pct), color: SERIES[0] },
                  { name: "Treasury", xs: v.curve.map((c) => c.years), ys: v.curve.map((c) => c.treasury_pct), color: SERIES[1] },
                ]}
              />
            </Panel>
            <Panel title="Spread by maturity" flex="1 1 460px" table={false} note="HQM minus Treasury">
              <BarChart ariaLabel="High-grade corporate spread over Treasuries, in basis points, by maturity"
                        unit="bp" format={(x) => x.toFixed(0)}
                        bars={v.curve.map((c) => ({ label: c.tenor, value: c.spread_bp }))} />
            </Panel>
          </div>

          <div className="row">
            <Panel title="Spread history" flex="1 1 460px" table={false}
                   note={`${withSpread.length} months with a Treasury curve in the archive`}>
              {withSpread.length >= 2 ? (
                <LineChart
                  ariaLabel="Monthly high-grade corporate spread over Treasuries at 2, 5 and 10 years"
                  fromZero={false} xLabel="Month" yUnit="bp" xFormat={monthLabel} yFormat={(y) => y.toFixed(0)}
                  lines={HIST.map((k, i) => ({
                    name: k, color: SERIES[i],
                    xs: withSpread.map((h) => monthX(h.month)),
                    ys: withSpread.map((h) => (h.spread_bp as Record<string, number>)[k]),
                  }))}
                />
              ) : <p className="pad muted">Not enough months with a Treasury curve yet.</p>}
              <p className="muted small">
                A spread needs the Treasury curve at the month end; this archive holds Treasury curves from{" "}
                {withSpread[0]?.month ?? "–"}.
              </p>
            </Panel>
            <Panel title="HQM corporate yields" flex="1 1 460px" table={false}
                   note={`monthly, from ${v.history[0]?.month ?? "–"}`}>
              <LineChart
                ariaLabel="Monthly high-quality corporate spot rates at 2, 5 and 10 years since 2020"
                fromZero={false} xLabel="Month" yUnit="rate %" xFormat={monthLabel} yFormat={(y) => y.toFixed(1)}
                lines={HIST.map((k, i) => ({
                  name: k, color: SERIES[i],
                  xs: v.history.map((h) => monthX(h.month)),
                  ys: v.history.map((h) => h.hqm_pct[k]),
                }))}
              />
              <p className="muted small">Monthly averages, as Treasury publishes them, about a week after each month ends.</p>
            </Panel>
          </div>

          <div className="row">
            <Panel title="CDS names" flex="2 1 700px"
                   note={<span className="pill warn">synthetic: invented names, spreads scaled from HQM</span>}>
              <div className="scroll">
                <table className="t">
                  <thead>
                    <tr>
                      <th scope="col">Name</th><th scope="col">Rating</th>
                      {TENORS.map((t) => <th key={t} scope="col" className="r">{t} bp</th>)}
                      <th scope="col" className="r">Coupon</th><th scope="col" className="r">5Y upfront</th>
                      <th scope="col" className="r">5Y default prob.</th>
                    </tr>
                  </thead>
                  <tbody>
                    {v.names.map((n) => (
                      <tr key={n.code}>
                        <th scope="row">{n.code}</th><td>{n.rating}</td>
                        {TENORS.map((t) => <td key={t} className="n">{n.spreads_bp[t].toFixed(0)}</td>)}
                        <td className="n">{n.coupon_bp}</td>
                        <td className="n">{n.upfront_5y_pct.toFixed(2)}%</td>
                        <td className="n strong">{n.default_prob_5y_pct.toFixed(2)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="pad muted small">
                Hazard curves bootstrapped under the ISDA standard model; recovery 40% (25% for SYN-B1). Upfront is
                what the protection buyer pays for the standard coupon (negative: the buyer receives).
              </p>
            </Panel>
          </div>
          <CdsPanel query={query} initial={v.cds} names={v.names.map((n) => n.code)} />
          <div className="sources small muted">
            {v.notices.map((n) => <p key={n}>{n}</p>)}
          </div>
        </>
      )}
    </>
  );
}

function CdsPanel({ query, initial, names }: { query: string; initial: CdsResult; names: string[] }) {
  const blank = { name: "SYN-BBB1", tenor_months: "60", coupon_bp: "", notional: "10000000", side: "buy" };
  const [form, setForm] = useState(blank);
  const [sent, setSent] = useState<typeof blank | null>(null);
  const params = new URLSearchParams();
  if (sent) for (const [k, val] of Object.entries(sent)) if (val) params.set(k, val);
  const sep = query ? "&" : "?";
  const priced = useApi<CdsResult>(sent ? `v1/credit/cds${query}${sep}${params.toString()}` : null);
  const c = (sent ? priced.data : null) ?? initial;
  const set = (k: keyof typeof blank) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm({ ...form, [k]: e.target.value });
  return (
    <div className="row">
      <Panel title="CDS pricer" flex="1 1 460px" table={false}
             note={STATIC ? "recorded copy: the default 5-year SYN-BBB1 only" : "ISDA standard model"}>
        <form className="form" onSubmit={(e) => { e.preventDefault(); setSent(form); }}>
          <label>Name
            <select value={form.name} onChange={set("name")} disabled={STATIC}>
              {names.map((n) => <option key={n}>{n}</option>)}
            </select>
          </label>
          <label>Tenor
            <select value={form.tenor_months} onChange={set("tenor_months")} disabled={STATIC}>
              {[12, 24, 36, 60, 84, 120].map((m) => <option key={m} value={m}>{m / 12}Y</option>)}
            </select>
          </label>
          <label>Coupon (bp)<input inputMode="decimal" placeholder="standard" value={form.coupon_bp} onChange={set("coupon_bp")} disabled={STATIC} /></label>
          <label>Notional<input inputMode="numeric" value={form.notional} onChange={set("notional")} disabled={STATIC} /></label>
          <label>Side
            <select value={form.side} onChange={set("side")} disabled={STATIC}>
              <option value="buy">Buy protection</option><option value="sell">Sell protection</option>
            </select>
          </label>
          <button type="submit" disabled={STATIC}>Price</button>
        </form>
        {priced.error && <Notice kind="error">{priced.error}</Notice>}
        <div className="figures">
          <div><span className="muted small">Par spread</span><span className="mono">{c.par_spread_bp.toFixed(2)} bp</span></div>
          <div><span className="muted small">Upfront (buyer pays)</span><span className="mono">{c.upfront_pct.toFixed(3)}%</span></div>
          <div><span className="muted small">Clean price</span><span className="mono">{c.clean_price.toFixed(3)}</span></div>
          <div><span className="muted small">Value, no upfront</span><span className="mono">{money(c.value)}</span></div>
          <div><span className="muted small">Risky duration</span><span className="mono">{(c.risky_annuity / c.notional).toFixed(3)}y</span></div>
          <div><span className="muted small">Accrued rebate</span><span className="mono">{money(c.accrued)}</span></div>
        </div>
        <table className="t">
          <tbody>
            <tr><th scope="row">CS01</th><td className="n">{money(c.risk.cs01)}</td><td className="muted small">every quote up 1 bp</td></tr>
            <tr><th scope="row">REC01</th><td className="n">{money(c.risk.rec01)}</td><td className="muted small">recovery up 1 point, curve rebuilt</td></tr>
            <tr><th scope="row">Jump to default</th><td className="n">{money(c.risk.jump_to_default)}</td><td className="muted small">if the name defaulted now</td></tr>
            <tr><th scope="row">Protection leg</th><td className="n">{money(c.legs.protection)}</td><td className="muted small">expected payout on default, discounted</td></tr>
            <tr><th scope="row">Premium leg</th><td className="n">{money(c.legs.premium)}</td><td className="muted small">coupon {c.coupon_bp} bp, incl. accrual on default {money(c.legs.accrual_on_default)}</td></tr>
          </tbody>
        </table>
        <p className="muted small">
          {c.name} ({c.rating}, synthetic), {c.side}, trade {c.trade_date}, maturity {c.maturity}. Discounting: {c.discounting}.
        </p>
      </Panel>
      <Panel title="Key-rate CS01" flex="1 1 460px" table={false} note="one quote up 1 bp at a time">
        <BarChart ariaLabel={`CS01 of the ${c.name} CDS to each quoted maturity's spread`} unit="per bp, in the notional currency"
                  format={(x) => x.toFixed(0)} bars={c.risk.key_cs01.map((k) => ({ label: k.tenor, value: k.cs01 }))} />
        <p className="muted small">
          A standard contract is sensitive almost only to quotes up to its own maturity; the sum of key-rate
          CS01s matches the parallel CS01 within 1%.
        </p>
        <table className="t">
          <thead><tr><th scope="col">Coupon period</th><th scope="col">Pays</th><th scope="col" className="r">Accrual</th></tr></thead>
          <tbody>
            {c.coupons.map((p) => (
              <tr key={p.pay}><th scope="row">{p.start} → {p.end}</th><td>{p.pay}</td><td className="n">{p.year_fraction.toFixed(4)}</td></tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </div>
  );
}
