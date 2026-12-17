"use client";
import { tr } from "@/lib/i18n";
// Laboratoriya ishlari: har bir lab — maqsad, nazariya havolalari, real vositalar bilan tartiblangan qadamlar
// (har qadam ish stantsiyasini shu vosita tanlangan holda ochadi), nazorat savollari va progress (localStorage).
// Tayyor natija ko'rsatilmaydi; "Misol" bloklari faqat hujjatlashtirilgan real sinov natijalari va aniq belgilangan.
import clsx from "clsx";
import { Check, ChevronDown, ChevronRight, ExternalLink, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { hydrateLabs, labHref, labProgress, stepKey, useLabs, type Lab, type LabStep } from "@/lib/labs";
import { LABS } from "./labData";

export function stepActionLabel(s: LabStep): string | null {
  if (s.tool) return tr("Vositani ochish");
  if (s.panel) return tr("Panelni ochish");
  if (s.mapTool) return tr("Identify'ni yoqish");
  if (s.dialog) return tr("Eksport oynasi");
  return null;
}

export function ProgressMini({ n, total }: { n: number; total: number }) {
  const pct = total ? Math.round((100 * n) / total) : 0;
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] text-muted tabular-nums" title={tr("{0} / {1} qadam bajarildi", [n, total])}>
      <span className="h-1.5 w-14 rounded bg-panel-2 border border-line overflow-hidden inline-block">
        <span className={clsx("block h-full", n === total && total ? "bg-ok" : "bg-accent")} style={{ width: `${pct}%` }} />
      </span>
      {n}/{total}
    </span>
  );
}

/** "Bajardim" belgisi (katakcha ko'rinishida). */
export function DoneToggle({ lab, stepId, size = 16 }: { lab: number; stepId: string; size?: number }) {
  const isDone = useLabs((st) => !!st.done[stepKey(lab, stepId)]);
  return (
    <button type="button" title={isDone ? tr("Bajarilmagan deb belgilash") : "Bajardim"} aria-label={isDone ? tr("Bajarilmagan deb belgilash") : "Bajardim"} aria-pressed={isDone}
      onClick={() => useLabs.getState().setDone(lab, stepId, !isDone)}
      style={{ width: size, height: size }}
      className={clsx("mt-0.5 shrink-0 rounded border inline-flex items-center justify-center",
        isDone ? "bg-ok border-ok text-white" : "border-line hover:border-accent")}>
      {isDone && <Check size={size - 5} strokeWidth={3} />}
    </button>
  );
}

function StepRow({ lab, s, i }: { lab: Lab; s: LabStep; i: number }) {
  const isDone = useLabs((st) => !!st.done[stepKey(lab.n, s.id)]);
  const action = stepActionLabel(s);
  return (
    <li className={clsx("border border-line rounded px-2 py-1.5 flex gap-2", isDone && "bg-ok/5 border-ok/40")}>
      <DoneToggle lab={lab.n} stepId={s.id} />
      <div className="flex-1 min-w-0 space-y-0.5">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-muted">{i + 1}.</span>
          <span className={clsx("font-semibold", isDone && "text-muted line-through decoration-1")}>{s.title}</span>
          {s.tool && <span className="font-mono text-[10.5px] px-1 rounded border border-line text-muted">{s.tool}</span>}
        </div>
        <p className="leading-relaxed">{s.text}</p>
        {s.hint && <p className="text-muted"><span className="font-medium">{tr("Tavsiya:")}</span> {s.hint}</p>}
      </div>
      {action && (
        <Link href={labHref(lab, i)} className="self-start shrink-0 inline-flex items-center gap-1 h-6 px-2 rounded border border-line bg-panel-2 hover:bg-hover text-[11px]" title={tr("Ish stantsiyasini shu qadam bilan ochish")}>
          {action} <ExternalLink size={11} />
        </Link>
      )}
    </li>
  );
}

