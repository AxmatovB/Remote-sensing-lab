"use client";
import { tr, tx } from "@/lib/i18n";
// Pastki panel: joriy sessiyadagi va tarixdagi vazifalar (jobs) — progress, log, xato, bekor qilish, natija.
import clsx from "clsx";
import dynamic from "next/dynamic";
import { Ban, ChevronDown, ChevronRight, FileText, MapPlus, RefreshCw, X } from "lucide-react";
import { memo, useCallback, useEffect, useMemo, useState } from "react";
import { Btn, IconBtn } from "@/components/ui/Button";
import { Empty, ErrorText, ProgressBar, Spinner } from "@/components/ui/Feedback";
import { StatusBadge, JobLog, cancelJob } from "@/components/jobs/JobView";
import { addJobOutputsToMap, isActive, toolName } from "@/components/jobs/actions";
import { api, errorText } from "@/lib/api";
import { dateTime, duration } from "@/lib/format";
import { useApp } from "@/lib/store";
import type { Job } from "@/lib/types";

// Spektral tahlil (ECharts bilan) faqat yorliq ochilganda yuklanadi
const SpectralPanel = dynamic(() => import("@/components/panels/SpectralPanel"), { ssr: false, loading: () => <div className="p-3"><Spinner /></div> });

const JobRow = memo(function JobRow({ job }: { job: Job }) {
  const [open, setOpen] = useState(false);
  const outputs = Object.keys(job.result?.outputs ?? {}).length;
  return (
    <div className="border-b border-line/60">
      <div className="flex items-center gap-2 px-2 h-8 text-xs hover:bg-hover">
        <button type="button" onClick={() => setOpen(!open)} className="text-muted" aria-label={open ? tr("Tafsilotni yig'ish") : tr("Tafsilotni ochish")} aria-expanded={open}>{open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}</button>
        <span className="w-48 truncate font-medium" title={job.tool_id}>{toolName(job.tool_id)}</span>
        <StatusBadge job={job} />
        <div className="w-40"><ProgressBar value={job.progress} status={job.status} /></div>
        <span className="flex-1 truncate text-muted" title={tx(job.error ?? job.message ?? "")}>{job.status === "failed" ? <span className="text-danger">{tx(job.error)}</span> : tx(job.message)}</span>
        <span className="w-16 text-right tabular-nums text-muted">{duration(job.exec_ms)}</span>
        <span className="w-28 text-right text-muted">{dateTime(job.created_at)}</span>
        <div className="flex items-center w-[76px] justify-end">
          {isActive(job) && <IconBtn title={tr("Bekor qilish")} onClick={() => cancelJob(job)}><Ban size={13} /></IconBtn>}
          {job.status === "done" && outputs > 0 && <IconBtn title={tr("Xaritaga qo'shish")} onClick={() => addJobOutputsToMap(job)}><MapPlus size={13} /></IconBtn>}
          <IconBtn title={tr("Hisobot va tafsilotlar (o'ng panel)")} onClick={() => useApp.getState().set({ rightPanel: { kind: "job", jobId: job.id } })}><FileText size={13} /></IconBtn>
        </div>
      </div>
      {open && (
        <div className="px-8 pb-2 space-y-1.5">
          {job.error && <ErrorText>{tx(job.error)}</ErrorText>}
          <div className="text-[11px] text-muted">{tr("id:")}{" "}<span className="font-mono">{job.id}</span> {tr("· parametrlar:")}{" "}<code>{JSON.stringify(job.params)}</code></div>
          <JobLog job={job} />
        </div>
      )}
    </div>
  );
});

const PAGE = 20;
/** Joriy sessiya ro'yxatida bir vaqtda chiziladigan qatorlar (uzun pipeline'larda DOM'ni yengil saqlash uchun). */
const SESSION_WINDOW = 200;

