"use client";
import { tr, trMap, haUnit } from "@/lib/i18n";
// AOI paneli (chap panel): ma'muriy chegaralar, koordinata kiritish, fayl import, AOI ma'lumoti.
// Muhim: chegaralar faqat backend'dagi rasmiy manbadan olinadi. Backend chegara bermasa — shuni
// ochiq aytamiz; hech qachon taxminiy chegara chizilmaydi.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import clsx from "clsx";
import { Search, MapPin, Crosshair, Trash, Download, Upload, LoaderCircle, TriangleAlert, Target, Plus } from "lucide-react";
import type { Feature, Geometry } from "geojson";
import { useApp, API_BASE } from "@/lib/store";
import type { Aoi } from "@/lib/types";
import { bboxOf, bboxToPolygon, validateBBox, parseLonLatList, isValidLat, isValidLon, type BBox } from "@/lib/geo/bounds";
import { geodesicCircle } from "@/lib/geo/geodesy";
import { toDMS, fmtNum } from "@/lib/geo/format";
import { utmZone } from "@/lib/geo/utm";
import { toAoiGeometry, aoiToFeatureCollection, newId } from "@/lib/geo/aoi";
import { parseGeoFile } from "@/lib/geo/parse";
import { commitAoi, clearAoi } from "./aoiActions";
import { useMapUi } from "./mapState";

// ------------------------------------------------------------------ umumiy kichik komponentlar
function Section({ title, children, defaultOpen = true }: { title: string; children: ReactNode; defaultOpen?: boolean }) {
  return (
    <details open={defaultOpen} className="group border-b border-line">
      <summary className="cursor-pointer select-none px-3 py-2 text-xs font-semibold text-fg hover:bg-hover">{title}</summary>
      <div className="space-y-2 px-3 pb-3 text-xs">{children}</div>
    </details>
  );
}
function Btn({ children, onClick, disabled, primary, danger, title }: { children: ReactNode; onClick: () => void; disabled?: boolean; primary?: boolean; danger?: boolean; title?: string }) {
  return (
    <button type="button" title={title} onClick={onClick} disabled={disabled}
      className={clsx(
        "inline-flex h-7 items-center justify-center gap-1.5 whitespace-nowrap rounded px-2.5 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        primary ? "bg-accent text-accent-fg hover:opacity-90" : danger ? "border border-danger/50 text-danger hover:bg-danger/10" : "border border-line bg-panel-2 text-fg hover:bg-hover",
      )}>
      {children}
    </button>
  );
}
function Msg({ kind, children }: { kind: "error" | "warn" | "info"; children: ReactNode }) {
  if (!children) return null;
  return (
    <div className={clsx("flex items-start gap-1.5 rounded border px-2 py-1.5",
      kind === "error" ? "border-danger/40 bg-danger/5 text-danger" : kind === "warn" ? "border-warn/40 bg-warn/5 text-warn" : "border-line bg-panel-2 text-muted")}>
      {kind !== "info" && <TriangleAlert size={13} className="mt-px shrink-0" />}
      <div className="min-w-0 break-words">{children}</div>
    </div>
  );
}

// ------------------------------------------------------------------ chegaralar API
interface BoundaryItem { id: string; name: string; level: number; parent_id: string | null; bbox?: number[] | null; source?: string | null; country?: string; iso3?: string; name_en?: string }

class ApiError extends Error { constructor(msg: string, public offline = false) { super(msg); } }

async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  let r: Response;
  try { r = await fetch(`${API_BASE}${path}`, { signal }); }
  catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(tr("Backend bilan bog'lanib bo'lmadi ({0}). Server ishga tushirilganini tekshiring.", [API_BASE]), true);
  }
  if (!r.ok) {
    let detail = "";
    try { const j = await r.json(); detail = typeof j?.detail === "string" ? j.detail : j?.detail ? JSON.stringify(j.detail) : ""; } catch { /* */ }
    throw new ApiError(detail || tr("Server xatosi: HTTP {0}", [r.status]));
  }
  return (await r.json()) as T;
}
const asList = (x: unknown): BoundaryItem[] =>
  Array.isArray(x) ? (x as BoundaryItem[]) : Array.isArray((x as { items?: unknown })?.items) ? ((x as { items: BoundaryItem[] }).items) : [];

