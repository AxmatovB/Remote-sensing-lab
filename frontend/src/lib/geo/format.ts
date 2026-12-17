import { haUnit } from "@/lib/i18n";
// Koordinata va o'lcham formatlash (sof funksiyalar).

/** Darajani DMS ko'rinishiga: 69.2401 → 69°14′24.36″ E */
export function toDMS(deg: number, axis: "lon" | "lat", secDecimals = 2): string {
  if (!Number.isFinite(deg)) return "—";
  const hemi = axis === "lat" ? (deg >= 0 ? "N" : "S") : (deg >= 0 ? "E" : "W");
  const abs = Math.abs(deg);
  let d = Math.floor(abs);
  let m = Math.floor((abs - d) * 60);
  let s = (abs - d - m / 60) * 3600;
  // yaxlitlashda 60″ / 60′ chiqib qolmasligi uchun
  const p = 10 ** secDecimals;
  s = Math.round(s * p) / p;
  if (s >= 60) { s -= 60; m += 1; }
  if (m >= 60) { m -= 60; d += 1; }
  return `${d}°${String(m).padStart(2, "0")}′${s.toFixed(secDecimals).padStart(secDecimals ? secDecimals + 3 : 2, "0")}″ ${hemi}`;
}

/** lon/lat juftini o'nli daraja ko'rinishida. */
export function formatLonLat(lon: number, lat: number, digits = 6): string {
  return `${lon.toFixed(digits)}, ${lat.toFixed(digits)}`;
}

/** Masofa: < 1 km → m, aks holda km. */
export function formatDistance(m: number): string {
  if (!Number.isFinite(m)) return "—";
  if (m < 1000) return `${m.toFixed(m < 10 ? 2 : 1)} m`;
  return `${(m / 1000).toFixed(m < 100000 ? 3 : 1)} km`;
}

/** Maydon: m² / ga (gektar) / km² — asosiy qiymat va ikkinchi birlik. */
export function formatArea(m2: number): { primary: string; secondary: string } {
  if (!Number.isFinite(m2)) return { primary: "—", secondary: "" };
  const ha = m2 / 1e4, km2 = m2 / 1e6;
  if (m2 < 1e4) return { primary: `${m2.toFixed(1)} m²`, secondary: `${ha.toFixed(4)} ${haUnit()}` };
  if (km2 < 1) return { primary: `${ha.toFixed(2)} ${haUnit()}`, secondary: `${km2.toFixed(4)} km²` };
  return { primary: `${fmtNum(km2, 3)} km²`, secondary: `${fmtNum(ha, 1)} ${haUnit()}` };
}

/** Minglarni bo'sh joy bilan ajratish (1 234 567.89). */
export function fmtNum(v: number, digits = 2): string {
  if (!Number.isFinite(v)) return "—";
  const [i, f] = Math.abs(v).toFixed(digits).split(".");
  const grouped = i.replace(/\B(?=(\d{3})+(?!\d))/g, "\u202f");
  return `${v < 0 ? "−" : ""}${grouped}${f ? "." + f : ""}`;
}
