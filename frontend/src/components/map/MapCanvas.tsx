"use client";
import { tr, trMap } from "@/lib/i18n";
// Asosiy xarita (MapLibre GL v6). Ota-elementni to'liq egallaydi.
//
// Nega globus uchun CesiumJS emas, MapLibre globe proyeksiyasi:
//  * bitta dvigatel — 2D va Globus rejimlari o'rtasida o'tishda xarita qayta yaratilmaydi;
//    manbalar, qatlamlar, AOI, chizish asboblari va ko'rinish (center/zoom) saqlanadi
//    (map.setProjection({type: "globe"}) faqat proyeksiyani almashtiradi);
//  * CesiumJS (bir necha MB JS + alohida 3D sahna, alohida qatlam API'si) bu ilova uchun ancha og'ir;
//    bizga relyef/3D model kerak emas — Yerning sharsimonligini ko'rsatish va XYZ raster/vektor
//    qatlamlar yetarli;
//  * terra-draw, queryRenderedFeatures, raster tile manbalari ikkala rejimda bir xil ishlaydi.
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useRef } from "react";
import {
  Map as MlMap, ScaleControl, AttributionControl, NavigationControl,
  type StyleSpecification, type GeoJSONSource, type MapMouseEvent, type LayerSpecification,
} from "maplibre-gl";
import {
  TerraDraw, TerraDrawPolygonMode, TerraDrawRectangleMode, TerraDrawCircleMode, TerraDrawFreehandMode,
} from "terra-draw";
import { TerraDrawMapLibreGLAdapter } from "terra-draw-maplibre-gl-adapter";
import type { FeatureCollection, Polygon } from "geojson";
import { useApp, API_BASE } from "@/lib/store";
import type { MapTool, MapLayer } from "@/lib/types";
import { geodesicCircle, vincentyInverse } from "@/lib/geo/geodesy";
import { BASEMAPS } from "./basemaps";
import { useMapUi, setCurrentMap, type IdentifyExtra } from "./mapState";
import { syncLayers, resetRegistry, ANCHOR_ID, vectorLayerIds, layerIdFromSource } from "./layerSync";
import { measureGeoJSON } from "./measure";
import { ensureAoiInfo, commitAoi } from "./aoiActions";
import { configureMaplibreWorker } from "./worker";
import { MapOverlays } from "./MapOverlays";
import { TRAINING_SOURCE, trainingSourceSpec, trainingLayerSpecs, bindTrainingToMap, trainingDrawMode, TrainingDrawBanner } from "./TrainingDraw";
import { submitDrawnGeometry } from "@/components/panels/trainingApi";

const EMPTY: FeatureCollection = { type: "FeatureCollection", features: [] };
const DRAW_MODE: Partial<Record<MapTool, string>> = {
  "draw-polygon": "polygon", "draw-rectangle": "rectangle", "draw-circle": "circle", "draw-freehand": "freehand",
};
const DRAW_SOURCE = {
  polygon: "draw-polygon", rectangle: "draw-rectangle", circle: "draw-circle", freehand: "draw-freehand",
} as const;
const DRAW_NAME: Record<string, string> = trMap({
  polygon: "Chizilgan poligon", rectangle: "Chizilgan to'rtburchak", circle: "Chizilgan doira", freehand: "Erkin chizilgan hudud",
});
const isMeasure = (t: MapTool) => t === "measure-distance" || t === "measure-area";
const DRAW_STYLE = { fillColor: "#22d3ee", fillOpacity: 0.15, outlineColor: "#22d3ee", outlineWidth: 2 } as const;

