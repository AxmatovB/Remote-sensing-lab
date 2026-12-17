"use client";
import { tr, tx } from "@/lib/i18n";
// Ma'lumot manbalari: STAC katalogdan sahna qidirish (joriy AOI bo'yicha).
import clsx from "clsx";
import { Search } from "lucide-react";
import { useEffect, useState } from "react";
import type { FeatureCollection } from "geojson";
import { Badge } from "@/components/ui/Badge";
import { Btn } from "@/components/ui/Button";
import { Empty, ErrorText, OfflineNotice, Spinner } from "@/components/ui/Feedback";
import { PanelHeader } from "@/components/ui/Section";
import { api, errorText, type Collection } from "@/lib/api";
import { area, date, pct } from "@/lib/format";
import { useApp } from "@/lib/store";
import { useProjects } from "@/lib/projects";
import type { SceneSummary } from "@/lib/types";
import { projectById } from "@/components/learn/projectData";

export const FOOTPRINTS_ID = "scene-footprints";

function footprints(scenes: SceneSummary[], highlight: string | null, selected: string | null): FeatureCollection {
  return {
    type: "FeatureCollection",
    features: scenes.map((s) => ({
      type: "Feature",
      id: s.id,
      geometry: s.geometry,
      properties: { id: s.id, datetime: s.datetime, cloud_cover: s.cloud_cover, platform: s.platform, highlight: s.id === highlight || s.id === selected, selected: s.id === selected },
    })),
  };
}

/** "scene-footprints" qatlamini yangilaydi (tarixga yozmasdan; hover ko'p chaqiriladi). */
export function syncFootprints(highlight: string | null = null) {
  const st = useApp.getState();
  const fc = footprints(st.scenes, highlight, st.selectedSceneId);
  const existing = st.layers.find((l) => l.id === FOOTPRINTS_ID);
  if (!st.scenes.length) {
    if (existing) useApp.setState((s) => ({ layers: s.layers.filter((l) => l.id !== FOOTPRINTS_ID) }));
    return;
  }
  const meta = { highlightId: highlight ?? st.selectedSceneId, selectedId: st.selectedSceneId };
  if (existing) st.updateLayerSilent(FOOTPRINTS_ID, { geojson: fc, meta });
  else {
    const bounds = st.aoi?.info?.bbox ?? null;
    useApp.setState((s) => ({ layers: [...s.layers, { id: FOOTPRINTS_ID, name: tr("Sahna chegaralari (footprints)"), kind: "scene-footprints", geojson: fc, visible: true, opacity: 1, bounds, meta }] }));
  }
}

const iso = (d: Date) => d.toISOString().slice(0, 10);

