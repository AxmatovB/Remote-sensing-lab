import { tr } from "@/lib/i18n";
// store.layers → MapLibre manbalari/qatlamlari sinxronizatsiyasi.
// Tamoyillar:
//  * Manba faqat uning "imzosi" (dataset, geojson obyekti, bounds) o'zgarganda qayta yaratiladi.
//  * Raster uslubi (bands/min/max/cmap) o'zgarsa — RasterTileSource.setTiles() (qatlamlar qolaveradi).
//  * Ko'rinish/shaffoflik — faqat setLayoutProperty/setPaintProperty.
//  * Tartib: store.layers[0] = eng pastki; hammasi "ml-anchor" dan pastda, overlay'lar (AOI va h.k.) tepada.
//  * Rasterlar faqat XYZ tile sifatida (butun rasterni yuklash yo'q).
import type { Map as MlMap, RasterTileSource, ExpressionSpecification, LayerSpecification } from "maplibre-gl";
import type { Dataset, LayerStyle, MapLayer } from "@/lib/types";
import { API_BASE } from "@/lib/store";

export const ANCHOR_ID = "ml-anchor";

interface Entry { sig: string; tilesUrl?: string; ids: string[]; kind: MapLayer["kind"]; styleSig: string }
const registry = new Map<string, Entry>();
let lastOrder = "";

const objIds = new WeakMap<object, number>();
let objSeq = 1;
const objId = (o: object) => { let v = objIds.get(o); if (!v) { v = objSeq++; objIds.set(o, v); } return v; };

const srcId = (id: string) => `ml-src-${id}`;

/** Raster tile URL'i (uslub so'rov parametrlari bilan). */
export function rasterTileUrl(datasetId: string, style?: LayerStyle): string {
  const q = new URLSearchParams();
  if (style) {
    const bands = style.bands?.length ? style.bands : style.band ? [style.band] : null;
    if (bands) q.set("bands", bands.join(","));
    const fmt = (v: number | number[] | undefined) => (v === undefined ? null : Array.isArray(v) ? v.join(",") : String(v));
    const mn = fmt(style.min), mx = fmt(style.max);
    if (mn !== null) q.set("min", mn);
    if (mx !== null) q.set("max", mx);
    if (style.cmap) q.set("cmap", style.cmap);
  }
  const qs = q.toString();
  return `${API_BASE}/datasets/${encodeURIComponent(datasetId)}/tiles/{z}/{x}/{y}.png${qs ? `?${qs}` : ""}`;
}

/** Datasetning piksel o'lchamidan foydali maksimal zoom (undan keyin overzoom — so'rov kamayadi). */
export function nativeMaxZoom(ds: Dataset | undefined, bounds: [number, number, number, number] | null | undefined): number {
  if (!ds?.pixel_size || !(ds.pixel_size > 0)) return 22;
  let px = ds.pixel_size;
  if (ds.crs && /4326|CRS84/i.test(ds.crs) && px < 1) px *= 111320; // gradusdagi piksel → metr (taxminan)
  const lat = bounds ? (bounds[1] + bounds[3]) / 2 : 0;
  const z = Math.log2((156543.03392 * Math.cos((lat * Math.PI) / 180)) / px);
  return Math.max(1, Math.min(22, Math.ceil(z) + 1));
}

function clampBounds(b: [number, number, number, number]): [number, number, number, number] {
  return [Math.max(-180, b[0]), Math.max(-85.0511, b[1]), Math.min(180, b[2]), Math.min(85.0511, b[3])];
}

/** Vektor sinflar rangi uchun ifoda. Xususiyat nomi: value | class | class_code. */
function colorExpr(style: LayerStyle | undefined, fallback: string): string | ExpressionSpecification {
  if (style?.classes?.length) {
    const m: unknown[] = ["match", ["to-number", ["coalesce", ["get", "value"], ["get", "class"], ["get", "class_code"], -9999]]];
    style.classes.forEach((c) => m.push(c.value, c.color));
    m.push(fallback);
    return m as ExpressionSpecification;
  }
  return fallback;
}

