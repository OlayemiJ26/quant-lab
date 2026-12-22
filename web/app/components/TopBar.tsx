"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { STATIC } from "@/lib/dataMode";
import { clock } from "@/lib/format";
import { useAsOf } from "./asOf";
import { useManifest } from "./useManifest";

/** "2026-12-17T14:00:00Z" <-> the value of an <input type="datetime-local"> read as UTC. */
function toInput(iso: string | null): string {
  if (!iso) {
    const d = new Date(Date.now() - 60 * 60 * 1000);
    return d.toISOString().slice(0, 19);
  }
  return iso.replace(/Z$/, "").slice(0, 19);
}

export function TopBar({ title, asOfIso, replayable = true }: {
  title: string;
  asOfIso: string | null;
  replayable?: boolean;
}) {
  const { mode, asOf } = useAsOf();
  const router = useRouter();
  const path = usePathname();
  const [picking, setPicking] = useState(false);
  const [value, setValue] = useState(toInput(asOf));
  useEffect(() => setValue(toInput(asOf)), [asOf]);

  const manifest = useManifest();
  const go = (iso: string | null) => {
    setPicking(false);
    router.push(iso ? `${path}?as_of=${encodeURIComponent(iso)}` : path);
  };

  return (
    <div className="topbar">
      <h1>{title}</h1>
      {replayable && STATIC && (
        <div className="switch" role="group" aria-label="Live or replay">
          <button type="button" disabled title="Live prices run on the server only">Live</button>
          <label className="on recorded">
            <span className="sr-only">Recorded time (UTC)</span>
            <select value={asOf ?? ""} onChange={(e) => go(e.target.value)}>
              {(manifest?.times ?? []).map((t) => (
                <option key={t} value={t}>Replay: {t.slice(5, 10)} {t.slice(11, 16)} UTC</option>
              ))}
            </select>
          </label>
        </div>
      )}
      {replayable && !STATIC && (
        <div className="switch" role="group" aria-label="Live or replay">
          <button type="button" className={mode === "live" ? "on" : ""} aria-pressed={mode === "live"}
                  onClick={() => go(null)}>Live</button>
          <button type="button" className={mode === "replay" ? "on" : ""}
                  aria-pressed={mode === "replay"} onClick={() => setPicking((p) => !p)}>
            {mode === "replay" && asOf ? `Replay: ${asOf.slice(0, 10)}` : "Replay"}
          </button>
        </div>
      )}
      {picking && (
        <form className="picker" onSubmit={(e) => { e.preventDefault(); go(`${value}Z`); }}>
          <label>
            Replay at (UTC)
            <input type="datetime-local" step={1} value={value} required
                   onChange={(e) => setValue(e.target.value.length === 16 ? `${e.target.value}:00` : e.target.value)} />
          </label>
          <button type="submit">Show</button>
        </form>
      )}
      <div className="chip">
        As of <span className="mono">{asOfIso ? clock(asOfIso) : "–"}</span>
        {asOfIso && mode === "replay" && <span className="muted"> {asOfIso.slice(0, 10)}</span>}
      </div>
      {!replayable && mode === "replay" && (
        <div className="chip muted">Platform health is always live</div>
      )}
      <div className="chip later">Scenario: base · Phase 5</div>
      <div className="chip later">Book: none yet · Phase 4</div>
    </div>
  );
}
