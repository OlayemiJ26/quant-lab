"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export interface ApiState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  fetchedAt: number | null; // ms, browser clock
}

/** GET /api/q/<path>; polls every `pollMs` if given. Keeps the last good data on error. */
export function useApi<T>(path: string | null, pollMs?: number): ApiState<T> {
  const [state, setState] = useState<ApiState<T>>({ data: null, error: null, loading: true,
                                                    fetchedAt: null });
  const current = useRef(path);
  current.current = path;

  const load = useCallback(async (p: string) => {
    try {
      const resp = await fetch(`/api/q/${p}`, { cache: "no-store" });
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
    setState({ data: null, error: null, loading: true, fetchedAt: null });
    void load(path);
    if (!pollMs) return;
    const id = setInterval(() => void load(path), pollMs);
    return () => clearInterval(id);
  }, [path, pollMs, load]);

  return state;
}
