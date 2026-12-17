"use client";
// Global yon ta'sirlar: mavzu, sozlamalarni saqlash, backend health, tool'lar keshi, klaviatura, avtomatik saqlash.
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useApp } from "@/lib/store";
import { loadTools } from "@/components/toolbox/useTools";
import { saveProject } from "@/components/panels/projectActions";

const KEY = "rslab.ui";

export function AppEffects() {
  const theme = useApp((s) => s.theme);
  const settings = useApp((s) => s.settings);
  const [restored, setRestored] = useState(false);

  // sozlamalarni tiklash (bir marta)
  useEffect(() => {
    try {
      const s = JSON.parse(localStorage.getItem(KEY) || "{}") as { theme?: "light" | "dark"; settings?: Partial<typeof settings> };
      if (s.theme) useApp.getState().set({ theme: s.theme });
      if (s.settings) useApp.getState().setSettings(s.settings);
    } catch { /* */ }
    setRestored(true);
  }, []);

  useEffect(() => {
    if (!restored) return;   // avval saqlangan sozlamalar tiklansin, keyin yoziladi
    document.documentElement.classList.toggle("dark", theme === "dark");
    try { localStorage.setItem(KEY, JSON.stringify({ theme, settings })); } catch { /* */ }
  }, [theme, settings, restored]);

  // backend health: har 15 s (aloqa yo'q bo'lsa har 5 s)
  useEffect(() => {
    let t: ReturnType<typeof setTimeout>;
    let stop = false;
    const tick = async () => {
      try { await api.health(); if (!useApp.getState().tools.length) loadTools().catch(() => undefined); } catch { /* backendOnline=false */ }
      if (!stop) t = setTimeout(tick, useApp.getState().backendOnline ? 15000 : 5000);
    };
    tick();
    return () => { stop = true; clearTimeout(t); };
  }, []);

  // klaviatura: Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z / Ctrl+S
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable)) return;
      if (!(e.ctrlKey || e.metaKey)) return;
      const k = e.key.toLowerCase();
      if (k === "z" && !e.shiftKey) { e.preventDefault(); useApp.getState().undo(); }
      else if (k === "y" || (k === "z" && e.shiftKey)) { e.preventDefault(); useApp.getState().redo(); }
      else if (k === "s") { e.preventDefault(); saveProject(); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  // avtomatik saqlash: saqlangan loyiha o'zgarganda 4 s kutib PUT
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | null = null;
    const unsub = useApp.subscribe((s, prev) => {
      if (!s.settings.autosave || !s.projectId) return;
      if (s.layers === prev.layers && s.aoi === prev.aoi && s.view === prev.view && s.projectName === prev.projectName) return;
      if (s.projectId !== prev.projectId) return;   // yangi ochilgan loyiha
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => { saveProject(true); }, 4000);
    });
    return () => { unsub(); if (timer) clearTimeout(timer); };
  }, []);

  return null;
}
