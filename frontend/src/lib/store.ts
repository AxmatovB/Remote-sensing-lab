"use client";
import { tr } from "@/lib/i18n";
// Markaziy holat (Zustand). Kontrakt: UI (layout, panellar) va xarita komponentlari shu store orqali bog'lanadi.
// Xarita ichki holati (MapLibre instansiyasi, chizish rejimi) — components/map ichida qoladi.
import { create } from "zustand";
import type { Aoi, Dataset, Job, MapLayer, MapMode, MapTool, SceneSummary, ToolSpec } from "./types";

export type LeftPanel = "browser" | "sources" | "layers" | "toolbox" | "aoi" | "projects" | "pipeline" | "training" | null;
export type RightPanel =
  | { kind: "layer"; layerId: string }
  | { kind: "tool"; toolId: string }
  | { kind: "scene"; sceneId: string }
  | { kind: "aoi" }
  | { kind: "identify" }
  | { kind: "job"; jobId: string }          // job hisobotini ko'rsatish
  | null;

// --- UI turlari (additive) ---
export interface UiSettings {
  areaUnit: "km2" | "ha";
  coordFormat: "dd" | "dms";
  autosave: boolean;
}
export interface Toast { id: number; kind: "info" | "success" | "error"; text: string }
export type TopDialog = "settings" | "export" | null;

export interface IdentifyResult {
  lon: number; lat: number;
  results: { layerId: string; layerName: string; values: Record<string, number | string | null> }[];
}

interface History { past: MapLayer[][]; future: MapLayer[][] }

export interface AppState {
  projectId: string | null;
  projectName: string;
  theme: "light" | "dark";

  leftPanel: LeftPanel;
  rightPanel: RightPanel;
  bottomOpen: boolean;

  mapMode: MapMode;
  mapTool: MapTool;
  view: { center: [number, number]; zoom: number; bearing: number; pitch: number };
  zoomRequest: { bounds: [number, number, number, number]; nonce: number } | null;

  aoi: Aoi | null;
  layers: MapLayer[];           // tartib: 0 = eng pastki
  selectedLayerId: string | null;
  history: History;

  scenes: SceneSummary[];       // oxirgi qidiruv natijalari
  selectedSceneId: string | null;
  datasets: Dataset[];
  jobs: Job[];
  identify: IdentifyResult | null;

  set: (p: Partial<AppState>) => void;
  setAoi: (a: Aoi | null) => void;
  addLayer: (l: MapLayer) => void;
  updateLayer: (id: string, p: Partial<MapLayer>) => void;
  removeLayer: (id: string) => void;
  moveLayer: (id: string, dir: "up" | "down") => void;
  zoomTo: (bounds: [number, number, number, number]) => void;
  undo: () => void;
  redo: () => void;
  upsertJob: (j: Job) => void;
  upsertDataset: (d: Dataset) => void;

  // --- UI maydonlari (additive) ---
  settings: UiSettings;
  cursor: [number, number] | null;          // xarita moduli kursor koordinatasini shu yerga yozishi mumkin (status bar ko'rsatadi)
  backendOnline: boolean | null;            // null = hali tekshirilmagan
  autoAddJobs: Record<string, true>;        // tugaganda natijasi avtomatik xaritaga qo'shiladigan job'lar
  tools: ToolSpec[];                        // /tools keshi
  toasts: Toast[];
  dialog: TopDialog;
  bottomTab: "active" | "history" | "spectral";   // "spectral" — M5 Spektral tahlil yorlig'i (additive)
  pipelineEditor: { open: boolean; pipelineId: string | null; template: string | null; nonce: number };
  setSettings: (p: Partial<UiSettings>) => void;
  toast: (kind: Toast["kind"], text: string) => void;
  dismissToast: (id: number) => void;
  updateLayerSilent: (id: string, p: Partial<MapLayer>) => void;   // tarixga yozmaydi (hover, slider sudrash)
  pushHistory: () => void;                                          // joriy qatlamlarni undo tarixiga yozadi
  reorderLayer: (id: string, toIndex: number) => void;             // drag & drop (0 = eng pastki)

  // --- M4 (o'quv namunalari) qo'shgan maydon (additive) ---
  /** Tool formasini oldindan to'ldirish: ToolForm `toolId` mos kelsa `values` ni qo'llaydi (nonce — har safar yangi). */
  toolPreset: { toolId: string; values: Record<string, unknown>; nonce: number } | null;
}

