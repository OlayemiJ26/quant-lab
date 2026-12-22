"use client";

import Link from "next/link";

import { crossRate } from "@/lib/cross";
import { STATIC } from "@/lib/dataMode";
import { bp, compact, fxRate, pct, pctFromFraction, price, rate, shortDate, tone, zscore } from "@/lib/format";
import type { Alert, LiveQuotes, Snapshot } from "@/lib/types";
import { useAsOf } from "./components/asOf";
import { LivePrice } from "./components/LivePrice";
import { Notice, Panel } from "./components/Panel";
import { TopBar } from "./components/TopBar";
import { useApi } from "./components/useApi";
import { useManifest } from "./components/useManifest";

const ALERT_TITLE: Record<Alert["kind"], string> = {
  large_move: "Big move",
  stale_price: "Stale price",
  no_data: "No data",
  not_published: "Waiting for data",
  service: "Service",
};

const ticker = (symbol: string) => symbol.replace(/USDT$/, "");
const LIVE_POLL_MS = 1500;
const STALE_MS = 10_000;

export function MarketsOverview() {
  const { mode, asOf, query } = useAsOf();
  const snap = useApi<Snapshot>(`v1/snapshot${query}`, mode === "live" ? 5000 : undefined);
  const s = snap.data;
  const manifest = useManifest();
  // Live mid-prices: live mode only. A replay shows closed-bar prices alone.
  const live = useApi<LiveQuotes>(mode === "live" ? "v1/live/quotes" : null, LIVE_POLL_MS);
  const liveBySymbol = new Map((live.data?.quotes ?? []).map((q) => [q.symbol, q]));
  const showLive = mode === "live";

  const eurusd = s?.fx.find((r) => r.series_id === "EURUSD.ECB");
  const eurgbp = s?.fx.find((r) => r.series_id === "EURGBP.ECB");
  const gbpusd = eurusd && eurgbp ? crossRate(eurusd, eurgbp) : null;

  return (
    <>
      <TopBar title="Markets overview" asOfIso={s?.as_of ?? null} />
      {snap.error && (
        <Notice kind="error">
          {mode === "replay" ? "Replay unavailable: " : "Live data unavailable: "}{snap.error}
          {s && " Showing the last snapshot received."}
        </Notice>
      )}
      {snap.loading && !s && <Notice>Loading snapshot…</Notice>}
      {s?.synthetic && (
        <Notice kind="warn">Synthetic data from the developer API (tools/dev_api.py). These are not market prices.</Notice>
      )}
      {STATIC && manifest && (
        <Notice>
          Recorded copy: {manifest.times.length} snapshots captured on the live server every{" "}
          {manifest.every_minutes} minutes, last on {manifest.recorded_at.slice(0, 10)}. Choose a time
          at the top right. Live prices run on the server only.
        </Notice>
      )}
      {mode === "replay" && s && !STATIC && (
        <Notice>Replay: every panel shows only what was known at {s.as_of.replace("T", " ").slice(0, 19)} UTC.</Notice>
      )}

      <div className="row">
        <Panel title={`Crypto · ${mode}`} flex="2 1 560px"
               note={`${s ? s.venue[0].toUpperCase() + s.venue.slice(1) : "Binance"} spot vs USDT · z-score of 1h move against 30 days`}>
          <div className="scroll">
            <table className="t">
              <thead>
                <tr>
                  <th scope="col" style={{ width: "12%" }}>Pair</th>
                  {showLive && (
                    <th scope="col" className="r" style={{ width: "16%" }}
                        title="Mid of Binance's best bid and offer, refreshed every 1.5 seconds">Live</th>
                  )}
                  <th scope="col" className="r" style={{ width: "16%" }}
                      title="Close of the latest completed 1-minute bar">Last (1m)</th>
                  <th scope="col" className="r" style={{ width: "14%" }}>1h</th>
                  <th scope="col" className="r" style={{ width: "14%" }}>24h</th>
                  <th scope="col" className="r" style={{ width: "14%" }}
                      title="Latest 1-hour log return over the RMS of hourly returns in the previous 30 days">1h z</th>
                  <th scope="col" className="r" style={{ width: "18%" }}>24h vol (USDT)</th>
                </tr>
              </thead>
              <tbody>
                {(s?.crypto ?? []).map((r) => (
                  <tr key={r.symbol}>
                    <th scope="row" className="strong">{ticker(r.symbol)}</th>
                    {showLive && (
                      <td className="n">
                        {(() => {
                          const q = liveBySymbol.get(r.symbol);
                          return <LivePrice value={q ? q.mid : null} stale={!q || q.age_ms > STALE_MS} />;
                        })()}
                      </td>
                    )}
                    <td className="n">{price(r.last)}</td>
                    <td className={`n ${tone(r.change_1h)}`}>{pctFromFraction(r.change_1h)}</td>
                    <td className={`n ${tone(r.change_24h)}`}>{pctFromFraction(r.change_24h)}</td>
                    <td className={`n ${r.zscore_1h !== null && Math.abs(r.zscore_1h) >= 3 ? "hot" : ""}`}>
                      {zscore(r.zscore_1h)}
                    </td>
                    <td className="n">{compact(r.volume_24h)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel title="Alerts" flex="1 1 300px" table={false}>
          {s && s.alerts.length === 0 && <p className="muted small">No alerts at this time.</p>}
          {(s?.alerts ?? []).map((a, i) => (
            <div key={`${a.kind}-${a.subject}-${i}`} className={`alert ${a.severity}`}>
              <strong>{ALERT_TITLE[a.kind]}</strong>
              <br />
              {a.subject}: {a.message}
            </div>
          ))}
          <Link href={`/ops${query}`} className="small">Open Data and ops</Link>
        </Panel>
      </div>

      <div className="row">
        <Panel title="Rates · daily" note="FRED, Bank of England">
          <table className="t">
            <thead>
              <tr>
                <th scope="col" style={{ width: "34%" }}>Series</th>
                <th scope="col" className="r" style={{ width: "22%" }}>Latest</th>
                <th scope="col" className="r" style={{ width: "20%" }}>1d (bp)</th>
                <th scope="col" className="r" style={{ width: "24%" }}>Date</th>
              </tr>
            </thead>
            <tbody>
              {(s?.rates ?? []).map((r) => (
                <tr key={r.series_id}>
                  <th scope="row">{r.label}</th>
                  <td className="n">{rate(r.value)}</td>
                  <td className={`n ${tone(r.change === null ? null : Math.round(r.change))}`}>{bp(r.change)}</td>
                  <td className="n muted">{shortDate(r.obs_date)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>

        <Panel title="FX · daily reference" note="ECB, for information only">
          <table className="t">
            <thead>
              <tr>
                <th scope="col" style={{ width: "34%" }}>Pair</th>
                <th scope="col" className="r" style={{ width: "22%" }}>Rate</th>
                <th scope="col" className="r" style={{ width: "20%" }}>1d</th>
                <th scope="col" className="r" style={{ width: "24%" }}>Date</th>
              </tr>
            </thead>
            <tbody>
              {(s?.fx ?? []).map((r) => (
                <tr key={r.series_id}>
                  <th scope="row">{r.label}</th>
                  <td className="n">{fxRate(r.value)}</td>
                  <td className={`n ${tone(r.change)}`}>{pct(r.change)}</td>
                  <td className="n muted">{shortDate(r.obs_date)}</td>
                </tr>
              ))}
              {gbpusd && (
                <tr>
                  <th scope="row" title="EUR/USD divided by EUR/GBP">GBP/USD (cross)</th>
                  <td className="n">{fxRate(gbpusd.value)}</td>
                  <td className={`n ${tone(gbpusd.change)}`}>{pct(gbpusd.change)}</td>
                  <td className="n muted">{shortDate(gbpusd.obs_date)}</td>
                </tr>
              )}
            </tbody>
          </table>
        </Panel>
      </div>
    </>
  );
}
