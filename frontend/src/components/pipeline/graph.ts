"use client";
// Pipeline grafi: React Flow tugunlari <-> backend graf formati ({nodes:[{id, tool_id, params, inputs, position}], edges}).
// inputs[param] = dataset_id | scene_id | GeoJSON | {node: <manba tugun id>, output: <chiqish nomi>}.
import type { Edge, Node } from "@xyflow/react";
import type { PipelineGraph } from "@/lib/api";
import { useApp } from "@/lib/store";
import type { JobStatus, ToolSpec } from "@/lib/types";

export interface StepData extends Record<string, unknown> {
  toolId: string;
  values: Record<string, unknown>;     // forma qiymatlari (param nomi -> qiymat)
  status?: JobStatus | "pending";
  jobId?: string;
  progress?: number;
  error?: string | null;              // validatsiya yoki bajarilish xatosi
}
export type StepNode = Node<StepData, "step">;

export const CONNECTABLE = new Set(["raster", "vector"]);
export const connectableOutputs = (spec?: ToolSpec) => (spec?.outputs ?? []).filter((o) => o.kind === "raster" || o.kind === "vector");

export function newNodeId(nodes: { id: string }[]): string {
  let i = nodes.length + 1;
  while (nodes.some((n) => n.id === `n${i}`)) i++;
  return `n${i}`;
}

export function initialValues(spec: ToolSpec): Record<string, unknown> {
  const v: Record<string, unknown> = {};
  spec.params.forEach((p) => {
    if (p.default !== null && p.default !== undefined) v[p.name] = p.default;
    else if (p.type === "bool") v[p.name] = false;
  });
  return v;
}

/** React Flow holatidan backend grafini yasaydi. AOI = joriy AOI, sahna = tugunda tanlangan yoki joriy tanlangan sahna. */
export function toGraph(nodes: StepNode[], edges: Edge[], tools: ToolSpec[]): PipelineGraph {
  const st = useApp.getState();
  return {
    nodes: nodes.map((n) => {
      const spec = tools.find((t) => t.id === n.data.toolId);
      const inputs: Record<string, unknown> = {};
      const params: Record<string, unknown> = {};
      for (const p of spec?.params ?? []) {
        const v = n.data.values[p.name];
        if (p.type === "raster" || p.type === "vector") {
          const e = edges.find((x) => x.target === n.id && x.targetHandle === p.name);
          if (e) inputs[p.name] = { node: e.source, output: e.sourceHandle ?? "" };
          else if (typeof v === "string" && v) inputs[p.name] = v;
        } else if (p.type === "aoi") {
          if (st.aoi) inputs[p.name] = st.aoi.geometry;
        } else if (p.type === "scene") {
          const sid = (typeof v === "string" && v) || st.selectedSceneId;
          if (sid) inputs[p.name] = sid;
        } else if (p.type === "json" && typeof v === "string") {
          try { params[p.name] = JSON.parse(v); } catch { params[p.name] = v; }
        } else if (v !== "" && v !== undefined) {
          params[p.name] = v;
        }
      }
      if (!spec) Object.assign(params, n.data.values);
      return { id: n.id, tool_id: n.data.toolId, params, inputs, position: n.position };
    }),
    edges: edges.map((e) => ({ id: e.id, source: e.source, source_output: e.sourceHandle ?? "", target: e.target, target_input: e.targetHandle ?? "" })),
  };
}

/** Backend grafidan React Flow holatiga. */
export function fromGraph(g: PipelineGraph): { nodes: StepNode[]; edges: Edge[] } {
  const nodes: StepNode[] = (g.nodes ?? []).map((n, i) => {
    const values: Record<string, unknown> = { ...(n.params ?? {}) };
    for (const [k, v] of Object.entries(n.inputs ?? {})) {
      if (typeof v === "string") values[k] = v;     // dataset yoki sahna id
    }
    return { id: n.id, type: "step", position: n.position ?? { x: 40 + i * 260, y: 120 }, data: { toolId: n.tool_id, values, status: "pending" } };
  });
  const edges: Edge[] = (g.edges ?? []).map((e) => ({ id: e.id || `${e.source}.${e.source_output}->${e.target}.${e.target_input}`, source: e.source, sourceHandle: e.source_output, target: e.target, targetHandle: e.target_input }));
  // eski formatda faqat inputs ichida {node, output} bo'lsa, qirralarni tiklaymiz
  for (const n of g.nodes ?? []) {
    for (const [k, v] of Object.entries(n.inputs ?? {})) {
      if (v && typeof v === "object" && "node" in v) {
        const src = String((v as { node: unknown }).node);
        const out = String((v as { output?: unknown }).output ?? "");
        if (!edges.some((e) => e.target === n.id && e.targetHandle === k)) edges.push({ id: `${src}.${out}->${n.id}.${k}`, source: src, sourceHandle: out, target: n.id, targetHandle: k });
      }
    }
  }
  return { nodes, edges };
}

