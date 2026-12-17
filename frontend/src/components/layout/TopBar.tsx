"use client";
import { tr } from "@/lib/i18n";
import clsx from "clsx";
import { Activity, Download, FilePlus2, FolderOpen, GraduationCap, Redo2, Satellite, Save, Settings, Undo2, Wrench } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useApp } from "@/lib/store";
import { newProject, saveProject } from "@/components/panels/projectActions";
import { LanguageSwitcher } from "./LanguageSwitcher";

function TopBtn({ icon, label, onClick, disabled, title, active }: { icon: React.ReactNode; label: string; onClick: () => void; disabled?: boolean; title?: string; active?: boolean }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} title={title ?? label} aria-label={title ?? label} aria-pressed={active}
      className={clsx("inline-flex items-center gap-1.5 h-7 px-2 rounded text-xs hover:bg-hover disabled:opacity-40 disabled:cursor-not-allowed", active && "bg-hover text-accent")}>
      {icon}<span className="hidden lg:inline">{label}</span>
    </button>
  );
}

export function TopBar() {
  const projectName = useApp((s) => s.projectName);
  const projectId = useApp((s) => s.projectId);
  const canUndo = useApp((s) => s.history.past.length > 0);
  const canRedo = useApp((s) => s.history.future.length > 0);
  const leftPanel = useApp((s) => s.leftPanel);
  const spectralOpen = useApp((s) => s.bottomOpen && s.bottomTab === "spectral");
  const set = useApp((s) => s.set);
  const [saving, setSaving] = useState(false);

  const toggleLeft = (p: "sources" | "toolbox" | "projects") => set({ leftPanel: leftPanel === p ? null : p });

  return (
    <header className="h-10 flex items-center gap-1 px-2 border-b border-line bg-panel shrink-0">
      <div className="flex items-center gap-1.5 pr-2 mr-1 border-r border-line h-6">
        <Satellite size={16} className="text-accent" />
        <span className="text-sm font-semibold whitespace-nowrap">{tr("Remote Sensing Lab")}</span>
      </div>
      <input
        aria-label={tr("Loyiha nomi")}
        title={tr("Loyiha nomi (tahrirlash mumkin)")}
        value={projectName}
        onChange={(e) => set({ projectName: e.target.value })}
        className="h-7 w-44 bg-transparent border border-transparent hover:border-line focus:border-accent rounded px-1.5 text-xs font-medium outline-none"
      />
      {projectId ? <span className="text-[10px] text-muted mr-1" title={tr("Loyiha id: {0}", [projectId])}>{tr("saqlangan")}</span> : <span className="text-[10px] text-warn mr-1">{tr("saqlanmagan")}</span>}
      <div className="h-6 border-l border-line mx-1" />
      <TopBtn icon={<FilePlus2 size={15} />} label={tr("Yangi")} title={tr("Yangi loyiha")} onClick={() => {
        const st = useApp.getState();
        if (st.layers.length && !window.confirm(tr("Joriy loyiha yopiladi (saqlanmagan o'zgarishlar yo'qoladi). Davom etilsinmi?"))) return;
        newProject();
      }} />
      <TopBtn icon={<FolderOpen size={15} />} label={tr("Ochish")} title={tr("Loyihani ochish")} active={leftPanel === "projects"} onClick={() => toggleLeft("projects")} />
      <TopBtn icon={<Save size={15} />} label={saving ? tr("Saqlanmoqda…") : tr("Saqlash")} title={tr("Loyihani saqlash (Ctrl+S)")} disabled={saving}
        onClick={async () => { setSaving(true); await saveProject(); setSaving(false); }} />
      <div className="h-6 border-l border-line mx-1" />
      <TopBtn icon={<Undo2 size={15} />} label={tr("Bekor")} title={tr("Qatlam o'zgarishini bekor qilish (Ctrl+Z)")} disabled={!canUndo} onClick={() => useApp.getState().undo()} />
      <TopBtn icon={<Redo2 size={15} />} label={tr("Qaytarish")} title={tr("Qaytarish (Ctrl+Y)")} disabled={!canRedo} onClick={() => useApp.getState().redo()} />
      <div className="h-6 border-l border-line mx-1" />
      <TopBtn icon={<Satellite size={15} />} label={tr("Ma'lumot manbalari")} title={tr("Sahna qidirish (Data Sources)")} active={leftPanel === "sources"} onClick={() => toggleLeft("sources")} />
      <TopBtn icon={<Wrench size={15} />} label="Processing" title={tr("Processing Toolbox")} active={leftPanel === "toolbox"} onClick={() => toggleLeft("toolbox")} />
      <TopBtn icon={<Activity size={15} />} label={tr("Spektr")} title={tr("Spektral tahlil: piksellar spektrini solishtirish (Identify yoqiladi)")} active={spectralOpen}
        onClick={() => set(spectralOpen ? { bottomOpen: false } : { bottomOpen: true, bottomTab: "spectral", mapTool: "identify" })} />
      <TopBtn icon={<Download size={15} />} label={tr("Eksport")} title={tr("Eksport (GeoTIFF / PNG / GeoJSON, loyiha)")} onClick={() => set({ dialog: "export" })} />
      <div className="flex-1" />
      <Link href="/learn" className="inline-flex items-center gap-1.5 h-7 px-2 rounded text-xs hover:bg-hover" title={tr("O'quv bo'limi")} aria-label={tr("O'rganish (o'quv bo'limi)")}>
        <GraduationCap size={15} /><span className="hidden lg:inline">{tr("O'rganish")}</span>
      </Link>
      <LanguageSwitcher />
      <TopBtn icon={<Settings size={15} />} label={tr("Sozlamalar")} onClick={() => set({ dialog: "settings" })} />
    </header>
  );
}
