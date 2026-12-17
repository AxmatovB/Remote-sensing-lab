import { tr } from "@/lib/i18n";
// Chegara (bbox) va koordinata tekshiruvi yordamchilari (sof funksiyalar).
import type { GeoJSON, Position } from "geojson";

export type BBox = [number, number, number, number];

export function isValidLon(v: number) { return Number.isFinite(v) && v >= -180 && v <= 180; }
export function isValidLat(v: number) { return Number.isFinite(v) && v >= -90 && v <= 90; }

/** Har qanday GeoJSON obyektining bbox'i [minLon, minLat, maxLon, maxLat]; bo'sh bo'lsa null. */
export function bboxOf(g: GeoJSON | null | undefined): BBox | null {
  if (!g) return null;
  const b: BBox = [Infinity, Infinity, -Infinity, -Infinity];
  const visit = (p: Position) => {
    if (p[0] < b[0]) b[0] = p[0];
    if (p[1] < b[1]) b[1] = p[1];
    if (p[0] > b[2]) b[2] = p[0];
    if (p[1] > b[3]) b[3] = p[1];
  };
  const walk = (o: GeoJSON | null): void => {
    if (!o) return;
    switch (o.type) {
      case "FeatureCollection": o.features.forEach((f) => walk(f)); break;
      case "Feature": walk(o.geometry); break;
      case "GeometryCollection": o.geometries.forEach((x) => walk(x)); break;
      case "Point": visit(o.coordinates); break;
      case "MultiPoint": case "LineString": o.coordinates.forEach(visit); break;
      case "MultiLineString": case "Polygon": o.coordinates.forEach((r) => r.forEach(visit)); break;
      case "MultiPolygon": o.coordinates.forEach((p) => p.forEach((r) => r.forEach(visit))); break;
    }
  };
  walk(g);
  return Number.isFinite(b[0]) ? b : null;
}

export function unionBBox(a: BBox | null, b: BBox | null): BBox | null {
  if (!a) return b; if (!b) return a;
  return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])];
}

/** bbox ni to'g'ri ekanini tekshiradi; xato bo'lsa o'zbekcha xabar qaytaradi. */
export function validateBBox(b: number[]): string | null {
  if (b.length !== 4 || b.some((v) => !Number.isFinite(v))) return tr("4 ta son kiriting: minLon, minLat, maxLon, maxLat");
  const [x0, y0, x1, y1] = b;
  if (!isValidLon(x0) || !isValidLon(x1)) return tr("Uzunlik (lon) −180…180 oralig'ida bo'lishi kerak");
  if (!isValidLat(y0) || !isValidLat(y1)) return tr("Kenglik (lat) −90…90 oralig'ida bo'lishi kerak");
  if (x0 >= x1) return tr("minLon maxLon dan kichik bo'lishi kerak");
  if (y0 >= y1) return tr("minLat maxLat dan kichik bo'lishi kerak");
  return null;
}

export function bboxToPolygon(b: BBox): { type: "Polygon"; coordinates: number[][][] } {
  const [x0, y0, x1, y1] = b;
  return { type: "Polygon", coordinates: [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]] };
}

/**
 * "lon lat" juftlari matnini o'qiydi: har satrda yoki ";" bilan ajratilgan, ichida bo'sh joy yoki vergul.
 * Masalan: "69.2 41.3\n69.3 41.3\n69.3 41.35". Natija — tekshirilgan nuqtalar yoki xato matni.
 */
export function parseLonLatList(text: string): { points: [number, number][] } | { error: string } {
  const parts = text.split(/[\n;]+/).map((s) => s.trim()).filter(Boolean);
  const pts: [number, number][] = [];
  for (let i = 0; i < parts.length; i++) {
    const nums = parts[i].split(/[\s,]+/).filter(Boolean).map(Number);
    if (nums.length !== 2 || nums.some((v) => !Number.isFinite(v))) return { error: tr("{0}-qator: \"lon lat\" ko'rinishida 2 ta son bo'lishi kerak", [i + 1]) };
    const [lon, lat] = nums;
    if (!isValidLon(lon)) return { error: tr("{0}-qator: uzunlik {1} −180…180 oralig'ida emas", [i + 1, lon]) };
    if (!isValidLat(lat)) return { error: tr("{0}-qator: kenglik {1} −90…90 oralig'ida emas", [i + 1, lat]) };
    pts.push([lon, lat]);
  }
  // takrorlangan yopuvchi nuqtani olib tashlash
  if (pts.length > 1 && pts[0][0] === pts[pts.length - 1][0] && pts[0][1] === pts[pts.length - 1][1]) pts.pop();
  if (pts.length < 3) return { error: tr("Poligon uchun kamida 3 ta har xil nuqta kerak") };
  return { points: pts };
}
