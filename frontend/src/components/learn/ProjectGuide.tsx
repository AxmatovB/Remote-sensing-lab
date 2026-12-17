"use client";
import { tr } from "@/lib/i18n";
// Ish stantsiyasidagi "Real loyiha" yo'riqnomasi (LabGuide uslubida suzuvchi karta).
// /?project=<id> havolasi: AOI (taxminiy to'rtburchak) o'rnatiladi, Ma'lumot manbalari paneli A davr filtrlari bilan ochiladi.
// Keyin foydalanuvchi A va B davr sahnalarini o'zi tanlaydi va pipeline shablonini ochadi — natijani o'zi ishga tushiradi.
import clsx from "clsx";
import { BookOpen, Check, ChevronLeft, ChevronRight, Globe2, Minus, X } from "lucide-react";
import Link from "next/link";
import { useEffect } from "react";
import { commitAoi } from "@/components/map/aoiActions";
import { useMapUi } from "@/components/map/mapState";
import { bboxToPolygon } from "@/lib/geo/bounds";
import { useLabs } from "@/lib/labs";
import { hydrateProjects, useProjects, type PeriodKey } from "@/lib/projects";
import { useApp } from "@/lib/store";
import { projectById, type RealProject } from "./projectData";

/** Loyiha AOI'sini o'rnatadi (xarita tayyor bo'lgach — zoom so'rovi yo'qolmasligi uchun). */
function applyAoi(p: RealProject) {
  const go = () => commitAoi(bboxToPolygon(p.bbox), "coordinates", p.aoiName);
  if (useMapUi.getState().mapReady) { go(); return; }
  const unsub = useMapUi.subscribe((s) => { if (s.mapReady) { unsub(); go(); } });
}

function searchPeriod(p: RealProject, k: PeriodKey) {
  const per = p.periods.find((x) => x.key === k)!;
  useProjects.getState().setSearchPreset({ collection: p.collection, start: per.start, end: per.end, maxCloud: p.maxCloud, append: true });
  useApp.getState().set({ leftPanel: "sources" });
}

function openTemplate(p: RealProject) {
  useApp.getState().set({ pipelineEditor: { open: true, pipelineId: null, template: `project:${p.id}`, nonce: Date.now() } });
}

const STEPS = ["AOI", "A davr sahnasi", "B davr sahnasi", "Pipeline", "Natijalar"] as const;

function PeriodStep({ p, k }: { p: RealProject; k: PeriodKey }) {
  const per = p.periods.find((x) => x.key === k)!;
  const chosen = useProjects((s) => s.scenes[k]);
  const other = useProjects((s) => s.scenes[k === "A" ? "B" : "A"]);
  const selectedId = useApp((s) => s.selectedSceneId);
  const selected = useApp((s) => s.scenes.find((x) => x.id === s.selectedSceneId));
  const chosenScene = useApp((s) => s.scenes.find((x) => x.id === chosen));
  const sameAsOther = !!selectedId && selectedId === other;
  return (
    <div className="space-y-1.5">
      <p><b>{per.label}</b> ({per.start} … {per.end}{tr(", bulut ≤")}{" "}{p.maxCloud}%). {per.note}</p>
      <button type="button" onClick={() => searchPeriod(p, k)} className="h-7 px-2 rounded border border-line bg-panel-2 hover:bg-hover font-medium">{tr("Qidiruvni shu davrga sozlash")}</button>
      <p className="text-muted">{tr("Panelda \"Sahnalarni qidirish\"ni bosing, natijalarni bulut % va AOI qoplanishi bo'yicha solishtirib, bittasini tanlang.")}</p>
      <div className="border border-line rounded px-2 py-1 space-y-1">
        <div className="text-[11px]"><span className="text-muted">{tr("Xaritada tanlangan:")}</span> {selected ? `${selected.datetime.slice(0, 10)} · ${selected.platform ?? ""}` : selectedId ?? "—"}</div>
        {selected?.aoi_coverage_pct != null && selected.aoi_coverage_pct < 99 && <div className="text-[11px] text-warn">{tr("AOI qoplanishi")}{" "}{selected.aoi_coverage_pct.toFixed(0)}{tr("% — to'liq emas.")}</div>}
        {sameAsOther && <div className="text-[11px] text-warn">{tr("Bu sahna")}{" "}{k === "A" ? "B" : "A"} {tr("davr uchun belgilangan.")}</div>}
        <button type="button" disabled={!selectedId || sameAsOther || selectedId === chosen}
          onClick={() => selectedId && useProjects.getState().setScene(k, selectedId)}
          className="h-6 px-2 rounded bg-accent text-accent-fg font-medium hover:opacity-90 disabled:opacity-40 disabled:cursor-not-allowed">{k} {tr("davr sahnasi sifatida belgilash")}</button>
        <div className="text-[11px]"><span className="text-muted">{k} {tr("davr sahnasi:")}</span> {chosen ? <span className="font-mono break-all">{chosenScene ? `${chosenScene.datetime.slice(0, 10)} · ` : ""}{chosen}</span> : "belgilanmagan"}</div>
      </div>
    </div>
  );
}

