"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";

const cache = new Map<string, unknown>();

/** Small data-fetching hook with stale-while-revalidate cache and abort-safe updates. */
export function useApi<T>(url: string | null, opts: { keepPrevious?: boolean } = {}) {
  const [data, setData] = useState<T | undefined>(() => (url ? (cache.get(url) as T | undefined) : undefined));
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState<boolean>(!!url && !cache.has(url));
  const seq = useRef(0);

  const load = useCallback(async () => {
    if (!url) return;
    const id = ++seq.current;
    if (cache.has(url)) setData(cache.get(url) as T);
    else if (!opts.keepPrevious) setData(undefined);
    setLoading(true);
    setError(null);
    try {
      const d = await api<T>(url);
      if (id !== seq.current) return;
      cache.set(url, d);
      setData(d);
    } catch (e) {
      if (id !== seq.current) return;
      setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
    } finally {
      if (id === seq.current) setLoading(false);
    }
  }, [url, opts.keepPrevious]);

  useEffect(() => {
    load();
  }, [load]);

  return { data, error, loading, reload: load, setData };
}

export function invalidate(prefix: string) {
  for (const k of [...cache.keys()]) if (k.startsWith(prefix)) cache.delete(k);
}
