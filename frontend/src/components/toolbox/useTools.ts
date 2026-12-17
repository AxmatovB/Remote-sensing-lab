"use client";
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/store";

let inflight: Promise<void> | null = null;

/** /tools ro'yxatini bir marta yuklab store.tools ga yozadi. */
export function loadTools(force = false): Promise<void> {
  if (!force && useApp.getState().tools.length) return Promise.resolve();
  if (inflight) return inflight;
  inflight = api.tools()
    .then((t) => { useApp.getState().set({ tools: t }); })
    .finally(() => { inflight = null; });
  return inflight;
}

export function useTools() {
  const tools = useApp((s) => s.tools);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const reload = (force = true) => {
    setLoading(true);
    setErr(null);
    loadTools(force).catch((e) => setErr(errorText(e))).finally(() => setLoading(false));
  };
  useEffect(() => { if (!useApp.getState().tools.length) reload(false); }, []);
  return { tools, err, loading, reload };
}
