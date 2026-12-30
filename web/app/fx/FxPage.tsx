"use client";

import { useState } from "react";

import { STATIC } from "@/lib/dataMode";
import { shortDate } from "@/lib/format";
import { type FxView, type OptionResult, money } from "@/lib/ratesTypes";
import { useAsOf } from "../components/asOf";
import { LineChart, SERIES } from "../components/LineChart";
import { Notice, Panel } from "../components/Panel";
import { TopBar } from "../components/TopBar";
import { useApi } from "../components/useApi";

const PAIRS = [
  { key: "EURUSD", label: "EUR/USD" },
  { key: "GBPUSD", label: "GBP/USD" },
  { key: "EURGBP", label: "EUR/GBP" },
] as const;
const slash = (p: string) => `${p.slice(0, 3)}/${p.slice(3)}`;
const vol = (v: number | null) => (v === null ? "–" : `${v.toFixed(2)}%`);

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="tile">
      <div className="muted small">{label}</div>
      <div className="big mono">{value}</div>
      {sub && <div className="muted small">{sub}</div>}
    </div>
  );
}

export function FxPage() {
  const { mode, query } = useAsOf();
  const [pair, setPair] = useState<(typeof PAIRS)[number]["key"]>("EURUSD");
  const sep = query ? "&" : "?";
  const view = useApi<FxView>(`v1/fx${query}${sep}pair=${pair}`);
  const v = view.data;
  return (
    <>
      <TopBar title="FX" asOfIso={v?.as_of ?? null} />
      <div className="switch inline" role="group" aria-label="Currency pair">
        {PAIRS.filter((p) => !STATIC || p.key === "EURUSD").map((p) => (
          <button key={p.key} type="button" className={pair === p.key ? "on" : ""}
                  aria-pressed={pair === p.key} onClick={() => setPair(p.key)}>{p.label}</button>
        ))}
      </div>
      {view.error && <Notice kind="error">FX unavailable: {view.error}</Notice>}
      {view.loading && !v && <Notice>Loading…</Notice>}
      {mode === "replay" && v && !STATIC && (
        <Notice>Replay: only values published by {v.as_of.replace("T", " ").slice(0, 16)} UTC are used.</Notice>
      )}
      {v && (
        <>
          <div className="tiles">
            <Tile label={`${slash(v.pair)} spot`} value={v.tiles.spot.toFixed(4)} sub={`ECB fixing, ${shortDate(v.fixing_date)}`} />
            <Tile label="1-year forward" value={v.tiles.forward_1y.toFixed(4)} sub={`${v.tiles.points_1y.toFixed(1)} points`} />
            <Tile label={`1-year rate gap (${v.quote} − ${v.base})`} value={`${v.tiles.rate_gap_1y_bp.toFixed(0)} bp`}
                  sub="drives the forward points" />
            <Tile label="Realised vol, 3 months" value={vol(v.tiles.realised_vol["3M"])}
                  sub={`1M ${vol(v.tiles.realised_vol["1M"])} · 1Y ${vol(v.tiles.realised_vol["1Y"])}`} />
          </div>

          <div className="row">
            <Panel title="Forward ladder" flex="2 1 700px"
                   note={`from spot ${shortDate(v.spot_date)} · ${v.base}: ${v.curves[v.base]} · ${v.quote}: ${v.curves[v.quote]}`}>
              <div className="scroll">
                <table className="t">
                  <thead>
                    <tr>
                      <th scope="col">Tenor</th><th scope="col">Delivery</th>
                      <th scope="col" className="r">{v.base} rate</th><th scope="col" className="r">{v.quote} rate</th>
                      <th scope="col" className="r">Outright</th><th scope="col" className="r">Points</th>
                    </tr>
                  </thead>
                  <tbody>
                    {v.ladder.map((r) => (
                      <tr key={r.tenor}>
                        <th scope="row">{r.tenor}</th><td>{r.delivery}</td>
                        <td className="n">{r.rate_base.toFixed(3)}%</td><td className="n">{r.rate_quote.toFixed(3)}%</td>
                        <td className="n strong">{r.outright.toFixed(5)}</td><td className="n">{r.points.toFixed(1)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="pad muted small">
                Covered interest parity on these curves, exactly. Cross-currency basis is not modelled, and
                government curves are not dealers' funding curves, so market points differ.
              </p>
            </Panel>
            <Panel title="Carry" flex="1 1 380px" note="3 months, long the first currency, funded in the second">
              <table className="t">
                <thead>
                  <tr><th scope="col">Pair</th><th scope="col" className="r">Carry</th>
                      <th scope="col" className="r">Vol 3M</th><th scope="col" className="r">Carry / vol</th></tr>
                </thead>
                <tbody>
                  {v.carry.map((r) => (
                    <tr key={r.pair}>
                      <th scope="row" title={r.position}>{slash(r.pair)}</th>
                      <td className="n">{r.carry_pct.toFixed(2)}%</td>
                      <td className="n">{vol(r.realised_vol_3m_pct)}</td>
                      <td className="n strong">{r.carry_to_vol === null ? "–" : r.carry_to_vol.toFixed(2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
          </div>
          <OptionPanel pair={v.pair} query={query} initial={v.option} />
          <div className="sources small muted">
            {v.notices.map((n) => <p key={n}>{n}</p>)}
            {STATIC && <p>Recorded copy: EUR/USD only. Sterling pairs use the SONIA curve, built from Bank of England spreadsheets that are not republished here.</p>}
          </div>
        </>
      )}
    </>
  );
}

function OptionPanel({ pair, query, initial }: { pair: string; query: string; initial: OptionResult }) {
  const blank = { expiry: "3M", kind: "call", notional: "1000000", strike: "", vol: "", atm: "", rr25: "", bf25: "" };
  const [form, setForm] = useState(blank);
  const [sent, setSent] = useState<typeof blank | null>(null);
  const params = new URLSearchParams({ pair });
  if (sent) for (const [k, val] of Object.entries(sent)) if (val) params.set(k, val);
  const sep = query ? "&" : "?";
  const priced = useApi<OptionResult>(sent ? `v1/fx/option${query}${sep}${params.toString()}` : null);
  const o = (sent ? priced.data : null) ?? initial;
  const set = (k: keyof typeof blank) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm({ ...form, [k]: e.target.value });
  const atmVol = o.smile.atm_pct;
  return (
    <div className="row">
      <Panel title="Option pricer" flex="1 1 460px" table={false}
             note={STATIC ? "recorded copy: the default 3-month ATM call only" : "Garman-Kohlhagen, European"}>
        <form className="form" onSubmit={(e) => { e.preventDefault(); setSent(form); }}>
          <label>Expiry
            <select value={form.expiry} onChange={set("expiry")} disabled={STATIC}>
              {["1W", "1M", "3M", "6M", "1Y", "2Y"].map((t) => <option key={t}>{t}</option>)}
            </select>
          </label>
          <label>Type
            <select value={form.kind} onChange={set("kind")} disabled={STATIC}>
              <option value="call">{pair.slice(0, 3)} call</option><option value="put">{pair.slice(0, 3)} put</option>
            </select>
          </label>
          <label>Notional ({pair.slice(0, 3)})<input inputMode="numeric" value={form.notional} onChange={set("notional")} disabled={STATIC} /></label>
          <label>Strike<input inputMode="decimal" placeholder="ATM" value={form.strike} onChange={set("strike")} disabled={STATIC} /></label>
          <label>Vol (%)<input inputMode="decimal" placeholder="smile" value={form.vol} onChange={set("vol")} disabled={STATIC} /></label>
          <button type="submit" disabled={STATIC}>Price</button>
        </form>
        {priced.error && <Notice kind="error">{priced.error}</Notice>}
        <div className="figures">
          <div><span className="muted small">Premium ({o.premium_ccy})</span><span className="mono">{money(o.premium)}</span></div>
          <div><span className="muted small">Premium (pips)</span><span className="mono">{o.premium_pips.toFixed(1)}</span></div>
          <div><span className="muted small">Premium (% of notional)</span><span className="mono">{o.premium_pct_of_notional.toFixed(3)}%</span></div>
          <div><span className="muted small">Strike</span><span className="mono">{o.strike.toFixed(5)}</span></div>
          <div><span className="muted small">Vol</span><span className="mono">{o.vol_pct.toFixed(2)}%</span></div>
          <div><span className="muted small">Forward</span><span className="mono">{o.forward.toFixed(5)}</span></div>
        </div>
        <table className="t">
          <tbody>
            <tr><th scope="row">Delta ({o.notional_ccy})</th><td className="n">{money(o.greeks.spot_delta)}</td>
                <td className="muted small">forward delta {o.greeks.forward_delta.toFixed(3)}</td></tr>
            <tr><th scope="row">Gamma ({o.notional_ccy})</th><td className="n">{money(o.greeks.gamma_per_1pct)}</td>
                <td className="muted small">delta change for a 1% spot move</td></tr>
            <tr><th scope="row">Vega ({o.premium_ccy})</th><td className="n">{money(o.greeks.vega_per_vol_point)}</td>
                <td className="muted small">per vol point</td></tr>
            <tr><th scope="row">Theta ({o.premium_ccy})</th><td className="n">{money(o.greeks.theta_per_day)}</td>
                <td className="muted small">per calendar day</td></tr>
          </tbody>
        </table>
        <p className="muted small">Expiry {o.expiry_date}, delivery {o.delivery_date}. Vol: {o.vol_from}.</p>
      </Panel>
      <Panel title={`Smile, ${o.expiry}`} flex="1 1 460px" table={false}
             note={<span className="pill warn">user-set inputs, not market data</span>}>
        <form className="form" onSubmit={(e) => { e.preventDefault(); setSent(form); }}>
          <label>ATM (%)<input inputMode="decimal" placeholder={atmVol.toFixed(2)} value={form.atm} onChange={set("atm")} disabled={STATIC} /></label>
          <label>25Δ RR (%)<input inputMode="decimal" placeholder={o.smile.rr25_pct.toFixed(2)} value={form.rr25} onChange={set("rr25")} disabled={STATIC} /></label>
          <label>25Δ BF (%)<input inputMode="decimal" placeholder={o.smile.bf25_pct.toFixed(2)} value={form.bf25} onChange={set("bf25")} disabled={STATIC} /></label>
          <button type="submit" disabled={STATIC}>Apply</button>
        </form>
        <LineChart
          ariaLabel={`Volatility smile for ${slash(pair)} at ${o.expiry}: vol by strike through the 25-delta put, ATM and 25-delta call`}
          fromZero={false} xLabel="Strike" yUnit="vol %" xFormat={(x) => x.toFixed(3)} yFormat={(y) => y.toFixed(2)}
          lines={[{ name: "Smile", xs: o.smile.curve.map((p) => p.strike), ys: o.smile.curve.map((p) => p.vol_pct), color: SERIES[0] }]}
          dots={{ name: "Pillars: 25Δ put, ATM, 25Δ call", points: o.smile.pillars.map((p) => ({ x: p.strike, y: p.vol_pct, label: p.label })) }}
        />
        <p className="muted small">
          ATM {atmVol.toFixed(2)}% ({o.smile.atm_from}); risk reversal {o.smile.rr25_pct.toFixed(2)}% and
          butterfly {o.smile.bf25_pct.toFixed(2)}% ({o.smile.rr_bf_from}). No free source of FX implied vols exists.
        </p>
      </Panel>
    </div>
  );
}
