import { tr } from "@/lib/i18n";
// GeoJSON / KML fayllarini o'qish (brauzerda).
import { kml as kmlToGeoJSON } from "@tmcw/togeojson";
import type { Feature, FeatureCollection, GeoJSON, Geometry } from "geojson";

export interface ParsedGeoFile { name: string; format: "geojson" | "kml"; data: FeatureCollection; featureCount: number }

const MAX_BYTES = 50 * 1024 * 1024;

/** Har qanday GeoJSON obyektini FeatureCollection'ga keltiradi. */
export function normalizeGeoJSON(g: GeoJSON): FeatureCollection {
  if (g.type === "FeatureCollection") return { type: "FeatureCollection", features: g.features.filter((f) => f && f.geometry) };
  if (g.type === "Feature") return { type: "FeatureCollection", features: g.geometry ? [g] : [] };
  return { type: "FeatureCollection", features: [{ type: "Feature", properties: {}, geometry: g as Geometry } as Feature] };
}

/** Matndan GeoJSON. Koordinatalar EPSG:4326 bo'lishi shart (RFC 7946); eski "crs" a'zosi tekshiriladi. */
export function parseGeoJSONText(text: string): FeatureCollection {
  let obj: unknown;
  try { obj = JSON.parse(text); } catch { throw new Error(tr("Fayl JSON formatida emas")); }
  const g = obj as GeoJSON & { crs?: { properties?: { name?: string } } };
  if (!g || typeof g !== "object" || !("type" in g)) throw new Error(tr("GeoJSON obyekti topilmadi"));
  const crsName = g.crs?.properties?.name;
  if (crsName && !/4326|CRS84/i.test(crsName)) {
    throw new Error(tr("Fayl koordinatalari {0} tizimida. Faqat EPSG:4326 (lon/lat) GeoJSON qabul qilinadi — avval QGIS/ogr2ogr bilan qayta proyeksiyalang.", [crsName]));
  }
  const fc = normalizeGeoJSON(g);
  // Koordinatalar lon/lat oralig'idami (proyeksiyalangan faylni aniqlash)
  const outOfRange = (c: unknown): boolean =>
    Array.isArray(c) && (typeof c[0] === "number" ? Math.abs(c[0] as number) > 180 || Math.abs(c[1] as number) > 90 : c.some(outOfRange));
  const geomOut = (g: Geometry | null): boolean =>
    !!g && (g.type === "GeometryCollection" ? g.geometries.some(geomOut) : outOfRange(g.coordinates));
  if (fc.features.some((f) => geomOut(f.geometry))) {
    throw new Error(tr("Koordinatalar lon/lat oralig'idan tashqarida — fayl proyeksiyalangan (masalan UTM) ko'rinadi. EPSG:4326 ga o'tkazing."));
  }
  return fc;
}

export function parseKMLText(text: string): FeatureCollection {
  const dom = new DOMParser().parseFromString(text, "text/xml");
  if (dom.getElementsByTagName("parsererror").length) throw new Error(tr("KML faylini o'qib bo'lmadi (XML xatosi)"));
  const fc = kmlToGeoJSON(dom) as FeatureCollection;
  return { type: "FeatureCollection", features: fc.features.filter((f) => f && f.geometry) };
}

/** Foydalanuvchi tanlagan faylni o'qiydi (.geojson, .json, .kml). KMZ hozircha qo'llanmaydi. */
export async function parseGeoFile(file: File): Promise<ParsedGeoFile> {
  if (file.size > MAX_BYTES) throw new Error(tr("Fayl juda katta (50 MB dan ortiq). Katta fayllarni backend orqali yuklang."));
  const lower = file.name.toLowerCase();
  if (lower.endsWith(".kmz")) throw new Error(tr("KMZ (siqilgan KML) hozircha qo'llanmaydi — faylni oching va ichidagi doc.kml ni yuklang."));
  const text = await file.text();
  const isKml = lower.endsWith(".kml") || /^\s*<\?xml|<kml[\s>]/i.test(text.slice(0, 500));
  const data = isKml ? parseKMLText(text) : parseGeoJSONText(text);
  if (!data.features.length) throw new Error(tr("Faylda geometriya topilmadi"));
  return { name: file.name.replace(/\.(geo)?json$|\.kml$/i, ""), format: isKml ? "kml" : "geojson", data, featureCount: data.features.length };
}
