// Two ways the dashboard gets its data:
//   server: the browser asks /api/q/v1/... which passes requests to the API (live or replay)
//   static: NEXT_PUBLIC_STATIC=1 at build time (the Vercel copy). Pages read recorded files
//           from /replay/, written on the server by tools/export_replay.py. Replay only.

export const STATIC = process.env.NEXT_PUBLIC_STATIC === "1";

export interface Manifest {
  recorded_at: string;
  host: string;
  times: string[];
  every_minutes: number;
  files: Record<string, string>;
}

/** Map an API path to the recorded file that answers it, or null if there is none. */
export function staticUrl(path: string, manifest: Manifest | null): string | null {
  if (manifest === null) return null;
  const [route, query = ""] = path.split("?");
  if (route === "v1/ops") return "/replay/ops.json";
  if (route === "v1/snapshot") {
    const asOf = new URLSearchParams(query).get("as_of") ?? manifest.times.at(-1) ?? null;
    const file = asOf === null ? undefined : manifest.files[asOf];
    return file ? `/replay/${file}` : null;
  }
  // Rates and FX: one recorded view per curve and pair, at the latest recorded time. The
  // pricers need the server; the recording holds their default inputs only.
  const q = new URLSearchParams(query);
  if (route === "v1/rates") return `/replay/rates/${q.get("curve") ?? "UST"}.json`;
  if (route === "v1/rates/swap") return "/replay/rates/swap.json";
  if (route === "v1/fx") return `/replay/fx/${q.get("pair") ?? "EURUSD"}.json`;
  // Phase 3: the pages at their default inputs (the pricers need the server).
  if (route === "v1/credit") return "/replay/credit/view.json";
  if (route === "v1/equities") return `/replay/equities/${q.get("window") ?? "3Y"}.json`;
  if (route === "v1/vol/surface") return "/replay/vol/surface.json";
  if (route === "v1/vol/price") return "/replay/vol/price.json";
  return null; // live quotes, history and custom pricer inputs need the server
}