function vectorLayerSpecs(id: string, kind: MapLayer["kind"], style: LayerStyle | undefined): LayerSpecification[] {
  const isBoundary = kind === "boundary";
  const stroke = style?.stroke ?? (isBoundary ? "#f59e0b" : "#38bdf8");
  const fill = style?.fill ?? stroke;
  const s = srcId(id);
  const polyFilter: ExpressionSpecification = ["match", ["geometry-type"], ["Polygon", "MultiPolygon"], true, false];
  const lineFilter: ExpressionSpecification = ["match", ["geometry-type"], ["LineString", "MultiLineString", "Polygon", "MultiPolygon"], true, false];
  const ptFilter: ExpressionSpecification = ["match", ["geometry-type"], ["Point", "MultiPoint"], true, false];
  return [
    { id: `ml-${id}-fill`, type: "fill", source: s, filter: polyFilter, paint: { "fill-color": colorExpr(style, fill), "fill-opacity": isBoundary ? 0.06 : 0.3 } },
    { id: `ml-${id}-line`, type: "line", source: s, filter: lineFilter, paint: { "line-color": style?.classes?.length ? colorExpr(style, stroke) : stroke, "line-width": isBoundary ? 2 : 1.5 } },
    { id: `ml-${id}-pt`, type: "circle", source: s, filter: ptFilter, paint: { "circle-color": colorExpr(style, fill), "circle-radius": 4, "circle-stroke-color": "#0f172a", "circle-stroke-width": 1 } },
  ];
}

function applyVisOpacity(map: MlMap, e: Entry, l: MapLayer) {
  const vis = l.visible ? "visible" : "none";
  const op = Math.max(0, Math.min(1, l.opacity ?? 1));
  for (const lid of e.ids) {
    if (!map.getLayer(lid)) continue;
    map.setLayoutProperty(lid, "visibility", vis);
    const t = map.getLayer(lid)!.type;
    if (t === "raster") map.setPaintProperty(lid, "raster-opacity", op);
    else if (t === "fill") map.setPaintProperty(lid, "fill-opacity", (l.kind === "boundary" ? 0.06 : 0.3) * op);
    else if (t === "line") map.setPaintProperty(lid, "line-opacity", op);
    else if (t === "circle") { map.setPaintProperty(lid, "circle-opacity", op); map.setPaintProperty(lid, "circle-stroke-opacity", op); }
  }
}

function removeEntry(map: MlMap, id: string, e: Entry) {
  for (const lid of e.ids) if (map.getLayer(lid)) map.removeLayer(lid);
  if (map.getSource(srcId(id))) map.removeSource(srcId(id));
  registry.delete(id);
}