const NOT_LOADED = "Ma'muriy chegaralar hali yuklanmagan. Backend ishga tushganda ular avtomatik yuklanadi (Overture Maps / OpenStreetMap to'plami); qo'lda: python scripts/load_boundaries.py. Taxminiy chegara ko'rsatilmaydi.";

function BoundaryPicker() {
  const [countries, setCountries] = useState<BoundaryItem[]>([]);
  const [country, setCountry] = useState("UZB");
  const [regions, setRegions] = useState<BoundaryItem[]>([]);
  const [districts, setDistricts] = useState<BoundaryItem[]>([]);
  const [regionId, setRegionId] = useState("");
  const [districtId, setDistrictId] = useState("");
  const [selected, setSelected] = useState<Feature | null>(null);
  const [selectedMeta, setSelectedMeta] = useState<BoundaryItem | null>(null);
  const [loading, setLoading] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<BoundaryItem[] | null>(null);
  const setUi = useMapUi((s) => s.set);
  const zoomTo = useApp((s) => s.zoomTo);
  const addLayer = useApp((s) => s.addLayer);

  // davlatlar (level 0) — ixtiyoriy; bo'lmasa faqat UZB
  useEffect(() => {
    const ac = new AbortController();
    apiGet<unknown>(`/boundaries?level=0`, ac.signal)
      .then((x) => setCountries(asList(x)))
      .catch(() => { /* viloyatlar so'rovi xatoni ko'rsatadi */ });
    return () => ac.abort();
  }, []);

  // viloyatlar
  useEffect(() => {
    const ac = new AbortController();
    setRegions([]); setDistricts([]); setRegionId(""); setDistrictId(""); setError(null);
    setLoading(tr("Viloyatlar yuklanmoqda…"));
    apiGet<unknown>(`/boundaries?country=${encodeURIComponent(country)}&level=1`, ac.signal)
      .then((x) => {
        const list = asList(x).sort((a, b) => a.name.localeCompare(b.name));
        setRegions(list);
        if (!list.length) setError(tr(NOT_LOADED));
      })
      .catch((e) => { if ((e as Error).name !== "AbortError") setError((e as Error).message); })
      .finally(() => setLoading(null));
    return () => ac.abort();
  }, [country]);

  // tumanlar/shaharlar
  useEffect(() => {
    if (!regionId) { setDistricts([]); return; }
    const ac = new AbortController();
    setDistricts([]); setDistrictId("");
    apiGet<unknown>(`/boundaries?country=${encodeURIComponent(country)}&level=2&parent=${encodeURIComponent(regionId)}`, ac.signal)
      .then((x) => setDistricts(asList(x).sort((a, b) => a.name.localeCompare(b.name))))
      .catch((e) => { if ((e as Error).name !== "AbortError") setError((e as Error).message); });
    return () => ac.abort();
  }, [country, regionId]);

  // tanlangan chegara geometriyasi
  const loadBoundary = async (item: BoundaryItem | null) => {
    setSelectedMeta(item);
    if (!item) { setSelected(null); setUi({ previewBoundary: null }); return; }
    setLoading(tr("\"{0}\" chegarasi yuklanmoqda…", [item.name])); setError(null);
    try {
      const f = await apiGet<Feature | { type: "FeatureCollection"; features: Feature[] }>(`/boundaries/${encodeURIComponent(item.id)}`);
      const feat: Feature | null = f.type === "Feature" ? f : f.type === "FeatureCollection" && f.features[0] ? f.features[0] : null;
      if (!feat?.geometry) throw new ApiError(tr("Chegara geometriyasi bo'sh qaytdi"));
      setSelected(feat);
      setUi({ previewBoundary: feat });
      const b = (item.bbox?.length === 4 ? item.bbox : bboxOf(feat)) as BBox | null;
      if (b) zoomTo(b);
    } catch (e) {
      setSelected(null); setUi({ previewBoundary: null });
      setError((e as Error).message);
    } finally { setLoading(null); }
  };

  // qidiruv (debounce)
  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) { setHits(null); return; }
    const ac = new AbortController();
    const t = setTimeout(() => {
      apiGet<unknown>(`/boundaries/search?q=${encodeURIComponent(term)}`, ac.signal)
        .then((x) => setHits(asList(x).slice(0, 30)))
        .catch((e) => { if ((e as Error).name !== "AbortError") { setHits([]); setError((e as Error).message); } });
    }, 300);
    return () => { clearTimeout(t); ac.abort(); };
  }, [q]);

  // panel yopilganda oldindan ko'rishni olib tashlash
  useEffect(() => () => useMapUi.getState().set({ previewBoundary: null }), []);

  const countryOptions = useMemo(() => {
    const opts = countries.map((c) => ({ id: c.id, code: c.iso3 ?? c.country ?? c.id, name: c.name }));
    if (!opts.some((o) => o.code === "UZB")) opts.unshift({ id: "UZB", code: "UZB", name: tr("O'zbekiston") });
    return opts;
  }, [countries]);
  const name = (b: BoundaryItem) => b.name + (b.name_en && b.name_en !== b.name ? ` (${b.name_en})` : "");
  const levelName = (l: number) => (l === 0 ? "davlat" : l === 1 ? "viloyat" : l === 2 ? "tuman/shahar" : tr("daraja {0}", [l]));
  const src = (selected?.properties as Record<string, unknown> | null)?.source ?? selectedMeta?.source;

  const useAsAoi = () => {
    if (!selected || !selectedMeta) return;
    const g = toAoiGeometry(selected);
    if (!g) { setError(tr("Bu chegara poligon emas — AOI qilib bo'lmaydi")); return; }
    commitAoi(g, "boundary", selectedMeta.name, { boundaryId: selectedMeta.id });
    setUi({ previewBoundary: null });
  };
  const addAsLayer = () => {
    if (!selected || !selectedMeta) return;
    addLayer({
      id: newId("bnd"), name: tr("{0} (chegara)", [selectedMeta.name]), kind: "boundary", geojson: selected,
      visible: true, opacity: 1, bounds: (bboxOf(selected) as BBox) ?? null,
      meta: { boundaryId: selectedMeta.id, source: src ?? null, level: selectedMeta.level },
    });
  };

  return (
    <>
      <div className="relative">
        <Search size={13} className="pointer-events-none absolute left-2 top-2 text-muted" />
        <input className="inp w-full pl-7" placeholder={tr("Nom bo'yicha qidirish (masalan: Chilonzor)")} value={q} onChange={(e) => setQ(e.target.value)} aria-label={tr("Chegara qidirish")} />
      </div>
      {hits && (
        <div className="max-h-40 overflow-auto rounded border border-line thin-scroll">
          {hits.length === 0 ? <div className="px-2 py-1.5 text-muted">{tr("Hech narsa topilmadi")}</div> : hits.map((h) => (
            <button key={h.id} type="button" className="flex w-full items-center justify-between gap-2 px-2 py-1 text-left hover:bg-hover"
              onClick={() => { setQ(""); setHits(null); void loadBoundary(h); }}>
              <span className="truncate">{name(h)}</span><span className="shrink-0 text-[10px] text-muted">{levelName(h.level)}</span>
            </button>
          ))}
        </div>
      )}

      <div className="grid grid-cols-[70px_1fr] items-center gap-x-2 gap-y-1.5">
        <span className="text-muted">{tr("Davlat")}</span>
        <select className="inp" value={country} onChange={(e) => setCountry(e.target.value)}>
          {countryOptions.map((c) => <option key={c.id} value={c.code}>{c.name}</option>)}
        </select>
        <span className="text-muted">{tr("Viloyat")}</span>
        <select className="inp" value={regionId} disabled={!regions.length}
          onChange={(e) => { setRegionId(e.target.value); void loadBoundary(regions.find((r) => r.id === e.target.value) ?? null); }}>
          <option value="">{tr("— tanlang —")}</option>
          {regions.map((r) => <option key={r.id} value={r.id}>{name(r)}</option>)}
        </select>
        <span className="text-muted">{tr("Tuman/shahar")}</span>
        <select className="inp" value={districtId} disabled={!districts.length}
          onChange={(e) => {
            setDistrictId(e.target.value);
            const d = districts.find((x) => x.id === e.target.value) ?? regions.find((r) => r.id === regionId) ?? null;
            void loadBoundary(d);
          }}>
          <option value="">{tr("— butun viloyat —")}</option>
          {districts.map((d) => <option key={d.id} value={d.id}>{name(d)}</option>)}
        </select>
      </div>

      {loading && <div className="flex items-center gap-1.5 text-muted"><LoaderCircle size={13} className="animate-spin" /> {loading}</div>}
      <Msg kind="warn">{error}</Msg>

      {selected && selectedMeta && (
        <div className="space-y-1.5 rounded border border-line bg-panel-2 p-2">
          <div className="flex items-center gap-1.5 font-medium"><MapPin size={13} className="text-warn" /> {selectedMeta.name} <span className="text-[10px] text-muted">({levelName(selectedMeta.level)})</span></div>
          {src ? <div className="text-[11px] text-muted">{tr("Manba:")}{" "}{String(src)}</div> : null}
          <div className="flex flex-wrap gap-1.5">
            <Btn primary onClick={useAsAoi}><Target size={13} /> {tr("AOI sifatida tanlash")}</Btn>
            <Btn onClick={addAsLayer} title={tr("Chegarani qatlam sifatida xaritaga qo'shish")}><Plus size={13} />{" "}{tr("Qatlam")}</Btn>
          </div>
        </div>
      )}
    </>
  );
}

