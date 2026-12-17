"use client";
import { tr } from "@/lib/i18n";
// Spektral tahlil (Spectral Analysis) holati: xaritada bosilgan piksellarning spektrlari (8 tagacha "pin").
// Barcha qiymatlar API dan: /datasets/{id}/identify (yuklangan raster) yoki /scenes/{id}/spectrum (hali yuklanmagan sahna).
// To'lqin uzunligi (center_nm): dataset kanal metadata'si yoki /reference/satellites (backend catalog/sensors.py — ESA/USGS).
import { create } from "zustand";
import { api } from "@/lib/api";
import type { BandMeta, Dataset } from "@/lib/types";
import { parseSatellites, type RefSatellite } from "@/components/learn/refdata";

export const MAX_PINS = 8;

/** Bir xil rang tartibi (ikkala mavzuda o'qiladigan, kategorik). */
export const PIN_COLORS = ["#3b82c4", "#2f9e5b", "#d9822b", "#c2413b", "#8b5cc7", "#1fa3a8", "#b8892a", "#d0558f"];

export interface SpectrumPoint { band: string; label: string; nm: number; value: number }

export interface PinnedSpectrum {
  id: string;
  name: string;                 // foydalanuvchi bergan nom ("Suv", "O'simlik" ...)
  color: string;
  lon: number; lat: number;
  source:
    | { kind: "dataset"; datasetId: string; datasetName: string }
    | { kind: "scene"; sceneId: string; collection?: string };
  real?: boolean; demo?: boolean;
  points: SpectrumPoint[];      // faqat reflectance kanallari, nm bo'yicha tartiblangan
  skipped: string[];            // to'lqin uzunligi noma'lum yoki qiymati yo'q (NaN/nodata) kanallar
  qa?: string | null;           // sahna spektrida SCL/QA sinfi
  note?: string | null;
}

export type PinInput = Omit<PinnedSpectrum, "id" | "color" | "name"> & { name?: string };

interface SpectralState {
  pins: PinnedSpectrum[];
  add: (p: PinInput) => string | null;
  rename: (id: string, name: string) => void;
  remove: (id: string) => void;
  clear: () => void;
}

let seq = 0;
export const useSpectral = create<SpectralState>((set, get) => ({
  pins: [],
  add: (p) => {
    const cur = get().pins;
    if (cur.length >= MAX_PINS) return null;
    const used = new Set(cur.map((x) => x.color));
    const color = PIN_COLORS.find((c) => !used.has(c)) ?? PIN_COLORS[cur.length % PIN_COLORS.length];
    const id = `sp${Date.now().toString(36)}${(seq++).toString(36)}`;
    set({ pins: [...cur, { ...p, id, color, name: p.name?.trim() || tr("Piksel {0}", [cur.length + 1]) }] });
    return id;
  },
  rename: (id, name) => set((s) => ({ pins: s.pins.map((x) => (x.id === id ? { ...x, name } : x)) })),
  remove: (id) => set((s) => ({ pins: s.pins.filter((x) => x.id !== id) })),
  clear: () => set({ pins: [] }),
}));

// ---------------------------------------------------------------- to'lqin uzunligi ma'lumotnomasi
let refPromise: Promise<RefSatellite[]> | null = null;
function refSatellites(): Promise<RefSatellite[]> {
  if (!refPromise) refPromise = api.referenceSatellites().then((r) => parseSatellites(r).satellites).catch((e) => { refPromise = null; throw e; });
  return refPromise;
}

const REFLECTANCE_NAME = /^(coastal|blue|green|red|rededge\d?|nir\d*|swir\d+)$/i;
const isReflectanceBand = (b: BandMeta) =>
  b.name !== "qa" && (b.unit ? /reflect/i.test(b.unit) : REFLECTANCE_NAME.test(b.name));

/** Dataset kanallari uchun markaziy to'lqin uzunligi: avval dataset metadata'si, bo'lmasa /reference/satellites. */
async function wavelengths(ds: Dataset): Promise<Map<string, number>> {
  const out = new Map<string, number>();
  for (const b of ds.bands) if (typeof b.center_nm === "number") out.set(b.name, b.center_nm);
  const missing = ds.bands.filter((b) => isReflectanceBand(b) && !out.has(b.name));
  if (!missing.length) return out;
  const prov = ds.provenance as Dataset["provenance"] & { collection?: string; platform?: string };
  const col = String(prov.collection ?? "");
  const key = col.startsWith("sentinel-2") ? "sentinel-2" : col.startsWith("landsat") ? (/9/.test(String(prov.platform ?? "")) ? "landsat-9" : "landsat-8") : null;
  if (!key) return out;   // sensor noma'lum — to'lqin uzunligini taxmin qilmaymiz
  try {
    const sats = await refSatellites();
    const sat = sats.find((s) => s.key === key) ?? (key.startsWith("landsat") ? sats.find((s) => s.key.startsWith("landsat")) : undefined);
    for (const b of missing) {
      // Landsat C2 L2: dataset "nir" kanali — asset "nir08" (backend SENSOR_ASSETS)
      const asset = key.startsWith("landsat") && b.name === "nir" ? "nir08" : b.name;
      const rb = sat?.bands?.find((x) => x.asset === asset);
      const nm = rb?.center_nm ?? (typeof rb?.min_um === "number" && typeof rb?.max_um === "number" ? ((rb.min_um + rb.max_um) / 2) * 1000 : undefined);
      if (typeof nm === "number") out.set(b.name, nm);
    }
  } catch { /* ma'lumotnoma yuklanmadi — shu kanallar "skipped" bo'ladi */ }
  return out;
}

