"use client";
// Sahna metadata'si (o'ng panel) va "Xaritaga yuklash" formasi (data.acquire tool'i orqali).
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { ErrorText, OfflineNotice, Spinner } from "@/components/ui/Feedback";
import { KV } from "@/components/ui/Section";
import { JobView } from "@/components/jobs/JobView";
import { submitJob } from "@/components/jobs/actions";
import { ToolForm } from "@/components/toolbox/ToolForm";
import { api, errorText, type SceneDetail } from "@/lib/api";
import { SCENE_META_LABEL, tr } from "@/lib/i18n";
import { useApp } from "@/lib/store";
import type { SceneSummary, ToolSpec } from "@/lib/types";

/** Backend sahna xulosasi (catalog/base.py normalize_item): types.ts dagi SceneSummary + provenance maydonlari. */
type SceneWithProv = SceneSummary & { real?: boolean; provider_label?: string | null; kind?: string | null; processing_baseline?: string | null };

function fmtMeta(v: unknown, k: string) {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "ha" : tr("yo'q");
  if (k === "Reflectance Scale/Offset" && v && typeof v === "object" && !Array.isArray(v)) {
    // {red: [scale, offset], nir: [...]} -> "red: ×0.0001, offset 0"
    return Object.entries(v as Record<string, unknown>).map(([b, so]) => {
      const [sc, off] = Array.isArray(so) ? so : [null, null];
      return <div key={b} className="font-mono text-[11px]">{b}: ×{sc ?? "—"}{tr(", offset")}{" "}{off ?? "—"}</div>;
    });
  }
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "string" && /^https?:\/\//.test(v)) return <a key={k} href={v} target="_blank" rel="noreferrer" className="text-accent hover:underline break-all">{k === "STAC" ? tr("STAC item (JSON)") : v}</a>;
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toFixed(3);
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

export function SceneDetails({ sceneId }: { sceneId: string }) {
  const aoi = useApp((s) => s.aoi);
  const [detail, setDetail] = useState<SceneDetail | null>(null);
  const [spec, setSpec] = useState<ToolSpec | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [toolErr, setToolErr] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const job = useApp((s) => (jobId ? s.jobs.find((j) => j.id === jobId) : undefined));

  useEffect(() => {
    let alive = true;
    setDetail(null); setErr(null); setJobId(null);
    api.scene(sceneId).then((d) => { if (alive) setDetail(d); }).catch((e) => { if (alive) setErr(errorText(e)); });
    return () => { alive = false; };
  }, [sceneId]);

  useEffect(() => {
    api.tool("data.acquire").then(setSpec).catch((e) => setToolErr(errorText(e)));
  }, []);

  // REAL belgisi backend qaytargan maydonlardan: scene.real (normalize_item: real=True — haqiqiy arxiv yozuvi)
  // yoki metadata "Real Data". Hech biri bo'lmasa belgi ko'rsatilmaydi (taxmin qilinmaydi).
  const sc = detail?.scene as SceneWithProv | undefined;
  const demo = !!detail?.provenance?.demo;
  const real = !demo && (sc?.real === true || detail?.metadata?.["Real Data"] === true);
  const providerLabel = sc?.provider_label || sc?.provider || null;
  const boaApplied = detail?.metadata?.["BOA Offset Applied in COG"] === true;
  const sceneParam = spec?.params.find((p) => p.type === "scene")?.name;
  const aoiParam = spec?.params.find((p) => p.type === "aoi")?.name;

  return (
    <div className="space-y-3">
      <OfflineNotice />
      <div className="flex items-center gap-2">
        <div className="text-sm font-semibold flex-1 break-all">{sceneId}</div>
        {detail && (demo ? <Badge tone="warn">DEMO</Badge> : real ? <Badge tone="ok" title={tr("Haqiqiy sun'iy yo'ldosh sahnasi (STAC arxiv yozuvi{0})", [providerLabel ? `, ${providerLabel}` : ""])}>REAL</Badge> : null)}
      </div>
      <ErrorText>{err}</ErrorText>
      {!detail && !err && <div className="flex gap-2 items-center text-xs text-muted"><Spinner /> {tr("Metadata yuklanmoqda…")}</div>}
      {detail && (
        <>
          {detail.scene.thumbnail && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={detail.scene.thumbnail} alt={tr("Sahna ko'rinishi (thumbnail)")} referrerPolicy="no-referrer" className="w-full max-h-48 object-contain rounded border border-line bg-panel-2" />
          )}
          <KV rows={Object.entries(detail.metadata).map(([k, v]) => [<span key={k} title={k}>{SCENE_META_LABEL[k] ?? k}</span>, fmtMeta(v, k)])} />
          {providerLabel && !("Provider" in detail.metadata) && <div className="text-[11px] text-muted">{tr("Provayder:")}{" "}{providerLabel}</div>}
          {boaApplied && (
            <div className="text-[11px] text-muted border border-dashed border-line rounded px-2 py-1">
              {tr("Bu sahnaning COG fayllarida BOA_ADD_OFFSET (−1000 DN = −0.1 reflectance) allaqachon qo'llangan (earthsearch:boa_offset_applied) — shuning uchun reflectance = DN × scale, offset 0; offset ikkinchi marta qo'llanmaydi.")}
            </div>
          )}
        </>
      )}
      <div className="border-t border-line pt-2 space-y-2">
        <div className="text-xs font-semibold">{tr("Xaritaga yuklash (AOI bo'yicha kesib olish)")}</div>
        {!aoi && <div className="text-xs text-warn">{tr("AOI belgilanmagan — sahna AOI bo'yicha kesiladi, avval AOI tanlang.")}</div>}
        <ErrorText>{toolErr}</ErrorText>
        {spec && (
          <ToolForm key={sceneId} spec={spec} hidden={[sceneParam, aoiParam].filter((x): x is string => !!x)}
            presets={sceneParam ? { [sceneParam]: sceneId } : {}} submitLabel={tr("Xaritaga yuklash")} busy={busy}
            onSubmit={async ({ inputs, params }) => {
              setBusy(true);
              try { const j = await submitJob(spec.id, inputs, params, true); setJobId(j.id); }
              catch (e) { throw new Error(errorText(e)); }
              finally { setBusy(false); }
            }} />
        )}
        {job && <JobView job={job} />}
      </div>
    </div>
  );
}