export function ProjectGuide() {
  const activeId = useProjects((s) => s.active);
  const step = useProjects((s) => s.step);
  const collapsed = useProjects((s) => s.collapsed);
  const scenes = useProjects((s) => s.scenes);
  const aoiName = useApp((s) => s.aoi?.name);
  const labActive = useLabs((s) => !!s.active);

  useEffect(() => {
    let alive = true;
    hydrateProjects().then(() => {
      if (!alive) return;
      const id = new URLSearchParams(window.location.search).get("project");
      const p = projectById(id);
      if (!p) return;
      useProjects.getState().setActive(p.id);
      useLabs.getState().setActive(null);      // bir vaqtda bitta yo'riqnoma
      applyAoi(p);
      searchPeriod(p, "A");
      window.history.replaceState(null, "", window.location.pathname);
    });
    return () => { alive = false; };
  }, []);

  const p = projectById(activeId);
  if (!p) return null;
  const idx = Math.min(step, STEPS.length - 1);
  const go = (i: number) => useProjects.getState().setStep(i);
  const ok = [aoiName === p.aoiName, !!scenes.A, !!scenes.B, false, false];

  if (collapsed || labActive) {
    return (
      <button type="button" onClick={() => useProjects.getState().setCollapsed(false)}
        className={clsx("absolute right-2 z-10 inline-flex items-center gap-1.5 h-7 px-2 rounded border border-line bg-panel/95 shadow text-xs hover:bg-hover", labActive ? "top-11" : "top-2")}
        title={tr("Real loyiha yo'riqnomasini ochish")} aria-label={tr("Real loyiha yo'riqnomasini ochish")}>
        <Globe2 size={13} className="text-accent" /> {tr("Loyiha ·")}{" "}{idx + 1}/{STEPS.length}
      </button>
    );
  }

  return (
    <section aria-label={tr("Real loyiha yo'riqnomasi")}
      className="absolute top-2 right-2 z-10 w-[310px] max-h-[calc(100%-1rem)] flex flex-col rounded border border-line bg-panel/95 shadow-lg text-xs">
      <header className="flex items-center gap-1.5 px-2 h-8 border-b border-line shrink-0">
        <Globe2 size={13} className="text-accent shrink-0" />
        <span className="font-semibold truncate flex-1" title={p.title}>{p.title}</span>
        <button type="button" title={tr("Yig'ish")} aria-label={tr("Yig'ish")} onClick={() => useProjects.getState().setCollapsed(true)} className="h-6 w-6 inline-flex items-center justify-center rounded text-muted hover:text-fg hover:bg-hover"><Minus size={13} /></button>
        <button type="button" title={tr("Loyiha yo'riqnomasini yopish")} aria-label={tr("Loyiha yo'riqnomasini yopish")} onClick={() => useProjects.getState().setActive(null)} className="h-6 w-6 inline-flex items-center justify-center rounded text-muted hover:text-fg hover:bg-hover"><X size={13} /></button>
      </header>
      <div className="flex items-center gap-1 px-2 py-1.5 border-b border-line shrink-0" role="tablist" aria-label={tr("Qadamlar")}>
        {STEPS.map((t, i) => (
          <button key={t} type="button" role="tab" aria-selected={i === idx} title={`${i + 1}. ${tr(t)}${ok[i] ? ` (${tr("bajarilgan")})` : ""}`} onClick={() => go(i)}
            className={clsx("h-5 min-w-5 px-1 rounded text-[10px] tabular-nums border inline-flex items-center justify-center",
              i === idx ? "border-accent text-accent" : "border-line text-muted hover:text-fg", ok[i] && "bg-ok/15 border-ok/50 text-ok")}>
            {ok[i] ? <Check size={10} strokeWidth={3} /> : i + 1}
          </button>
        ))}
      </div>
      <div className="p-2 space-y-1.5 overflow-auto thin-scroll leading-relaxed">
        <div className="font-semibold">{idx + 1}. {tr(STEPS[idx])}</div>
        {idx === 0 && (
          <>
            <p>{p.aoiNote}</p>
            <p className="text-muted">{tr("Hudud: [")}{p.bbox.join(", ")}{tr("] (minLon, minLat, maxLon, maxLat), EPSG:4326.")}</p>
            <button type="button" onClick={() => applyAoi(p)} className="h-7 px-2 rounded border border-line bg-panel-2 hover:bg-hover font-medium">{tr("AOI ni qayta o'rnatish")}</button>
            {aoiName && aoiName !== p.aoiName && <p className="text-warn">{tr("Joriy AOI boshqa: \"")}{aoiName}&quot;.</p>}
          </>
        )}
        {idx === 1 && <PeriodStep p={p} k="A" />}
        {idx === 2 && <PeriodStep p={p} k="B" />}
        {idx === 3 && (
          <>
            <p>{tr("Shablon: ikkala davr uchun")}{" "}<span className="font-mono">{tr("data.acquire → raster.cloudmask → indices.")}{p.index} {tr("→ classify.threshold → stats.class_area")}</span>{tr(", o'rtada")}{" "}<span className="font-mono">change.index_difference</span>{" "}{tr("va")}{" "}<span className="font-mono">change.landcover</span>{tr(". Yuklash ruxsati:")}{" "}{p.resolution} m.</p>
            <p className="text-muted">{tr("Chegaralar:")}{" "}{p.threshold.note}</p>
            {(!scenes.A || !scenes.B) && <p className="text-warn">{tr("A va B sahnalarini avval belgilang — aks holda acquire tugunlarida sahnani qo'lda tanlashingiz kerak bo'ladi.")}</p>}
            <button type="button" onClick={() => openTemplate(p)} className="h-7 px-2 rounded bg-accent text-accent-fg font-medium hover:opacity-90">{tr("Pipeline shablonini ochish")}</button>
            <p className="text-muted">{tr("Muharrirda \"Tekshirish\", so'ng \"Ishga tushirish\" ni bosing. Hech narsa avtomatik ishga tushmaydi.")}</p>
          </>
        )}
        {idx === 4 && (
          <>
            <p>{tr("Har bir qadam tugagach, Vazifalar panelidagi \"Hisobot\" tugmasi bilan natijani oching:")}{" "}<span className="font-mono">stats.class_area</span> {tr("— sinflar maydoni (km², %),")}{" "}<span className="font-mono">change.landcover</span> {tr("— o'tish matritsasi,")}{" "}<span className="font-mono">change.index_difference</span> {tr("— Δ statistikasi.")}</p>
            <p className="text-muted">{tr("Hisobot jadvallarini CSV, butun hisobotni JSON sifatida yuklab olish mumkin.")}</p>
            <button type="button" onClick={() => useApp.getState().set({ bottomOpen: true, bottomTab: "active" })} className="h-7 px-2 rounded border border-line bg-panel-2 hover:bg-hover font-medium">{tr("Vazifalar panelini ochish")}</button>
            <ul className="list-disc pl-4 text-muted space-y-0.5">{p.cautions.map((c) => <li key={c}>{c}</li>)}</ul>
          </>
        )}
      </div>
      <footer className="flex items-center gap-1 px-2 py-1.5 border-t border-line shrink-0">
        <button type="button" disabled={idx === 0} onClick={() => go(idx - 1)} title={tr("Oldingi qadam")} aria-label={tr("Oldingi qadam")}
          className="h-7 w-7 inline-flex items-center justify-center rounded border border-line hover:bg-hover disabled:opacity-40"><ChevronLeft size={14} /></button>
        <span className="flex-1" />
        <Link href={`/learn#loyiha-${p.id}`} title={tr("Loyiha tavsifi va savollar")} className="h-7 px-1.5 inline-flex items-center gap-1 rounded text-muted hover:text-fg hover:bg-hover"><BookOpen size={13} />{" "}{tr("Tavsif")}</Link>
        <button type="button" disabled={idx >= STEPS.length - 1} onClick={() => go(idx + 1)} title={tr("Keyingi qadam")} aria-label={tr("Keyingi qadam")}
          className="h-7 w-7 inline-flex items-center justify-center rounded border border-line hover:bg-hover disabled:opacity-40"><ChevronRight size={14} /></button>
      </footer>
    </section>
  );
}

export default ProjectGuide;
