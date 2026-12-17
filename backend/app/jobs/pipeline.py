"""Pipeline (ish oqimi grafi): tekshirish, ishga tushirish va qadamlar orasida natijalarni uzatish.

Graf: {"nodes": [{"id", "tool_id", "params", "inputs": {param: dataset_id | scene_id | GeoJSON |
                                                         {"node": nodeId, "output": name}}}], "edges": [...]}
`edges` faqat UI uchun; bog'lanishlar `inputs` ichidagi havolalardan olinadi.

Ishga tushirish: barcha tugunlar uchun job'lar BITTA tranzaksiyada yaratiladi — kirishi tayyor tugunlar
'queued', oldingi qadamni kutayotganlari 'waiting'. Worker vazifani tugatgach `on_job_finished` bolalardagi
havolalarni hosil bo'lgan dataset id bilan almashtiradi va ularni 'queued' qiladi; ota-qadam xato bilan
tugasa, unga bog'liq barcha qadamlar tushunarli xabar bilan 'failed' bo'ladi.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import text

from ..db import engine, jdump, q
from ..tools import registry
from ..tools.base import Tool, ToolError, coerce_params
from . import inputs as inp
from .queue import find_cached, insert_job
from .store import JOB_COLS, TERMINAL, band_names, get_dataset_row, get_job_row, is_uuid, job_out

log = logging.getLogger(__name__)


class PipelineInvalid(ToolError):
    def __init__(self, errors: list[dict]):
        self.errors = errors
        super().__init__("Pipeline grafida xatolar bor: " + "; ".join(f"[{e['node']}] {e['message']}" for e in errors))


# ---------------------------------------------------------------- kanal bashorati
# Tool chiqishidagi kanallarni oldindan aytish (pipeline tekshiruvi uchun). Bilib bo'lmasa — None.
PASSTHROUGH = {"raster.clip", "raster.reproject", "raster.resample", "raster.cloudmask", "raster.mosaic",
               "enhance.histeq", "enhance.clahe", "enhance.gamma", "enhance.gaussian", "enhance.median",
               "enhance.bilateral", "enhance.dos", "enhance.stretch"}
SINGLE_BAND_PREFIXES = ("indices.", "classify.")


class BandInfo(dict):
    """{"kind": raster|vector|report, "bands": [..] | None, "certain": bool}"""


def _bands_param(tool: Tool, params: dict) -> list[str] | None:
    for p in tool.params:
        if p.type == "bands":
            v = params.get(p.name, p.default)
            if isinstance(v, list) and v:
                return [str(x) for x in v]
    return None


def predict_outputs(tool: Tool, params: dict, in_bands: dict[str, BandInfo]) -> dict[str, BandInfo]:
    first_raster = next((in_bands[p.name] for p in tool.params if p.type == "raster" and p.name in in_bands), None)
    out: dict[str, BandInfo] = {}
    for o in tool.outputs:
        info = BandInfo(kind=o.kind, bands=None, certain=False)
        if o.kind == "raster":
            if tool.id in ("data.acquire", "raster.extract_bands"):
                b = _bands_param(tool, params)
                if b:
                    qa = next((p for p in tool.params if p.name == "include_qa"), None)
                    if qa is not None and params.get("include_qa", qa.default) and "qa" not in b:
                        b = b + ["qa"]          # data.acquire: include_qa=true bo'lsa QA/SCL kanali qo'shiladi
                    info.update(bands=b, certain=True)
            elif tool.id.startswith(SINGLE_BAND_PREFIXES):
                # ToolContext.save_raster(name, ndarray) kanal nomini chiqish nomiga teng qiladi
                info.update(bands=[o.name], certain=False)
            elif tool.id in PASSTHROUGH and first_raster and first_raster.get("bands"):
                info.update(bands=list(first_raster["bands"]), certain=first_raster.get("certain", False))
        out[o.name] = info
    return out


# ---------------------------------------------------------------- tekshiruv
def _graph_dict(graph: Any) -> dict:
    if hasattr(graph, "model_dump"):
        return graph.model_dump()
    return dict(graph or {})


def _topo(nodes: dict[str, dict], deps: dict[str, set[str]]) -> tuple[list[str], set[str]]:
    indeg = {n: len(deps[n]) for n in nodes}
    children: dict[str, list[str]] = {n: [] for n in nodes}
    for n, ds in deps.items():
        for d in ds:
            children[d].append(n)
    order, ready = [], [n for n in nodes if indeg[n] == 0]
    while ready:
        n = ready.pop(0)
        order.append(n)
        for c in children[n]:
            indeg[c] -= 1
            if indeg[c] == 0:
                ready.append(c)
    cyclic = set(nodes) - set(order)
    return order, cyclic


def _norm_ref(v: dict, nodes: dict[str, dict]) -> dict:
    ref = {"node": str(v.get("node")), "output": v.get("output")}
    if not ref["output"] and ref["node"] in nodes:
        t = registry.get_tool(nodes[ref["node"]]["tool_id"])
        if t and t.outputs:
            ref["output"] = t.outputs[0].name
    return ref


def analyze(graph: Any) -> tuple[list[dict], list[str], dict[str, dict]]:
    """Grafni tekshiradi. (xatolar, topologik tartib, normallashtirilgan tugunlar) qaytaradi."""
    g = _graph_dict(graph)
    errors: list[dict] = []
    raw_nodes = g.get("nodes") or []
    if not raw_nodes:
        return [{"node": None, "message": "Pipeline bo'sh: kamida bitta qadam qo'shing."}], [], {}
    nodes: dict[str, dict] = {}
    for n in raw_nodes:
        nid = str(n.get("id") or "")
        if not nid:
            errors.append({"node": None, "message": "Har bir qadamning 'id' si bo'lishi kerak."})
            continue
        if nid in nodes:
            errors.append({"node": nid, "message": f"'{nid}' id takrorlangan."})
            continue
        nodes[nid] = {"id": nid, "tool_id": n.get("tool_id"), "params": dict(n.get("params") or {}),
                      "inputs": dict(n.get("inputs") or {})}

    tools: dict[str, Tool] = {}
    for nid, n in nodes.items():
        t = registry.get_tool(n["tool_id"] or "")
        if t is None:
            errors.append({"node": nid, "message": f"'{n['tool_id']}' algoritmi topilmadi."})
        else:
            tools[nid] = t

    deps: dict[str, set[str]] = {nid: set() for nid in nodes}
    for nid, n in nodes.items():
        for pname, v in list(n["inputs"].items()):
            vals = v if isinstance(v, list) else [v]
            new = []
            for x in vals:
                if inp.is_ref(x):
                    ref = _norm_ref(x, nodes)
                    if ref["node"] not in nodes:
                        errors.append({"node": nid, "message": f"'{pname}' kirishi mavjud bo'lmagan '{ref['node']}' "
                                                                f"qadamiga ulangan."})
                    elif ref["node"] == nid:
                        errors.append({"node": nid, "message": f"'{pname}' kirishi qadamning o'ziga ulangan."})
                    else:
                        deps[nid].add(ref["node"])
                    new.append(ref)
                else:
                    new.append(x)
            n["inputs"][pname] = new if isinstance(v, list) else new[0]

    order, cyclic = _topo(nodes, deps)
    for nid in sorted(cyclic):
        errors.append({"node": nid, "message": "Grafda sikl bor: qadamlar bir-birining natijasini kutib qolgan."})

    predicted: dict[str, dict[str, BandInfo]] = {}
    for nid in order:
        n, t = nodes[nid], tools.get(nid)
        if t is None:
            continue
        in_bands: dict[str, BandInfo] = {}
        pmap = {p.name: p for p in t.params}
        for pname in n["inputs"]:
            if pname not in pmap:
                errors.append({"node": nid, "message": f"'{t.name}' algoritmida '{pname}' nomli kirish yo'q."})
        for p in t.params:
            if p.type not in inp.INPUT_TYPES:
                continue
            v = n["inputs"].get(p.name, n["params"].get(p.name) if p.type == "aoi" else None)
            if v is None or v == "" or v == []:
                if p.required and not (p.type == "aoi" and p.default is not None):
                    errors.append({"node": nid, "message": f"'{p.label}' kirishi ulanmagan (majburiy)."})
                continue
            for x in (v if isinstance(v, list) else [v]):
                if inp.is_ref(x):
                    src = tools.get(x["node"])
                    if src is None:
                        continue
                    outs = predicted.get(x["node"], {})
                    if x["output"] not in {o.name for o in src.outputs}:
                        errors.append({"node": nid, "message": f"'{p.label}': '{src.name}' algoritmida "
                                                                f"'{x['output']}' nomli chiqish yo'q."})
                        continue
                    info = outs.get(x["output"], BandInfo(kind="raster", bands=None, certain=False))
                    if p.type == "raster" and info["kind"] != "raster":
                        errors.append({"node": nid, "message": f"'{p.label}' raster kutadi, lekin '{x['node']}' "
                                                                f"qadamining '{x['output']}' chiqishi — {info['kind']}."})
                        continue
                    if p.type == "vector" and info["kind"] not in ("vector",):
                        errors.append({"node": nid, "message": f"'{p.label}' vektor kutadi, lekin '{x['node']}' "
                                                                f"qadamining '{x['output']}' chiqishi — {info['kind']}."})
                        continue
                    if p.type == "raster":
                        _check_bands(errors, nid, t, p, info, f"'{x['node']}' qadamining natijasi", n["params"])
                        in_bands.setdefault(p.name, info)
                elif p.type == "raster":
                    row = get_dataset_row(x) if is_uuid(x) else None
                    if row is None:
                        errors.append({"node": nid, "message": f"'{p.label}': dataset topilmadi ({str(x)[:40]})."})
                        continue
                    if row["kind"] != "raster":
                        errors.append({"node": nid, "message": f"'{p.label}' raster kutadi, '{row['name']}' esa vektor."})
                        continue
                    info = BandInfo(kind="raster", bands=band_names(row), certain=True)
                    _check_bands(errors, nid, t, p, info, f"'{row['name']}' dataseti", n["params"])
                    in_bands.setdefault(p.name, info)
                elif p.type == "vector" and isinstance(x, str):
                    row = get_dataset_row(x) if is_uuid(x) else None
                    if row is None or row["kind"] != "vector":
                        errors.append({"node": nid, "message": f"'{p.label}': vektor dataset topilmadi."})
                elif p.type == "scene" and not isinstance(x, str):
                    errors.append({"node": nid, "message": f"'{p.label}' uchun sahna id kerak."})
                elif p.type == "aoi":
                    try:
                        from . import geo
                        geo.aoi_for_processing(x, p.label)
                    except ToolError as e:
                        errors.append({"node": nid, "message": str(e)})
        # oddiy parametrlar
        try:
            params = dict(n["params"])
            for p in t.params:
                if p.type == "aoi" and p.name in n["inputs"]:
                    params[p.name] = n["inputs"][p.name] if not inp.is_ref(n["inputs"][p.name]) else {"type": "Polygon"}
            coerce_params(t, params)
        except ToolError as e:
            errors.append({"node": nid, "message": str(e)})
        predicted[nid] = predict_outputs(t, n["params"], in_bands)
    return errors, order, nodes


def _check_bands(errors: list, nid: str, tool: Tool, p, info: BandInfo, what: str,
                 node_params: dict | None = None) -> None:
    from ..tools.base import required_bands
    req = required_bands(tool, p, node_params)
    if not req or info.get("bands") is None:
        return
    bands = info["bands"]
    if info.get("certain"):
        missing = [b for b in req if b not in bands]
        if missing:
            errors.append({"node": nid, "message": (
                f"'{tool.name}' uchun '{p.label}' kirishida {', '.join(missing)} kanal(lar)i kerak, lekin {what}da "
                f"faqat: {', '.join(bands) or '—'}.")})
    elif len(bands) < len(req):
        errors.append({"node": nid, "message": (
            f"'{tool.name}' uchun '{p.label}' kirishida {len(req)} ta kanal ({', '.join(req)}) kerak, lekin {what} "
            f"{len(bands)} kanalli (masalan, indeks natijasi bitta kanal).")})


def validate(graph: Any) -> dict:
    errors, _, _ = analyze(graph)
    return {"ok": not errors, "errors": errors}


# ---------------------------------------------------------------- ishga tushirish
def run(graph: Any, *, project_id: str | None = None, pipeline_id: str | None = None) -> dict:
    errors, order, nodes = analyze(graph)
    if errors:
        raise PipelineInvalid(errors)
    g = _graph_dict(graph)
    run_id = str(uuid.uuid4())
    plans: list[dict] = []
    done_outputs: dict[str, dict] = {}     # node -> outputs (keshdan olingan qadamlar uchun)
    errs: list[dict] = []
    for nid in order:
        n = nodes[nid]
        ins = _resolve_refs(n["inputs"], done_outputs)
        try:
            prep = inp.prepare(n["tool_id"], ins, n["params"], allow_refs=True)
        except ToolError as e:
            errs.append({"node": nid, "message": str(e)})
            continue
        plan = {"node": nid, "prep": prep, "cached": None}
        if not prep["unresolved"]:
            cached = find_cached(prep["cache_key"])
            if cached:
                plan["cached"] = cached
                done_outputs[nid] = (cached["result"] or {}).get("outputs") or {}
        plans.append(plan)
    if errs:
        raise PipelineInvalid(errs)

    node_jobs: dict[str, str] = {}
    with engine().begin() as conn:
        conn.execute(text("""INSERT INTO pipeline_run (id, pipeline_id, project_id, graph)
                             VALUES (:id, :pid, :proj, CAST(:g AS jsonb))"""),
                     {"id": run_id, "pid": pipeline_id, "proj": project_id, "g": jdump(g)})
        for plan in plans:
            prep = plan["prep"]
            node_jobs[plan["node"]] = insert_job(
                conn, tool_id=prep["tool"].id, inputs=prep["inputs"], params=prep["params"],
                cache_key=prep["cache_key"], heavy=prep["heavy"], project_id=project_id,
                status="waiting" if prep["unresolved"] else "queued", pipeline_run_id=run_id,
                pipeline_step=plan["node"], cached_from=plan["cached"],
                message="Oldingi qadam(lar) natijasini kutmoqda" if prep["unresolved"] else None)
        conn.execute(text("UPDATE pipeline_run SET node_jobs = CAST(:nj AS jsonb) WHERE id = :id"),
                     {"nj": jdump(node_jobs), "id": run_id})
    return run_status(run_id)


def _resolve_refs(inputs: dict, outputs_by_node: dict[str, dict]) -> dict:
    out = {}
    for k, v in inputs.items():
        vals = v if isinstance(v, list) else [v]
        new = []
        for x in vals:
            if inp.is_ref(x) and x["node"] in outputs_by_node and x.get("output") in outputs_by_node[x["node"]]:
                new.append(outputs_by_node[x["node"]][x["output"]])
            else:
                new.append(x)
        out[k] = new if isinstance(v, list) else new[0]
    return out


def run_status(run_id: str) -> dict | None:
    if not is_uuid(run_id):
        return None
    r = q("""SELECT id::text AS id, pipeline_id::text AS pipeline_id, project_id::text AS project_id, graph,
                    node_jobs, created_at FROM pipeline_run WHERE id = :id""", id=run_id).mappings().first()
    if not r:
        return None
    jobs = {row["id"]: row for row in q(f"SELECT {JOB_COLS} FROM job WHERE pipeline_run_id = :id",
                                        id=run_id).mappings().all()}
    steps, statuses = [], []
    for node in (r["graph"].get("nodes") or []):
        jid = (r["node_jobs"] or {}).get(node["id"])
        j = jobs.get(jid)
        st = j["status"] if j else "missing"
        statuses.append(st)
        steps.append({"node": node["id"], "tool_id": node.get("tool_id"), "job_id": jid,
                      "status": st, "job": job_out(j) if j else None,
                      "outputs": ((j["result"] or {}).get("outputs") or {}) if j else {}})
    if any(s in ("failed",) for s in statuses):
        agg = "failed" if all(s in TERMINAL for s in statuses) else "running"
    elif all(s == "done" for s in statuses):
        agg = "done"
    elif all(s in TERMINAL for s in statuses):
        agg = "cancelled"
    elif any(s == "running" for s in statuses) or any(s in TERMINAL for s in statuses):
        agg = "running"
    else:
        agg = "queued"
    return {"run_id": r["id"], "pipeline_id": r["pipeline_id"], "project_id": r["project_id"], "status": agg,
            "created_at": r["created_at"].isoformat(), "steps": steps,
            "jobs": [s["job"] for s in steps if s["job"]]}


# ---------------------------------------------------------------- natijani uzatish
def on_job_finished(job_id: str) -> None:
    """Tugagan (done/failed/cancelled) vazifaning pipeline'dagi bolalarini yangilaydi (rekursiv)."""
    stack = [job_id]
    seen = set()
    while stack:
        jid = stack.pop()
        if jid in seen:
            continue
        seen.add(jid)
        try:
            stack.extend(_propagate(jid))
        except Exception:  # noqa: BLE001
            log.exception("Pipeline natijasini uzatishda xato (job %s)", jid)


