"use client";
import { tr } from "@/lib/i18n";
// Browser: serverdagi datasetlar (raster/vektor). Qidirish, xaritaga qo'shish, o'chirish.
import { Hexagon, Image as ImageIcon, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ProvenanceBadge } from "@/components/ui/Badge";
import { Btn, IconBtn } from "@/components/ui/Button";
import { Empty, ErrorText, OfflineNotice, Spinner } from "@/components/ui/Feedback";
import { PanelHeader } from "@/components/ui/Section";
import { api, errorText } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useApp } from "@/lib/store";
import type { Dataset } from "@/lib/types";
import { addDatasetToMap, layerIdFor } from "@/components/jobs/actions";
import { useDebounced } from "@/components/ui/useDebounced";

const PAGE = 30;

export function BrowserPanel() {
  const projectId = useApp((s) => s.projectId);
  // faqat dataset id'lari kerak: qatlam uslubi/shaffofligi o'zgarganda ro'yxat qayta chizilmaydi
  const onMapKey = useApp((s) => s.layers.map((l) => l.id).join("|"));
  const [items, setItems] = useState<Dataset[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [kind, setKind] = useState("");
  const [scope, setScope] = useState<"project" | "all">("all");
  const [q, setQ] = useState("");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const r = await api.datasets({ project_id: scope === "project" ? projectId : undefined, kind: kind || undefined, limit: PAGE, offset });
      setItems(r.items);
      setTotal(r.total);
      r.items.forEach((d) => useApp.getState().upsertDataset(d));
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setLoading(false);
    }
  }, [scope, projectId, kind, offset]);

  useEffect(() => { load(); }, [load]);

  const del = async (d: Dataset) => {
    if (!window.confirm(tr("\"{0}\" datasetini serverdan o'chirasizmi? Fayl ham o'chiriladi, buni qaytarib bo'lmaydi.", [d.name]))) return;
    try {
      await api.deleteDataset(d.id);
      const st = useApp.getState();
      if (st.layers.some((l) => l.id === layerIdFor(d.id))) st.removeLayer(layerIdFor(d.id));
      useApp.setState((s) => ({ datasets: s.datasets.filter((x) => x.id !== d.id) }));
      st.toast("info", tr("O'chirildi: {0}", [d.name]));
      load();
    } catch (e) {
      useApp.getState().toast("error", errorText(e));
    }
  };

  const dq = useDebounced(q, 150);
  const filtered = useMemo(() => {
    const qq = dq.trim().toLowerCase();
    return qq ? items.filter((d) => `${d.name} ${d.provenance?.tool_id ?? ""} ${d.id}`.toLowerCase().includes(qq)) : items;
  }, [items, dq]);
  const onMapIds = useMemo(() => new Set(onMapKey.split("|")), [onMapKey]);

  return (
    <div className="flex flex-col h-full">
      <PanelHeader title={tr("Browser (datasetlar)")}>
        <IconBtn title={tr("Yangilash")} onClick={load}>{loading ? <Spinner size={13} /> : <RefreshCw size={13} />}</IconBtn>
      </PanelHeader>
      <div className="p-2 space-y-1.5 border-b border-line">
        <input className="inp" type="search" aria-label={tr("Datasetlarni qidirish")} placeholder={tr("Nomi yoki algoritm bo'yicha qidirish…")} value={q} onChange={(e) => setQ(e.target.value)} />
        <div className="grid grid-cols-2 gap-1.5">
          <select className="inp" aria-label={tr("Dataset turi")} value={kind} onChange={(e) => { setKind(e.target.value); setOffset(0); }}>
            <option value="">{tr("Barcha turlar")}</option>
            <option value="raster">{tr("Raster")}</option>
            <option value="vector">{tr("Vektor")}</option>
          </select>
          <select className="inp" aria-label={tr("Qamrov")} value={scope} onChange={(e) => { setScope(e.target.value as "project" | "all"); setOffset(0); }}>
            <option value="all">{tr("Barcha loyihalar")}</option>
            <option value="project" disabled={!projectId}>{tr("Joriy loyiha")}</option>
          </select>
        </div>
      </div>
      <div className="flex-1 overflow-auto thin-scroll">
        <div className="p-2 space-y-2"><OfflineNotice /><ErrorText>{err}</ErrorText></div>
        {!loading && !err && filtered.length === 0 && <Empty>{tr("Serverda dataset yo'q. Sahna yuklang, algoritm ishga tushiring yoki fayl yuklang.")}</Empty>}
        {filtered.map((d) => {
          const onMap = onMapIds.has(layerIdFor(d.id));
          return (
            <div key={d.id} className="group flex items-start gap-1.5 px-2 py-1.5 border-b border-line/60 hover:bg-hover">
              {d.kind === "raster" ? <ImageIcon size={14} className="text-muted mt-0.5 shrink-0" /> : <Hexagon size={14} className="text-muted mt-0.5 shrink-0" />}
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-1 min-w-0">
                  <span className="text-xs truncate" title={d.name}>{d.name}</span>
                  <ProvenanceBadge provenance={d.provenance} />
                </div>
                <div className="text-[11px] text-muted truncate">
                  {d.provenance?.tool_id ?? d.format} · {d.kind === "raster" ? tr("{0} kanal", [d.bands.length]) : tr("{0} obyekt", [String((d.stats as { features?: number })?.features ?? "?")])} · {dateTime(d.created_at)}
                </div>
              </div>
              <IconBtn title={onMap ? tr("Xaritada bor") : tr("Xaritaga qo'shish")} disabled={onMap} onClick={() => addDatasetToMap(d, true)}><Plus size={14} /></IconBtn>
              <IconBtn title={tr("Serverdan o'chirish")} onClick={() => del(d)}><Trash2 size={13} /></IconBtn>
            </div>
          );
        })}
      </div>
      {total > PAGE && (
        <div className="flex items-center justify-between px-2 h-9 border-t border-line text-xs">
          <Btn disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>{tr("Oldingi")}</Btn>
          <span className="text-muted">{offset + 1}–{Math.min(offset + PAGE, total)} / {total}</span>
          <Btn disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>{tr("Keyingi")}</Btn>
        </div>
      )}
    </div>
  );
}
