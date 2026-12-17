"use client";
// Pipeline muharriri (@xyflow/react): tugunlar = algoritmlar, qirralar = chiqish → kirish.
// Tekshirish (POST /pipelines/validate), ishga tushirish (POST /pipelines/run + GET /pipelines/runs/{id}),
// saqlash/yuklash (/pipelines). Shablon faqat tugunlarni to'ldiradi — "Ishga tushirish" bosilmaguncha hech narsa bajarilmaydi.
import "@xyflow/react/dist/style.css";
import { Background, Controls, ReactFlow, ReactFlowProvider, addEdge, useEdgesState, useNodesState, type Connection, type Edge } from "@xyflow/react";
import { CheckCircle2, LayoutGrid, MapPlus, Play, Save, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Btn, IconBtn } from "@/components/ui/Button";
import { ErrorText, OfflineNotice, ProgressBar, Spinner } from "@/components/ui/Feedback";
import { Collapsible } from "@/components/ui/Section";
import { EduBlock } from "@/components/toolbox/EduBlock";
import { ParamField } from "@/components/toolbox/ToolForm";
import { useTools } from "@/components/toolbox/useTools";
import { addJobOutputsToMap } from "@/components/jobs/actions";
import { JobLog } from "@/components/jobs/JobView";
import { ApiError, api, errorText } from "@/lib/api";
import { CATEGORY_LABEL, tr, tx } from "@/lib/i18n";
import { useApp } from "@/lib/store";
import type { Job, JobStatus } from "@/lib/types";
import { STARTER_CHAIN, STARTER_LINKS, STARTER_POS, buildTemplate, connectableOutputs, fromGraph, initialValues, newNodeId, toGraph, topoOrder, type StepNode } from "./graph";
import { StepNodeView } from "./StepNode";
import { buildProjectTemplate } from "./projectTemplate";
import { useDebounced } from "@/components/ui/useDebounced";
import { projectById } from "@/components/learn/projectData";
import { useProjects } from "@/lib/projects";

const nodeTypes = { step: StepNodeView };
const TERMINAL: JobStatus[] = ["done", "failed", "cancelled"];

interface StepState { node: string; status: JobStatus; jobId?: string; progress?: number; error?: string | null; job?: Job }

/** GET /pipelines/runs/{id} javobini qadamlar ro'yxatiga keltiradi (steps[] yoki jobs[]). */
function parseRun(r: unknown): { steps: StepState[]; status?: string } {
  const o = (r ?? {}) as Record<string, unknown>;
  const arr = (Array.isArray(o.steps) ? o.steps : Array.isArray(o.jobs) ? o.jobs : Array.isArray(r) ? r : []) as Record<string, unknown>[];
  const steps: StepState[] = arr.flatMap((s) => {
    const job = (s.job && typeof s.job === "object" ? s.job : ("tool_id" in s ? s : undefined)) as Job | undefined;
    const node = String(s.node ?? s.node_id ?? s.step ?? s.pipeline_step ?? (job as unknown as Record<string, unknown> | undefined)?.pipeline_step ?? "");
    if (!node) return [];
    return [{
      node,
      status: (s.status ?? job?.status ?? "queued") as JobStatus,
      jobId: (s.job_id as string | undefined) ?? job?.id ?? (typeof s.id === "string" && "tool_id" in s ? s.id : undefined),
      progress: (s.progress as number | undefined) ?? job?.progress,
      error: (s.error as string | null | undefined) ?? job?.error,
      job: job && "tool_id" in job ? job : undefined,
    }];
  });
  return { steps, status: typeof o.status === "string" ? o.status : undefined };
}

