"use client";
import { getLocale, tr, tx } from "@/lib/i18n";
// Backend API uchun tiplangan klient (docs/API_CONTRACT.md). Barcha so'rovlar shu fayl orqali o'tadi:
// xatolar `ApiError` sifatida qaytadi (UI ularni inline yoki toast ko'rinishida ko'rsatadi),
// tarmoq uzilsa store.backendOnline = false bo'ladi va status bar "Backend bilan aloqa yo'q" deydi.
import type { Feature, FeatureCollection, Geometry } from "geojson";
import { API_BASE, useApp } from "./store";
import type { AoiInfo, Dataset, Job, LayerStyle, SceneSummary, ToolSpec } from "./types";

export const apiBase = (): string => API_BASE.replace(/\/+$/, "");

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
  get offline() { return this.status === 0; }
}

export const OFFLINE_MSG = "Backend bilan aloqa yo'q";

/** FastAPI xato javobidan o'qiladigan matn chiqaradi (422 validatsiya ro'yxati ham). */
function detailText(body: unknown, fallback: string): string {
  if (!body || typeof body !== "object") return typeof body === "string" && body ? body : fallback;
  const d = (body as { detail?: unknown; message?: unknown; error?: unknown }).detail
    ?? (body as { message?: unknown }).message ?? (body as { error?: unknown }).error;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) {
    return d.map((e) => {
      if (e && typeof e === "object") {
        const o = e as { loc?: unknown[]; msg?: string };
        const loc = Array.isArray(o.loc) ? o.loc.filter((x) => x !== "body").join(".") : "";
        return loc ? `${loc}: ${o.msg ?? ""}` : String(o.msg ?? JSON.stringify(e));
      }
      return String(e);
    }).join("; ");
  }
  if (d && typeof d === "object") {
    const m = (d as { message?: unknown }).message;
    if (typeof m === "string") return m;
    return JSON.stringify(d);
  }
  return fallback;
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) return tx(e.message);
  if (e instanceof Error) return tx(e.message);
  return String(e);
}

function markOnline(v: boolean) {
  const st = useApp.getState();
  if (st.backendOnline !== v) st.set({ backendOnline: v });
}

interface ReqOpts { method?: string; body?: unknown; form?: FormData; query?: Record<string, unknown>; signal?: AbortSignal }

