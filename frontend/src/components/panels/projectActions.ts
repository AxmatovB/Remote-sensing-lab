"use client";
import { tr } from "@/lib/i18n";
// Loyiha (project) holatini yig'ish / tiklash: state = {view, layers, aoi, settings}.
import { api, errorText, type Project, type ProjectState } from "@/lib/api";
import { useApp } from "@/lib/store";
import type { Aoi, MapLayer } from "@/lib/types";

export function buildState(): ProjectState {
  const s = useApp.getState();
  return {
    view: s.view,
    layers: s.layers,
    aoi: s.aoi,
    settings: { mapMode: s.mapMode, ui: s.settings },
  };
}

export function applyProject(p: Project) {
  const st = p.state ?? {};
  const layers = Array.isArray(st.layers) ? (st.layers as MapLayer[]) : [];
  const view = st.view as { center: [number, number]; zoom: number; bearing: number; pitch: number } | undefined;
  const settings = (st.settings ?? {}) as { mapMode?: "2d" | "globe" };
  useApp.setState((s) => ({
    projectId: p.id,
    projectName: p.name,
    layers,
    aoi: (st.aoi as Aoi | null) ?? null,
    view: view && Array.isArray(view.center) ? view : s.view,
    mapMode: settings.mapMode ?? s.mapMode,
    history: { past: [], future: [] },
    selectedLayerId: null,
    rightPanel: null,
    scenes: [],
    selectedSceneId: null,
  }));
  // Xarita saqlangan ko'rinishga o'tadi: AOI yoki birinchi qatlam chegarasiga.
  const b = (st.aoi as Aoi | null)?.info?.bbox ?? layers.find((l) => l.bounds)?.bounds;
  if (b) useApp.getState().zoomTo(b as [number, number, number, number]);
}

export function newProject() {
  useApp.setState({
    projectId: null,
    projectName: tr("Yangi loyiha"),
    layers: [],
    aoi: null,
    history: { past: [], future: [] },
    selectedLayerId: null,
    rightPanel: null,
    scenes: [],
    selectedSceneId: null,
  });
}

/** Saqlaydi: id bo'lsa PUT, bo'lmasa POST. Muvaffaqiyatli bo'lsa loyihani qaytaradi. */
export async function saveProject(silent = false): Promise<Project | null> {
  const s = useApp.getState();
  const body = { name: s.projectName.trim() || tr("Nomsiz loyiha"), state: buildState() };
  try {
    const p = s.projectId ? await api.saveProject(s.projectId, body) : await api.createProject(body);
    useApp.setState({ projectId: p.id, projectName: p.name });
    try { localStorage.setItem("rslab.lastProject", p.id); } catch { /* localStorage yo'q */ }
    if (!silent) s.toast("success", tr("Loyiha saqlandi: {0}", [p.name]));
    return p;
  } catch (e) {
    s.toast("error", tr("Loyihani saqlab bo'lmadi: {0}", [errorText(e)]));
    return null;
  }
}

export async function openProject(id: string) {
  const s = useApp.getState();
  try {
    const p = await api.project(id);
    applyProject(p);
    try { localStorage.setItem("rslab.lastProject", p.id); } catch { /* */ }
    s.toast("info", tr("Loyiha ochildi: {0}", [p.name]));
  } catch (e) {
    s.toast("error", tr("Loyihani ochib bo'lmadi: {0}", [errorText(e)]));
  }
}