function buildStyle(basemap: string): StyleSpecification {
  const sources: StyleSpecification["sources"] = {};
  const layers: LayerSpecification[] = [{ id: "bg", type: "background", paint: { "background-color": "#0b1220" } }];
  for (const b of BASEMAPS) {
    sources[`bm-${b.id}`] = b.source;
    layers.push({
      id: `bm-${b.id}`, type: "raster", source: `bm-${b.id}`,
      layout: { visibility: b.id === basemap ? "visible" : "none" },
      paint: { "raster-fade-duration": 0 },
    });
  }
  // Ma'lumot qatlamlari shu langardan pastga qo'yiladi; overlay'lar undan yuqorida.
  layers.push({ id: ANCHOR_ID, type: "background", layout: { visibility: "none" }, paint: { "background-opacity": 0 } });
  for (const id of ["ov-fp", "ov-preview", "ov-aoi", "ov-measure", "ov-identify"]) sources[id] = { type: "geojson", data: EMPTY };
  sources[TRAINING_SOURCE] = trainingSourceSpec();   // o'quv namunalari (sinf rangida)
  layers.push(
    // fill faqat bosish (hit-test) uchun: bitta MGRS tayldagi 20+ sahna ustma-ust tushadi va har biri 5% bo'lsa ham
    // umumiy rang xaritani binafsha qilib qo'yardi — shuning uchun fill ko'rinmaydi, chegarasi chiziq bilan ko'rsatiladi.
    { id: "ov-fp-fill", type: "fill", source: "ov-fp", paint: { "fill-color": "#a78bfa", "fill-opacity": 0 } },
    { id: "ov-fp-line", type: "line", source: "ov-fp", paint: { "line-color": "#a78bfa", "line-width": 1.2, "line-opacity": 0.8 } },
    { id: "ov-fp-sel", type: "line", source: "ov-fp", filter: ["==", ["get", "id"], ""], paint: { "line-color": "#facc15", "line-width": 3 } },
    ...trainingLayerSpecs(),
    { id: "ov-preview-fill", type: "fill", source: "ov-preview", paint: { "fill-color": "#f59e0b", "fill-opacity": 0.08 } },
    { id: "ov-preview-line", type: "line", source: "ov-preview", paint: { "line-color": "#f59e0b", "line-width": 2 } },
    { id: "ov-aoi-fill", type: "fill", source: "ov-aoi", paint: { "fill-color": "#22d3ee", "fill-opacity": 0.08 } },
    { id: "ov-aoi-line", type: "line", source: "ov-aoi", paint: { "line-color": "#22d3ee", "line-width": 2.2, "line-dasharray": [3, 2] } },
    { id: "ov-measure-fill", type: "fill", source: "ov-measure", filter: ["==", ["get", "role"], "area"], paint: { "fill-color": "#f472b6", "fill-opacity": 0.15 } },
    { id: "ov-measure-line", type: "line", source: "ov-measure", filter: ["!=", ["get", "role"], "vertex"], paint: { "line-color": "#f472b6", "line-width": 2.2 } },
    { id: "ov-measure-pt", type: "circle", source: "ov-measure", filter: ["==", ["get", "role"], "vertex"], paint: { "circle-radius": 4, "circle-color": "#ffffff", "circle-stroke-color": "#f472b6", "circle-stroke-width": 2 } },
    { id: "ov-identify-pt", type: "circle", source: "ov-identify", paint: { "circle-radius": 6, "circle-opacity": 0, "circle-stroke-color": "#facc15", "circle-stroke-width": 2.5 } },
  );
  return { version: 8, sources, layers, projection: { type: "mercator" } };
}

function setData(map: MlMap, id: string, data: GeoJSON.GeoJSON) {
  (map.getSource(id) as GeoJSONSource | undefined)?.setData(data);
}

