"use client";
// Processing Toolbox: kategoriyalar bo'yicha guruhlangan algoritmlar ro'yxati va qidiruv.
import clsx from "clsx";
import { ChevronDown, ChevronRight, FlaskConical, RefreshCw } from "lucide-react";
import { useMemo, useState } from "react";
import { IconBtn } from "@/components/ui/Button";
import { Empty, ErrorText, OfflineNotice, Spinner } from "@/components/ui/Feedback";
import { PanelHeader } from "@/components/ui/Section";
import { CATEGORY_LABEL, CATEGORY_ORDER, tr } from "@/lib/i18n";
import { useLabs } from "@/lib/labs";
import { useApp } from "@/lib/store";
import { labByN } from "@/components/learn/labData";
import { useTools } from "./useTools";
import { useDebounced } from "@/components/ui/useDebounced";

export function ToolboxPanel() {
  const { tools, err, loading, reload } = useTools();
  const rp = useApp((s) => s.rightPanel);
  const [q, setQ] = useState("");
  // faol laboratoriya qadamining vositasi ro'yxatda belgilanadi
  const labTool = useLabs((s) => (s.active ? labByN(s.active.lab)?.steps[s.active.step]?.tool : undefined));
  const [closed, setClosed] = useState<Record<string, boolean>>({});

  const dq = useDebounced(q, 150);
  const groups = useMemo(() => {
    const qq = dq.trim().toLowerCase();
    const f = qq ? tools.filter((t) => `${t.name} ${t.id} ${t.description} ${t.category}`.toLowerCase().includes(qq)) : tools;
    const cats = Array.from(new Set([...CATEGORY_ORDER, ...f.map((t) => t.category)]));
    return cats.map((c) => [c, f.filter((t) => t.category === c).sort((a, b) => a.name.localeCompare(b.name))] as const).filter(([, l]) => l.length);
  }, [tools, dq]);

  return (
    <div className="flex flex-col h-full">
      <PanelHeader title={tr("Processing Toolbox")}>
        <IconBtn title={tr("Qayta yuklash")} onClick={() => reload(true)}>{loading ? <Spinner size={13} /> : <RefreshCw size={13} />}</IconBtn>
      </PanelHeader>
      <div className="p-2 border-b border-line">
        <input className="inp" type="search" aria-label={tr("Algoritm qidirish")} placeholder={tr("Algoritm qidirish (masalan: ndvi, kmeans)…")} value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="flex-1 overflow-auto thin-scroll">
        <div className="p-2 space-y-2 empty:hidden"><OfflineNotice /><ErrorText>{err}</ErrorText></div>
        {!loading && !err && groups.length === 0 && <Empty>{tools.length ? tr("Mos algoritm topilmadi.") : tr("Algoritmlar ro'yxati bo'sh.")}</Empty>}
        {groups.map(([cat, list]) => {
          const open = dq.trim() ? true : !closed[cat];
          return (
            <div key={cat}>
              <button type="button" aria-expanded={open} onClick={() => setClosed({ ...closed, [cat]: open })}
                className="w-full flex items-center gap-1 px-2 h-7 text-xs font-semibold hover:bg-hover text-left">
                {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                <span className="flex-1 truncate">{CATEGORY_LABEL[cat] ?? cat}</span>
                <span className="text-muted font-normal">{list.length}</span>
              </button>
              {open && list.map((t) => {
                const active = rp?.kind === "tool" && rp.toolId === t.id;
                return (
                  <button key={t.id} type="button" title={t.description}
                    onClick={() => useApp.getState().set({ rightPanel: { kind: "tool", toolId: t.id } })}
                    className={clsx("w-full text-left pl-7 pr-2 py-1 text-xs hover:bg-hover", active && "bg-accent/10 text-accent")}>
                    <div className="truncate flex items-center gap-1">
                      {labTool === t.id && <FlaskConical size={11} className="text-accent shrink-0"><title>{tr("Faol laboratoriya qadami")}</title></FlaskConical>}
                      <span className="truncate">{t.name}</span>
                    </div>
                    <div className="text-[10px] text-muted font-mono truncate">{t.id}</div>
                  </button>
                );
              })}
            </div>
          );
        })}
      </div>
    </div>
  );
}