// ------------------------------------------------------------------ koordinata kiritish
function CoordinateInput() {
  const [tab, setTab] = useState<"bbox" | "vertices" | "circle">("bbox");
  const [bbox, setBbox] = useState({ minLon: "", minLat: "", maxLon: "", maxLat: "" });
  const [verts, setVerts] = useState("");
  const [circ, setCirc] = useState({ lon: "", lat: "", r: "" });
  const [error, setError] = useState<string | null>(null);
  const num = (s: string) => (s.trim() === "" ? NaN : Number(s.replace(",", ".")));

  const apply = () => {
    setError(null);
    if (tab === "bbox") {
      const b = [num(bbox.minLon), num(bbox.minLat), num(bbox.maxLon), num(bbox.maxLat)];
      const err = validateBBox(b);
      if (err) { setError(err); return; }
      commitAoi(bboxToPolygon(b as BBox), "coordinates", tr("Koordinata bo'yicha bbox"));
    } else if (tab === "vertices") {
      const r = parseLonLatList(verts);
      if ("error" in r) { setError(r.error); return; }
      const ring = [...r.points, r.points[0]];
      commitAoi({ type: "Polygon", coordinates: [ring] }, "coordinates", tr("Koordinata bo'yicha poligon"));
    } else {
      const lon = num(circ.lon), lat = num(circ.lat), r = num(circ.r);
      if (!isValidLon(lon)) { setError(tr("Markaz uzunligi (lon) −180…180 oralig'ida bo'lishi kerak")); return; }
      if (!isValidLat(lat) || Math.abs(lat) > 89) { setError(tr("Markaz kengligi (lat) −89…89 oralig'ida bo'lishi kerak")); return; }
      if (!(r > 0) || r > 2_000_000) { setError(tr("Radius 0 dan katta va 2 000 000 m dan kichik bo'lishi kerak")); return; }
      commitAoi(geodesicCircle([lon, lat], r, 64), "coordinates", tr("Doira: r = {0} m", [fmtNum(r, 0)]));
    }
  };

  const field = (label: string, value: string, onChange: (v: string) => void, ph: string) => (
    <label className="block"><span className="lbl">{label}</span>
      <input className="inp w-full font-mono" inputMode="decimal" value={value} placeholder={ph} onChange={(e) => onChange(e.target.value)} />
    </label>
  );

  return (
    <>
      <div className="flex gap-1">
        {([["bbox", "BBox"], ["vertices", tr("Uchlar ro'yxati")], ["circle", tr("Markaz + radius")]] as const).map(([k, l]) => (
          <button key={k} type="button" onClick={() => { setTab(k); setError(null); }}
            className={clsx("h-6 rounded px-2 text-[11px]", tab === k ? "bg-accent text-accent-fg" : "border border-line hover:bg-hover")}>{l}</button>
        ))}
      </div>
      {tab === "bbox" && (
        <div className="grid grid-cols-2 gap-1.5">
          {field(tr("minLon (g'arb)"), bbox.minLon, (v) => setBbox({ ...bbox, minLon: v }), "69.20")}
          {field(tr("minLat (janub)"), bbox.minLat, (v) => setBbox({ ...bbox, minLat: v }), "41.28")}
          {field(tr("maxLon (sharq)"), bbox.maxLon, (v) => setBbox({ ...bbox, maxLon: v }), "69.30")}
          {field(tr("maxLat (shimol)"), bbox.maxLat, (v) => setBbox({ ...bbox, maxLat: v }), "41.35")}
        </div>
      )}
      {tab === "vertices" && (
        <label className="block"><span className="lbl">{tr("Har qatorda \"lon lat\" (kamida 3 nuqta, EPSG:4326)")}</span>
          <textarea className="inp h-24 w-full resize-y font-mono" value={verts} onChange={(e) => setVerts(e.target.value)}
            placeholder={"69.20 41.28\n69.30 41.28\n69.30 41.35\n69.20 41.35"} />
        </label>
      )}
      {tab === "circle" && (
        <div className="grid grid-cols-3 gap-1.5">
          {field(tr("Markaz lon"), circ.lon, (v) => setCirc({ ...circ, lon: v }), "69.2797")}
          {field(tr("Markaz lat"), circ.lat, (v) => setCirc({ ...circ, lat: v }), "41.3111")}
          {field(tr("Radius (m)"), circ.r, (v) => setCirc({ ...circ, r: v }), "5000")}
        </div>
      )}
      <Msg kind="error">{error}</Msg>
      <Btn primary onClick={apply}><Target size={13} /> {tr("AOI o'rnatish")}</Btn>
    </>
  );
}