/** Store qatlamlarini xaritaga qo'llaydi. Xato bo'lsa — xabar matnini qaytaradi. */
export function syncLayers(map: MlMap, layers: MapLayer[], datasets: Dataset[]): string[] {
  const errors: string[] = [];
  const wanted = layers.filter((l) => l.kind === "raster" || l.kind === "vector" || l.kind === "boundary" || l.kind === "aoi");
  const wantedIds = new Set(wanted.map((l) => l.id));

  // 1) o'chirilganlarini olib tashlash
  for (const [id, e] of [...registry]) if (!wantedIds.has(id)) removeEntry(map, id, e);

  // 2) qo'shish / yangilash
  for (const l of wanted) {
    try {
      const ds = l.datasetId ? datasets.find((d) => d.id === l.datasetId) : undefined;
      const bounds = l.bounds ?? ds?.bounds_lonlat ?? null;
      if (l.kind === "raster") {
        if (!l.datasetId) { errors.push(tr("\"{0}\": raster qatlamda datasetId yo'q", [l.name])); continue; }
        const style = l.style ?? ds?.style;
        const tiles = rasterTileUrl(l.datasetId, style);
        const maxzoom = nativeMaxZoom(ds, bounds);
        const sig = `r|${l.datasetId}|${bounds?.join(",") ?? ""}|${maxzoom}|${style?.type === "classes" ? "n" : "l"}`;
        let e = registry.get(l.id);
        if (e && e.sig !== sig) { removeEntry(map, l.id, e); e = undefined; }
        if (!e) {
          map.addSource(srcId(l.id), {
            type: "raster", tiles: [tiles], tileSize: 256, maxzoom,
            ...(bounds ? { bounds: clampBounds(bounds) } : {}),
          });
          const lid = `ml-${l.id}-raster`;
          map.addLayer({
            id: lid, type: "raster", source: srcId(l.id),
            paint: { "raster-opacity": l.opacity, "raster-fade-duration": 0, "raster-resampling": style?.type === "classes" ? "nearest" : "linear" },
          }, ANCHOR_ID);
          e = { sig, tilesUrl: tiles, ids: [lid], kind: l.kind, styleSig: "" };
          registry.set(l.id, e);
          lastOrder = "";
        } else if (e.tilesUrl !== tiles) {
          (map.getSource(srcId(l.id)) as RasterTileSource | undefined)?.setTiles([tiles]);
          e.tilesUrl = tiles;
        }
        applyVisOpacity(map, e, l);
      } else {
        // vektor: dataset GeoJSON (URL), lokal geojson yoki chegara
        let data: string | GeoJSON.GeoJSON | null = null;
        let dataKey = "";
        if (l.geojson) { data = l.geojson; dataKey = `gj${objId(l.geojson)}`; }
        else if (l.datasetId) { data = `${API_BASE}/datasets/${encodeURIComponent(l.datasetId)}/geojson`; dataKey = `ds${l.datasetId}`; }
        else if (l.kind === "boundary" && typeof l.meta?.boundaryId === "string") {
          data = `${API_BASE}/boundaries/${encodeURIComponent(l.meta.boundaryId)}`; dataKey = `b${l.meta.boundaryId}`;
        }
        if (!data) { errors.push(tr("\"{0}\": vektor ma'lumot manbasi yo'q", [l.name])); continue; }
        const style = l.style ?? ds?.style;
        const styleSig = JSON.stringify([style?.fill, style?.stroke, style?.classes]);
        const sig = `v|${dataKey}|${l.kind}|${styleSig}`;
        let e = registry.get(l.id);
        if (e && e.sig !== sig) { removeEntry(map, l.id, e); e = undefined; }
        if (!e) {
          map.addSource(srcId(l.id), { type: "geojson", data: data as never });
          const specs = vectorLayerSpecs(l.id, l.kind, style);
          for (const sp of specs) map.addLayer(sp, ANCHOR_ID);
          e = { sig, ids: specs.map((s) => s.id), kind: l.kind, styleSig };
          registry.set(l.id, e);
          lastOrder = "";
        }
        applyVisOpacity(map, e, l);
      }
    } catch (err) {
      errors.push(tr("\"{0}\" qatlamini xaritaga qo'shib bo'lmadi: {1}", [l.name, (err as Error).message]));
    }
  }

  // 3) tartib (faqat o'zgarganda)
  const order = wanted.map((l) => l.id).join("|");
  if (order !== lastOrder) {
    for (const l of wanted) {
      const e = registry.get(l.id);
      if (!e) continue;
      for (const lid of e.ids) if (map.getLayer(lid)) map.moveLayer(lid, ANCHOR_ID);
    }
    lastOrder = order;
  }
  return errors;
}

/** Ko'rinib turgan vektor qatlamlarining MapLibre layer id'lari (identify uchun). */
export function vectorLayerIds(layerId: string): string[] {
  const e = registry.get(layerId);
  return e && e.kind !== "raster" ? e.ids : [];
}

/** Xarita yo'q qilinganda registr tozalanadi. */
export function resetRegistry() { registry.clear(); lastOrder = ""; }

/** MapLibre manba id'sidan store qatlam id'sini topish (xato xabarlari uchun). */
export function layerIdFromSource(sourceId: string | undefined): string | null {
  return sourceId && sourceId.startsWith("ml-src-") ? sourceId.slice(7) : null;
}
