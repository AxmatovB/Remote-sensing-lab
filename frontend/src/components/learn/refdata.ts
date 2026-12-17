"use client";
// /reference/* javoblarini xavfsiz o'qish uchun yordamchilar (javob shakli massiv yoki obyekt bo'lishi mumkin).

export interface RefBand {
  id: string; name?: string; uz?: string; common?: string; asset?: string | null;
  center_nm?: number; bandwidth_nm?: number; min_um?: number; max_um?: number; min_nm?: number; max_nm?: number;
  res_m?: number; note?: string;
}
export interface RefSatellite {
  key: string; name: string; agency?: string; launch?: Record<string, string>; sensor?: string;
  orbit?: { type?: string; altitude_km?: number; inclination_deg?: number; local_time?: string };
  swath_km?: number; temporal?: string; radiometric_bits?: number | null; spatial?: string;
  bands?: RefBand[]; uses?: string[]; source?: string;
}

export function parseSatellites(r: unknown): { satellites: RefSatellite[]; sources: Record<string, string> } {
  if (Array.isArray(r)) return { satellites: r as RefSatellite[], sources: {} };
  const o = (r ?? {}) as Record<string, unknown>;
  const sats = Array.isArray(o.satellites) ? o.satellites : Array.isArray(o.items) ? o.items : [];
  const sources = o.sources && typeof o.sources === "object" ? (o.sources as Record<string, string>) : {};
  return { satellites: sats as RefSatellite[], sources };
}

/** Kanal diapazoni mikrometrda [min, max] (rasmiy ma'lumotdagi maydonlardan). */
export function bandRangeUm(b: RefBand): [number, number] | null {
  if (typeof b.min_um === "number" && typeof b.max_um === "number") return [b.min_um, b.max_um];
  if (typeof b.center_nm === "number" && typeof b.bandwidth_nm === "number") return [(b.center_nm - b.bandwidth_nm / 2) / 1000, (b.center_nm + b.bandwidth_nm / 2) / 1000];
  if (typeof b.min_nm === "number" && typeof b.max_nm === "number") return [b.min_nm / 1000, b.max_nm / 1000];
  return null;
}

export interface RefIndex {
  key: string; name?: string; formula?: string; bands?: string[]; range?: number[]; reference?: string;
  variables?: Record<string, string>; how?: string; interpretation?: [number, number, string][]; limitations?: string; uses?: string[]; cmap?: string;
}

export function parseIndices(r: unknown): RefIndex[] {
  if (Array.isArray(r)) return (r as RefIndex[]).map((x, i) => ({ ...x, key: x.key ?? String(i) }));
  const o = (r ?? {}) as Record<string, unknown>;
  const src = o.indices && typeof o.indices === "object" ? (o.indices as Record<string, unknown>) : o;
  if (Array.isArray(src)) return parseIndices(src);
  return Object.entries(src).filter(([, v]) => v && typeof v === "object").map(([k, v]) => ({ key: k, ...(v as Omit<RefIndex, "key">) }));
}
