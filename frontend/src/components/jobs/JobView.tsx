"use client";
// Bitta job holati: Input → Algorithm → Parameters → Status → Output → Execution time, log, xato, hisobot.
import { Ban, FileJson, MapPlus } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Btn } from "@/components/ui/Button";
import { ErrorText, ProgressBar } from "@/components/ui/Feedback";
import { Collapsible, KV } from "@/components/ui/Section";
import { JobReport } from "@/components/toolbox/JobReport";
import { downloadJson, safeName } from "@/components/ui/download";
import { api, errorText } from "@/lib/api";
import { dateTime, duration } from "@/lib/format";
import { statusLabel, tr, tx } from "@/lib/i18n";
import { useApp } from "@/lib/store";
import type { Job } from "@/lib/types";
import { addJobOutputsToMap, isActive, toolName } from "./actions";

export function StatusBadge({ job }: { job: Job }) {
  const tone = job.status === "done" ? "ok" : job.status === "failed" ? "danger" : job.status === "cancelled" ? "neutral" : "accent";
  return <Badge tone={tone}>{statusLabel(job.status)}{job.cached ? tr(" · kesh") : ""}</Badge>;
}

export async function cancelJob(job: Job) {
  try {
    await api.cancelJob(job.id);
    const j = await api.job(job.id).catch(() => null);
    if (j) useApp.getState().upsertJob(j);
    useApp.getState().toast("info", tr("Bekor qilish so'rovi yuborildi."));
  } catch (e) {
    useApp.getState().toast("error", errorText(e));
  }
}

function inputSummary(v: unknown): string {
  if (typeof v === "string") {
    const d = useApp.getState().datasets.find((x) => x.id === v);
    return d ? d.name : v;
  }
  if (v && typeof v === "object" && "type" in v) return tr("GeoJSON ({0})", [String((v as { type: string }).type)]);
  return JSON.stringify(v);
}

export function JobLog({ job }: { job: Job }) {
  if (!job.log?.length) return <div className="text-xs text-muted">{tr("Log bo'sh.")}</div>;
  return (
    <div className="font-mono text-[11px] bg-panel-2 border border-line rounded px-2 py-1 max-h-48 overflow-auto thin-scroll">
      {job.log.map((l, i) => (
        <div key={i} className={l.level === "error" ? "text-danger" : l.level === "warning" || l.level === "warn" ? "text-warn" : ""}>
          <span className="text-muted">[{l.t.toFixed(2)}s]</span> {l.msg}
        </div>
      ))}
    </div>
  );
}

/** Job hisobotini (backend qaytargan haqiqiy qiymatlar) JSON hujjat sifatida — Eksport oynasi ham shuni ishlatadi. */
export function jobReportDoc(job: Job) {
  return {
    format: "rslab.job-report/1",
    exported_at: new Date().toISOString(),
    job: {
      id: job.id, tool_id: job.tool_id, status: job.status, cached: job.cached ?? false, cached_from: job.cached_from ?? null,
      inputs: job.inputs, params: job.params,
      created_at: job.created_at, started_at: job.started_at, finished_at: job.finished_at, exec_ms: job.exec_ms,
      pipeline_run_id: job.pipeline_run_id ?? null, pipeline_step: job.pipeline_step ?? null,
      outputs: job.result?.outputs ?? {},
    },
    report: job.result?.report ?? {},
    log: job.log ?? [],
  };
}

export const jobFileBase = (job: Job) => `${job.tool_id}_${job.id.slice(0, 8)}`;
export const downloadJobReport = (job: Job) => downloadJson(`${safeName(jobFileBase(job))}_hisobot.json`, jobReportDoc(job));

export function JobView({ job, compact = false }: { job: Job; compact?: boolean }) {
  const [adding, setAdding] = useState(false);
  const outputs = Object.entries(job.result?.outputs ?? {});
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <span className="text-xs font-semibold flex-1 truncate">{toolName(job.tool_id)}</span>
        <StatusBadge job={job} />
      </div>
      <ProgressBar value={job.progress} status={job.status} />
      <div className="flex items-center justify-between text-[11px] text-muted">
        <span>{job.message ? tx(job.message) : (isActive(job) ? `${Math.round(job.progress)}%` : "")}</span>
        <span>{job.exec_ms !== null ? tr("Bajarilish vaqti: {0}", [duration(job.exec_ms)]) : ""}</span>
      </div>
      {job.error && <ErrorText>{tx(job.error)}</ErrorText>}
      <div className="flex flex-wrap gap-1.5">
        {isActive(job) && <Btn variant="danger" onClick={() => cancelJob(job)}><Ban size={12} /> {tr("Bekor qilish")}</Btn>}
        {job.status === "done" && (
          <Btn title={tr("Hisobot, parametrlar, kirishlar va log — JSON fayl")} onClick={() => downloadJobReport(job)}><FileJson size={13} /> {tr("Hisobot (JSON)")}</Btn>
        )}
        {job.status === "done" && outputs.length > 0 && (
          <Btn variant="primary" disabled={adding} onClick={async () => { setAdding(true); await addJobOutputsToMap(job); setAdding(false); }}>
            <MapPlus size={13} /> {tr("Xaritaga qo'shish")}
          </Btn>
        )}
      </div>
      {!compact && (
        <Collapsible title={tr("Tafsilotlar (kirish, parametrlar, vaqt)")}>
          <KV rows={[
            ["Algoritm", <span key="a" className="font-mono text-[11px]">{job.tool_id}</span>],
            ...Object.entries(job.inputs ?? {}).map(([k, v]) => [tr("Kirish: {0}", [k]), inputSummary(v)] as [string, string]),
            ["Parametrlar", <code key="p" className="text-[11px] break-all">{JSON.stringify(job.params)}</code>],
            ...outputs.map(([k, v]) => [tr("Chiqish: {0}", [k]), <span key={k} className="font-mono text-[11px]">{String(v)}</span>] as [string, React.ReactNode]),
            ["Yaratilgan", dateTime(job.created_at)],
            ["Boshlangan", dateTime(job.started_at)],
            ["Tugagan", dateTime(job.finished_at)],
            [tr("Job id"), <span key="id" className="font-mono text-[11px]">{job.id}</span>],
          ]} />
        </Collapsible>
      )}
      {!compact && (
        <Collapsible title={tr("Bajarilish logi ({0})", [job.log?.length ?? 0])} defaultOpen={job.status === "failed"}>
          <JobLog job={job} />
        </Collapsible>
      )}
      {!compact && job.status === "done" && job.result?.report && Object.keys(job.result.report).length > 0 && (
        <div>
          <div className="text-xs font-semibold mb-1">{tr("Natija hisoboti")}</div>
          <JobReport report={job.result.report} fileBase={jobFileBase(job)} />
        </div>
      )}
    </div>
  );
}

/** O'ng panel: job hisobotini ko'rsatish (pastki paneldan ochiladi). */
export function JobPanel({ jobId }: { jobId: string }) {
  const live = useApp((s) => s.jobs.find((j) => j.id === jobId));
  const [fetched, setFetched] = useState<Job | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (live) return;
    let alive = true;
    api.job(jobId).then((j) => { if (alive) setFetched(j); }).catch((e) => { if (alive) setErr(errorText(e)); });
    return () => { alive = false; };
  }, [jobId, live]);
  const job = live ?? fetched;
  if (err) return <ErrorText>{err}</ErrorText>;
  if (!job) return <div className="text-xs text-muted">{tr("Yuklanmoqda…")}</div>;
  return <JobView job={job} />;
}
