"use client";
import { tr, tx, haUnit } from "@/lib/i18n";
// O'quv namunalari (training samples): backend /training-sets API klienti va umumiy holat.
// TrainingPanel (chap panel), xarita (TrainingDraw — chizish va namunalarni ko'rsatish) va ToolForm
// (training/validation kirishida to'plamni tanlash) shu modul orqali bog'lanadi.
import { create } from "zustand";
import type { Feature, FeatureCollection, Geometry } from "geojson";
import { errorText, request } from "@/lib/api";
import { useApp } from "@/lib/store";
import type { Dataset } from "@/lib/types";

export interface TrainingClass { code: number; name: string; color: string }
export interface TrainingSet {
  id: string; project_id: string | null; name: string; classes: TrainingClass[];
  samples: number; polygons: number; points: number;
  export_dataset_id: string | null; exported_at: string | null; export_stale: boolean;
  created_at: string; updated_at: string;
}
export interface SampleProps {
  sample_id: string; class_code: number; class_name: string; area_ha: number | null; source: string;
  created_at?: string; fixed?: boolean; message?: string;
}
export type SampleFeature = Feature<Geometry, SampleProps> & { id: string };
export interface SummaryClass extends TrainingClass { polygons: number; points: number; samples: number; area_ha: number; tiny_polygons: number }
export interface TrainingWarning { level: "error" | "warning" | "info"; code: string; message: string; class_code: number | null }
export interface TrainingSummary {
  set_id: string; classes: SummaryClass[];
  totals: { samples: number; polygons: number; points: number; area_ha: number; classes_with_samples: number };
  ready: boolean; warnings: TrainingWarning[];
}
export interface ExportResult { dataset: Dataset; reused: boolean; features: number }
export interface ImportResult { imported: number; skipped: Record<string, number>; added_classes: TrainingClass[]; set: TrainingSet }

const enc = encodeURIComponent;

export const trainingApi = {
  list: (projectId?: string | null) =>
    request<{ items: TrainingSet[]; total: number }>("/training-sets", { query: { project_id: projectId ?? undefined, limit: 200 } }),
  create: (b: { name: string; project_id?: string | null; classes?: TrainingClass[] }) => request<TrainingSet>("/training-sets", { body: b }),
  get: (id: string) => request<TrainingSet>(`/training-sets/${enc(id)}`),
  patch: (id: string, b: { name?: string; classes?: TrainingClass[] }) => request<TrainingSet>(`/training-sets/${enc(id)}`, { method: "PATCH", body: b }),
  remove: (id: string) => request<null>(`/training-sets/${enc(id)}`, { method: "DELETE" }),
  samples: (id: string) => request<FeatureCollection<Geometry, SampleProps>>(`/training-sets/${enc(id)}/samples`),
  addSample: (id: string, geometry: Geometry, classCode: number) =>
    request<SampleFeature>(`/training-sets/${enc(id)}/samples`, { body: { type: "Feature", properties: { class_code: classCode }, geometry } }),
  deleteSample: (id: string, sid: string) => request<null>(`/training-sets/${enc(id)}/samples/${enc(sid)}`, { method: "DELETE" }),
  summary: (id: string) => request<TrainingSummary>(`/training-sets/${enc(id)}/summary`),
  exportSet: (id: string, name?: string) => request<ExportResult>(`/training-sets/${enc(id)}/export`, { body: name ? { name } : {} }),
  importDataset: (id: string, datasetId: string, replace = false) =>
    request<ImportResult>(`/training-sets/${enc(id)}/import`, { body: { dataset_id: datasetId, replace } }),
};

export type DrawKind = "polygon" | "point";

interface TrainingState {
  sets: TrainingSet[];
  loaded: boolean;
  loading: boolean;
  error: string | null;
  activeSetId: string | null;
  activeClass: number | null;
  samples: SampleFeature[];
  summary: TrainingSummary | null;
  draw: DrawKind | null;          // xaritada chizish rejimi (null — o'chiq)
  showOnMap: boolean;
  saving: boolean;                // namuna yuborilmoqda
  highlightId: string | null;     // ro'yxatda tanlangan namuna (xaritada ajratiladi)
  set: (p: Partial<TrainingState>) => void;
}

export const useTraining = create<TrainingState>((set) => ({
  sets: [], loaded: false, loading: false, error: null,
  activeSetId: null, activeClass: null, samples: [], summary: null,
  draw: null, showOnMap: true, saving: false, highlightId: null,
  set: (p) => set(p),
}));

export const activeSet = (): TrainingSet | undefined => {
  const s = useTraining.getState();
  return s.sets.find((x) => x.id === s.activeSetId);
};

function upsertSet(t: TrainingSet) {
  useTraining.setState((s) => ({ sets: [t, ...s.sets.filter((x) => x.id !== t.id)] }));
}

