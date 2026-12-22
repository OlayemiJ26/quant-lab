"use client";

import { useSearchParams } from "next/navigation";

/** The as-of lives in the URL (?as_of=...), so every page and every panel share it. */
export function useAsOf(): { mode: "live" | "replay"; asOf: string | null; query: string } {
  const params = useSearchParams();
  const asOf = params.get("as_of");
  return { mode: asOf ? "replay" : "live", asOf, query: asOf ? `?as_of=${encodeURIComponent(asOf)}` : "" };
}