export function DataSourcesPanel() {
  const aoi = useApp((s) => s.aoi);
  const scenes = useApp((s) => s.scenes);
  const selectedSceneId = useApp((s) => s.selectedSceneId);
  const unit = useApp((s) => s.settings.areaUnit);
  const [cols, setCols] = useState<Collection[]>([]);
  const [colErr, setColErr] = useState<string | null>(null);
  const [collection, setCollection] = useState("");
  const [start, setStart] = useState(() => iso(new Date(Date.now() - 90 * 86400e3)));
  const [end, setEnd] = useState(() => iso(new Date()));
  const [cloud, setCloud] = useState(20);
  const [limit, setLimit] = useState(30);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [meta, setMeta] = useState<{ provider: string; count: number; notes: string[] } | null>(null);
  const [append, setAppend] = useState(false);
  // Real loyiha / boshqa paneldan kelgan qidiruv sozlamasi (store.searchPreset.nonce o'zgarganda qo'llanadi)
  const preset = useProjects((s) => s.searchPreset);
  const project = projectById(useProjects((s) => s.active));
  useEffect(() => {
    if (!preset) return;
    if (preset.collection) setCollection(preset.collection);
    setStart(preset.start); setEnd(preset.end); setCloud(preset.maxCloud); setAppend(preset.append);
  }, [preset]);

  const loadCols = () => {
    setColErr(null);
    api.collections().then((c) => { setCols(c); setCollection((cur) => cur || c.find((x) => x.available !== false)?.id || ""); }).catch((e) => setColErr(errorText(e)));
  };
  useEffect(loadCols, []);

  const search = async () => {
    if (!aoi) return;
    setBusy(true);
    setErr(null);
    try {
      const r = await api.search({ collection, aoi: aoi.geometry, start, end, max_cloud: cloud, limit });
      setMeta({ provider: r.provider, count: r.count, notes: r.notes ?? [] });
      if (append) {
        // oldingi natijalar saqlanadi (masalan, ikki davr sahnalari bitta ro'yxatda); takrorlar olib tashlanadi
        useApp.setState((s) => {
          const ids = new Set(r.scenes.map((x) => x.id));
          return { scenes: [...s.scenes.filter((x) => !ids.has(x.id)), ...r.scenes] };
        });
      } else useApp.setState({ scenes: r.scenes, selectedSceneId: null });
      syncFootprints();
      if (!r.scenes.length) useApp.getState().toast("info", tr("Berilgan shartlar bo'yicha sahna topilmadi. Sana oralig'ini kengaytiring yoki bulut chegarasini oshiring."));
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const select = (s: SceneSummary) => {
    useApp.setState({ selectedSceneId: s.id, rightPanel: { kind: "scene", sceneId: s.id } });
    syncFootprints();
  };

  const col = cols.find((c) => c.id === collection);

  return (
    <div className="flex flex-col h-full">
      <PanelHeader title={tr("Ma'lumot manbalari (Data Sources)")} />
      <div className="p-2 space-y-2 border-b border-line">
        <OfflineNotice />
        <div>
          <span className="lbl">{tr("To'plam (Collection)")}</span>
          {colErr ? (
            <div className="space-y-1"><ErrorText>{colErr}</ErrorText><Btn onClick={loadCols}>{tr("Qayta urinish")}</Btn></div>
          ) : (
            <select className="inp" aria-label={tr("To'plam (Collection)")} value={collection} onChange={(e) => setCollection(e.target.value)}>
              {cols.map((c) => <option key={c.id} value={c.id} disabled={c.available === false}>{tx(c.title)}{c.requires_key ? (c.key_configured ? tr(" (kalit sozlangan)") : tr(" (kalit kerak)")) : ""}{c.available === false ? tr(" — mavjud emas") : ""}</option>)}
            </select>
          )}
          {col && <div className="text-[11px] text-muted mt-0.5">{tr("Provayder:")}{" "}{col.provider}</div>}
          {col?.requires_key && !col.key_configured && col.notes && <div className="text-[11px] text-warn">{tr("Kalit sozlanmagan")}: {tx(col.notes)}</div>}
          {cols.filter((c) => c.available === false && c.note).map((c) => <div key={c.id} className="text-[11px] text-muted">{tx(c.title)}: {tx(c.note)}</div>)}
        </div>
        {project && (
          <div className="text-[11px] border border-dashed border-accent/50 rounded px-2 py-1 space-y-1">
            <div><span className="text-muted">{tr("Loyiha:")}</span> {project.title}</div>
            <div className="flex flex-wrap gap-1">
              {project.periods.map((p) => (
                <Btn key={p.key} title={`${p.start} … ${p.end}: ${p.note}`}
                  onClick={() => { setCollection(project.collection); setStart(p.start); setEnd(p.end); setCloud(project.maxCloud); setAppend(true); }}>
                  {p.key}: {p.start.slice(0, 7)}…{p.end.slice(0, 7)}
                </Btn>
              ))}
            </div>
          </div>
        )}
        <div className="grid grid-cols-2 gap-1.5">
          <label><span className="lbl">{tr("Boshlanish")}</span><input type="date" className="inp" value={start} max={end} onChange={(e) => setStart(e.target.value)} /></label>
          <label><span className="lbl">{tr("Tugash")}</span><input type="date" className="inp" value={end} min={start} onChange={(e) => setEnd(e.target.value)} /></label>
        </div>
        <div>
          <span className="lbl">{tr("Maksimal bulut qoplami:")}{" "}<b className="text-fg">{cloud}%</b></span>
          <input type="range" aria-label={tr("Maksimal bulut qoplami (%)")} min={0} max={100} step={1} value={cloud} onChange={(e) => setCloud(Number(e.target.value))} className="w-full" />
        </div>
        <div className="flex items-center gap-1.5 text-[11px]">
          <label className="flex items-center gap-1.5" title={tr("Yoqilsa, yangi qidiruv natijalari oldingilariga qo'shiladi (masalan, ikki davr sahnalarini bitta ro'yxatda tanlash uchun)")}>
            <input type="checkbox" checked={append} onChange={(e) => setAppend(e.target.checked)} /> {tr("Natijalarni oldingilariga qo'shish")}
          </label>
          {append && scenes.length > 0 && <button type="button" className="ml-auto text-muted hover:text-fg underline" onClick={() => { useApp.setState({ scenes: [], selectedSceneId: null }); syncFootprints(); }}>{tr("ro'yxatni tozalash")}</button>}
        </div>
        <label className="block"><span className="lbl">{tr("Natijalar soni (limit)")}</span>
          <input type="number" className="inp" min={1} max={200} value={limit} onChange={(e) => setLimit(Math.max(1, Math.min(200, Number(e.target.value) || 30)))} />
        </label>
        {aoi ? (
          <div className="text-[11px] text-muted">AOI: <b className="text-fg">{aoi.name}</b>{aoi.info ? ` · ${area(aoi.info.area_km2, unit)}` : ""}</div>
        ) : (
          <div className="text-xs text-warn border border-warn/40 rounded px-2 py-1.5 space-y-1">
            <div>{tr("Qidirish uchun avval o'rganiladigan hududni (AOI) belgilang: xaritada chizing, ma'muriy chegarani tanlang yoki fayl import qiling.")}</div>
            <Btn onClick={() => useApp.getState().set({ leftPanel: "aoi" })}>{tr("AOI Manager'ni ochish")}</Btn>
          </div>
        )}
        <ErrorText>{err}</ErrorText>
        <Btn variant="primary" className="w-full" disabled={!aoi || !collection || busy} onClick={search}>
          {busy ? <Spinner /> : <Search size={13} />} {busy ? tr("Qidirilmoqda…") : tr("Sahnalarni qidirish")}
        </Btn>
      </div>
      {meta && (
        <div className="px-2 py-1.5 border-b border-line text-[11px] space-y-0.5">
          <div><span className="text-muted">{tr("Manba:")}</span> {tx(meta.provider)} · <b>{meta.count}</b> {tr("ta sahna")}</div>
          {meta.notes.map((n, i) => <div key={i} className="text-warn">{tx(n)}</div>)}
        </div>
      )}
      <div className="flex-1 overflow-auto thin-scroll" onMouseLeave={() => syncFootprints()}>
        {!scenes.length && !busy && meta && <Empty>{tr("Sahna topilmadi.")}</Empty>}
        {scenes.map((s) => (
          <button key={s.id} type="button" onClick={() => select(s)} onMouseEnter={() => syncFootprints(s.id)}
            className={clsx("w-full flex gap-2 px-2 py-1.5 border-b border-line/60 text-left hover:bg-hover", selectedSceneId === s.id && "bg-accent/10")}>
            <div className="h-14 w-14 shrink-0 rounded border border-line bg-panel-2 overflow-hidden flex items-center justify-center">
              {s.thumbnail ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={s.thumbnail} alt="" loading="lazy" referrerPolicy="no-referrer" className="h-full w-full object-cover" />
              ) : <span className="text-[9px] text-muted">{tr("rasm yo'q")}</span>}
            </div>
            <div className="min-w-0 flex-1 text-xs space-y-0.5">
              <div className="flex items-center gap-1">
                <span className="font-semibold">{date(s.datetime)}</span>
                <span className="text-muted truncate">{s.platform ?? ""}</span>
              </div>
              <div className="flex flex-wrap gap-1">
                <Badge tone={s.cloud_cover !== null && s.cloud_cover > 30 ? "warn" : "neutral"} title={tr("Bulut qoplami")}>☁ {pct(s.cloud_cover)}</Badge>
                <Badge tone={s.aoi_coverage_pct !== null && s.aoi_coverage_pct < 99 ? "warn" : "ok"} title={tr("AOI qoplanishi")}>AOI {pct(s.aoi_coverage_pct, 0)}</Badge>
                {s.pixel_size_m && <Badge>{s.pixel_size_m} m</Badge>}
              </div>
              <div className="text-[10px] text-muted font-mono truncate" title={s.id}>{s.id}</div>
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}
