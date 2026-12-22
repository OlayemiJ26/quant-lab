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
  return null; // live quotes and history need the server
}
