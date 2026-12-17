"use client";
// Tanlangan algoritm (o'ng panel): tavsif, "O'rganish" bloki, forma, ishga tushirish, progress, log, hisobot, Oldin/Keyin.
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Btn } from "@/components/ui/Button";
import { ErrorText, OfflineNotice, Spinner } from "@/components/ui/Feedback";
import { JobView } from "@/components/jobs/JobView";
import { LabToolHint } from "@/components/learn/LabGuide";
import { addDatasetIdToMap, layerIdFor, submitJob } from "@/components/jobs/actions";
import { api, errorText } from "@/lib/api";
import { CATEGORY_LABEL, tr } from "@/lib/i18n";
import { useApp } from "@/lib/store";
import type { Job, ToolSpec } from "@/lib/types";
import { EduBlock } from "./EduBlock";
import { ToolForm } from "./ToolForm";

/** Kirish va chiqish rasterlarini xaritada solishtirish: chiqish qatlamining shaffofligini boshqaradi (real qatlamlar). */
export function BeforeAfter({ job, spec }: { job: Job; spec: ToolSpec }) {
  const layers = useApp((s) => s.layers);
  const rasterParams = spec.params.filter((p) => p.type === "raster").map((p) => p.name);
  const inputIds = rasterParams.map((n) => job.inputs?.[n]).filter((v): v is string => typeof v === "string");
  const outIds = Object.values(job.result?.outputs ?? {}).filter((v): v is string => typeof v === "string");
  const outLayer = outIds.map((id) => layers.find((l) => l.id === layerIdFor(id))).find(Boolean);
  const inLayer = inputIds.map((id) => layers.find((l) => l.id === layerIdFor(id))).find(Boolean);
  if (job.status !== "done" || !inputIds.length || !outIds.length) return null;
  return (
    <div className="border border-line rounded p-2 space-y-1.5">
      <div className="text-xs font-semibold">{tr("Oldin / Keyin (kirish va natijani solishtirish)")}</div>
      {!inLayer || !outLayer ? (
        <div className="flex flex-wrap gap-1.5 text-xs items-center">
          <span className="text-muted">{tr("Solishtirish uchun ikkala qatlam ham xaritada bo'lishi kerak.")}</span>
          {!inLayer && <Btn onClick={() => addDatasetIdToMap(inputIds[0])}>{tr("Kirishni qo'shish")}</Btn>}
          {!outLayer && <Btn onClick={() => addDatasetIdToMap(outIds[0])}>{tr("Natijani qo'shish")}</Btn>}
        </div>
      ) : (
        <>
          <div className="flex gap-1">
            <Btn variant={outLayer.opacity === 0 ? "primary" : "default"} onClick={() => {
              const st = useApp.getState(); st.updateLayer(inLayer.id, { visible: true }); st.updateLayer(outLayer.id, { opacity: 0, visible: true });
            }}>{tr("Oldin")}</Btn>
            <Btn variant={outLayer.opacity === 1 ? "primary" : "default"} onClick={() => {
              const st = useApp.getState(); st.updateLayer(outLayer.id, { opacity: 1, visible: true });
            }}>{tr("Keyin")}</Btn>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="text-muted truncate max-w-24" title={inLayer.name}>{inLayer.name}</span>
            <input type="range" min={0} max={1} step={0.02} value={outLayer.opacity} className="flex-1"
              onPointerDown={() => useApp.getState().pushHistory()}
              onChange={(e) => useApp.getState().updateLayerSilent(outLayer.id, { opacity: Number(e.target.value), visible: true })} />
            <span className="text-muted truncate max-w-24" title={outLayer.name}>{outLayer.name}</span>
          </div>
        </>
      )}
    </div>
  );
}

export function ToolPanel({ toolId }: { toolId: string }) {
  const cached = useApp((s) => s.tools.find((t) => t.id === toolId));
  const [spec, setSpec] = useState<ToolSpec | null>(cached ?? null);
  const [err, setErr] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const job = useApp((s) => (jobId ? s.jobs.find((j) => j.id === jobId) : undefined));

  useEffect(() => {
    let alive = true;
    setErr(null);
    setJobId(null);
    api.tool(toolId).then((t) => { if (alive) setSpec(t); }).catch((e) => { if (alive && !cached) setErr(errorText(e)); });
    return () => { alive = false; };
  }, [toolId]); // eslint-disable-line react-hooks/exhaustive-deps

  if (err) return <div className="space-y-2"><OfflineNotice /><ErrorText>{err}</ErrorText></div>;
  if (!spec) return <div className="flex items-center gap-2 text-xs text-muted"><Spinner />{" "}{tr("Yuklanmoqda…")}</div>;

  return (
    <div className="space-y-3">
      <div>
        <div className="flex items-center gap-2">
          <div className="text-sm font-semibold flex-1">{spec.name}</div>
          {spec.heavy && <Badge tone="warn" title={tr("Hisoblash og'ir — ko'proq vaqt olishi mumkin")}>{tr("og'ir")}</Badge>}
        </div>
        <div className="text-[11px] text-muted">{CATEGORY_LABEL[spec.category] ?? spec.category} · <span className="font-mono">{spec.id}</span> · v{spec.version}</div>
        {spec.description && <p className="text-xs mt-1.5 whitespace-pre-wrap">{spec.description}</p>}
      </div>
      <LabToolHint toolId={spec.id} />
      <EduBlock edu={spec.edu} />
      <div className="border-t border-line pt-2">
        <div className="text-xs font-semibold mb-2">{tr("Parametrlar")}</div>
        <ToolForm key={spec.id} spec={spec} busy={busy} onSubmit={async ({ inputs, params }) => {
          setBusy(true);
          try {
            const j = await submitJob(spec.id, inputs, params, true);
            setJobId(j.id);
          } catch (e) {
            throw new Error(errorText(e));
          } finally {
            setBusy(false);
          }
        }} />
      </div>
      {spec.outputs.length > 0 && (
        <div className="text-[11px] text-muted">{tr("Chiqishlar:")}{" "}{spec.outputs.map((o) => `${o.label || o.name} (${o.kind})`).join(", ")}</div>
      )}
      {job && (
        <div className="border-t border-line pt-2 space-y-2">
          <div className="text-xs font-semibold">{tr("Natija")}</div>
          <JobView job={job} />
          <BeforeAfter job={job} spec={spec} />
        </div>
      )}
    </div>
  );
}
