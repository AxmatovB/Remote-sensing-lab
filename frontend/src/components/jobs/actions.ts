"use client";
import { tr } from "@/lib/i18n";
// Job va dataset'larni xaritaga bog'lovchi umumiy amallar (panellar, poller va pipeline ishlatadi).
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/store";
import type { Dataset, Job, MapLayer } from "@/lib/types";

export const layerIdFor = (datasetId: string) => `ds-${datasetId}`;

export function datasetToLayer(d: Dataset): MapLayer {
  return {
    id: layerIdFor(d.id),
    name: d.name,
    kind: d.kind,
    datasetId: d.id,
    visible: true,
    opacity: 1,
    style: d.style,
    bounds: d.bounds_lonlat,
    meta: { provenance: d.provenance, format: d.format, crs: d.crs, bands: d.bands.map((b) => b.name) },
  };
}

/** Datasetni xaritaga qo'shadi (allaqachon bo'lsa — faqat tanlaydi). */
export function addDatasetToMap(d: Dataset, zoom = false) {
  const st = useApp.getState();
  st.upsertDataset(d);
  const lid = layerIdFor(d.id);
  if (st.layers.some((l) => l.id === lid)) {
    st.set({ selectedLayerId: lid });
  } else {
    st.addLayer(datasetToLayer(d));
  }
  if (zoom && d.bounds_lonlat) st.zoomTo(d.bounds_lonlat);
}

export async function addDatasetIdToMap(id: string, zoom = false): Promise<Dataset | null> {
  const st = useApp.getState();
  try {
    const d = st.datasets.find((x) => x.id === id) ?? (await api.dataset(id));
    addDatasetToMap(d, zoom);
    return d;
  } catch (e) {
    st.toast("error", tr("Dataset {0} ni yuklab bo'lmadi: {1}", [id.slice(0, 8), errorText(e)]));
    return null;
  }
}

/** Job natijalarini (result.outputs) xaritaga qo'shadi. Qo'shilgan datasetlar sonini qaytaradi. */
export async function addJobOutputsToMap(job: Job, zoom = true): Promise<number> {
  const outs = Object.values(job.result?.outputs ?? {}).filter((v): v is string => typeof v === "string");
  let n = 0;
  for (let i = 0; i < outs.length; i++) {
    const d = await addDatasetIdToMap(outs[i], zoom && i === 0);
    if (d) n++;
  }
  return n;
}

/** Faol = hali tugamagan (queued, running yoki pipeline'da oldingi qadamni kutayotgan "waiting"). */
export const isActive = (j: Job) => !["done", "failed", "cancelled"].includes(j.status as string);

/** Yangi job yaratadi, store'ga yozadi va (ixtiyoriy) tugagach natijani avtomatik qo'shishni belgilaydi. */
export async function submitJob(toolId: string, inputs: Record<string, unknown>, params: Record<string, unknown>, autoAdd = true): Promise<Job> {
  const st = useApp.getState();
  const job = await api.createJob({ tool_id: toolId, inputs, params, project_id: st.projectId });
  st.upsertJob(job);
  if (job.status === "done") {
    if (autoAdd) await addJobOutputsToMap(job);
    if (job.cached) st.toast("info", tr("Natija keshdan olindi (xuddi shu kirish va parametrlar bilan avval hisoblangan)."));
  } else if (autoAdd) {
    useApp.setState((s) => ({ autoAddJobs: { ...s.autoAddJobs, [job.id]: true } }));
  }
  return job;
}

export function toolName(toolId: string): string {
  return useApp.getState().tools.find((t) => t.id === toolId)?.name ?? toolId;
}