// ------------------------------------------------------------------ fayl import
function FileImport() {
  const [asAoi, setAsAoi] = useState(true);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "error" | "info"; text: string } | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const addLayer = useApp((s) => s.addLayer);
  const zoomTo = useApp((s) => s.zoomTo);

  const onFile = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true); setMsg(null);
    try {
      const p = await parseGeoFile(file);
      const bounds = bboxOf(p.data);
      addLayer({ id: newId("imp"), name: p.name, kind: "vector", geojson: p.data, visible: true, opacity: 1, bounds, meta: { source: `import:${p.format}`, file: file.name } });
      let text = tr("{0} ta obyekt \"{1}\" qatlamiga qo'shildi ({2}).", [p.featureCount, p.name, p.format.toUpperCase()]);
      if (asAoi) {
        const g = toAoiGeometry(p.data);
        if (g) { commitAoi(g, "import", p.name); text += tr(" Poligonlar birlashtirilib AOI qilindi."); }
        else text += tr(" Faylda poligon yo'q — AOI o'rnatilmadi.");
      } else if (bounds) zoomTo(bounds);
      setMsg({ kind: "info", text });
    } catch (e) {
      setMsg({ kind: "error", text: (e as Error).message });
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  return (
    <>
      <input ref={inputRef} type="file" accept=".geojson,.json,.kml,application/geo+json,application/vnd.google-earth.kml+xml" className="hidden"
        onChange={(e) => void onFile(e.target.files?.[0])} />
      <div className="flex items-center gap-2">
        <Btn onClick={() => inputRef.current?.click()} disabled={busy}>
          {busy ? <LoaderCircle size={13} className="animate-spin" /> : <Upload size={13} />} {tr("GeoJSON / KML tanlash")}
        </Btn>
        <label className="flex items-center gap-1.5 text-[11px]">
          <input type="checkbox" checked={asAoi} onChange={(e) => setAsAoi(e.target.checked)} /> {tr("AOI sifatida ham")}
        </label>
      </div>
      <div className="text-[11px] text-muted">{tr("Koordinatalar EPSG:4326 (lon/lat) bo'lishi kerak. Bir nechta poligon bo'lsa, ular birlashtiriladi (union).")}</div>
      {msg && <Msg kind={msg.kind}>{msg.text}</Msg>}
    </>
  );
}

