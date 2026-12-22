"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { STATIC, staticUrl } from "@/lib/dataMode";
import { useManifest } from "./useManifest";

export interface ApiState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  fetchedAt: number | null; // ms, browser clock
}

/** GET /api/q/<path>; polls every `pollMs` if given. Keeps the last good data on error. */
export function useApi<T>(path: string | null, pollMs?: number): ApiState<T> {
  const manifest = useManifest();
  // Static build: read the recorded file for this path; nothing to poll.
  const url = path === null ? null : STATIC ? staticUrl(path, manifest) : `/api/q/${path}`;
  if (STATIC) pollMs = undefined;
  const [state, setState] = useState<ApiState<T>>({ data: null, error: null, loading: true,
                                                    fetchedAt: null });
  const current = useRef(url);
  current.current = url;

  const load = useCallback(async (p: string) => {
    try {
      const resp = await fetch(p, { cache: "no-store" });
      const body = await resp.json();
      if (current.current !== p) return; // the as-of changed while this was in flight
      if (!resp.ok) {
        setState((s) => ({ ...s, loading: false,
                           error: typeof body.detail === "string" ? body.detail : resp.statusText }));
      } else {
        setState({ data: body as T, error: null, loading: false, fetchedAt: Date.now() });
      }
    } catch (err) {
      if (current.current === p) {
        setState((s) => ({ ...s, loading: false, error: (err as Error).message }));
      }
    }
  }, []);

  useEffect(() => {
    if (path === null) return;
    if (url === null) {
      // Static build: still loading the manifest, or this needs the live server.
      setState({ data: null, loading: STATIC && manifest === null, fetchedAt: null,
                 error: STATIC && manifest !== null ? "not in this recording" : null });
      return;
    }
    setState({ data: null, error: null, loading: true, fetchedAt: null });
    void load(url);
    if (!pollMs) return;
    const id = setInterval(() => void load(url), pollMs);
    return () => clearInterval(id);
  }, [path, url, manifest, pollMs, load]);

  return state;
}