export default function MapCanvas() {
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    configureMaplibreWorker();
    const app = useApp.getState();
    const ui = useMapUi.getState();

    let map: MlMap;
    try {
      map = new MlMap({
        container: el,
        style: buildStyle(ui.basemap),
        center: app.view.center,
        zoom: app.view.zoom,
        bearing: app.view.bearing,
        pitch: app.view.pitch,
        attributionControl: false,
        maxPitch: 60,
        fadeDuration: 0,
      });
    } catch (e) {
      useMapUi.getState().notify("error", tr("Xaritani yaratib bo'lmadi (WebGL qo'llab-quvvatlanmasligi mumkin): {0}", [(e as Error).message]));
      return;
    }
    setCurrentMap(map);
    map.addControl(new AttributionControl({ compact: true }), "bottom-right");
    map.addControl(new NavigationControl({ showCompass: true, visualizePitch: true }), "bottom-right");
    map.addControl(new ScaleControl({ unit: "metric", maxWidth: 120 }), "bottom-left");

    const cleanups: (() => void)[] = [];
    let draw: TerraDraw | null = null;
    let circleCenter: [number, number] | null = null;
    let disposed = false;
    let lastWrittenView = "";
    let basemapWarned: string | null = null;

    // ---------------------------------------------------------------- xato xabarlari
    map.on("error", (ev) => {
      const sid = (ev as unknown as { sourceId?: string }).sourceId;
      const lid = layerIdFromSource(sid);
      if (lid) {
        const l = useApp.getState().layers.find((x) => x.id === lid);
        useMapUi.getState().notify("error", tr("\"{0}\" qatlami yuklanmadi — backend ({1}) bilan bog'lanib bo'lmadi yoki dataset topilmadi.", [l?.name ?? lid, API_BASE]));
      } else if (sid?.startsWith("bm-")) {
        // har bir asos xarita uchun bir marta ogohlantiramiz (har yuklanmagan tile uchun qayta chiqmasin)
        if (basemapWarned !== sid) {
          basemapWarned = sid;
          useMapUi.getState().notify("warn", tr("Asos xarita tile'lari yuklanmadi (internet aloqasini tekshiring). Boshqa asos xaritani yoki \"Asos xaritasiz (oflayn)\" ni tanlash mumkin."));
        }
      } else if (ev.error?.message) {
        console.warn("[MapCanvas]", ev.error.message);
      }
    });

    // ---------------------------------------------------------------- store → xarita
    let syncTimer: ReturnType<typeof setTimeout> | null = null;
    const scheduleSync = () => {
      if (syncTimer) return;
      syncTimer = setTimeout(() => {
        syncTimer = null;
        if (disposed) return;
        if (!map.isStyleLoaded()) { scheduleSync(); return; }
        const s = useApp.getState();
        const errs = syncLayers(map, s.layers, s.datasets);
        errs.forEach((e) => useMapUi.getState().notify("error", e));
        applyFootprintControl(s.layers);
      }, 40);
    };

    const applyAoi = () => {
      const aoi = useApp.getState().aoi;
      setData(map, "ov-aoi", aoi ? { type: "Feature", properties: { name: aoi.name }, geometry: aoi.geometry } : EMPTY);
      if (aoi && !aoi.info) void ensureAoiInfo(aoi);
    };

    const applyFootprints = () => {
      const { scenes } = useApp.getState();
      const fc: FeatureCollection = {
        type: "FeatureCollection",
        features: (scenes ?? []).filter((s) => s.geometry).map((s) => ({
          type: "Feature", properties: { id: s.id, datetime: s.datetime, cloud: s.cloud_cover }, geometry: s.geometry,
        })),
      };
      setData(map, "ov-fp", fc);
    };
    const applySelectedScene = () => {
      const id = useApp.getState().selectedSceneId ?? "";
      map.setFilter("ov-fp-sel", ["==", ["get", "id"], id]);
    };
    // "scene-footprints" turidagi MapLayer bo'lsa — u footprint overlay'ining ko'rinishi/shaffofligini boshqaradi.
    const applyFootprintControl = (layers: MapLayer[]) => {
      const ctl = layers.find((l) => l.kind === "scene-footprints");
      const vis = ctl && !ctl.visible ? "none" : "visible";
      const op = ctl ? ctl.opacity : 1;
      for (const id of ["ov-fp-fill", "ov-fp-line", "ov-fp-sel"]) map.setLayoutProperty(id, "visibility", vis);
      map.setPaintProperty("ov-fp-line", "line-opacity", 0.8 * op);
    };

    const applyPreview = () => setData(map, "ov-preview", useMapUi.getState().previewBoundary ?? EMPTY);
    const applyMeasure = () => {
      const u = useMapUi.getState();
      setData(map, "ov-measure", measureGeoJSON(u.measure, u.measureCursor));
    };
    const applyBasemap = () => {
      const b = useMapUi.getState().basemap;
      basemapWarned = null;
      for (const d of BASEMAPS) map.setLayoutProperty(`bm-${d.id}`, "visibility", d.id === b ? "visible" : "none");
    };
    const applyProjection = () => {
      map.setProjection({ type: useApp.getState().mapMode === "globe" ? "globe" : "mercator" });
    };

    const applyTool = () => {
      const tool = useApp.getState().mapTool;
      const tdraw = trainingDrawMode();   // o'quv namunasi chizilayotgan bo'lsa u ustun
      const mode = tdraw === "polygon" ? "polygon" : tdraw === "point" ? undefined : DRAW_MODE[tool];
      if (draw) {
        try { draw.setMode(mode ?? "static"); } catch { /* terra-draw hali tayyor emas */ }
      }
      circleCenter = null;
      if (!isMeasure(tool)) useMapUi.getState().set({ measureCursor: null });
      if (isMeasure(tool) || mode) map.doubleClickZoom.disable(); else map.doubleClickZoom.enable();
      if (!mode) map.getCanvas().style.cursor = tool === "pan" && !tdraw ? "" : "crosshair";
    };

    const applyView = () => {
      const v = useApp.getState().view;
      if (JSON.stringify(v) === lastWrittenView) return;
      const c = map.getCenter();
      if (Math.abs(c.lng - v.center[0]) > 1e-7 || Math.abs(c.lat - v.center[1]) > 1e-7 || Math.abs(map.getZoom() - v.zoom) > 1e-4 ||
          Math.abs(map.getBearing() - v.bearing) > 1e-3 || Math.abs(map.getPitch() - v.pitch) > 1e-3) {
        map.jumpTo({ center: v.center, zoom: v.zoom, bearing: v.bearing, pitch: v.pitch });
      }
    };

    let lastZoomNonce = 0;
    const applyZoomRequest = () => {
      const zr = useApp.getState().zoomRequest;
      if (!zr || zr.nonce === lastZoomNonce) return;
      lastZoomNonce = zr.nonce;
      const [x0, y0, x1, y1] = zr.bounds;
      if (![x0, y0, x1, y1].every(Number.isFinite)) return;
      if (x0 === x1 && y0 === y1) { map.easeTo({ center: [x0, y0], zoom: Math.max(map.getZoom(), 14), duration: 400 }); return; }
      map.fitBounds([[x0, Math.max(-85, y0)], [x1, Math.min(85, y1)]], { padding: 48, duration: 500, maxZoom: 17 });
    };

    const applyIdentifyPoint = () => {
      const idf = useApp.getState().identify;
      setData(map, "ov-identify", idf ? { type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [idf.lon, idf.lat] } } : EMPTY);
    };

    // ---------------------------------------------------------------- yuklangandan keyin
    map.on("load", () => {
      if (disposed) return;
      applyProjection();
      applyAoi();
      applyFootprints();
      applySelectedScene();
      applyPreview();
      applyMeasure();
      applyIdentifyPoint();
      scheduleSync();

      // terra-draw: AOI chizish (overlay'lardan keyin start → uning qatlamlari eng tepada)
      try {
        draw = new TerraDraw({
          adapter: new TerraDrawMapLibreGLAdapter({ map, coordinatePrecision: 9 }),
          modes: [
            new TerraDrawPolygonMode({ styles: DRAW_STYLE }),
            new TerraDrawRectangleMode({ styles: DRAW_STYLE }),
            // projection "globe" — terra-draw doirani sferik (geodezik) ko'rsatadi; tugagach Vincenty bilan qayta quriladi
            new TerraDrawCircleMode({ projection: "globe", segments: 64, styles: DRAW_STYLE }),
            new TerraDrawFreehandMode({ styles: DRAW_STYLE }),
          ],
        });
        draw.start();
        draw.on("finish", (id) => {
          if (!draw) return;
          const f = draw.getSnapshotFeature(id);
          const mode = draw.getMode();
          if (!f || f.geometry.type !== "Polygon") return;
          if (trainingDrawMode() === "polygon") {
            // o'quv namunasi: backend'ga yoziladi, rejim yoqiq qoladi (keyingi namunani chizish mumkin)
            void submitDrawnGeometry(f.geometry as Polygon);
            setTimeout(() => { try { draw?.clear(); } catch { /* */ } }, 0);
            return;
          }
          let geometry = f.geometry as Polygon;
          if (mode === "circle") {
            const ring = geometry.coordinates[0].slice(0, -1);
            const center: [number, number] = circleCenter ?? [
              ring.reduce((s, p) => s + p[0], 0) / ring.length,
              ring.reduce((s, p) => s + p[1], 0) / ring.length,
            ];
            const rk = (f.properties as Record<string, unknown> | undefined)?.radiusKilometers;
            const radiusM = typeof rk === "number" && rk > 0 ? rk * 1000 : vincentyInverse(center, ring[0]).distance;
            geometry = geodesicCircle(center, radiusM, 64);
            useMapUi.getState().notify("info", tr("Doira AOI: radius {0} (64 uchli geodezik poligon).", [radiusM >= 1000 ? (radiusM / 1000).toFixed(3) + " km" : radiusM.toFixed(1) + " m"]));
          }
          const src = DRAW_SOURCE[mode as keyof typeof DRAW_SOURCE] ?? "draw-polygon";
          commitAoi(geometry, src, DRAW_NAME[mode] ?? tr("Chizilgan hudud"), undefined, false);
          // chizma endi AOI overlay sifatida ko'rinadi — terra-draw qatlamini tozalab, Pan rejimiga qaytamiz
          // (terra-draw'ning finish ishlovchisi tugagach, keyingi tick'da)
          setTimeout(() => {
            try { draw?.clear(); } catch { /* */ }
            useApp.getState().set({ mapTool: "pan" });
          }, 0);
        });
      } catch (e) {
        useMapUi.getState().notify("error", tr("Chizish asboblarini yoqib bo'lmadi: {0}", [(e as Error).message]));
      }
      applyTool();
      cleanups.push(bindTrainingToMap(map, applyTool));
      applyZoomRequest();
      useMapUi.getState().set({ mapReady: true });
    });

    // ---------------------------------------------------------------- xarita → store
    map.on("moveend", () => {
      const c = map.getCenter();
      const view = { center: [c.lng, c.lat] as [number, number], zoom: map.getZoom(), bearing: map.getBearing(), pitch: map.getPitch() };
      lastWrittenView = JSON.stringify(view);
      useApp.getState().set({ view });
    });

    let rafCursor = 0;
    let pendingCursor: [number, number] | null = null;
    const writeCursor = (c: [number, number] | null) => {
      const u = useMapUi.getState();
      const patch: { cursor: [number, number] | null; measureCursor?: [number, number] | null } = { cursor: c };
      if (c && isMeasure(useApp.getState().mapTool) && u.measure && !u.measure.finished) patch.measureCursor = c;
      u.set(patch);
      // UI agentining status bar'i uchun (store.cursor ixtiyoriy maydon)
      if ("cursor" in useApp.getState()) useApp.getState().set({ cursor: c } as never);
    };
    map.on("mousemove", (e: MapMouseEvent) => {
      pendingCursor = [e.lngLat.lng, e.lngLat.lat];
      if (!rafCursor) {
        rafCursor = requestAnimationFrame(() => { rafCursor = 0; writeCursor(pendingCursor); });
      }
      const st = useApp.getState();
      if (st.mapTool === "pan" && st.scenes.length && !trainingDrawMode()) {
        const hit = map.queryRenderedFeatures(e.point, { layers: ["ov-fp-fill"] }).length > 0;
        map.getCanvas().style.cursor = hit ? "pointer" : "";
      }
    });
    const onLeave = () => { pendingCursor = null; writeCursor(null); };
    map.getCanvas().addEventListener("mouseleave", onLeave);
    cleanups.push(() => map.getCanvas().removeEventListener("mouseleave", onLeave));

    map.on("click", (e: MapMouseEvent) => {
      const tool = useApp.getState().mapTool;
      const pt: [number, number] = [e.lngLat.lng, e.lngLat.lat];
      const tdraw = trainingDrawMode();
      if (tdraw === "point") { void submitDrawnGeometry({ type: "Point", coordinates: pt }); return; }
      if (tdraw) return;   // poligon namunasi chizilmoqda — terra-draw o'zi ishlaydi
      if (tool === "draw-circle") { if (!circleCenter) circleCenter = pt; return; }
      if (isMeasure(tool)) {
        const kind = tool === "measure-distance" ? "distance" : "area";
        const u = useMapUi.getState();
        const m = u.measure;
        if (!m || m.finished || m.kind !== kind) u.set({ measure: { kind, points: [pt], finished: false }, measureCursor: pt });
        else u.set({ measure: { ...m, points: [...m.points, pt] } });
        return;
      }
      if (tool === "identify") { void runIdentify(map, pt, [e.point.x, e.point.y]); return; }
      if (tool === "pan") {
        const hits = map.queryRenderedFeatures(e.point, { layers: ["ov-fp-fill"] });
        if (hits.length) {
          // bir-birini yopgan footprint'lar ichida tanlanganidan keyingisini tanlash (ketma-ket bosish)
          const ids = hits.map((h) => String(h.properties?.id ?? "")).filter(Boolean);
          const cur = useApp.getState().selectedSceneId;
          const i = cur ? ids.indexOf(cur) : -1;
          const id = ids[(i + 1) % ids.length];
          if (id) useApp.getState().set({ selectedSceneId: id, rightPanel: { kind: "scene", sceneId: id } });
        }
      }
    });

    map.on("dblclick", (e) => {
      if (!isMeasure(useApp.getState().mapTool)) return;
      e.preventDefault();
      const u = useMapUi.getState();
      const m = u.measure;
      if (!m || m.finished) return;
      // dblclick'dan oldin ikkita click ham kelgan — ustma-ust tushgan oxirgi nuqtalarni olib tashlash
      const pts = [...m.points];
      while (pts.length >= 2) {
        const pa = map.project(pts[pts.length - 1]), pb = map.project(pts[pts.length - 2]);
        if (Math.hypot(pa.x - pb.x, pa.y - pb.y) < 4) pts.pop(); else break;
      }
      u.set({ measure: { ...m, points: pts, finished: true }, measureCursor: null });
    });

    const onKey = (ev: KeyboardEvent) => {
      const t = ev.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      const tool = useApp.getState().mapTool;
      if (ev.key === "Escape") {
        if (isMeasure(tool)) useMapUi.getState().set({ measure: null, measureCursor: null });
        circleCenter = null;
      } else if (ev.key === "Enter" && isMeasure(tool)) {
        const u = useMapUi.getState();
        if (u.measure && !u.measure.finished) u.set({ measure: { ...u.measure, finished: true }, measureCursor: null });
      }
    };
    window.addEventListener("keydown", onKey);
    cleanups.push(() => window.removeEventListener("keydown", onKey));

    // ---------------------------------------------------------------- obunalar
    const ready = (fn: () => void) => { if (!disposed && map.isStyleLoaded()) fn(); };
    cleanups.push(useApp.subscribe((s, p) => {
      if (s.layers !== p.layers || s.datasets !== p.datasets) scheduleSync();
      if (s.aoi !== p.aoi) ready(applyAoi);
      if (s.scenes !== p.scenes) ready(applyFootprints);
      if (s.selectedSceneId !== p.selectedSceneId) ready(applySelectedScene);
      if (s.mapMode !== p.mapMode) ready(applyProjection);
      if (s.mapTool !== p.mapTool) ready(applyTool);
      if (s.view !== p.view) applyView();
      if (s.zoomRequest !== p.zoomRequest) ready(applyZoomRequest);
      if (s.identify !== p.identify) ready(applyIdentifyPoint);
    }));
    cleanups.push(useMapUi.subscribe((s, p) => {
      if (s.basemap !== p.basemap) ready(applyBasemap);
      if (s.previewBoundary !== p.previewBoundary) ready(applyPreview);
      if (s.measure !== p.measure || s.measureCursor !== p.measureCursor) ready(applyMeasure);
    }));

    // konteyner o'lchami o'zgarsa (panellar ochilib-yopilganda)
    const ro = new ResizeObserver(() => map.resize());
    ro.observe(el);
    cleanups.push(() => ro.disconnect());

    return () => {
      disposed = true;
      if (syncTimer) clearTimeout(syncTimer);
      if (rafCursor) cancelAnimationFrame(rafCursor);
      cleanups.forEach((f) => f());
      try { draw?.stop(); } catch { /* */ }
      draw = null;
      resetRegistry();
      setCurrentMap(null);
      useMapUi.getState().set({ mapReady: false, cursor: null });
      map.remove();
    };
  }, []);

  return (
    <div className="relative h-full w-full overflow-hidden">
      {/* maplibre-gl.css .maplibregl-map ga position: relative beradi va u Tailwind'ning "absolute" sinfidan ustun turadi
          (qatlamsiz CSS) — shuning uchun joylashuv inline style bilan beriladi, aks holda konteyner balandligi 0 bo'ladi. */}
      <div ref={containerRef} style={{ position: "absolute", inset: 0 }} />
      <MapOverlays />
      <TrainingDrawBanner />
    </div>
  );
}

