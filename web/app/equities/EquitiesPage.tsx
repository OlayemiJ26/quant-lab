"use client";

import { useState } from "react";

import {
  type EquitiesView,
  type VolPrice,
  type VolSurface,
  bn,
  diverging,
  sequential,
} from "@/lib/creditTypes";
import { STATIC } from "@/lib/dataMode";
import { shortDate } from "@/lib/format";
import { useAsOf } from "../components/asOf";
import { BarChart } from "../components/BarChart";
import { LineChart, SERIES } from "../components/LineChart";
import { Notice, Panel } from "../components/Panel";
import { TopBar } from "../components/TopBar";
import { useApi } from "../components/useApi";

const WINDOWS = [{ key: "1Y", label: "1 year" }, { key: "3Y", label: "3 years" }, { key: "ALL", label: "Since 2020" }] as const;
const num = (v: number | null, dp = 2, unit = "") => (v === null ? "–" : `${v.toFixed(dp)}${unit}`);
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const yearMonth = (x: number) => `${MONTHS[Math.min(11, Math.floor((x - Math.floor(x)) * 12))]} ${String(Math.floor(x)).slice(2)}`;
const dayX = (iso: string) => {
  const d = new Date(`${iso}T00:00:00Z`);
  return d.getUTCFullYear() + (d.getTime() - Date.UTC(d.getUTCFullYear(), 0, 1)) / (365.25 * 864e5);
};

export function EquitiesPage() {
  const { mode, query } = useAsOf();
  const [win, setWin] = useState<(typeof WINDOWS)[number]["key"]>("3Y");
  const sep = query ? "&" : "?";
  const eq = useApi<EquitiesView>(`v1/equities${query}${sep}window=${win}`);
  const vol = useApi<VolSurface>(`v1/vol/surface${query}`);
  const e = eq.data;
  return (
    <>
      <TopBar title="Equities and vol" asOfIso={e?.as_of ?? vol.data?.as_of ?? null} />
      {mode === "replay" && e && !STATIC && (
        <Notice>Replay: only values published by {e.as_of.replace("T", " ").slice(0, 16)} UTC are used.</Notice>
      )}
      {eq.error && <Notice kind="error">Equities unavailable: {eq.error}</Notice>}
      <div className="switch inline" role="group" aria-label="Factor window">
        {WINDOWS.map((w) => (
          <button key={w.key} type="button" className={win === w.key ? "on" : ""} aria-pressed={win === w.key}
                  onClick={() => setWin(w.key)} disabled={STATIC && w.key !== "3Y"}>{w.label}</button>
        ))}
      </div>
      {e && <Factors v={e} />}
      {e && <FundamentalsTable v={e} />}
      {vol.error && <Notice kind="error">Vol surface unavailable: {vol.error}</Notice>}
      {vol.loading && !vol.data && <Notice>Fitting the vol surface…</Notice>}
      {vol.data && <Surface s={vol.data} />}
      {vol.data && <Pricer query={query} s={vol.data} />}
      <div className="sources small muted">
        {e?.notices.map((n) => <p key={n}>{n}</p>)}
        {vol.data?.notices.map((n) => <p key={n}>{n}</p>)}
      </div>
    </>
  );
}