const snapshot = (s: AppState) => ({ past: [...s.history.past.slice(-49), s.layers], future: [] });

export const useApp = create<AppState>((set, get) => ({
  projectId: null,
  projectName: tr("Yangi loyiha"),
  theme: "dark",
  leftPanel: "layers",
  rightPanel: null,
  bottomOpen: false,
  mapMode: "2d",
  mapTool: "pan",
  view: { center: [64.5, 41.4], zoom: 5, bearing: 0, pitch: 0 },   // O'zbekiston
  zoomRequest: null,
  aoi: null,
  layers: [],
  selectedLayerId: null,
  history: { past: [], future: [] },
  scenes: [],
  selectedSceneId: null,
  datasets: [],
  jobs: [],
  identify: null,

  set: (p) => set(p),
  setAoi: (a) => set({ aoi: a }),
  addLayer: (l) => set((s) => ({ history: snapshot(s), layers: [...s.layers.filter((x) => x.id !== l.id), l], selectedLayerId: l.id })),
  updateLayer: (id, p) => set((s) => ({ history: snapshot(s), layers: s.layers.map((l) => (l.id === id ? { ...l, ...p } : l)) })),
  removeLayer: (id) => set((s) => ({ history: snapshot(s), layers: s.layers.filter((l) => l.id !== id), selectedLayerId: s.selectedLayerId === id ? null : s.selectedLayerId })),
  moveLayer: (id, dir) => set((s) => {
    const i = s.layers.findIndex((l) => l.id === id);
    const j = dir === "up" ? i + 1 : i - 1;
    if (i < 0 || j < 0 || j >= s.layers.length) return {};
    const arr = [...s.layers];
    [arr[i], arr[j]] = [arr[j], arr[i]];
    return { history: snapshot(s), layers: arr };
  }),
  zoomTo: (bounds) => set({ zoomRequest: { bounds, nonce: Date.now() } }),
  undo: () => set((s) => {
    const prev = s.history.past[s.history.past.length - 1];
    if (!prev) return {};
    return { layers: prev, history: { past: s.history.past.slice(0, -1), future: [s.layers, ...s.history.future] } };
  }),
  redo: () => set((s) => {
    const next = s.history.future[0];
    if (!next) return {};
    return { layers: next, history: { past: [...s.history.past, s.layers], future: s.history.future.slice(1) } };
  }),
  upsertJob: (j) => set((s) => ({ jobs: [j, ...s.jobs.filter((x) => x.id !== j.id)] })),
  upsertDataset: (d) => set((s) => ({ datasets: [d, ...s.datasets.filter((x) => x.id !== d.id)] })),

  settings: { areaUnit: "km2", coordFormat: "dd", autosave: false },
  cursor: null,
  backendOnline: null,
  autoAddJobs: {},
  tools: [],
  toasts: [],
  dialog: null,
  bottomTab: "active",
  pipelineEditor: { open: false, pipelineId: null, template: null, nonce: 0 },
  toolPreset: null,
  setSettings: (p) => set((s) => ({ settings: { ...s.settings, ...p } })),
  toast: (kind, text) => {
    const id = Date.now() + Math.random();
    set((s) => ({ toasts: [...s.toasts.slice(-4), { id, kind, text }] }));
    setTimeout(() => get().dismissToast(id), kind === "error" ? 9000 : 4500);
  },
  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  updateLayerSilent: (id, p) => set((s) => ({ layers: s.layers.map((l) => (l.id === id ? { ...l, ...p } : l)) })),
  pushHistory: () => set((s) => ({ history: snapshot(s) })),
  reorderLayer: (id, toIndex) => set((s) => {
    const i = s.layers.findIndex((l) => l.id === id);
    if (i < 0) return {};
    const arr = [...s.layers];
    const [it] = arr.splice(i, 1);
    arr.splice(Math.max(0, Math.min(arr.length, toIndex)), 0, it);
    return { history: snapshot(s), layers: arr };
  }),
}));

// NEXT_PUBLIC_API_URL "http://host:8000" yoki "http://host:8000/api" bo'lishi mumkin — ikkalasi ham /api ga keltiriladi
const RAW_API = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");
export const API_BASE = RAW_API.endsWith("/api") ? RAW_API : `${RAW_API}/api`;
