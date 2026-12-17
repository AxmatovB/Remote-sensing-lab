"use client";
// Xarita komponentlarining ichki holati (umumiy store.ts ga kirmaydigan narsalar):
// basemap, kursor koordinatasi, o'lchash, chegarani oldindan ko'rish, identify tafsilotlari.
// MapLibre instansiyasi modul darajasida saqlanadi (React holatiga emas).
import { create } from "zustand";
import type { Map as MlMap } from "maplibre-gl";
import type { Feature } from "geojson";
import type { BasemapId } from "./basemaps";
import { useApp } from "@/lib/store";

export interface MeasureState {
  kind: "distance" | "area";
  points: [number, number][];
  finished: boolean;
}

export interface IdentifyExtra {
  kind: "raster" | "vector";
  x?: number | null; y?: number | null; crs?: string | null;
  indices?: Record<string, number | null>;
  bandMeta?: { name: string; center_nm?: number; common?: string; unit?: string }[];
  datasetName?: string;
  real?: boolean; demo?: boolean;
  error?: string;
}

interface MapUiState {
  basemap: BasemapId;
  cursor: [number, number] | null;
  measure: MeasureState | null;
  measureCursor: [number, number] | null;
  previewBoundary: Feature | null;     // AoiManager'da tanlangan, hali AOI qilinmagan chegara
  identifyExtra: Record<string, IdentifyExtra>;
  identifyLoading: boolean;
  aoiNote: string | null;              // AOI hisoblash manbasi haqida izoh
  aoiBusy: boolean;
  mapReady: boolean;
  set: (p: Partial<MapUiState>) => void;
  /** Xabar (UI agentining toast tizimi orqali); bir xil matn 10 s ichida takrorlanmaydi. */
  notify: (kind: "info" | "warn" | "error" | "success", text: string) => void;
}

const recent = new Map<string, number>();

export const useMapUi = create<MapUiState>((set) => ({
  basemap: "osm",
  cursor: null,
  measure: null,
  measureCursor: null,
  previewBoundary: null,
  identifyExtra: {},
  identifyLoading: false,
  aoiNote: null,
  aoiBusy: false,
  mapReady: false,
  set: (p) => set(p),
  notify: (kind, text) => {
    const now = Date.now();
    const last = recent.get(text);
    if (last && now - last < 10000) return;
    recent.set(text, now);
    const app = useApp.getState() as unknown as { toast?: (k: "info" | "success" | "error", t: string) => void };
    if (typeof app.toast === "function") app.toast(kind === "warn" ? "error" : kind, text);
    else console.warn("[map]", text);
  },
}));

// ---- MapLibre instansiyasi (bitta xarita)
let currentMap: MlMap | null = null;
export const setCurrentMap = (m: MlMap | null) => { currentMap = m; };
export const getCurrentMap = () => currentMap;
