"use client";
import { tr } from "@/lib/i18n";
// Chap panel: saqlangan pipeline'lar ro'yxati va muharrirni ochish.
import { FolderOpen, GitBranch, RefreshCw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Btn, IconBtn } from "@/components/ui/Button";
import { Empty, ErrorText, OfflineNotice, Spinner } from "@/components/ui/Feedback";
import { PanelHeader } from "@/components/ui/Section";
import { api, errorText, type Pipeline } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useApp } from "@/lib/store";

const open = (pipelineId: string | null, template: string | null) =>
  useApp.getState().set({ pipelineEditor: { open: true, pipelineId, template, nonce: Date.now() } });

export function PipelinePanel() {
  const editorOpen = useApp((s) => s.pipelineEditor.open);
  const [items, setItems] = useState<Pipeline[]>([]);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setErr(null);
    try { setItems(await api.pipelines()); } catch (e) { setErr(errorText(e)); } finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load, editorOpen]);

  const del = async (p: Pipeline) => {
    if (!window.confirm(tr("\"{0}\" pipeline'ini o'chirasizmi?", [p.name]))) return;
    try { await api.deletePipeline(p.id); load(); } catch (e) { useApp.getState().toast("error", errorText(e)); }
  };

  return (
    <div className="flex flex-col h-full">
      <PanelHeader title={tr("Pipeline (ish oqimi)")}>
        <IconBtn title={tr("Yangilash")} onClick={load}>{loading ? <Spinner size={13} /> : <RefreshCw size={13} />}</IconBtn>
      </PanelHeader>
      <div className="p-2 space-y-1.5 border-b border-line">
        <OfflineNotice />
        <p className="text-[11px] text-muted">{tr("Algoritmlarni zanjir qilib ulang: har bir qadam oldingi qadam natijasini kirish sifatida oladi.")}</p>
        <Btn variant="primary" className="w-full" onClick={() => open(null, null)}><GitBranch size={13} /> {tr("Yangi pipeline")}</Btn>
        <Btn className="w-full" onClick={() => open(null, "starter")}>{tr("Shablon: Sentinel-2 → NDVI → K-Means")}</Btn>
        <ErrorText>{err}</ErrorText>
      </div>
      <div className="flex-1 overflow-auto thin-scroll">
        {!loading && !err && items.length === 0 && <Empty>{tr("Saqlangan pipeline yo'q.")}</Empty>}
        {items.map((p) => (
          <div key={p.id} className="flex items-center gap-1 px-2 py-1.5 border-b border-line/60 hover:bg-hover">
            <button type="button" className="flex-1 min-w-0 text-left" onClick={() => open(p.id, null)}>
              <div className="text-xs truncate">{p.name}</div>
              <div className="text-[11px] text-muted">{p.graph?.nodes?.length ?? 0} {tr("qadam ·")}{" "}{dateTime(p.updated_at ?? p.created_at)}</div>
            </button>
            <IconBtn title={tr("Muharrirda ochish")} onClick={() => open(p.id, null)}><FolderOpen size={13} /></IconBtn>
            <IconBtn title={tr("O'chirish")} onClick={() => del(p)}><Trash2 size={13} /></IconBtn>
          </div>
        ))}
      </div>
    </div>
  );
}