function LabCard({ lab, open, onToggle }: { lab: Lab; open: boolean; onToggle: () => void }) {
  const done = useLabs((s) => s.done);
  const { n, total } = labProgress(lab, done);
  const nextIdx = Math.max(0, lab.steps.findIndex((s) => !done[stepKey(lab.n, s.id)]));
  return (
    <article id={`lab-${lab.n}`} className="border border-line rounded bg-panel scroll-mt-14">
      <button type="button" onClick={onToggle} aria-expanded={open}
        className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-hover rounded">
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        <span className="text-muted text-xs w-11 shrink-0">Lab {lab.n}</span>
        <span className="text-sm font-semibold flex-1 min-w-0">{lab.title}</span>
        {n === total && total > 0 && <Check size={14} className="text-ok" />}
        <ProgressMini n={n} total={total} />
      </button>
      {open && (
        <div className="px-3 pb-3 space-y-3 text-xs">
          <div className="space-y-1">
            <div><span className="text-muted">{tr("Maqsad:")}</span> {lab.goal}</div>
            {lab.needs && <div><span className="text-muted">{tr("Kerak:")}</span> {lab.needs}</div>}
            <div className="flex flex-wrap items-center gap-1">
              <span className="text-muted">{tr("Nazariya:")}</span>
              {lab.theory.map((t) => <a key={t.id} href={`#${t.id}`} className="px-1.5 h-5 inline-flex items-center rounded border border-line hover:border-accent hover:text-accent">{t.label}</a>)}
            </div>
          </div>

          <ol className="space-y-1.5">
            {lab.steps.map((s, i) => <StepRow key={s.id} lab={lab} s={s} i={i} />)}
          </ol>

          {lab.example && (
            <div className="border border-dashed border-line rounded px-2 py-1.5 bg-panel-2 leading-relaxed">{lab.example}</div>
          )}

          <div className="space-y-1">
            <div className="font-semibold text-[11px] uppercase tracking-wide text-muted">{tr("Tushunishni tekshirish")}</div>
            {lab.questions.map((q, i) => (
              <details key={i} className="border border-line rounded">
                <summary className="cursor-pointer px-2 py-1.5 hover:bg-hover rounded"><span className="text-muted mr-1">{i + 1}.</span>{q.q}</summary>
                <div className="px-2 pb-2 pt-0.5 leading-relaxed"><span className="text-muted">{tr("Javob:")}{" "}</span>{q.a}</div>
              </details>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-line">
            <Link href={labHref(lab, nextIdx)}
              className="inline-flex items-center gap-1 h-7 px-2.5 rounded bg-accent text-accent-fg font-medium hover:opacity-90">
              {n === 0 ? tr("Labni boshlash") : n === total ? tr("Ish stantsiyasida ochish") : tr("Davom ettirish ({0}-qadam)", [nextIdx + 1])} <ExternalLink size={12} />
            </Link>
            {n > 0 && (
              <button type="button" className="inline-flex items-center gap-1 h-7 px-2 rounded text-muted hover:text-fg hover:bg-hover"
                onClick={() => { if (window.confirm(tr("Lab {0} progressi tozalansinmi?", [lab.n]))) useLabs.getState().resetLab(lab.n); }}>
                <RotateCcw size={12} /> {tr("Progressni tozalash")}
              </button>
            )}
          </div>
        </div>
      )}
    </article>
  );
}

export function Labs() {
  const done = useLabs((s) => s.done);
  const [open, setOpen] = useState<Record<number, boolean>>({});

  useEffect(() => {
    hydrateLabs();
    const fromHash = () => {
      const m = /^#lab-(\d+)$/.exec(window.location.hash);
      if (m) setOpen((o) => ({ ...o, [Number(m[1])]: true }));
    };
    fromHash();
    window.addEventListener("hashchange", fromHash);
    return () => window.removeEventListener("hashchange", fromHash);
  }, []);

  const totalSteps = LABS.reduce((a, l) => a + l.steps.length, 0);
  const doneSteps = LABS.reduce((a, l) => a + labProgress(l, done).n, 0);
  const doneLabs = LABS.filter((l) => { const p = labProgress(l, done); return p.n === p.total; }).length;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3 text-xs border border-line rounded bg-panel px-3 py-2">
        <span className="font-semibold">{tr("Umumiy progress")}</span>
        <ProgressMini n={doneSteps} total={totalSteps} />
        <span className="text-muted">{doneLabs} / {LABS.length} {tr("lab yakunlangan")}</span>
        <span className="text-muted flex-1 min-w-48">{tr("Qadam \"Bajardim\" katakchasi bilan yoki ish stantsiyasida shu qadam vositasining vazifasi muvaffaqiyatli tugaganda belgilanadi. Progress shu brauzerda saqlanadi.")}</span>
      </div>
      {LABS.map((l) => <LabCard key={l.n} lab={l} open={!!open[l.n]} onToggle={() => setOpen((o) => ({ ...o, [l.n]: !o[l.n] }))} />)}
    </div>
  );
}
