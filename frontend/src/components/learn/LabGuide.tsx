"use client";
import { tr } from "@/lib/i18n";
// Ish stantsiyasidagi laboratoriya yo'riqnomasi (xaritaning yuqori o'ng burchagida suzuvchi ixcham karta).
// 1) URL so'rovini o'qiydi: /?lab=4&step=2&tool=indices.ndvi (&panel=…&maptool=identify&dialog=export) —
//    faol lab/qadamni o'rnatadi va mavjud store amallari bilan kerakli vosita/panelni ochadi.
// 2) Faol qadamni ko'rsatadi: matn, tavsiya, "Ochish", "Bajardim", oldingi/keyingi.
// 3) Faol labdagi qadam vositasining vazifasi (job) haqiqatan "done" bo'lganda qadamni avtomatik belgilaydi.
import clsx from "clsx";
import { BookOpen, Check, ChevronLeft, ChevronRight, FlaskConical, Minus, X } from "lucide-react";
import Link from "next/link";
import { useEffect } from "react";
import { hydrateLabs, stepKey, useLabs, type LabPanel, type LabStep } from "@/lib/labs";
import { hydrateProjects, useProjects } from "@/lib/projects";
import { useApp } from "@/lib/store";
import type { Job } from "@/lib/types";
import { labByN } from "./labData";
import { DoneToggle, ProgressMini, stepActionLabel } from "./Labs";

const PANELS: LabPanel[] = ["browser", "sources", "layers", "toolbox", "aoi", "projects", "pipeline", "training"];

/** Qadam uchun ish stantsiyasidagi vosita/panelni ochadi (faqat mavjud store amallari). */
export function openStep(s: Pick<LabStep, "tool" | "panel" | "mapTool" | "dialog" | "params">) {
  const st = useApp.getState();
  if (s.tool) {
    st.set({ leftPanel: "toolbox", rightPanel: { kind: "tool", toolId: s.tool } });
    // tavsiya etilgan parametrlar (foydalanuvchi o'zgartira oladi); ToolForm store.toolPreset ni o'qiydi
    if (s.params && Object.keys(s.params).length) st.set({ toolPreset: { toolId: s.tool, values: s.params, nonce: Date.now() } });
  }
  else if (s.panel && PANELS.includes(s.panel)) st.set({ leftPanel: s.panel });
  if (s.mapTool === "identify") st.set({ mapTool: "identify" });
  if (s.dialog === "export") st.set({ dialog: "export" });
}

function readQuery() {
  const q = new URLSearchParams(window.location.search);
  const lab = Number(q.get("lab"));
  if (!q.has("lab") || !Number.isInteger(lab) || !labByN(lab)) return null;
  const L = labByN(lab)!;
  const stepN = Number(q.get("step") || 1);
  const step = Number.isInteger(stepN) ? Math.min(Math.max(stepN - 1, 0), L.steps.length - 1) : 0;
  const tool = q.get("tool");
  const panel = q.get("panel") as LabPanel | null;
  const maptool = q.get("maptool");
  const dialog = q.get("dialog");
  return {
    lab, step,
    target: {
      tool: tool && /^[a-z_]+\.[a-z0-9_]+$/.test(tool) ? tool : undefined,
      panel: panel && PANELS.includes(panel) ? panel : undefined,
      mapTool: maptool === "identify" ? "identify" as const : undefined,
      dialog: dialog === "export" ? "export" as const : undefined,
    },
  };
}

const RECENT_MS = 10 * 60 * 1000;

/** Faol labdagi vositaga mos, muvaffaqiyatli tugagan job'larni kuzatadi. */
function useAutoMark() {
  useEffect(() => {
    const prev = new Map<string, Job["status"]>(useApp.getState().jobs.map((j) => [j.id, j.status]));
    const unsub = useApp.subscribe((s, p) => {
      if (s.jobs === p.jobs) return;
      for (const j of s.jobs) {
        const before = prev.get(j.id);
        prev.set(j.id, j.status);
        if (j.status !== "done" || before === "done") continue;
        if (before === undefined) {
          // ilgari ko'rilmagan, darhol "done" (masalan keshdan) — faqat yangi yaratilgan bo'lsa
          const t = Date.parse(j.created_at);
          if (!Number.isFinite(t) || Date.now() - t > RECENT_MS) continue;
        }
        const { active, done, setDone } = useLabs.getState();
        const lab = active ? labByN(active.lab) : undefined;
        if (!lab || !active) continue;
        const cur = lab.steps[active.step];
        const target = cur?.tool === j.tool_id && !done[stepKey(lab.n, cur.id)]
          ? cur : lab.steps.find((x) => x.tool === j.tool_id && !done[stepKey(lab.n, x.id)]);
        if (!target) continue;
        setDone(lab.n, target.id, true);
        // joriy qadam bajarilsa yo'riqnoma keyingi qadamga o'tadi (vosita avtomatik ochilmaydi)
        if (target === cur && active.step < lab.steps.length - 1) useLabs.setState({ active: { lab: lab.n, step: active.step + 1 } });
        useApp.getState().toast("success", tr("Lab {0}: \"{1}\" qadami bajarildi (vazifa muvaffaqiyatli tugadi).", [lab.n, target.title]));
      }
    });
    return unsub;
  }, []);
}