/** Topologik tartib (Kahn). Sikl bo'lsa null. */
export function topoOrder(nodes: { id: string }[], edges: Edge[]): string[] | null {
  const indeg = new Map(nodes.map((n) => [n.id, 0]));
  edges.forEach((e) => indeg.set(e.target, (indeg.get(e.target) ?? 0) + 1));
  const q = nodes.filter((n) => !indeg.get(n.id)).map((n) => n.id);
  const out: string[] = [];
  while (q.length) {
    const id = q.shift()!;
    out.push(id);
    edges.filter((e) => e.source === id).forEach((e) => {
      indeg.set(e.target, (indeg.get(e.target) ?? 0) - 1);
      if (indeg.get(e.target) === 0) q.push(e.target);
    });
  }
  return out.length === nodes.length ? out : null;
}

/** Boshlang'ich shablon: tugunlar to'ldiriladi, hech narsa ishga tushmaydi.
 *  Ilmiy jihatdan to'g'ri tartib: NDVI va K-Means bulutdan tozalangan REFLECTANCE ustida hisoblanadi;
 *  RGB kompozit + CLAHE faqat ko'rish uchun alohida shoxcha (cho'zilgan display qiymatlardan indeks hisoblanmaydi). */
export const STARTER_CHAIN = ["data.acquire", "raster.cloudmask", "indices.ndvi", "classify.kmeans", "raster.composite", "enhance.clahe"];
/** [manba indeksi, maqsad indeksi] — STARTER_CHAIN dagi tartib bo'yicha */
export const STARTER_LINKS: [number, number][] = [[0, 1], [1, 2], [2, 3], [1, 4], [4, 5]];
export const STARTER_POS: [number, number][] = [[30, 40], [320, 40], [610, 40], [900, 40], [610, 250], [900, 250]];

export function buildTemplate(chain: string[], tools: ToolSpec[], links?: [number, number][],
                              pos?: [number, number][]): { nodes: StepNode[]; edges: Edge[]; missing: string[] } {
  const missing = chain.filter((id) => !tools.some((t) => t.id === id));
  if (missing.length) links = undefined;            // shoxchali bog'lanish indekslari endi to'g'ri kelmaydi
  const kept = chain.filter((id) => !missing.includes(id));
  const nodes: StepNode[] = kept.map((id, i) => {
    const spec = tools.find((t) => t.id === id)!;
    const p = (!missing.length && pos?.[i]) || [30 + (i % 3) * 290, 40 + Math.floor(i / 3) * 210];
    return { id: `n${i + 1}`, type: "step", position: { x: p[0], y: p[1] }, data: { toolId: id, values: initialValues(spec), status: "pending" } };
  });
  const pairs: [number, number][] = links ?? kept.slice(1).map((_, i) => [i, i + 1]);
  const edges: Edge[] = [];
  for (const [a, b] of pairs) {
    const src = nodes[a], dst = nodes[b];
    if (!src || !dst) continue;
    const out = connectableOutputs(tools.find((t) => t.id === src.data.toolId))[0];
    const inp = tools.find((t) => t.id === dst.data.toolId)?.params.find((p) => p.type === "raster");
    if (out && inp) edges.push({ id: `${src.id}.${out.name}->${dst.id}.${inp.name}`, source: src.id, sourceHandle: out.name, target: dst.id, targetHandle: inp.name });
  }
  return { nodes, edges, missing };
}
