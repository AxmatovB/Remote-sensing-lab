// O'lchash natijalarini hisoblash (geodezik, WGS84) — xarita overlay va toolbar uchun.
import type { FeatureCollection } from "geojson";
import { densifyGeodesic, geodesicLength, polygonArea, ringPerimeter } from "@/lib/geo/geodesy";
import type { MeasureState } from "./mapState";

export interface MeasureResult { lengthM: number; areaM2: number | null; perimeterM: number | null; nPoints: number }

/** Joriy o'lchash (tugallanmagan bo'lsa kursor nuqtasi ham hisobga olinadi). */
export function computeMeasure(m: MeasureState | null, cursor: [number, number] | null): MeasureResult | null {
  if (!m || !m.points.length) return null;
  const pts = !m.finished && cursor ? [...m.points, cursor] : m.points;
  if (m.kind === "distance") return { lengthM: geodesicLength(pts), areaM2: null, perimeterM: null, nPoints: pts.length };
  if (pts.length < 3) return { lengthM: geodesicLength(pts), areaM2: null, perimeterM: null, nPoints: pts.length };
  return { lengthM: 0, areaM2: polygonArea([pts]), perimeterM: ringPerimeter(pts), nPoints: pts.length };
}

/** O'lchash geometriyasi (xaritada ko'rsatish uchun, qirralar geodezik bo'ylab zichlashtirilgan). */
export function measureGeoJSON(m: MeasureState | null, cursor: [number, number] | null): FeatureCollection {
  const fc: FeatureCollection = { type: "FeatureCollection", features: [] };
  if (!m || !m.points.length) return fc;
  const pts = !m.finished && cursor ? [...m.points, cursor] : m.points;
  if (m.kind === "area" && pts.length >= 3) {
    const ring = densifyGeodesic([...pts, pts[0]], 5000);
    fc.features.push({ type: "Feature", properties: { role: "area" }, geometry: { type: "Polygon", coordinates: [ring] } });
  } else if (pts.length >= 2) {
    fc.features.push({ type: "Feature", properties: { role: "line" }, geometry: { type: "LineString", coordinates: densifyGeodesic(pts, 5000) } });
  }
  m.points.forEach((p, i) => fc.features.push({ type: "Feature", properties: { role: "vertex", i }, geometry: { type: "Point", coordinates: p } }));
  return fc;
}