// ---------------------------------------------------------------- Identify (piksel / obyekt qiymatlari)
async function runIdentify(map: MlMap, pt: [number, number], screen: [number, number]) {
  const { layers, datasets } = useApp.getState();
  useMapUi.getState().set({ identifyLoading: true, identifyExtra: {} });
  useApp.getState().set({ identify: { lon: pt[0], lat: pt[1], results: [] }, rightPanel: { kind: "identify" } });

  const visible = [...layers].reverse().filter((l) => l.visible); // yuqoridagi qatlam birinchi
  const extras: Record<string, IdentifyExtra> = {};
  const results: { layerId: string; layerName: string; values: Record<string, number | string | null> }[] = [];

  type Ds = (typeof datasets)[number];
  const cache = new Map<string, Ds>(datasets.map((d) => [d.id, d]));
  const getDataset = async (id: string): Promise<Ds | undefined> => {
    if (cache.has(id)) return cache.get(id);
    try {
      const r = await fetch(`${API_BASE}/datasets/${encodeURIComponent(id)}`);
      if (r.ok) { const d = (await r.json()) as Ds; cache.set(id, d); return d; }
    } catch { /* backend yo'q */ }
    return undefined;
  };

  await Promise.all(visible.map(async (l) => {
    if (l.kind === "raster" && l.datasetId) {
      const ds = await getDataset(l.datasetId);
      try {
        const r = await fetch(`${API_BASE}/datasets/${encodeURIComponent(l.datasetId)}/identify?lon=${pt[0]}&lat=${pt[1]}`);
        if (!r.ok) {
          let detail = tr("HTTP {0}", [r.status]);
          try { const j = await r.json(); if (j?.detail) detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* */ }
          throw new Error(detail);
        }
        const j = (await r.json()) as { x?: number; y?: number; crs?: string; values?: Record<string, number | null>; indices?: Record<string, number | null> };
        results.push({ layerId: l.id, layerName: l.name, values: j.values ?? {} });
        extras[l.id] = {
          kind: "raster", x: j.x, y: j.y, crs: j.crs, indices: j.indices, bandMeta: ds?.bands, datasetName: ds?.name,
          real: ds?.provenance?.real, demo: ds?.provenance?.demo,
        };
      } catch (e) {
        results.push({ layerId: l.id, layerName: l.name, values: {} });
        extras[l.id] = {
          kind: "raster", bandMeta: ds?.bands, datasetName: ds?.name,
          error: e instanceof TypeError
            ? tr("Backend bilan bog'lanib bo'lmadi — piksel qiymatlarini o'qib bo'lmadi.")
            : tr("Qiymat o'qilmadi: {0}", [(e as Error).message]),
        };
      }
    } else if (l.kind === "vector" || l.kind === "boundary" || l.kind === "aoi") {
      const ids = vectorLayerIds(l.id).filter((id) => map.getLayer(id));
      if (!ids.length) return;
      const feats = map.queryRenderedFeatures([screen[0], screen[1]], { layers: ids });
      if (!feats.length) return;
      const values: Record<string, number | string | null> = {};
      for (const [k, v] of Object.entries(feats[0].properties ?? {})) {
        values[k] = v === null || typeof v === "number" || typeof v === "string" ? v : JSON.stringify(v);
      }
      values["geometriya"] = feats[0].geometry.type;
      results.push({ layerId: l.id, layerName: l.name, values });
      extras[l.id] = { kind: "vector" };
    }
  }));

  const order = new Map(visible.map((l, i) => [l.id, i]));
  results.sort((a, b) => (order.get(a.layerId) ?? 0) - (order.get(b.layerId) ?? 0));
  const cur = useApp.getState().identify;
  if (cur && cur.lon === pt[0] && cur.lat === pt[1]) {
    useMapUi.getState().set({ identifyExtra: extras, identifyLoading: false });
    useApp.getState().set({ identify: { lon: pt[0], lat: pt[1], results } });
  }
}