// ------------------------------------------------------------------ AOI ma'lumot kartasi
const SOURCE_LABEL: Record<Aoi["source"], string> = trMap({
  "draw-polygon": "Chizilgan (poligon)", "draw-rectangle": "Chizilgan (to'rtburchak)", "draw-circle": "Chizilgan (doira)",
  "draw-freehand": "Chizilgan (erkin)", coordinates: "Koordinatalar kiritilgan", import: "Fayldan import", boundary: "Ma'muriy chegara",
});

function AoiInfoCard() {
  const aoi = useApp((s) => s.aoi);
  const zoomTo = useApp((s) => s.zoomTo);
  const busy = useMapUi((s) => s.aoiBusy);
  const note = useMapUi((s) => s.aoiNote);
  const nVerts = useMemo(() => {
    if (!aoi) return 0;
    const polys = aoi.geometry.type === "Polygon" ? [aoi.geometry.coordinates] : aoi.geometry.coordinates;
    return polys.reduce((s, p) => s + p.reduce((t, r) => t + Math.max(0, r.length - 1), 0), 0);
  }, [aoi]);

  if (!aoi) {
    return <div className="text-muted">{tr("AOI tanlanmagan. Xaritada chizing (asboblar panelidagi poligon/to'rtburchak/doira/erkin), chegara tanlang, koordinata kiriting yoki fayl yuklang.")}</div>;
  }
  const i = aoi.info;
  const download = () => {
    const fc = aoiToFeatureCollection(aoi.name, aoi.geometry, i, { source: aoi.source, boundaryId: aoi.boundaryId ?? null });
    const blob = new Blob([JSON.stringify(fc, null, 2)], { type: "application/geo+json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = `${aoi.name.replace(/[^\p{L}\p{N}_-]+/gu, "_") || "aoi"}.geojson`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const zone = i ? utmZone(i.centroid[0], i.centroid[1]) : null;

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0 truncate font-medium" title={aoi.name}>{aoi.name}</div>
        <span className="shrink-0 rounded border border-line px-1.5 text-[10px] text-muted">{SOURCE_LABEL[aoi.source] ?? aoi.source}</span>
      </div>
      {busy && !i && <div className="flex items-center gap-1.5 text-muted"><LoaderCircle size={13} className="animate-spin" />{" "}{tr("Hisoblanmoqda…")}</div>}
      {i && (
        <table className="tbl">
          <tbody>
            <tr><th>{tr("Maydon")}</th><td className="num">{fmtNum(i.area_km2, 4)} km²<br /><span className="text-muted">{fmtNum(i.area_km2 * 100, 2)} {haUnit()}</span></td></tr>
            <tr><th>{tr("Perimetr")}</th><td className="num">{fmtNum(i.perimeter_km, 3)} km</td></tr>
            <tr><th>BBox</th><td className="num font-mono text-[11px]">{i.bbox.map((v) => v.toFixed(5)).join(", ")}</td></tr>
            <tr><th>{tr("Markaz (centroid)")}</th><td className="num font-mono text-[11px]">{i.centroid[1].toFixed(6)}, {i.centroid[0].toFixed(6)}<br /><span className="text-muted">{toDMS(i.centroid[1], "lat", 1)} {toDMS(i.centroid[0], "lon", 1)}</span></td></tr>
            <tr><th>{tr("Koordinatalar CRS")}</th><td>{tr("EPSG:4326 (WGS 84, lon/lat)")}</td></tr>
            <tr><th>{tr("Ishlov uchun CRS")}</th><td>{i.utm_crs} <span className="text-muted">{tr("(WGS 84 / UTM")}{" "}{zone}{i.centroid[1] >= 0 ? "N" : "S"})</span></td></tr>
            <tr><th>{tr("Uchlar soni")}</th><td className="num">{nVerts}</td></tr>
          </tbody>
        </table>
      )}
      {note && <div className="text-[11px] text-muted">{note} {tr("Maydon geodezik (WGS84 ellipsoidi) hisoblangan.")}</div>}
      <div className="flex flex-wrap gap-1.5">
        <Btn onClick={() => { const b = i?.bbox ?? bboxOf(aoi.geometry as Geometry); if (b) zoomTo(b as BBox); }}><Crosshair size={13} />{" "}{tr("Yaqinlashtirish")}</Btn>
        <Btn onClick={download}><Download size={13} /> GeoJSON</Btn>
        <Btn danger onClick={clearAoi}><Trash size={13} />{" "}{tr("Tozalash")}</Btn>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ panel
export default function AoiManager() {
  return (
    <div className="flex h-full flex-col overflow-auto text-fg thin-scroll">
      <Section title={tr("Joriy AOI (Area of Interest)")}><AoiInfoCard /></Section>
      <Section title={tr("Ma'muriy chegara (davlat → viloyat → tuman)")}><BoundaryPicker /></Section>
      <Section title={tr("Koordinata bilan kiritish")} defaultOpen={false}><CoordinateInput /></Section>
      <Section title={tr("Fayldan import (GeoJSON / KML)")} defaultOpen={false}><FileImport /></Section>
    </div>
  );
}
