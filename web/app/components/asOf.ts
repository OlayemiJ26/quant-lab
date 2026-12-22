"use client";

import { useSearchParams } from "next/navigation";

import { STATIC } from "@/lib/dataMode";
import { useManifest } from "./useManifest";

/** The as-of lives in the URL (?as_of=...), so every page and every panel share it. The
 *  static (recorded) build has no live mode: without a time it shows the latest recording. */
export function useAsOf(): { mode: "live" | "replay"; asOf: string | null; query: string } {
  const params = useSearchParams();
  const manifest = useManifest();
  const asOf = params.get("as_of") ?? (STATIC ? (manifest?.times.at(-1) ?? null) : null);
  const mode = STATIC || asOf ? "replay" : "live";
  return { mode, asOf, query: asOf ? `?as_of=${encodeURIComponent(asOf)}` : "" };
}