function History() {
  const projectId = useApp((s) => s.projectId);
  const [onlyProject, setOnlyProject] = useState(false);
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [items, setItems] = useState<Job[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      const r = await api.jobs({ project_id: onlyProject ? projectId : undefined, status: status || undefined, limit: PAGE, offset });
      setItems(r.items); setTotal(r.total);
    } catch (e) { setErr(errorText(e)); } finally { setLoading(false); }
  }, [onlyProject, projectId, status, offset]);
  useEffect(() => { load(); }, [load]);
  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center gap-2 px-2 h-8 border-b border-line text-xs">
        <select className="inp !w-36" value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }}>
          <option value="">{tr("Barcha holatlar")}</option>
          <option value="done">{tr("Tayyor")}</option>
          <option value="failed">{tr("Xato")}</option>
          <option value="running">{tr("Bajarilmoqda")}</option>
          <option value="queued">{tr("Navbatda")}</option>
          <option value="cancelled">{tr("Bekor qilingan")}</option>
        </select>
        <label className="flex items-center gap-1"><input type="checkbox" checked={onlyProject} disabled={!projectId} onChange={(e) => { setOnlyProject(e.target.checked); setOffset(0); }} /> {tr("Faqat joriy loyiha")}</label>
        <IconBtn title={tr("Yangilash")} onClick={load}>{loading ? <Spinner size={13} /> : <RefreshCw size={13} />}</IconBtn>
        <div className="flex-1" />
        <Btn disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>{tr("Oldingi")}</Btn>
        <span className="text-muted">{total ? `${offset + 1}–${Math.min(offset + PAGE, total)} / ${total}` : "0"}</span>
        <Btn disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>{tr("Keyingi")}</Btn>
      </div>
      <div className="flex-1 overflow-auto thin-scroll">
        {err && <div className="p-2"><ErrorText>{err}</ErrorText></div>}
        {!loading && !err && items.length === 0 && <Empty>{tr("Tarix bo'sh.")}</Empty>}
        {items.map((j) => <JobRow key={j.id} job={j} />)}
      </div>
    </div>
  );
}

function SessionJobs({ jobs }: { jobs: Job[] }) {
  const [limit, setLimit] = useState(SESSION_WINDOW);
  const sorted = useMemo(() => [...jobs].sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? "")), [jobs]);
  if (!sorted.length) return <Empty>{tr("Bu sessiyada hali vazifa ishga tushirilmagan. Processing Toolbox yoki Ma'lumot manbalari panelidan boshlang.")}</Empty>;
  return (
    <>
      {sorted.slice(0, limit).map((j) => <JobRow key={j.id} job={j} />)}
      {sorted.length > limit && (
        <div className="p-2 text-center"><Btn onClick={() => setLimit(limit + SESSION_WINDOW)}>{tr("Yana")}{" "}{Math.min(SESSION_WINDOW, sorted.length - limit)} {tr("ta ko'rsatish (")}{sorted.length - limit}{" "}{tr("qoldi)")}</Btn></div>
      )}
    </>
  );
}

export function BottomPanel() {
  const open = useApp((s) => s.bottomOpen);
  const tab = useApp((s) => s.bottomTab);
  const jobs = useApp((s) => s.jobs);
  const set = useApp((s) => s.set);
  const active = useMemo(() => jobs.filter(isActive).length, [jobs]);
  if (!open) return null;
  const tabs = [["active", `Joriy sessiya (${jobs.length}${active ? `, ${active} faol` : ""})`], ["history", "Tarix"], ["spectral", tr("Spektral tahlil")]] as const;
  return (
    <div className={clsx("shrink-0 border-t border-line bg-panel flex flex-col", tab === "spectral" ? "h-72" : "h-60")}>
      <div className="flex items-center h-8 px-1 border-b border-line" role="tablist" aria-label={tr("Pastki panel")}>
        {tabs.map(([k, l]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => set({ bottomTab: k })}
            className={clsx("px-3 h-8 text-xs border-b-2 -mb-px", tab === k ? "border-accent text-fg" : "border-transparent text-muted hover:text-fg")}>{l}</button>
        ))}
        <div className="flex-1" />
        {tab === "active" && jobs.some((j) => !isActive(j)) && (
          <Btn variant="ghost" onClick={() => useApp.setState((s) => ({ jobs: s.jobs.filter(isActive) }))}>{tr("Tugaganlarni tozalash")}</Btn>
        )}
        <IconBtn title={tr("Pastki panelni yopish")} onClick={() => set({ bottomOpen: false })}><X size={14} /></IconBtn>
      </div>
      <div className={clsx("flex-1 min-h-0", tab === "spectral" ? "overflow-hidden" : "overflow-auto thin-scroll")}>
        {tab === "active" ? <SessionJobs jobs={jobs} /> : tab === "history" ? <History /> : <SpectralPanel />}
      </div>
    </div>
  );
}