export function buildUrl(path: string, query?: Record<string, unknown>): string {
  const u = `${apiBase()}${path}`;
  if (!query) return u;
  const qs = Object.entries(query)
    .filter(([, v]) => v !== undefined && v !== null && v !== "")
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(Array.isArray(v) ? v.join(",") : String(v))}`)
    .join("&");
  return qs ? `${u}?${qs}` : u;
}

export async function request<T>(path: string, o: ReqOpts = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(buildUrl(path, o.query), {
      method: o.method ?? (o.body !== undefined || o.form ? "POST" : "GET"),
      headers: o.form || o.body === undefined
        ? { "Accept-Language": getLocale() }
        : { "Content-Type": "application/json", "Accept-Language": getLocale() },
      body: o.form ?? (o.body !== undefined ? JSON.stringify(o.body) : undefined),
      signal: o.signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    markOnline(false);
    throw new ApiError(0, tr(OFFLINE_MSG));
  }
  markOnline(true);
  const ct = res.headers.get("content-type") ?? "";
  const body: unknown = res.status === 204 ? null : ct.includes("json") ? await res.json().catch(() => null) : await res.text().catch(() => "");
  if (!res.ok) {
    const fb = res.status === 404 ? tr("Topilmadi (404)") : res.status === 422 ? tr("Kiritilgan ma'lumot noto'g'ri (422)") : tr("Server xatosi ({0})", [res.status]);
    throw new ApiError(res.status, detailText(body, fb), body);
  }
  return body as T;
}

/** Ro'yxat javoblarini bir xil ko'rinishga keltiradi: massiv yoki {items, total}. */
export interface Page<T> { items: T[]; total: number }
function asPage<T>(r: unknown): Page<T> {
  if (Array.isArray(r)) return { items: r as T[], total: r.length };
  const o = (r ?? {}) as { items?: T[]; total?: number };
  const items = Array.isArray(o.items) ? o.items : [];
  return { items, total: typeof o.total === "number" ? o.total : items.length };
}

// ---------- turlar (kontraktda tavsiflangan, types.ts da yo'q) ----------
export interface Health { status?: string; db?: unknown; storage?: unknown; worker?: unknown; [k: string]: unknown }
export interface Collection { id: string; title: string; provider: string; requires_key: boolean; key_configured?: boolean; available?: boolean; note?: string; notes?: string }
export interface SearchRequest { collection: string; aoi: Geometry; start: string; end: string; max_cloud: number; limit: number }
export interface SearchResponse { provider: string; count: number; notes: string[]; scenes: SceneSummary[] }
export interface SceneDetail { scene: SceneSummary; metadata: Record<string, unknown>; provenance?: { real?: boolean; demo?: boolean } }
export interface Boundary { id: string; name: string; level: number; parent_id: string | null; bbox: number[]; source: string }
export interface CreateJob { tool_id: string; inputs: Record<string, unknown>; params: Record<string, unknown>; project_id?: string | null }
export interface Project { id: string; name: string; state: ProjectState; created_at?: string; updated_at?: string }
export interface ProjectState { view?: unknown; layers?: unknown[]; aoi?: unknown; settings?: unknown }

/** Pipeline grafi. inputs[param] = dataset_id | scene_id | GeoJSON | {node, output} (oldingi qadam chiqishi). */
export interface PipelineNode {
  id: string; tool_id: string;
  params: Record<string, unknown>;
  inputs: Record<string, unknown>;
  position?: { x: number; y: number };
}
export interface PipelineEdge { id: string; source: string; source_output: string; target: string; target_input: string }
export interface PipelineGraph { nodes: PipelineNode[]; edges: PipelineEdge[] }
export interface Pipeline { id: string; name: string; graph: PipelineGraph; created_at?: string; updated_at?: string }
export interface PipelineRunStart { run_id: string; jobs: Job[] }
export interface ValidateResult { ok: boolean; errors: { node: string | null; message: string }[] }

// ---------- endpoint'lar ----------
export const api = {
  health: () => request<Health>("/health"),

  referenceSatellites: () => request<unknown>("/reference/satellites"),
  referenceIndices: () => request<unknown>("/reference/indices"),
  referenceComposites: () => request<unknown>("/reference/composites"),

  collections: () => request<Collection[] | { items: Collection[] }>("/catalog/collections").then((r) => asPage<Collection>(r).items),
  search: (b: SearchRequest) => request<SearchResponse>("/catalog/search", { body: b }),
  scene: (id: string) => request<SceneDetail>(`/scenes/${encodeURIComponent(id)}`),
  spectrum: (id: string, lon: number, lat: number) => request<unknown>(`/scenes/${encodeURIComponent(id)}/spectrum`, { query: { lon, lat } }),

  describeAoi: (geometry: Geometry) => request<AoiInfo>("/aoi/describe", { body: { geometry } }),
  boundaries: (q: { country?: string; level?: number; parent?: string }) => request<Boundary[]>("/boundaries", { query: q }),
  boundary: (id: string) => request<Feature>(`/boundaries/${encodeURIComponent(id)}`),
  boundarySearch: (q: string) => request<Boundary[]>("/boundaries/search", { query: { q } }),

  tools: () => request<ToolSpec[] | { items: ToolSpec[] }>("/tools").then((r) => asPage<ToolSpec>(r).items),
  tool: (id: string) => request<ToolSpec>(`/tools/${encodeURIComponent(id)}`),

  createJob: (b: CreateJob) => request<Job>("/jobs", { body: b }),
  jobs: (q: { project_id?: string | null; status?: string; limit?: number; offset?: number }) =>
    request<unknown>("/jobs", { query: q }).then((r) => asPage<Job>(r)),
  job: (id: string) => request<Job>(`/jobs/${encodeURIComponent(id)}`),
  cancelJob: (id: string) => request<unknown>(`/jobs/${encodeURIComponent(id)}/cancel`, { method: "POST" }),

  datasets: (q: { project_id?: string | null; kind?: string; limit?: number; offset?: number; q?: string }) =>
    request<unknown>("/datasets", { query: q }).then((r) => asPage<Dataset>(r)),
  dataset: (id: string) => request<Dataset>(`/datasets/${encodeURIComponent(id)}`),
  patchDataset: (id: string, b: { name?: string; style?: LayerStyle }) => request<Dataset>(`/datasets/${encodeURIComponent(id)}`, { method: "PATCH", body: b }),
  deleteDataset: (id: string) => request<unknown>(`/datasets/${encodeURIComponent(id)}`, { method: "DELETE" }),
  preview: (id: string) => request<{ url: string; coordinates: number[][] }>(`/datasets/${encodeURIComponent(id)}/preview`),
  identify: (id: string, lon: number, lat: number) => request<Record<string, unknown>>(`/datasets/${encodeURIComponent(id)}/identify`, { query: { lon, lat } }),
  geojson: (id: string) => request<FeatureCollection>(`/datasets/${encodeURIComponent(id)}/geojson`),
  upload: (file: File, projectId?: string | null) => {
    const f = new FormData();
    f.append("file", file, file.name);
    if (projectId) f.append("project_id", projectId);
    return request<Dataset>("/datasets/upload", { form: f });
  },

  projects: () => request<unknown>("/projects").then((r) => asPage<Project>(r).items),
  createProject: (b: { name: string; state: ProjectState }) => request<Project>("/projects", { body: b }),
  project: (id: string) => request<Project>(`/projects/${encodeURIComponent(id)}`),
  saveProject: (id: string, b: { name: string; state: ProjectState }) => request<Project>(`/projects/${encodeURIComponent(id)}`, { method: "PUT", body: b }),
  deleteProject: (id: string) => request<unknown>(`/projects/${encodeURIComponent(id)}`, { method: "DELETE" }),

  pipelines: () => request<unknown>("/pipelines").then((r) => asPage<Pipeline>(r).items),
  createPipeline: (b: { name: string; graph: PipelineGraph; project_id?: string | null }) => request<Pipeline>("/pipelines", { body: b }),
  pipeline: (id: string) => request<Pipeline>(`/pipelines/${encodeURIComponent(id)}`),
  savePipeline: (id: string, b: { name: string; graph: PipelineGraph }) => request<Pipeline>(`/pipelines/${encodeURIComponent(id)}`, { method: "PUT", body: b }),
  deletePipeline: (id: string) => request<unknown>(`/pipelines/${encodeURIComponent(id)}`, { method: "DELETE" }),
  runPipeline: (graph: PipelineGraph, projectId?: string | null) => request<PipelineRunStart>("/pipelines/run", { body: { graph, project_id: projectId ?? null } }),
  runSavedPipeline: (id: string, projectId?: string | null) => request<PipelineRunStart>(`/pipelines/${encodeURIComponent(id)}/run`, { body: { project_id: projectId ?? null } }),
  pipelineRun: (runId: string) => request<unknown>(`/pipelines/runs/${encodeURIComponent(runId)}`),
  validatePipeline: (graph: PipelineGraph) => request<ValidateResult>("/pipelines/validate", { body: { graph } }),
};

/** XYZ tile URL (style parametrlari bilan) — xarita moduli o'zi ham yasashi mumkin. */
export function tileUrl(id: string, style?: LayerStyle): string {
  const q: Record<string, unknown> = {};
  if (style?.type === "rgb" && style.bands) q.bands = style.bands;
  if (style?.type === "singleband" && style.band) q.bands = style.band;
  if (style?.min !== undefined) q.min = style.min;
  if (style?.max !== undefined) q.max = style.max;
  if (style?.cmap) q.cmap = style.cmap;
  return buildUrl(`/datasets/${encodeURIComponent(id)}/tiles/{z}/{x}/{y}.png`, q).replace(/%7B/g, "{").replace(/%7D/g, "}");
}

export const downloadUrl = (id: string, format: "tif" | "png" | "geojson") =>
  buildUrl(`/datasets/${encodeURIComponent(id)}/download`, { format });
