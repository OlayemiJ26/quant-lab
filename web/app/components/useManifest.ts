"use client";

import { useEffect, useState } from "react";

import { STATIC, type Manifest } from "@/lib/dataMode";

let cached: Promise<Manifest | null> | null = null;

function load(): Promise<Manifest | null> {
  cached ??= fetch("/replay/manifest.json", { cache: "no-store" })
    .then((r) => (r.ok ? (r.json() as Promise<Manifest>) : null))
    .catch(() => null);
  return cached;
}

/** The recorded-replay manifest in static mode (loaded once); always null on the server build. */
export function useManifest(): Manifest | null {
  const [m, setM] = useState<Manifest | null>(null);
  useEffect(() => {
    if (STATIC) void load().then(setM);
  }, []);
  return m;
}
