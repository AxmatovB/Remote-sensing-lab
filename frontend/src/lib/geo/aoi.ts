import { tr } from "@/lib/i18n";
// AOI yordamchilari: geometriyani normallashtirish, lokal AoiInfo hisoblash, backend /aoi/describe.
import { union as turfUnion, centerOfMass, featureCollection, feature as turfFeature, kinks } from "@turf/turf";
import type { Feature, FeatureCollection, GeoJSON, MultiPolygon, Polygon } from "geojson";
import type { AoiGeometry, AoiInfo } from "../types";
import { API_BASE } from "../store";
import { measurePolygonGeometry } from "./geodesy";
import { utmEpsg } from "./utm";
import { bboxOf } from "./bounds";

/** GeoJSON ichidagi barcha Polygon/MultiPolygon'larni yig'adi. */
export function collectPolygons(g: GeoJSON | null | undefined): Feature<Polygon | MultiPolygon>[] {
  const out: Feature<Polygon | MultiPolygon>[] = [];
  const walk = (o: GeoJSON | null | undefined): void => {
    if (!o) return;
    if (o.type === "FeatureCollection") o.features.forEach(walk);
    else if (o.type === "Feature") walk(o.geometry);
    else if (o.type === "GeometryCollection") o.geometries.forEach(walk);
    else if (o.type === "Polygon" || o.type === "MultiPolygon") out.push(turfFeature(o) as Feature<Polygon | MultiPolygon>);
  };
  walk(g);
  return out;
}

/** Bir nechta poligonni bitta AOI geometriyasiga birlashtiradi (union). Poligon bo'lmasa null. */
export function toAoiGeometry(g: GeoJSON | null | undefined): AoiGeometry | null {
  const polys = collectPolygons(g);
  if (!polys.length) return null;
  if (polys.length === 1) return polys[0].geometry;
  try {
    const u = turfUnion(featureCollection(polys));
    if (u) return u.geometry;
  } catch {
    /* union xatosi — quyida MultiPolygon sifatida birlashtiramiz */
  }
  const coords: number[][][][] = [];
  for (const p of polys) {
    if (p.geometry.type === "Polygon") coords.push(p.geometry.coordinates);
    else coords.push(...p.geometry.coordinates);
  }
  return { type: "MultiPolygon", coordinates: coords };
}

/**
 * AOI ma'lumotini brauzerda hisoblash (backend ishlamaganda zaxira).
 * Maydon/perimetr — WGS84 geodezik (geodesy.ts: authalic sfera + Vincenty), bbox — EPSG:4326,
 * centroid — lon/lat tekisligidagi massa markazi (turf.centerOfMass), UTM — centroid zonasi.
 */
export function describeAoiLocal(geometry: AoiGeometry): AoiInfo {
  const { areaM2, perimeterM } = measurePolygonGeometry(geometry);
  const bbox = bboxOf(geometry) ?? [0, 0, 0, 0];
  let centroid: [number, number];
  try {
    const c = centerOfMass(turfFeature(geometry)).geometry.coordinates;
    centroid = [c[0], c[1]];
  } catch {
    centroid = [(bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2];
  }
  return {
    area_km2: areaM2 / 1e6,
    perimeter_km: perimeterM / 1000,
    bbox,
    centroid,
    utm_crs: utmEpsg(centroid[0], centroid[1]),
  };
}

export interface DescribeResult { info: AoiInfo; source: "backend" | "local"; warning?: string }

/** Avval backend /aoi/describe, ishlamasa lokal hisob. */
export async function describeAoi(geometry: AoiGeometry, signal?: AbortSignal): Promise<DescribeResult> {
  try {
    const r = await fetch(`${API_BASE}/aoi/describe`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ geometry }),
      signal,
    });
    if (!r.ok) throw new Error(tr("HTTP {0}", [r.status]));
    const info = (await r.json()) as AoiInfo;
    if (typeof info?.area_km2 !== "number" || !Array.isArray(info?.bbox)) throw new Error(tr("noto'g'ri javob"));
    return { info, source: "backend" };
  } catch (e) {
    if ((e as Error)?.name === "AbortError") throw e;
    return {
      info: describeAoiLocal(geometry),
      source: "local",
      warning: tr("Backend bilan bog'lanib bo'lmadi — AOI ma'lumoti brauzerda geodezik usulda hisoblandi."),
    };
  }
}

/** O'z-o'zini kesib o'tuvchi poligonni aniqlash (ogohlantirish uchun). */
export function hasSelfIntersection(geometry: AoiGeometry): boolean {
  try { return kinks(geometry).features.length > 0; } catch { return false; }
}

export function aoiToFeatureCollection(name: string, geometry: AoiGeometry, info?: AoiInfo, extra?: Record<string, unknown>): FeatureCollection {
  return {
    type: "FeatureCollection",
    features: [{ type: "Feature", properties: { name, ...(info ?? {}), crs: "EPSG:4326", ...(extra ?? {}) }, geometry }],
  };
}

export function newId(prefix = "id"): string {
  const rnd = typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID().slice(0, 8) : Math.random().toString(36).slice(2, 10);
  return `${prefix}-${rnd}`;
}
