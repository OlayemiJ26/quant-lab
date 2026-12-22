"use client";

import { STATIC } from "@/lib/dataMode";
import { age, bytes, compact, ms } from "@/lib/format";
import type { Ops, ServiceHealth } from "@/lib/types";
import { Notice, Panel } from "../components/Panel";
import { TopBar } from "../components/TopBar";
import { useApi } from "../components/useApi";

const TOPICS = ["md.trades.v1", "md.quotes.v1", "md.bars.1s.v1", "md.bars.1m.v1", "md.daily.v1"];
const GROUPS: [string, string][] = [["kdb-handler", "kdb handler"], ["bar-builder", "Bar builder"],
                                    ["archiver", "Archiver"]];
const LOADERS: [string, string][] = [["fred", "FRED: Treasuries, SOFR"], ["boe", "Bank of England: SONIA"],
                                     ["ecb", "ECB reference rates"]];
const TARGET_NS = 1e9;
const GOOD = new Set(["ok", "stub"]);

type Feed = { connected?: boolean; msgs_per_s?: number; last_message_ns?: number; reconnects?: number };

function Status({ status }: { status: string }) {
  const kind = GOOD.has(status) ? "good" : status === "degraded" || status === "waiting" ? "warn" : "bad";
  const label = { ok: "Healthy", stub: "Stub", degraded: "Degraded", waiting: "Waiting" }[status] ?? status;
  return <span className={`pill ${kind}`}>{label[0].toUpperCase() + label.slice(1)}</span>;
}

function num(v: unknown): number | null {
  return typeof v === "number" ? v : null;
}

function headline(svc: ServiceHealth): string {
  const d = svc.details ?? {};
  if (svc.error) return svc.error;
  if (typeof d.last_error === "string") return d.last_error;
  const parts: string[] = [];
  for (const [k, label] of [["delivered", "delivered"], ["bars_sent", "bars sent"],
                            ["rows_sent", "rows to kdb"], ["files_written", "files"],
                            ["rows_written", "rows archived"], ["sent", "sent last run"]] as const) {
    const v = num(d[k]);
    if (v !== null) parts.push(`${compact(v)} ${label}`);
  }
  return parts.join(" · ");
}