def _propagate(job_id: str) -> list[str]:
    parent = get_job_row(job_id)
    if not parent or not parent["pipeline_run_id"] or parent["status"] not in TERMINAL:
        return []
    run_id, step = parent["pipeline_run_id"], parent["pipeline_step"]
    children = q("""SELECT id::text FROM job WHERE pipeline_run_id = :r AND status = 'waiting'""",
                 r=run_id).scalars().all()
    finished: list[str] = []
    for cid in children:
        with engine().begin() as conn:
            row = conn.execute(text(f"SELECT {JOB_COLS} FROM job WHERE id = :id AND status = 'waiting' FOR UPDATE"),
                               {"id": cid}).mappings().first()
            if not row:
                continue
            ins = dict(row["inputs"] or {})
            refs_here = False
            fail_msg = None
            for k, v in ins.items():
                vals = v if isinstance(v, list) else [v]
                new = []
                for x in vals:
                    if inp.is_ref(x) and x["node"] == step:
                        refs_here = True
                        if parent["status"] == "done":
                            did = ((parent["result"] or {}).get("outputs") or {}).get(x.get("output"))
                            if not did:
                                fail_msg = (f"Oldingi qadam '{step}' ({parent['tool_id']}) '{x.get('output')}' "
                                            f"chiqishini yaratmadi.")
                            new.append(did or x)
                        else:
                            holat = {"failed": "xato bilan tugadi", "cancelled": "bekor qilindi"}[parent["status"]]
                            fail_msg = (f"Oldingi qadam '{step}' ({parent['tool_id']}) {holat}"
                                        + (f": {parent['error']}" if parent.get("error") else "."))
                            new.append(x)
                    else:
                        new.append(x)
                ins[k] = new if isinstance(v, list) else new[0]
            if not refs_here:
                continue
            if fail_msg:
                conn.execute(text("""UPDATE job SET status = 'failed', error = :e, message = 'Bajarilmadi',
                                     finished_at = now() WHERE id = :id"""), {"e": fail_msg, "id": cid})
                finished.append(cid)
                continue
            if inp.has_refs(ins):
                conn.execute(text("UPDATE job SET inputs = CAST(:i AS jsonb) WHERE id = :id"),
                             {"i": jdump(ins), "id": cid})
                continue
            try:
                prep = inp.prepare(row["tool_id"], ins, row["params"] or {})
            except ToolError as e:
                conn.execute(text("""UPDATE job SET status = 'failed', inputs = CAST(:i AS jsonb), error = :e,
                                     message = 'Kirish tekshiruvidan o''tmadi', finished_at = now() WHERE id = :id"""),
                             {"i": jdump(ins), "e": str(e), "id": cid})
                finished.append(cid)
                continue
            cached = find_cached(prep["cache_key"])
            if cached:
                conn.execute(text("""UPDATE job SET status = 'done', inputs = CAST(:i AS jsonb), params = CAST(:p AS jsonb),
                                     cache_key = :k, result = CAST(:res AS jsonb), cached_from = :cf, progress = 100,
                                     exec_ms = 0, started_at = now(), finished_at = now(),
                                     message = 'Natija keshdan olindi' WHERE id = :id"""),
                             {"i": jdump(prep["inputs"]), "p": jdump(prep["params"]), "k": prep["cache_key"],
                              "res": jdump(cached["result"]), "cf": cached["id"], "id": cid})
                finished.append(cid)
            else:
                conn.execute(text("""UPDATE job SET status = 'queued', inputs = CAST(:i AS jsonb), params = CAST(:p AS jsonb),
                                     cache_key = :k, heavy = :h, message = 'Navbatda', created_at = created_at
                                     WHERE id = :id"""),
                             {"i": jdump(prep["inputs"]), "p": jdump(prep["params"]), "k": prep["cache_key"],
                              "h": prep["heavy"], "id": cid})
                conn.execute(text("SELECT pg_notify('rslab_jobs', :id)"), {"id": cid})
    return finished


def reconcile_waiting() -> int:
    """Xavfsizlik to'ri: ota-qadami allaqachon tugagan, lekin hali 'waiting' turgan vazifalarni qayta ishlaydi
    (masalan, worker natijani uzatishdan oldin o'ldirilgan bo'lsa). Supervisor vaqti-vaqti bilan chaqiradi."""
    rows = q("""SELECT p.id::text FROM job p
                WHERE p.status IN ('done', 'failed', 'cancelled') AND p.pipeline_run_id IN (
                    SELECT DISTINCT pipeline_run_id FROM job WHERE status = 'waiting' AND pipeline_run_id IS NOT NULL)
             """).scalars().all()
    for pid in rows:
        on_job_finished(pid)
    return len(rows)