export function LabGuide() {
  const active = useLabs((s) => s.active);
  const collapsed = useLabs((s) => s.collapsed);
  const done = useLabs((s) => s.done);

  useEffect(() => {
    let alive = true;
    hydrateLabs().then(() => {
      if (!alive) return;
      const q = readQuery();
      if (!q) return;
      useLabs.getState().setActive({ lab: q.lab, step: q.step });
      void hydrateProjects().then(() => useProjects.getState().setActive(null));   // bir vaqtda bitta yo'riqnoma
      const L = labByN(q.lab)!;
      const s = L.steps[q.step];
      // URL dagi nishon qadamnikiga mos bo'lsa uni ochamiz; aks holda qadamning o'z nishoni
      const t = q.target;
      openStep(t.tool || t.panel || t.mapTool || t.dialog ? { ...t, params: t.tool && t.tool === s.tool ? s.params : undefined } : s);
      // URL ni tozalaymiz (qayta yuklashda qayta ochilmasin)
      window.history.replaceState(null, "", window.location.pathname);
    });
    return () => { alive = false; };
  }, []);

  useAutoMark();

  const lab = active ? labByN(active.lab) : undefined;
  if (!active || !lab) return null;
  const idx = Math.min(active.step, lab.steps.length - 1);
  const s = lab.steps[idx];
  const nDone = lab.steps.filter((x) => done[stepKey(lab.n, x.id)]).length;
  const go = (i: number) => useLabs.getState().setActive({ lab: lab.n, step: i });
  const close = () => useLabs.getState().setActive(null);

  if (collapsed) {
    return (
      <button type="button" onClick={() => useLabs.getState().setCollapsed(false)}
        className="absolute top-2 right-2 z-10 inline-flex items-center gap-1.5 h-7 px-2 rounded border border-line bg-panel/95 shadow text-xs hover:bg-hover"
        title={tr("Laboratoriya yo'riqnomasini ochish")}>
        <FlaskConical size={13} className="text-accent" /> Lab {lab.n} · {idx + 1}/{lab.steps.length}
        <ProgressMini n={nDone} total={lab.steps.length} />
      </button>
    );
  }

  const action = stepActionLabel(s);
  const isDone = !!done[stepKey(lab.n, s.id)];
  return (
    <section aria-label={tr("Laboratoriya yo'riqnomasi")}
      className="absolute top-2 right-2 z-10 w-[300px] max-h-[calc(100%-1rem)] flex flex-col rounded border border-line bg-panel/95 shadow-lg text-xs">
      <header className="flex items-center gap-1.5 px-2 h-8 border-b border-line shrink-0">
        <FlaskConical size={13} className="text-accent shrink-0" />
        <span className="font-semibold truncate flex-1" title={lab.title}>Lab {lab.n}. {lab.title}</span>
        <button type="button" title={tr("Yig'ish")} aria-label={tr("Yig'ish")} onClick={() => useLabs.getState().setCollapsed(true)} className="h-6 w-6 inline-flex items-center justify-center rounded text-muted hover:text-fg hover:bg-hover"><Minus size={13} /></button>
        <button type="button" title={tr("Labni yopish (progress saqlanadi)")} aria-label={tr("Labni yopish")} onClick={close} className="h-6 w-6 inline-flex items-center justify-center rounded text-muted hover:text-fg hover:bg-hover"><X size={13} /></button>
      </header>
      <div className="flex items-center gap-1 px-2 py-1.5 border-b border-line shrink-0" role="tablist" aria-label={tr("Qadamlar")}>
        {lab.steps.map((x, i) => {
          const d = !!done[stepKey(lab.n, x.id)];
          return (
            <button key={x.id} type="button" role="tab" aria-selected={i === idx} title={`${i + 1}. ${x.title}${d ? ` (${tr("bajarilgan")})` : ""}`} onClick={() => go(i)}
              className={clsx("h-5 min-w-5 px-1 rounded text-[10px] tabular-nums border inline-flex items-center justify-center",
                i === idx ? "border-accent text-accent" : "border-line text-muted hover:text-fg",
                d && "bg-ok/15 border-ok/50 text-ok")}>
              {d ? <Check size={10} strokeWidth={3} /> : i + 1}
            </button>
          );
        })}
        <span className="flex-1" />
        <ProgressMini n={nDone} total={lab.steps.length} />
      </div>
      <div className="p-2 space-y-1.5 overflow-auto thin-scroll">
        <div className="flex items-start gap-2">
          <DoneToggle lab={lab.n} stepId={s.id} />
          <div className="min-w-0">
            <div className={clsx("font-semibold", isDone && "text-muted line-through decoration-1")}>{idx + 1}. {s.title}</div>
            {s.tool && <div className="font-mono text-[10.5px] text-muted">{s.tool}</div>}
          </div>
        </div>
        <p className="leading-relaxed">{s.text}</p>
        {s.hint && <p className="text-muted leading-relaxed"><span className="font-medium">{tr("Tavsiya:")}</span> {s.hint}</p>}
        {s.tool && !isDone && <p className="text-[11px] text-muted">{tr("Vazifa muvaffaqiyatli tugasa, qadam avtomatik belgilanadi.")}</p>}
      </div>
      <footer className="flex items-center gap-1 px-2 py-1.5 border-t border-line shrink-0">
        <button type="button" disabled={idx === 0} onClick={() => go(idx - 1)} title={tr("Oldingi qadam")} aria-label={tr("Oldingi qadam")}
          className="h-7 w-7 inline-flex items-center justify-center rounded border border-line hover:bg-hover disabled:opacity-40"><ChevronLeft size={14} /></button>
        {action && (
          <button type="button" onClick={() => openStep(s)} className="h-7 px-2 rounded border border-line bg-panel-2 hover:bg-hover font-medium">{action}</button>
        )}
        {!isDone ? (
          <button type="button" onClick={() => { useLabs.getState().setDone(lab.n, s.id, true); if (idx < lab.steps.length - 1) go(idx + 1); }}
            className="h-7 px-2 rounded bg-accent text-accent-fg font-medium hover:opacity-90">{tr("Bajardim")}</button>
        ) : null}
        <span className="flex-1" />
        <Link href={`/learn#lab-${lab.n}`} title={tr("Nazariya, savollar va barcha qadamlar")} className="h-7 px-1.5 inline-flex items-center gap-1 rounded text-muted hover:text-fg hover:bg-hover"><BookOpen size={13} />{" "}{tr("Savollar")}</Link>
        <button type="button" disabled={idx >= lab.steps.length - 1} onClick={() => go(idx + 1)} title={tr("Keyingi qadam")} aria-label={tr("Keyingi qadam")}
          className="h-7 w-7 inline-flex items-center justify-center rounded border border-line hover:bg-hover disabled:opacity-40"><ChevronRight size={14} /></button>
      </footer>
    </section>
  );
}

/** Algoritm panelida: agar bu vosita faol lab qadamiga tegishli bo'lsa, qadam tavsiyasini ko'rsatadi. */
export function LabToolHint({ toolId }: { toolId: string }) {
  const active = useLabs((s) => s.active);
  const lab = active ? labByN(active.lab) : undefined;
  if (!lab || !active) return null;
  const cur = lab.steps[active.step];
  const s = cur?.tool === toolId ? cur : undefined;
  if (!s) return null;
  return (
    <div className="border border-dashed border-accent/50 rounded px-2 py-1.5 text-xs bg-accent/5 space-y-0.5">
      <div className="flex items-center gap-1 font-semibold"><FlaskConical size={12} className="text-accent" /> Lab {lab.n}, {active.step + 1}{tr("-qadam:")}{" "}{s.title}</div>
      {s.hint ? <div><span className="text-muted">{tr("Tavsiya:")}</span> {s.hint}</div> : <div className="text-muted">{s.text}</div>}
    </div>
  );
}