export function DataOps() {
  const ops = useApi<Ops>("v1/ops", 5000);
  const o = ops.data;
  // A recording is shown as of the moment it was taken, not as of now.
  const recordedMs = STATIC && o?.recorded_at ? Date.parse(o.recorded_at) : null;
  const nowNs = (recordedMs ?? ops.fetchedAt ?? Date.now()) * 1e6;
  const asOfIso = recordedMs !== null ? new Date(recordedMs).toISOString()
    : ops.fetchedAt ? new Date(ops.fetchedAt).toISOString() : null;

  const services = Object.entries(o?.services ?? {});
  const healthy = services.filter(([, s]) => GOOD.has(s.status)).length;
  const ingest = (o?.services.ingest?.details ?? {}) as Record<string, Feed>;
  const feeds = (["binance", "coinbase"] as const).map((n) => [n, ingest[n] ?? {}] as const);
  const msgsPerS = feeds.reduce((t, [, f]) => t + (f.msgs_per_s ?? 0), 0);
  const loaders = o?.services.loaders;
  const ld = (loaders?.details ?? {}) as Record<string, unknown>;
  const errors = (ld.errors ?? {}) as Record<string, string>;
  const rowsBySource = (ld.rows_by_source ?? {}) as Record<string, number>;
  const lat = o?.kdb.latency;
  const memUsed = o?.kdb.memHeap ?? null;
  const memCap = o?.kdb.memCap ?? null;

  return (
    <>
      <TopBar title="Data and ops" asOfIso={asOfIso} replayable={false} />
      <div className="row tight">
        {o && (
          <div className={`chip ${healthy === services.length ? "good" : "warn"}`}>
            {healthy} of {services.length} services healthy
          </div>
        )}
      </div>
      {ops.error && <Notice kind="error">Ops data unavailable: {ops.error}</Notice>}
      {ops.loading && !o && <Notice>Loading…</Notice>}
      {STATIC && o && (
        <Notice>Recorded on the live server at {asOfIso?.replace("T", " ").slice(0, 16)} UTC. This copy has no live server behind it.</Notice>
      )}
      {o?.synthetic && (
        <Notice kind="warn">Synthetic figures from the developer API (tools/dev_api.py), not a running platform.</Notice>
      )}

      <div className="tiles">
        <div className="tile">
          <div className="muted small">Exchange to kdb latency, p95</div>
          <div className="big mono">{o?.kdb.error ? "–" : ms(lat?.p95)}</div>
          <div className={`small ${lat?.p95 && lat.p95 > TARGET_NS ? "warn-text" : "muted"}`}>
            target under 1,000 ms · last {lat?.count?.toLocaleString("en-GB") ?? 0} trades
          </div>
        </div>
        <div className="tile">
          <div className="muted small">Messages per second, all feeds</div>
          <div className="big mono">{o ? msgsPerS.toLocaleString("en-GB") : "–"}</div>
          <div className="muted small">Binance and Coinbase, last second</div>
        </div>
        <div className="tile">
          <div className="muted small">KDB-X memory (heap)</div>
          <div className="big mono">
            {memUsed !== null && memCap ? `${(memUsed / 2 ** 30).toFixed(1)} / ${Math.round(memCap / 2 ** 30)} GB` : "–"}
          </div>
          <div className="bar">
            <div style={{ width: `${memUsed !== null && memCap ? Math.min(100, (100 * memUsed) / memCap) : 0}%` }} />
          </div>
        </div>
        <div className="tile">
          <div className="muted small">Parquet on S3</div>
          <div className="big mono">{bytes(o?.storage.bytes)}</div>
          <div className="muted small">
            {o?.storage.error ? o.storage.error : `${(o?.storage.files ?? 0).toLocaleString("en-GB")} files`}
          </div>
        </div>
      </div>

      <div className="row">
        <Panel title="Live feeds" flex="1 1 460px">
          <table className="t">
            <thead>
              <tr>
                <th scope="col" style={{ width: "30%" }}>Feed</th>
                <th scope="col" style={{ width: "18%" }}>Status</th>
                <th scope="col" className="r" style={{ width: "16%" }}>Msg/s</th>
                <th scope="col" className="r" style={{ width: "18%" }}>Last message</th>
                <th scope="col" className="r" style={{ width: "18%" }}>Reconnects</th>
              </tr>
            </thead>
            <tbody>
              {feeds.map(([name, f]) => (
                <tr key={name}>
                  <th scope="row">{name === "binance" ? "Binance trades and best bid/offer" : "Coinbase ticker"}</th>
                  <td><Status status={f.connected === undefined ? "unknown" : f.connected ? "ok" : "degraded"} /></td>
                  <td className="n">{f.msgs_per_s ?? "–"}</td>
                  <td className="n">{f.last_message_ns ? age(f.last_message_ns, nowNs) : "–"}</td>
                  <td className="n">{f.reconnects ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>

        <Panel title="Consumer lag by topic" flex="1 1 460px"
               note="messages not yet processed">
          <table className="t">
            <thead>
              <tr>
                <th scope="col" style={{ width: "34%" }}>Topic</th>
                {GROUPS.map(([, label]) => <th key={label} scope="col" className="r">{label}</th>)}
              </tr>
            </thead>
            <tbody>
              {TOPICS.map((t) => (
                <tr key={t}>
                  <th scope="row" className="mono small">{t}</th>
                  {GROUPS.map(([g]) => {
                    const lag = o?.consumer_lag[g];
                    const v = lag?.topics?.[t];
                    return <td key={g} className="n">{lag?.error ? "error" : v === undefined ? "–" : v.toLocaleString("en-GB")}</td>;
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small pad">The archiver writes an hour at a time, so its lag rises and falls by design.</p>
        </Panel>
      </div>

      <div className="row">
        <Panel title="Daily and bulk loaders" flex="1 1 460px">
          <div className="scroll">
            <table className="t">
              <thead>
                <tr>
                  <th scope="col" style={{ width: "30%" }}>Loader</th>
                  <th scope="col" style={{ width: "16%" }}>Status</th>
                  <th scope="col" className="r" style={{ width: "18%" }}>Last run</th>
                  <th scope="col" className="r" style={{ width: "12%" }}>Rows</th>
                  <th scope="col" style={{ width: "24%" }}>Next run</th>
                </tr>
              </thead>
              <tbody>
                {LOADERS.map(([src, label]) => {
                  const last = num(ld.last_run_ns);
                  const next = num(ld.next_run_ns);
                  return (
                    <tr key={src}>
                      <th scope="row">{label}</th>
                      <td>{loaders ? <Status status={errors[src] ? "degraded" : "ok"} /> : "–"}</td>
                      <td className="n">{last ? `${age(last, nowNs)} ago` : "–"}</td>
                      <td className="n">{rowsBySource[src] ?? (last ? 0 : "–")}</td>
                      <td className="muted">{errors[src] ? errors[src] : next ? `in ${age(nowNs, next)}` : "–"}</td>
                    </tr>
                  );
                })}
                <tr>
                  <th scope="row">Binance archive: trades</th>
                  <td><span className="pill info">On demand</span></td>
                  <td className="n">–</td>
                  <td className="n">–</td>
                  <td className="muted">Data checks workflow; results in results/phase-1</td>
                </tr>
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel title="Services" flex="1 1 460px">
          <table className="t">
            <thead>
              <tr>
                <th scope="col" style={{ width: "26%" }}>Service</th>
                <th scope="col" style={{ width: "18%" }}>Status</th>
                <th scope="col">Detail</th>
              </tr>
            </thead>
            <tbody>
              {services.map(([name, svc]) => (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  <td><Status status={svc.status} /></td>
                  <td className="muted small">{headline(svc)}</td>
                </tr>
              ))}
              {o && (
                <tr>
                  <th scope="row">kdb (RDB)</th>
                  <td><Status status={o.kdb.error ? "unreachable" : "ok"} /></td>
                  <td className="muted small">
                    {o.kdb.error ?? Object.entries(o.kdb.rows ?? {}).map(([t, n]) => `${t} ${compact(n)}`).join(" · ")}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </Panel>
      </div>
    </>
  );
}