function Palette({ onAdd }: { onAdd: (toolId: string) => void }) {
  const { tools, err, loading } = useTools();
  const [q, setQ] = useState("");
  const dq = useDebounced(q, 150);
  const list = useMemo(() => {
    const qq = dq.trim().toLowerCase();
    return tools.filter((t) => !qq || `${t.name} ${t.id}`.toLowerCase().includes(qq));
  }, [tools, dq]);
  const cats = useMemo(() => Array.from(new Set(list.map((t) => t.category))), [list]);
  return (
    <div className="w-52 shrink-0 border-r border-line flex flex-col bg-panel">
      <div className="p-2 border-b border-line"><input className="inp" type="search" aria-label={tr("Algoritm qidirish (tugun qo'shish)")} placeholder={tr("Algoritm qo'shish…")} value={q} onChange={(e) => setQ(e.target.value)} /></div>
      <div className="flex-1 overflow-auto thin-scroll text-xs">
        {loading && <div className="p-2"><Spinner /></div>}
        {err && <div className="p-2"><ErrorText>{err}</ErrorText></div>}
        {cats.map((c) => (
          <div key={c}>
            <div className="px-2 pt-2 pb-0.5 text-[10px] uppercase tracking-wide text-muted">{CATEGORY_LABEL[c] ?? c}</div>
            {list.filter((t) => t.category === c).map((t) => (
              <button key={t.id} type="button" title={tr("{0}\n\nTugun qo'shish", [t.description])} onClick={() => onAdd(t.id)} className="w-full text-left px-2 py-0.5 hover:bg-hover truncate">+ {t.name}</button>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

function NodeConfig({ node, edges, onChange, onDelete }: { node: StepNode; edges: Edge[]; onChange: (values: Record<string, unknown>) => void; onDelete: () => void }) {
  const spec = useApp((s) => s.tools.find((t) => t.id === node.data.toolId));
  const job = useApp((s) => (node.data.jobId ? s.jobs.find((j) => j.id === node.data.jobId) : undefined));
  if (!spec) return <div className="p-3 text-xs text-danger">&quot;{node.data.toolId}{tr("\" algoritmi serverda topilmadi.")}</div>;
  const set = (k: string, v: unknown) => onChange({ ...node.data.values, [k]: v });
  const basic = spec.params.filter((p) => !p.advanced);
  const adv = spec.params.filter((p) => p.advanced);
  const field = (p: (typeof spec.params)[number]) => {
    if (p.type === "raster" || p.type === "vector") {
      const e = edges.find((x) => x.target === node.id && x.targetHandle === p.name);
      if (e) return <div key={p.name}><span className="lbl">{p.label}</span><div className="text-xs border border-line rounded px-2 py-1 bg-panel-2">← {e.source} · {e.sourceHandle}</div></div>;
    }
    if (p.type === "aoi") return <div key={p.name}><span className="lbl">{p.label}</span><div className="text-[11px] text-muted">{tr("Ishga tushirilganda joriy AOI ishlatiladi.")}</div></div>;
    return <ParamField key={p.name} p={p} value={node.data.values[p.name] ?? ""} onChange={(v) => set(p.name, v)} bands={[]} />;
  };
  return (
    <div className="p-2 space-y-2.5">
      <div className="flex items-center gap-1">
        <div className="flex-1 min-w-0"><div className="text-sm font-semibold truncate">{spec.name}</div><div className="text-[10px] text-muted font-mono">{node.id} · {spec.id}</div></div>
        <IconBtn title={tr("Tugunni o'chirish")} onClick={onDelete}><Trash2 size={13} /></IconBtn>
      </div>
      <EduBlock edu={spec.edu} />
      {basic.map(field)}
      {adv.length > 0 && <Collapsible title={tr("Qo'shimcha sozlamalar ({0})", [adv.length])}><div className="space-y-2.5">{adv.map(field)}</div></Collapsible>}
      {node.data.error && <ErrorText>{tx(node.data.error)}</ErrorText>}
      {job && (
        <div className="space-y-1.5 border-t border-line pt-2">
          <ProgressBar value={job.progress} status={job.status} />
          {job.status === "done" && <Btn variant="primary" onClick={() => addJobOutputsToMap(job)}><MapPlus size={13} /> {tr("Oraliq natijani xaritaga qo'shish")}</Btn>}
          <JobLog job={job} />
        </div>
      )}
    </div>
  );
}

function EditorInner() {
  const ed = useApp((s) => s.pipelineEditor);
  const tools = useApp((s) => s.tools);
  const aoi = useApp((s) => s.aoi);
  const theme = useApp((s) => s.theme);
  const [nodes, setNodes, onNodesChange] = useNodesState<StepNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [name, setName] = useState(tr("Yangi pipeline"));
  const [pipelineId, setPipelineId] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string; list?: string[] } | null>(null);
  const [busy, setBusy] = useState<"" | "validate" | "run" | "save" | "load">("");
  const [runId, setRunId] = useState<string | null>(null);
  const runTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useTools();

  const patchNode = useCallback((id: string, p: Partial<StepNode["data"]>) => {
    setNodes((ns) => ns.map((n) => (n.id === id ? { ...n, data: { ...n.data, ...p } } : n)));
  }, [setNodes]);

  // ochilganda: saqlangan pipeline yoki shablon
  useEffect(() => {
    setMsg(null); setRunId(null); setSelected(null);
    if (ed.pipelineId) {
      setBusy("load");
      api.pipeline(ed.pipelineId).then((p) => {
        const g = fromGraph(p.graph);
        setNodes(g.nodes); setEdges(g.edges); setName(p.name); setPipelineId(p.id);
      }).catch((e) => setMsg({ kind: "err", text: errorText(e) })).finally(() => setBusy(""));
    } else if (ed.template === "starter") {
      setPipelineId(null);
      setName(tr("Sentinel-2 → NDVI → K-Means (shablon)"));
      if (!tools.length) { setNodes([]); setEdges([]); return; }
      const t = buildTemplate(STARTER_CHAIN, tools, STARTER_LINKS, STARTER_POS);
      setNodes(t.nodes); setEdges(t.edges);
      setMsg({ kind: "ok", text: tr("Shablon tugunlari qo'yildi. Parametrlarni tekshiring, so'ng \"Tekshirish\" va \"Ishga tushirish\" ni bosing."), list: t.missing.length ? [tr("Serverda yo'q algoritmlar tashlab ketildi: {0}", [t.missing.join(", ")])] : undefined });
    } else if (ed.template?.startsWith("project:")) {
      // Real loyiha shabloni: ikki sanali zanjir; A/B sahnalari loyiha yo'riqnomasida belgilangan bo'lsa qo'yiladi
      const pr = projectById(ed.template.slice("project:".length));
      setPipelineId(null);
      if (!pr) { setName(tr("Yangi pipeline")); setNodes([]); setEdges([]); setMsg({ kind: "err", text: tr("Loyiha shabloni topilmadi.") }); return; }
      setName(tr("{0} (shablon)", [pr.title]));
      if (!tools.length) { setNodes([]); setEdges([]); return; }
      const sc = useProjects.getState().scenes;
      const t = buildProjectTemplate(pr, tools, sc);
      setNodes(t.nodes); setEdges(t.edges);
      const notes: string[] = [];
      if (!sc.A || !sc.B) notes.push(tr("A va/yoki B davr sahnasi hali belgilanmagan: a_acquire va b_acquire tugunlarida sahnani tanlang (aks holda xaritada tanlangan sahna ishlatiladi)."));
      if (t.missing.length) notes.push(tr("Serverda yo'q algoritmlar tashlab ketildi: {0}", [t.missing.join(", ")]));
      setMsg({ kind: "ok", text: tr("Loyiha shabloni qo'yildi: yuqori qator — A davr, pastki — B davr, o'rtada — o'zgarish. Parametrlarni tekshiring, so'ng \"Tekshirish\" va \"Ishga tushirish\" ni bosing."), list: notes.length ? notes : undefined });
    } else {
      setPipelineId(null); setName(tr("Yangi pipeline")); setNodes([]); setEdges([]);
    }
  }, [ed.nonce, tools.length > 0]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => { if (runTimer.current) clearTimeout(runTimer.current); }, []);

  const addNode = (toolId: string) => {
    const spec = tools.find((t) => t.id === toolId);
    if (!spec) return;
    setNodes((ns) => {
      const id = newNodeId(ns);
      const maxX = ns.reduce((m, n) => Math.max(m, n.position.x), -260);
      return [...ns, { id, type: "step", position: { x: maxX + 280, y: 80 + (ns.length % 3) * 40 }, data: { toolId, values: initialValues(spec), status: "pending" } }];
    });
  };

  const onConnect = useCallback((c: Connection) => {
    setEdges((es) => addEdge({ ...c, id: `${c.source}.${c.sourceHandle}->${c.target}.${c.targetHandle}` }, es.filter((e) => !(e.target === c.target && e.targetHandle === c.targetHandle))));
  }, [setEdges]);

  const autoLayout = () => {
    const order = topoOrder(nodes, edges);
    if (!order) { setMsg({ kind: "err", text: tr("Grafda sikl bor — ulanishlarni tekshiring.") }); return; }
    const level = new Map<string, number>();
    order.forEach((id) => {
      const ins = edges.filter((e) => e.target === id).map((e) => level.get(e.source) ?? 0);
      level.set(id, ins.length ? Math.max(...ins) + 1 : 0);
    });
    const perLevel = new Map<number, number>();
    setNodes((ns) => ns.map((n) => {
      const l = level.get(n.id) ?? 0;
      const k = perLevel.get(l) ?? 0;
      perLevel.set(l, k + 1);
      return { ...n, position: { x: 30 + l * 280, y: 40 + k * 190 } };
    }));
  };

  const graph = () => toGraph(nodes, edges, tools);

  const validate = async (): Promise<boolean> => {
    setBusy("validate"); setMsg(null);
    setNodes((ns) => ns.map((n) => ({ ...n, data: { ...n.data, error: null } })));
    try {
      if (!nodes.length) { setMsg({ kind: "err", text: tr("Pipeline bo'sh — algoritm qo'shing.") }); return false; }
      if (!topoOrder(nodes, edges)) { setMsg({ kind: "err", text: tr("Grafda sikl bor.") }); return false; }
      const g = graph();
      const r = await api.validatePipeline(g);
      const byNode = new Map<string, string[]>();
      const general: string[] = [];
      // ikki sanali zanjirda ikkala data.acquire bir xil sahnani o'qisa — o'zgarish doim nol bo'ladi (ogohlantirish)
      const acq = g.nodes.filter((n) => n.tool_id === "data.acquire" && typeof n.inputs.scene === "string");
      const sameScene = acq.length > 1 && new Set(acq.map((n) => n.inputs.scene)).size < acq.length;
      if (sameScene) general.push(tr("Ogohlantirish: {0} tugunlaridan kamida ikkitasi bir xil sahnani o'qiydi — ikki sana solishtirilmaydi. Har biriga boshqa sahna tanlang.", [acq.map((n) => n.id).join(", ")]));
      for (const e of r.errors ?? []) {
        if (e.node) byNode.set(e.node, [...(byNode.get(e.node) ?? []), e.message]); else general.push(e.message);
      }
      setNodes((ns) => ns.map((n) => ({ ...n, data: { ...n.data, error: byNode.get(n.id)?.join("; ") ?? null } })));
      if (r.ok) setMsg({ kind: "ok", text: tr("Graf to'g'ri: barcha ulanishlar va kanallar mos."), list: general.length ? general : undefined });
      else setMsg({ kind: "err", text: tr("Tekshiruvda {0} ta xato topildi.", [r.errors.length]), list: [...general, ...Array.from(byNode.entries()).map(([k, v]) => `${k}: ${v.join("; ")}`)] });
      return r.ok;
    } catch (e) {
      setMsg({ kind: "err", text: errorText(e) });
      return false;
    } finally {
      setBusy("");
    }
  };

  const applySteps = useCallback((steps: StepState[]) => {
    const st = useApp.getState();
    steps.forEach((s) => { if (s.job) st.upsertJob(s.job); });
    setNodes((ns) => ns.map((n) => {
      const s = steps.find((x) => x.node === n.id);
      return s ? { ...n, data: { ...n.data, status: s.status, jobId: s.jobId ?? n.data.jobId, progress: s.progress, error: s.status === "failed" ? s.error ?? tr("xato") : n.data.error } } : n;
    }));
  }, [setNodes]);

  const pollRun = useCallback((id: string) => {
    const tick = async () => {
      try {
        const r = parseRun(await api.pipelineRun(id));
        applySteps(r.steps);
        const allDone = r.steps.length > 0 && r.steps.every((s) => TERMINAL.includes(s.status)) && (!r.status || !["running", "queued"].includes(r.status));
        if (allDone || (r.status && ["done", "failed", "cancelled"].includes(r.status))) {
          const failed = r.steps.filter((s) => s.status === "failed").length;
          setMsg(failed ? { kind: "err", text: tr("Pipeline tugadi: {0} ta qadam xato bilan.", [failed]) } : { kind: "ok", text: tr("Pipeline muvaffaqiyatli tugadi. Tugunni tanlab oraliq natijani xaritaga qo'shishingiz mumkin.") });
          setRunId(null);
          return;
        }
      } catch {
        // tarmoq xatosi — qayta urinamiz
      }
      runTimer.current = setTimeout(tick, 1500);
    };
    runTimer.current = setTimeout(tick, 800);
  }, [applySteps]);

  const run = async () => {
    if (!(await validate())) return;
    setBusy("run");
    try {
      const r = await api.runPipeline(graph(), useApp.getState().projectId);
      setRunId(r.run_id);
      const steps: StepState[] = (r.jobs ?? []).map((j) => ({ node: String((j as Job & { pipeline_step?: string }).pipeline_step ?? ""), status: j.status, jobId: j.id, progress: j.progress, error: j.error, job: j })).filter((s) => s.node);
      setNodes((ns) => ns.map((n) => ({ ...n, data: { ...n.data, status: "queued", jobId: undefined, error: null } })));
      applySteps(steps);
      setMsg({ kind: "ok", text: tr("Pipeline ishga tushirildi (run {0}).", [r.run_id.slice(0, 8)]) });
      pollRun(r.run_id);
    } catch (e) {
      // 422: {detail, errors: [{node, message}]} — tugunlarga yozamiz
      const errs = e instanceof ApiError && e.detail && typeof e.detail === "object" ? (e.detail as { errors?: { node: string | null; message: string }[] }).errors : undefined;
      if (errs?.length) {
        setNodes((ns) => ns.map((n) => ({ ...n, data: { ...n.data, error: errs.filter((x) => x.node === n.id).map((x) => x.message).join("; ") || null } })));
        setMsg({ kind: "err", text: tr("Pipeline ishga tushmadi — tugunlardagi xatolarni tuzating."), list: errs.map((x) => `${x.node ?? "graf"}: ${x.message}`) });
      } else {
        setMsg({ kind: "err", text: errorText(e) });
      }
    } finally {
      setBusy("");
    }
  };

  const save = async () => {
    setBusy("save");
    try {
      const body = { name: name.trim() || tr("Nomsiz pipeline"), graph: graph() };
      const p = pipelineId ? await api.savePipeline(pipelineId, body) : await api.createPipeline({ ...body, project_id: useApp.getState().projectId });
      setPipelineId(p.id);
      setMsg({ kind: "ok", text: tr("Saqlandi: {0}", [p.name]) });
    } catch (e) {
      setMsg({ kind: "err", text: errorText(e) });
    } finally {
      setBusy("");
    }
  };

  const close = () => useApp.getState().set({ pipelineEditor: { ...ed, open: false } });
  const selNode = nodes.find((n) => n.id === selected);

  return (
    <div className="absolute inset-0 z-30 flex flex-col bg-bg" role="region" aria-label={tr("Pipeline muharriri")}>
      <div className="h-10 flex items-center gap-1.5 px-2 border-b border-line bg-panel shrink-0">
        <span className="text-xs font-semibold text-muted mr-1">Pipeline</span>
        <input className="inp !w-64" value={name} onChange={(e) => setName(e.target.value)} aria-label={tr("Pipeline nomi")} />
        <Btn onClick={autoLayout} title={tr("Tugunlarni ulanish tartibida joylash")}><LayoutGrid size={13} />{" "}{tr("Tartiblash")}</Btn>
        <Btn onClick={validate} disabled={!!busy}>{busy === "validate" ? <Spinner /> : <CheckCircle2 size={13} />}{" "}{tr("Tekshirish")}</Btn>
        <Btn variant="primary" onClick={run} disabled={!!busy || !!runId}>{busy === "run" || runId ? <Spinner /> : <Play size={13} />} {tr("Ishga tushirish")}</Btn>
        <Btn onClick={save} disabled={!!busy}><Save size={13} />{" "}{tr("Saqlash")}</Btn>
        {!aoi && <span className="text-[11px] text-warn ml-1">{tr("AOI belgilanmagan")}</span>}
        <div className="flex-1" />
        <IconBtn title={tr("Pipeline muharririni yopish")} onClick={close}><X size={15} /></IconBtn>
      </div>
      {msg && (
        <div role="status" className={`px-3 py-1.5 text-xs border-b border-line ${msg.kind === "err" ? "text-danger" : "text-ok"}`}>
          {msg.text}
          {msg.list?.map((l, i) => <div key={i} className={msg.kind === "err" ? "text-danger" : "text-warn"}>• {l}</div>)}
        </div>
      )}
      <div className="flex-1 flex min-h-0">
        <Palette onAdd={addNode} />
        <div className="flex-1 min-w-0 relative">
          <OfflineNotice className="absolute top-2 left-2 z-10 bg-panel" />
          {busy === "load" && <div className="absolute top-2 right-2 z-10"><Spinner /></div>}
          <ReactFlow<StepNode, Edge>
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnect={onConnect}
            onNodeClick={(_, n) => setSelected(n.id)}
            onPaneClick={() => setSelected(null)}
            isValidConnection={(c) => {
              const src = nodes.find((n) => n.id === c.source);
              const tgt = nodes.find((n) => n.id === c.target);
              const out = connectableOutputs(tools.find((t) => t.id === src?.data.toolId)).find((o) => o.name === c.sourceHandle);
              const inp = tools.find((t) => t.id === tgt?.data.toolId)?.params.find((p) => p.name === c.targetHandle);
              return !!out && !!inp && out.kind === inp.type && c.source !== c.target;
            }}
            forceColorMode={theme}
            fitView
            deleteKeyCode={["Delete", "Backspace"]}
          >
            <Background gap={16} />
            <Controls showInteractive={false} />
          </ReactFlow>
          {!nodes.length && busy !== "load" && (
            <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
              <div className="text-xs text-muted text-center bg-panel border border-line rounded px-4 py-3 pointer-events-auto space-y-2">
                <div>{tr("Chapdagi ro'yxatdan algoritm qo'shing va chiqishlarni (yashil) kirishlarga (ko'k) ulang.")}</div>
                <Btn onClick={() => useApp.getState().set({ pipelineEditor: { open: true, pipelineId: null, template: "starter", nonce: Date.now() } })}>{tr("Shablonni yuklash: acquire → cloudmask → composite → CLAHE → NDVI → K-Means")}</Btn>
              </div>
            </div>
          )}
        </div>
        <div className="w-72 shrink-0 border-l border-line bg-panel overflow-auto thin-scroll">
          {selNode ? (
            <NodeConfig node={selNode} edges={edges} onChange={(values) => patchNode(selNode.id, { values })}
              onDelete={() => { setNodes((ns) => ns.filter((n) => n.id !== selNode.id)); setEdges((es) => es.filter((e) => e.source !== selNode.id && e.target !== selNode.id)); setSelected(null); }} />
          ) : (
            <div className="p-3 text-xs text-muted space-y-2">
              <div>{tr("Tugunni tanlab parametrlarini sozlang. Tugallangan tugunni tanlab, uning oraliq natijasini xaritaga qo'shish mumkin.")}</div>
              <div>{tr("Ulanmagan raster kirishlar uchun mavjud datasetni tanlang; AOI har doim joriy AOI, sahna esa tugunda tanlangan yoki Ma'lumot manbalari panelida tanlangan sahna.")}</div>
              <div>{tr("Qadamlar soni:")}{" "}{nodes.length}{tr(", ulanishlar:")}{" "}{edges.length}</div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export default function PipelineEditor() {
  return <ReactFlowProvider><EditorInner /></ReactFlowProvider>;
}
