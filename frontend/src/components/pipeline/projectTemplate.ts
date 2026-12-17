"use client";
// "Real loyihalar" uchun ikki sanali pipeline shabloni (faqat tugunlar to'ldiriladi — hech narsa avtomatik ishga tushmaydi):
//   A: data.acquire → raster.cloudmask → indices.<X> → classify.threshold → stats.class_area
//   B: data.acquire → raster.cloudmask → indices.<X> → classify.threshold → stats.class_area
//   A+B: change.index_difference (maskalangan reflectance'lar), change.landcover (ikki sinflar rasteri)
import type { Edge } from "@xyflow/react";
import type { ToolSpec } from "@/lib/types";
import type { RealProject } from "@/components/learn/projectData";
import { initialValues, type StepNode } from "./graph";

interface NodeDef { id: string; tool: string; level: number; row: number; values?: Record<string, unknown> }
interface EdgeDef { from: string; out: string; to: string; inp: string }

export function buildProjectTemplate(p: RealProject, tools: ToolSpec[], scenes: { A?: string; B?: string }): { nodes: StepNode[]; edges: Edge[]; missing: string[] } {
  const ix = `indices.${p.index}`;
  const thr = { ...(p.threshold.breaks ? { breaks: p.threshold.breaks } : {}), ...(p.threshold.labels ? { labels: p.threshold.labels } : {}) };
  const acq = (sid?: string) => ({ resolution: p.resolution, include_qa: true, cloud_mask: false, ...(sid ? { scene: sid } : {}) });
  const defs: NodeDef[] = [
    { id: "a_acquire", tool: "data.acquire", level: 0, row: 0, values: acq(scenes.A) },
    { id: "a_mask", tool: "raster.cloudmask", level: 1, row: 0 },
    { id: "a_index", tool: ix, level: 2, row: 0 },
    { id: "a_classes", tool: "classify.threshold", level: 3, row: 0, values: thr },
    { id: "a_area", tool: "stats.class_area", level: 4, row: 0 },
    { id: "b_acquire", tool: "data.acquire", level: 0, row: 2, values: acq(scenes.B) },
    { id: "b_mask", tool: "raster.cloudmask", level: 1, row: 2 },
    { id: "b_index", tool: ix, level: 2, row: 2 },
    { id: "b_classes", tool: "classify.threshold", level: 3, row: 2, values: thr },
    { id: "b_area", tool: "stats.class_area", level: 4, row: 2 },
    { id: "ab_diff", tool: "change.index_difference", level: 2, row: 1, values: { index: p.index } },
    { id: "ab_landcover", tool: "change.landcover", level: 4, row: 1, values: { mode: "from_to" } },
  ];
  const outIx = p.index;   // indices.<x> chiqishi nomi = indeks nomi (backend tools/indices.py)
  const edgeDefs: EdgeDef[] = [];
  for (const k of ["a", "b"]) {
    edgeDefs.push(
      { from: `${k}_acquire`, out: "reflectance", to: `${k}_mask`, inp: "input" },
      { from: `${k}_mask`, out: "masked", to: `${k}_index`, inp: "input" },
      { from: `${k}_index`, out: outIx, to: `${k}_classes`, inp: "raster" },
      { from: `${k}_classes`, out: "classes", to: `${k}_area`, inp: "raster" },
    );
  }
  edgeDefs.push(
    { from: "a_mask", out: "masked", to: "ab_diff", inp: "before" },
    { from: "b_mask", out: "masked", to: "ab_diff", inp: "after" },
    { from: "a_classes", out: "classes", to: "ab_landcover", inp: "before" },
    { from: "b_classes", out: "classes", to: "ab_landcover", inp: "after" },
  );

  const missing = Array.from(new Set(defs.filter((d) => !tools.some((t) => t.id === d.tool)).map((d) => d.tool)));
  const nodes: StepNode[] = defs.filter((d) => !missing.includes(d.tool)).map((d) => {
    const spec = tools.find((t) => t.id === d.tool)!;
    return {
      id: d.id, type: "step",
      position: { x: 30 + d.level * 280, y: 30 + d.row * 200 },
      data: { toolId: d.tool, values: { ...initialValues(spec), ...(d.values ?? {}) }, status: "pending" },
    };
  });
  const ids = new Set(nodes.map((n) => n.id));
  const edges: Edge[] = edgeDefs
    .filter((e) => ids.has(e.from) && ids.has(e.to))
    // chiqish/kirish nomlari serverdagi spetsifikatsiyaga mosligini tekshiramiz (mos kelmasa qirra qo'yilmaydi)
    .filter((e) => {
      const src = tools.find((t) => t.id === defs.find((d) => d.id === e.from)!.tool);
      const dst = tools.find((t) => t.id === defs.find((d) => d.id === e.to)!.tool);
      return !!src?.outputs.some((o) => o.name === e.out) && !!dst?.params.some((x) => x.name === e.inp);
    })
    .map((e) => ({ id: `${e.from}.${e.out}->${e.to}.${e.inp}`, source: e.from, sourceHandle: e.out, target: e.to, targetHandle: e.inp }));
  return { nodes, edges, missing };
}