function Factors({ v }: { v: EquitiesView }) {
  const f = v.factors;
  const [shown, setShown] = useState<string[]>(["MKTRF", "HML", "MOM"]);
  const toggle = (k: string) =>
    setShown((s) => (s.includes(k) ? s.filter((x) => x !== k) : s.length < 3 ? [...s, k] : s));
  const xs = f.growth.dates.map(dayX);
  return (
    <div className="row">
      <Panel title="Factor returns" flex="1 1 520px"
             note={`${shortDate(f.first_day)} to ${shortDate(f.last_day)}, ${f.days} days`}>
        <table className="t">
          <thead>
            <tr><th scope="col">Factor</th><th scope="col" className="r">Return / yr</th><th scope="col" className="r">Vol / yr</th>
                <th scope="col" className="r">Return / vol</th><th scope="col" className="r">Max drawdown</th><th scope="col">Chart</th></tr>
          </thead>
          <tbody>
            {f.factors.map((x) => (
              <tr key={x.key}>
                <th scope="row" title={x.name}>{x.key}</th>
                <td className="n">{num(x.ann_return_pct, 1, "%")}</td><td className="n">{num(x.ann_vol_pct, 1, "%")}</td>
                <td className="n strong">{num(x.ratio)}</td><td className="n">{num(x.max_drawdown_pct, 1, "%")}</td>
                <td><input type="checkbox" aria-label={`Show ${x.key} on the chart`} checked={shown.includes(x.key)}
                           onChange={() => toggle(x.key)} disabled={!shown.includes(x.key) && shown.length >= 3} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="pad muted small">MKTRF is the market's excess return; the others are long-short portfolios. Up to three on the chart at once.</p>
      </Panel>
      <Panel title="Growth of 1" flex="1 1 520px" table={false} note="daily returns compounded">
        {shown.length > 0 && (
          <LineChart
            ariaLabel={`Growth of 1 invested in ${shown.join(", ")} factor portfolios`}
            fromZero={false} xLabel="Date" yUnit="growth of 1" xFormat={yearMonth}
            yFormat={(y) => y.toFixed(2)}
            lines={shown.map((k, i) => ({ name: k, xs, ys: f.growth.series[k].map((y) => y ?? NaN), color: SERIES[i] }))}
          />
        )}
      </Panel>
      <Panel title="Correlation" flex="1 1 420px" note="daily returns, this window">
        <table className="t heat">
          <thead><tr><th />{f.correlation.keys.map((k) => <th key={k} scope="col" className="r">{k}</th>)}</tr></thead>
          <tbody>
            {f.correlation.matrix.map((row, i) => (
              <tr key={f.correlation.keys[i]}>
                <th scope="row">{f.correlation.keys[i]}</th>
                {row.map((c, j) => (
                  <td key={j} className="n" style={{ background: c === null ? undefined : diverging(c), color: "#e6edf3" }}>
                    {num(c)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        <p className="pad muted small">Blue for positive, red for negative, gray near zero.</p>
      </Panel>
    </div>
  );
}

function FundamentalsTable({ v }: { v: EquitiesView }) {
  return (
    <div className="row">
      <Panel title="Fundamentals" flex="1 1 900px" note="USD billions, trailing twelve months, as filed with the SEC">
        <div className="scroll">
          <table className="t">
            <thead>
              <tr>
                <th scope="col">Company</th><th scope="col" className="r">Revenue</th><th scope="col" className="r">Growth</th>
                <th scope="col" className="r">Op. margin</th><th scope="col" className="r">Net margin</th>
                <th scope="col" className="r">Cash</th><th scope="col" className="r">LT debt</th><th scope="col" className="r">Net debt</th>
                <th scope="col" className="r">Equity</th><th scope="col">Period to</th><th scope="col">Filed</th>
              </tr>
            </thead>
            <tbody>
              {v.fundamentals.map((r) => (
                <tr key={r.ticker}>
                  <th scope="row" title={r.name}>{r.ticker}</th>
                  <td className="n strong">{bn(r.Revenue_ttm)}</td><td className="n">{num(r.revenue_growth_pct, 1, "%")}</td>
                  <td className="n">{num(r.operating_margin_pct, 1, "%")}</td><td className="n">{num(r.net_margin_pct, 1, "%")}</td>
                  <td className="n">{bn(r.Cash)}</td><td className="n">{bn(r.LongTermDebt)}</td><td className="n">{bn(r.net_debt)}</td>
                  <td className="n">{bn(r.Equity)}</td>
                  <td>{r.period_end ?? "–"}</td><td>{r.last_filed ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="pad muted small">
          A dash is a figure the company does not report under the tags read (for example Exxon Mobil and Johnson &amp;
          Johnson report no operating income line); nothing is derived to fill it.
        </p>
      </Panel>
    </div>
  );
}

function Surface({ s }: { s: VolSurface }) {
  const [pick, setPick] = useState(4);
  const all = s.smiles.flatMap((m) => m.quotes.map((q) => q.mid));
  const lo = Math.min(...all);
  const hi = Math.max(...all);
  const sm = s.smiles[pick];
  const h = s.heston;
  return (
    <>
      <div className="row">
        <Panel title={`Implied vol surface, ${s.underlying}`} flex="2 1 720px"
               note={<span className="pill warn">synthetic: generated from known Heston parameters</span>}>
          <div className="scroll">
            <table className="t heat">
              <thead>
                <tr><th scope="col">Expiry</th>
                  {s.z_buckets.map((z) => <th key={z} scope="col" className="r">{z > 0 ? `+${z}` : z}σ</th>)}
                  <th scope="col">SVI</th></tr>
              </thead>
              <tbody>
                {s.smiles.map((m, i) => (
                  <tr key={m.expiry} onClick={() => setPick(i)} className={i === pick ? "picked" : ""}>
                    <th scope="row">{m.expiry}</th>
                    {s.z_buckets.map((z) => {
                      const q = m.quotes.find((x) => x.z === z);
                      if (!q) return <td key={z} />;
                      const c = sequential(q.mid, lo, hi);
                      return <td key={z} className="n" style={{ background: c.fill, color: c.ink }}
                                 title={`strike ${q.strike}, bid ${q.bid.toFixed(2)} ask ${q.ask.toFixed(2)}`}>{q.mid.toFixed(1)}</td>;
                    })}
                    <td>{m.butterfly_ok && m.wings_ok ? <span className="pill good">no arbitrage</span> : <span className="pill bad">arbitrage</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="pad muted small">
            Mid vols in %, by expiry and standardised moneyness ln(K/F) / (ATM vol × √T); darker is lower. Spot{" "}
            {s.spot.toFixed(2)}. Calendar check between neighbouring expiries over the strikes both quote:{" "}
            {s.calendar.ok ? "total variance rises with expiry everywhere" : `fails (worst drop ${s.calendar.worst_drop})`}.
            Click a row for its smile.
          </p>
        </Panel>
      </div>
      <div className="row">
        <Panel title={`Smile, ${sm.expiry}`} flex="1 1 460px" table={false}
               note={`SVI fit error ${sm.rmse_vol_pct.toFixed(2)} vol points`}>
          <LineChart
            ariaLabel={`Implied vol smile at ${sm.expiry}: raw SVI fit and quoted mids by log-moneyness`}
            fromZero={false} xLabel="ln(K/F)" yUnit="vol %" xFormat={(x) => x.toFixed(2)} yFormat={(y) => y.toFixed(1)}
            lines={[{ name: "SVI fit", xs: sm.svi_curve.map((p) => p.k), ys: sm.svi_curve.map((p) => p.vol), color: SERIES[0] }]}
            dots={{ name: "Quoted mids", points: sm.quotes.map((q) => ({ x: q.k, y: q.mid, label: `K ${q.strike}` })) }}
          />
          <p className="muted small">
            Durrleman&apos;s g at least {sm.min_g.toFixed(4)} (must stay ≥ 0); a = {sm.svi.a.toFixed(4)}, b = {sm.svi.b.toFixed(4)},
            ρ = {sm.svi.rho.toFixed(3)}, m = {sm.svi.m.toFixed(4)}, σ = {sm.svi.sigma.toFixed(4)}.
          </p>
        </Panel>
        <Panel title="Heston calibration" flex="1 1 460px" note={`${h.evaluations} evaluations, ${h.converged ? "converged" : "not converged"}`}>
          <table className="t">
            <thead><tr><th scope="col">Parameter</th><th scope="col" className="r">Fitted</th><th scope="col" className="r">True</th></tr></thead>
            <tbody>
              {(["v0", "kappa", "theta", "sigma", "rho"] as const).map((k) => (
                <tr key={k}><th scope="row">{k}</th><td className="n strong">{h.fitted[k].toFixed(4)}</td><td className="n">{h.true[k].toFixed(4)}</td></tr>
              ))}
            </tbody>
          </table>
          <p className="pad muted small">
            Fit error {h.rmse_vol_pct.toFixed(2)} vol points across all quotes, against 0.15 points of noise added to the
            true surface. Feller 2κθ − σ² = {h.feller.toFixed(3)} (negative: variance can touch zero).
          </p>
          <p className="pad muted small">Fit error by expiry, vol points:</p>
          <BarChart ariaLabel="Heston calibration error in vol points by expiry" unit="vol points"
                    format={(x) => x.toFixed(2)} bars={h.rmse_by_expiry_pct.map((b) => ({ label: b.expiry, value: b.rmse }))} />
        </Panel>
      </div>
    </>
  );
}

function Pricer({ query, s }: { query: string; s: VolSurface }) {
  const blank = { style: "european", model: "bs", method: "mc", right: "call", strike: "", expiry: "1", vol_pct: "",
                  barrier: "", barrier_kind: "down-and-out", fixings: "12", paths: "100000" };
  const [form, setForm] = useState(blank);
  const [sent, setSent] = useState(blank);
  const params = new URLSearchParams();
  for (const [k, val] of Object.entries(sent)) if (val) params.set(k, val);
  const sep = query ? "&" : "?";
  const r = useApi<VolPrice>(`v1/vol/price${query}${sep}${params.toString()}`);
  const p = r.data;
  const set = (k: keyof typeof blank) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm({ ...form, [k]: e.target.value });
  const conv = p?.convergence;
  return (
    <div className="row">
      <Panel title="Option pricer" flex="1 1 520px" table={false}
             note={STATIC ? "recorded copy: the default 1-year ATM call by Monte Carlo" : `on ${s.underlying}, synthetic`}>
        <form className="form" onSubmit={(e) => { e.preventDefault(); setSent(form); }}>
          <label>Style<select value={form.style} onChange={set("style")} disabled={STATIC}>
            {["european", "american", "barrier", "asian"].map((x) => <option key={x}>{x}</option>)}</select></label>
          <label>Model<select value={form.model} onChange={set("model")} disabled={STATIC}>
            <option value="bs">Black-Scholes</option><option value="heston">Heston (fitted)</option></select></label>
          <label>Method<select value={form.method} onChange={set("method")} disabled={STATIC}>
            <option value="analytic">formula</option><option value="mc">Monte Carlo</option><option value="fd">finite differences</option></select></label>
          <label>Type<select value={form.right} onChange={set("right")} disabled={STATIC}>
            <option value="call">call</option><option value="put">put</option></select></label>
          <label>Strike<input inputMode="decimal" placeholder={`ATM ${s.spot.toFixed(0)}`} value={form.strike} onChange={set("strike")} disabled={STATIC} /></label>
          <label>Expiry (years)<input inputMode="decimal" value={form.expiry} onChange={set("expiry")} disabled={STATIC} /></label>
          <label>Vol (%)<input inputMode="decimal" placeholder="from the fit" value={form.vol_pct} onChange={set("vol_pct")} disabled={STATIC} /></label>
          {form.style === "barrier" && <>
            <label>Barrier<input inputMode="decimal" placeholder="±15% of spot" value={form.barrier} onChange={set("barrier")} disabled={STATIC} /></label>
            <label>Kind<select value={form.barrier_kind} onChange={set("barrier_kind")} disabled={STATIC}>
              {["down-and-out", "up-and-out", "down-and-in", "up-and-in"].map((x) => <option key={x}>{x}</option>)}</select></label>
          </>}
          {form.style === "asian" && <label>Fixings<input inputMode="numeric" value={form.fixings} onChange={set("fixings")} disabled={STATIC} /></label>}
          <label>Paths<select value={form.paths} onChange={set("paths")} disabled={STATIC}>
            {["10000", "100000", "400000"].map((x) => <option key={x}>{x}</option>)}</select></label>
          <button type="submit" disabled={STATIC}>Price</button>
        </form>
        {r.error && <Notice kind="error">{r.error}</Notice>}
        {r.loading && <Notice>Pricing…</Notice>}
        {p && (
          <>
            <div className="figures">
              <div><span className="muted small">Price</span><span className="mono">{p.price.toFixed(4)}</span></div>
              <div><span className="muted small">Standard error</span><span className="mono">{p.std_error === null ? "exact" : p.std_error.toFixed(4)}</span></div>
              <div><span className="muted small">Reference</span><span className="mono">{p.reference === null ? "–" : p.reference.toFixed(4)}</span></div>
              <div><span className="muted small">Vol</span><span className="mono">{p.vol_pct.toFixed(2)}%</span></div>
              {p.variance_ratio != null && <div><span className="muted small">Variance cut</span><span className="mono">{p.variance_ratio.toFixed(1)}×</span></div>}
              {p.european != null && <div><span className="muted small">European</span><span className="mono">{p.european.toFixed(4)}</span></div>}
              {p.geometric_closed_form != null && <div><span className="muted small">Geometric (formula)</span><span className="mono">{p.geometric_closed_form.toFixed(4)}</span></div>}
            </div>
            {p.greeks && (
              <table className="t"><tbody>
                {Object.entries(p.greeks).map(([k, g]) => (
                  <tr key={k}><th scope="row">{k.replaceAll("_", " ")}</th><td className="n">{g === null ? "–" : g.toFixed(5)}</td></tr>
                ))}
              </tbody></table>
            )}
            <p className="muted small">
              {p.style} {p.right}, strike {p.strike}, {p.expiry_years}y, {p.model === "bs" ? "Black-Scholes" : "Heston"} by {p.method}.
              Vol: {p.vol_from}. {p.note ?? ""} Reference: {p.method === "analytic" ? "–" : "the formula, or finite differences where there is none"}.
            </p>
          </>
        )}
      </Panel>
      <Panel title="Monte Carlo convergence" flex="1 1 520px" table={false}
             note="plain antithetic estimate, no control variate">
        {conv && p?.reference != null ? (
          <>
            <LineChart
              ariaLabel="Monte Carlo price with a band of three standard errors against the reference price, as paths grow"
              fromZero={false} xLabel="Paths (log scale)" yUnit="price" xFormat={(x) => `${Math.round(10 ** x).toLocaleString()}`}
              yFormat={(y) => y.toFixed(2)}
              lines={[
                { name: "MC price", xs: conv.map((c) => Math.log10(c.paths)), ys: conv.map((c) => c.price), color: SERIES[0] },
                { name: "+3 SE", xs: conv.map((c) => Math.log10(c.paths)), ys: conv.map((c) => c.price + 3 * c.std_error), color: SERIES[0], dashed: true },
                { name: "−3 SE", xs: conv.map((c) => Math.log10(c.paths)), ys: conv.map((c) => c.price - 3 * c.std_error), color: SERIES[0], dashed: true },
                { name: "Reference", xs: conv.map((c) => Math.log10(c.paths)), ys: conv.map(() => p.reference as number), color: SERIES[1] },
              ]}
            />
            <p className="muted small">The standard error halves with every fourfold increase in paths.</p>
          </>
        ) : <p className="pad muted">Choose Monte Carlo for a European or Asian option to see convergence.</p>}
      </Panel>
    </div>
  );
}
