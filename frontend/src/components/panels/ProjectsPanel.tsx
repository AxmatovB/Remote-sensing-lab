"use client";
import { tr } from "@/lib/i18n";
// Loyihalar: ro'yxat, ochish, o'chirish, avtomatik saqlash.
import clsx from "clsx";
import { FolderOpen, RefreshCw, Save, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Btn, IconBtn } from "@/components/ui/Button";
import { Empty, ErrorText, OfflineNotice, Spinner } from "@/components/ui/Feedback";
import { PanelHeader } from "@/components/ui/Section";
import { api, errorText, type Project } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useApp } from "@/lib/store";
import { newProject, openProject, saveProject } from "./projectActions";

export function ProjectsPanel() {
  const projectId = useApp((s) => s.projectId);
  const autosave = useApp((s) => s.settings.autosave);
  const [items, setItems] = useState<Project[]>([]);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setErr(null);
    try { setItems(await api.projects()); } catch (e) { setErr(errorText(e)); } finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load, projectId]);

  const del = async (p: Project) => {
    if (!window.confirm(tr("\"{0}\" loyihasini o'chirasizmi? (Datasetlar serverda qoladi.)", [p.name]))) return;
    try {
      await api.deleteProject(p.id);
      if (p.id === useApp.getState().projectId) newProject();
      load();
    } catch (e) { useApp.getState().toast("error", errorText(e)); }
  };

  return (
    <div className="flex flex-col h-full">
      <PanelHeader title={tr("Loyihalar (Projects)")}>
        <IconBtn title={tr("Yangilash")} onClick={load}>{loading ? <Spinner size={13} /> : <RefreshCw size={13} />}</IconBtn>
      </PanelHeader>
      <div className="p-2 space-y-2 border-b border-line">
        <OfflineNotice />
        <div className="flex gap-1.5">
          <Btn variant="primary" onClick={async () => { await saveProject(); load(); }}><Save size={13} /> {tr("Joriy loyihani saqlash")}</Btn>
        </div>
        <label className="flex items-center gap-2 text-xs">
          <input type="checkbox" checked={autosave} onChange={(e) => useApp.getState().setSettings({ autosave: e.target.checked })} />
          {tr("Avtomatik saqlash")}
        </label>
        {autosave && !projectId && <div className="text-[11px] text-muted">{tr("Avtomatik saqlash loyiha birinchi marta saqlangandan keyin ishlaydi.")}</div>}
        <ErrorText>{err}</ErrorText>
      </div>
      <div className="flex-1 overflow-auto thin-scroll">
        {!loading && !err && items.length === 0 && <Empty>{tr("Saqlangan loyiha yo'q.")}</Empty>}
        {items.map((p) => (
          <div key={p.id} className={clsx("group flex items-center gap-1 px-2 py-1.5 border-b border-line/60 hover:bg-hover", p.id === projectId && "bg-accent/10")}>
            <button type="button" className="flex-1 min-w-0 text-left" onClick={() => openProject(p.id)} title={tr("Ochish")}>
              <div className="text-xs truncate">{p.name}{p.id === projectId ? tr(" (ochiq)") : ""}</div>
              <div className="text-[11px] text-muted">{dateTime(p.updated_at ?? p.created_at)}{Array.isArray(p.state?.layers) ? tr(" · {0} qatlam", [p.state.layers.length]) : ""}</div>
            </button>
            <IconBtn title={tr("Ochish")} onClick={() => openProject(p.id)}><FolderOpen size={13} /></IconBtn>
            <IconBtn title={tr("O'chirish")} onClick={() => del(p)}><Trash2 size={13} /></IconBtn>
          </div>
        ))}
      </div>
    </div>
  );
}
