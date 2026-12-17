import { tr, haUnit } from "@/lib/i18n";
// Raqam, sana, maydon va koordinatalarni ko'rsatish uchun yordamchilar.
import type { UiSettings } from "./store";

export function num(v: unknown, digits = 3): string {
  if (v === null || v === undefined || v === "") return "—";
  const n = typeof v === "number" ? v : Number(v);
  if (!Number.isFinite(n)) return String(v);
  if (Number.isInteger(n) && Math.abs(n) < 1e15) return n.toLocaleString("en-US").replace(/,/g, " ");
  const a = Math.abs(n);
  if (a !== 0 && (a < 1e-3 || a >= 1e7)) return n.toExponential(Math.max(1, digits - 1));
  return Number(n.toFixed(digits)).toString();
}

export function pct(v: number | null | undefined, digits = 1): string {
  return v === null || v === undefined || !Number.isFinite(v) ? "—" : `${v.toFixed(digits)}%`;
}

export function date(v: string | null | undefined): string {
  if (!v) return "—";
  const d = new Date(v);
  if (isNaN(d.getTime())) return v;
  return d.toISOString().slice(0, 10);
}

export function dateTime(v: string | null | undefined): string {
  if (!v) return "—";
  const d = new Date(v);
  if (isNaN(d.getTime())) return v;
  const p = (x: number) => String(x).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function duration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(1)} s`;
  return tr("{0} min {1} s", [Math.floor(s / 60), Math.round(s % 60)]);
}

export function area(km2: number | null | undefined, unit: UiSettings["areaUnit"]): string {
  if (km2 === null || km2 === undefined || !Number.isFinite(km2)) return "—";
  return unit === "ha" ? `${num(km2 * 100, 2)} ${haUnit()}` : `${num(km2, 3)} km²`;
}

function dms(v: number, pos: string, neg: string): string {
  const s = v < 0 ? neg : pos;
  const a = Math.abs(v);
  const d = Math.floor(a);
  const mFloat = (a - d) * 60;
  const m = Math.floor(mFloat);
  const sec = (mFloat - m) * 60;
  return `${d}°${String(m).padStart(2, "0")}′${sec.toFixed(1).padStart(4, "0")}″${s}`;
}

export function coord(lon: number, lat: number, f: UiSettings["coordFormat"]): string {
  if (f === "dms") return `${dms(lat, "N", "S")} ${dms(lon, "E", "W")}`;
  return `${lat.toFixed(5)}, ${lon.toFixed(5)}`;
}

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 ** 2).toFixed(1)} MB`;
}

export function shortId(id: string | null | undefined): string {
  return id ? (id.length > 10 ? id.slice(0, 8) : id) : "—";
}