export async function loadSets(): Promise<void> {
  const st = useTraining.getState();
  if (st.loading) return;
  st.set({ loading: true, error: null });
  try {
    const r = await trainingApi.list();
    const cur = useTraining.getState().activeSetId;
    useTraining.setState({ sets: r.items, loaded: true });
    if (cur && !r.items.some((x) => x.id === cur)) selectSet(null);
  } catch (e) {
    useTraining.setState({ error: errorText(e) });
  } finally {
    useTraining.setState({ loading: false });
  }
}

/** Faol to'plam namunalari va xulosasini qayta o'qiydi (to'plam hisoblagichlari ham yangilanadi). */
export async function refreshActive(): Promise<void> {
  const id = useTraining.getState().activeSetId;
  if (!id) { useTraining.setState({ samples: [], summary: null }); return; }
  try {
    const [fc, sm, meta] = await Promise.all([trainingApi.samples(id), trainingApi.summary(id), trainingApi.get(id)]);
    if (useTraining.getState().activeSetId !== id) return;
    useTraining.setState({ samples: fc.features as SampleFeature[], summary: sm, error: null });
    upsertSet(meta);
  } catch (e) {
    useTraining.setState({ error: errorText(e) });
  }
}

export function selectSet(id: string | null) {
  const t = id ? useTraining.getState().sets.find((x) => x.id === id) : undefined;
  useTraining.setState({
    activeSetId: id, samples: [], summary: null, draw: null, highlightId: null,
    activeClass: t?.classes[0]?.code ?? null,
  });
  if (id) void refreshActive();
}

export async function createSet(name: string): Promise<void> {
  const t = await trainingApi.create({ name, project_id: useApp.getState().projectId });
  upsertSet(t);
  selectSet(t.id);
}

export async function saveSetMeta(id: string, patch: { name?: string; classes?: TrainingClass[] }): Promise<TrainingSet> {
  const t = await trainingApi.patch(id, patch);
  upsertSet(t);
  const st = useTraining.getState();
  if (st.activeSetId === id) {
    if (st.activeClass !== null && !t.classes.some((c) => c.code === st.activeClass)) useTraining.setState({ activeClass: t.classes[0]?.code ?? null });
    await refreshActive();
  }
  return t;
}

export async function deleteSet(id: string): Promise<void> {
  await trainingApi.remove(id);
  useTraining.setState((s) => ({ sets: s.sets.filter((x) => x.id !== id) }));
  if (useTraining.getState().activeSetId === id) selectSet(null);
}

/** Xaritada chizilgan geometriyani faol to'plamga faol sinf bilan yozadi. */
export async function submitDrawnGeometry(geometry: Geometry): Promise<void> {
  const st = useTraining.getState();
  const app = useApp.getState();
  const t = activeSet();
  if (!t || st.activeClass === null) { app.toast("error", tr("Namuna uchun to'plam va sinf tanlanmagan.")); return; }
  const cls = t.classes.find((c) => c.code === st.activeClass);
  st.set({ saving: true });
  try {
    const f = await trainingApi.addSample(t.id, geometry, st.activeClass);
    if (f.properties.fixed && f.properties.message) app.toast("info", tx(f.properties.message));
    else app.toast("success", tr("Namuna qo'shildi: {0}", [cls?.name ?? f.properties.class_name]) + (f.properties.area_ha !== null ? ` · ${f.properties.area_ha.toFixed(3)} ${haUnit()}` : ""));
    await refreshActive();
  } catch (e) {
    app.toast("error", tr("Namuna saqlanmadi: {0}", [errorText(e)]));
  } finally {
    useTraining.setState({ saving: false });
  }
}

export async function removeSample(sampleId: string): Promise<void> {
  const id = useTraining.getState().activeSetId;
  if (!id) return;
  await trainingApi.deleteSample(id, sampleId);
  await refreshActive();
}

/** To'plamni vektor dataset sifatida eksport qiladi va uni store.datasets ga qo'shadi (tool formalari ko'radi). */
export async function exportSet(id: string, name?: string): Promise<ExportResult> {
  const r = await trainingApi.exportSet(id, name);
  useApp.getState().upsertDataset(r.dataset);
  void trainingApi.get(id).then(upsertSet).catch(() => undefined);
  return r;
}

/** Namunalar xaritada: har obyektga sinf rangi `color` xususiyati sifatida qo'shiladi. */
export function trainingOverlay(): FeatureCollection {
  const st = useTraining.getState();
  const t = activeSet();
  if (!t || !st.showOnMap) return { type: "FeatureCollection", features: [] };
  const colors = new Map(t.classes.map((c) => [c.code, c.color]));
  return {
    type: "FeatureCollection",
    features: st.samples.map((f) => ({
      type: "Feature", geometry: f.geometry,
      properties: {
        id: f.id, class_code: f.properties.class_code, class_name: f.properties.class_name,
        color: colors.get(f.properties.class_code) ?? "#718096", hl: f.id === st.highlightId ? 1 : 0,
      },
    })),
  };
}