/** Identify natijasidan (dataset qiymatlari) spektr yasaydi. */
export async function spectrumFromIdentify(datasetId: string, values: Record<string, number | string | null>, lon: number, lat: number) {
  const ds = await api.dataset(datasetId);
  const nm = await wavelengths(ds);
  const points: SpectrumPoint[] = [];
  const skipped: string[] = [];
  for (const b of ds.bands.filter(isReflectanceBand)) {
    const v = values[b.name];
    const w = nm.get(b.name);
    if (typeof v !== "number" || !Number.isFinite(v) || w === undefined) { skipped.push(b.name); continue; }
    points.push({ band: b.name, label: b.description?.split(" ")[0] ?? b.name, nm: w, value: v });
  }
  points.sort((a, b) => a.nm - b.nm);
  return {
    lon, lat, points, skipped,
    source: { kind: "dataset" as const, datasetId, datasetName: ds.name },
    real: ds.provenance?.real, demo: ds.provenance?.demo,
  };
}

interface SceneSpectrumResp {
  scene_id?: string; collection?: string; lon?: number; lat?: number;
  bands?: { band_id?: string | null; common?: string; name?: string; center_nm?: number | null; value?: number | null }[];
  qa?: { class?: string; code?: number } | null;
  note?: string;
  provenance?: { real?: boolean; demo?: boolean };
}

/** GET /scenes/{id}/spectrum — hali yuklanmagan sahnaning asl pikselidan spektr. */
export async function spectrumFromScene(sceneId: string, lon: number, lat: number) {
  const r = (await api.spectrum(sceneId, lon, lat)) as SceneSpectrumResp;
  const points: SpectrumPoint[] = [];
  const skipped: string[] = [];
  for (const b of r.bands ?? []) {
    const name = b.common ?? b.name ?? b.band_id ?? "?";
    if (typeof b.value !== "number" || !Number.isFinite(b.value) || typeof b.center_nm !== "number") { skipped.push(name); continue; }
    points.push({ band: name, label: b.band_id ?? name, nm: b.center_nm, value: b.value });
  }
  points.sort((a, b) => a.nm - b.nm);
  return {
    lon: r.lon ?? lon, lat: r.lat ?? lat, points, skipped,
    source: { kind: "scene" as const, sceneId: r.scene_id ?? sceneId, collection: r.collection },
    real: r.provenance?.real, demo: r.provenance?.demo,
    qa: r.qa?.class ?? null, note: r.note ?? null,
  };
}

/** Spektral burchak (Spectral Angle Mapper, Kruse va b., 1993): umumiy kanallar bo'yicha, gradusda. */
export function spectralAngle(a: PinnedSpectrum, b: PinnedSpectrum): { deg: number; n: number } | null {
  const mb = new Map(b.points.map((p) => [p.band, p.value]));
  let dot = 0, na = 0, nb = 0, n = 0;
  for (const p of a.points) {
    const v = mb.get(p.band);
    if (v === undefined) continue;
    dot += p.value * v; na += p.value * p.value; nb += v * v; n++;
  }
  if (n < 2 || na === 0 || nb === 0) return null;
  const c = Math.max(-1, Math.min(1, dot / Math.sqrt(na * nb)));
  return { deg: (Math.acos(c) * 180) / Math.PI, n };
}

/** Pin qilingan spektrlar — "uzun" jadval (har qator: bitta piksel × kanal), CSV uchun. */
export function spectraRows(pins: PinnedSpectrum[]): unknown[][] {
  const rows = [["name", "source", "source_id", "lon", "lat", "band", "band_label", "center_nm", "reflectance"]];
  for (const p of pins) {
    const sid = p.source.kind === "dataset" ? p.source.datasetId : p.source.sceneId;
    for (const pt of p.points) rows.push([p.name, p.source.kind, sid, p.lon.toFixed(6), p.lat.toFixed(6), pt.band, pt.label, String(pt.nm), String(pt.value)]);
  }
  return rows;
}
