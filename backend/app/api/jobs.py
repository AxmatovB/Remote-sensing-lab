"""Vazifalar (jobs), loyihalar (projects), pipeline'lar."""
from __future__ import annotations

import logging
import shutil

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import text

from ..db import engine, jdump, q
from ..jobs import pipeline as pl
from ..jobs import queue
from ..jobs.store import get_job_row, job_out, storage_dir
from ..schemas import JobCreate, PipelineIn, PipelineRunIn, PipelineRunOptions, PipelineUpdate, ProjectIn, \
    ProjectUpdate
from .common import not_found, optional_uuid, page, require_uuid
from .datasets import NAME_ILIKE, name_pattern, remove_dataset_files

log = logging.getLogger(__name__)
router = APIRouter()
ACTIVE = ("queued", "waiting", "running")


# ------------------------------------------------------------------ jobs
@router.post("/jobs", tags=["jobs"])
def create_job(body: JobCreate):
    pid = optional_uuid(body.project_id, "Loyiha")
    if pid and not q("SELECT 1 FROM project WHERE id = :id", id=pid).first():
        raise HTTPException(422, "Ko'rsatilgan loyiha topilmadi.")
    return queue.enqueue(body.tool_id, body.inputs, body.params, project_id=pid)


@router.get("/jobs", tags=["jobs"])
def list_jobs(project_id: str | None = None, status: str | None = None, pipeline_run_id: str | None = None,
              limit: int = 50, offset: int = 0):
    lim, off = page(limit, offset)
    return queue.list_jobs(optional_uuid(project_id, "Loyiha"), status, lim, off,
                           optional_uuid(pipeline_run_id, "Pipeline run"))


@router.get("/jobs/{job_id}", tags=["jobs"])
def get_job(job_id: str):
    row = get_job_row(job_id)
    if row is None:
        raise not_found("Vazifa")
    return job_out(row)


@router.post("/jobs/{job_id}/cancel", tags=["jobs"])
def cancel_job(job_id: str):
    try:
        return queue.cancel(job_id)
    except KeyError as e:
        raise not_found("Vazifa") from e


# ------------------------------------------------------------------ projects
PROJECT_COLS = "id::text AS id, name, state, created_at, updated_at"


def _project(r) -> dict:
    return {"id": r["id"], "name": r["name"], "state": r["state"] or {}, "created_at": r["created_at"].isoformat(),
            "updated_at": r["updated_at"].isoformat()}


@router.get("/projects", tags=["projects"])
def list_projects(limit: int = 50, offset: int = 0, q_: str | None = Query(None, alias="q", max_length=200)):
    """`q` — loyiha nomi bo'yicha qidiruv (katta-kichik harf farqsiz, qism satr)."""
    lim, off = page(limit, offset)
    pat = name_pattern(q_)
    w = f"WHERE {NAME_ILIKE}" if pat else ""
    total = q(f"SELECT count(*) FROM project {w}", q=pat).scalar()
    rows = q(f"SELECT {PROJECT_COLS} FROM project {w} ORDER BY updated_at DESC LIMIT :l OFFSET :o",
             q=pat, l=lim, o=off).mappings()
    return {"items": [_project(r) for r in rows], "total": total, "limit": lim, "offset": off}


@router.post("/projects", tags=["projects"], status_code=201)
def create_project(body: ProjectIn):
    r = q(f"INSERT INTO project (name, state) VALUES (:n, CAST(:s AS jsonb)) RETURNING {PROJECT_COLS}",
          n=body.name, s=jdump(body.state)).mappings().first()
    return _project(r)


@router.get("/projects/{project_id}", tags=["projects"])
def get_project(project_id: str):
    require_uuid(project_id, "Loyiha")
    r = q(f"SELECT {PROJECT_COLS} FROM project WHERE id = :id", id=project_id).mappings().first()
    if not r:
        raise not_found("Loyiha")
    return _project(r)


@router.put("/projects/{project_id}", tags=["projects"])
def update_project(project_id: str, body: ProjectUpdate):
    require_uuid(project_id, "Loyiha")
    r = q(f"""UPDATE project SET name = COALESCE(:n, name), state = COALESCE(CAST(:s AS jsonb), state),
              updated_at = now() WHERE id = :id RETURNING {PROJECT_COLS}""",
          n=body.name, s=jdump(body.state) if body.state is not None else None, id=project_id).mappings().first()
    if not r:
        raise not_found("Loyiha")
    return _project(r)


def _project_usage(project_id: str) -> dict:
    """Loyihaga bog'liq yozuvlar soni (o'chirishdan oldin ko'rsatish uchun)."""
    r = q("""SELECT
               (SELECT count(*) FROM dataset WHERE project_id = :p
                  OR job_id IN (SELECT id FROM job WHERE project_id = :p)) AS datasets,
               (SELECT count(*) FROM job WHERE project_id = :p) AS jobs,
               (SELECT count(*) FROM job WHERE project_id = :p AND status = ANY(:act)) AS active_jobs,
               (SELECT count(*) FROM pipeline WHERE project_id = :p) AS pipelines""",
          p=project_id, act=list(ACTIVE)).mappings().first()
    return {k: int(v) for k, v in dict(r).items()}


@router.get("/projects/{project_id}/usage", tags=["projects"])
def project_usage(project_id: str):
    """Loyihani o'chirsa nima o'chishini oldindan ko'rsatadi: datasetlar, vazifalar (faol), pipeline'lar."""
    require_uuid(project_id, "Loyiha")
    if not q("SELECT 1 FROM project WHERE id = :id", id=project_id).first():
        raise not_found("Loyiha")
    return _project_usage(project_id)


@router.delete("/projects/{project_id}", tags=["projects"], status_code=204)
def delete_project(project_id: str, keep_data: bool = False):
    """Loyihani o'chiradi.

    Standart: loyihaning navbatdagi/kutayotgan/ishlayotgan vazifalari avval bekor qilinadi, keyin uning
    datasetlari (DB yozuvi + storage ichidagi fayl) va vazifalari o'chiriladi; pipeline'lari CASCADE bilan.
    Hali ishlayotgan vazifa bekor qilish so'rovini olib, loyihadan ajratiladi (worker uni to'xtatadi va yozuvi
    `cancelled` bo'lib qoladi) — ishlayotgan jarayonni yo'qotib qo'ymaslik uchun uning yozuvi o'chirilmaydi.

    `?keep_data=true`: faqat loyiha yozuvi o'chadi, datasetlar va vazifalar saqlanib, loyihadan ajratiladi
    (project_id = NULL); hech narsa bekor qilinmaydi.

    Javob 204 (tana yo'q, frontend va eski kontrakt bilan mos); natija sonlari sarlavhalarda:
    X-Deleted-Datasets, X-Deleted-Files, X-Deleted-Jobs, X-Cancelled-Jobs, X-Detached-Jobs, X-Detached-Datasets.
    O'chirishdan oldin sonlarni ko'rish: GET /projects/{id}/usage.
    """
    require_uuid(project_id, "Loyiha")
    if not q("SELECT 1 FROM project WHERE id = :id", id=project_id).first():
        raise not_found("Loyiha")
    counts = {"deleted_datasets": 0, "deleted_files": 0, "deleted_jobs": 0, "cancelled_jobs": 0,
              "detached_jobs": 0, "detached_datasets": 0}
    if keep_data:
        u = _project_usage(project_id)
        q("DELETE FROM project WHERE id = :id", id=project_id)     # FK: ON DELETE SET NULL
        counts["detached_jobs"], counts["detached_datasets"] = u["jobs"], u["datasets"]
        return _deleted_response(counts)

    # 1) faol vazifalarni bekor qilish (pipeline'dagi bog'liq qadamlar ham sababi bilan to'xtaydi)
    active = q("SELECT id::text FROM job WHERE project_id = :p AND status = ANY(:act)",
               p=project_id, act=list(ACTIVE)).scalars().all()
    for jid in active:
        try:
            queue.cancel(jid)
            counts["cancelled_jobs"] += 1
        except (KeyError, queue.JobStateError):
            pass        # shu orada tugagan

    # 2) DB: datasetlar, tugagan vazifalar, loyiha — bitta tranzaksiyada
    with engine().begin() as conn:
        conn.execute(text("SELECT id FROM project WHERE id = :p FOR UPDATE"), {"p": project_id})
        ds = conn.execute(text("""DELETE FROM dataset WHERE project_id = :p
                     OR job_id IN (SELECT id FROM job WHERE project_id = :p AND status <> 'running')
                     RETURNING id::text, path"""), {"p": project_id}).all()
        jobs = conn.execute(text("""DELETE FROM job WHERE project_id = :p AND status <> 'running'
                     RETURNING id::text"""), {"p": project_id}).scalars().all()
        counts["detached_jobs"] = conn.execute(text(
            "UPDATE job SET project_id = NULL WHERE project_id = :p AND status = 'running'"),
            {"p": project_id}).rowcount
        conn.execute(text("DELETE FROM project WHERE id = :p"), {"p": project_id})
    counts["deleted_datasets"], counts["deleted_jobs"] = len(ds), len(jobs)

    # 3) fayllar (faqat storage ichida; DB tranzaksiyasi muvaffaqiyatli bo'lgandan keyin)
    for did, rel in ds:
        if remove_dataset_files(did, rel):
            counts["deleted_files"] += 1
    jobs_dir = (storage_dir() / "jobs").resolve()
    for jid in jobs:
        wd = (jobs_dir / jid).resolve()
        if wd.parent == jobs_dir and wd.is_dir():
            shutil.rmtree(wd, ignore_errors=True)
    log.info("Loyiha %s o'chirildi: %s", project_id, counts)
    return _deleted_response(counts)


def _deleted_response(counts: dict) -> Response:
    hdr = {"X-" + "-".join(w.capitalize() for w in k.split("_")): str(v) for k, v in counts.items()}
    return Response(status_code=204, headers=hdr)


# ------------------------------------------------------------------ pipelines
PIPE_COLS = "id::text AS id, project_id::text AS project_id, name, graph, created_at, updated_at"


def _pipe(r) -> dict:
    return {"id": r["id"], "project_id": r["project_id"], "name": r["name"], "graph": r["graph"],
            "created_at": r["created_at"].isoformat(), "updated_at": r["updated_at"].isoformat()}


@router.get("/pipelines", tags=["pipelines"])
def list_pipelines(project_id: str | None = None, limit: int = 50, offset: int = 0,
                   q_: str | None = Query(None, alias="q", max_length=200)):
    """`q` — pipeline nomi bo'yicha qidiruv (katta-kichik harf farqsiz, qism satr)."""
    lim, off = page(limit, offset)
    pid = optional_uuid(project_id, "Loyiha")
    pat = name_pattern(q_)
    conds = (["project_id = CAST(:p AS uuid)"] if pid else []) + ([NAME_ILIKE] if pat else [])
    w = ("WHERE " + " AND ".join(conds)) if conds else ""
    total = q(f"SELECT count(*) FROM pipeline {w}", p=pid, q=pat).scalar()
    rows = q(f"SELECT {PIPE_COLS} FROM pipeline {w} ORDER BY updated_at DESC LIMIT :l OFFSET :o",
             p=pid, q=pat, l=lim, o=off).mappings()
    return {"items": [_pipe(r) for r in rows], "total": total, "limit": lim, "offset": off}


@router.post("/pipelines", tags=["pipelines"], status_code=201)
def create_pipeline(body: PipelineIn):
    pid = optional_uuid(body.project_id, "Loyiha")
    r = q(f"""INSERT INTO pipeline (project_id, name, graph) VALUES (:p, :n, CAST(:g AS jsonb))
              RETURNING {PIPE_COLS}""", p=pid, n=body.name, g=jdump(body.graph.model_dump())).mappings().first()
    out = _pipe(r)
    out["validation"] = pl.validate(body.graph)
    return out


@router.post("/pipelines/validate", tags=["pipelines"])
def validate_pipeline(body: PipelineRunIn):
    return pl.validate(body.graph)


@router.post("/pipelines/run", tags=["pipelines"])
def run_unsaved(body: PipelineRunIn):
    return pl.run(body.graph, project_id=optional_uuid(body.project_id, "Loyiha"))


@router.get("/pipelines/runs/{run_id}", tags=["pipelines"])
def run_status(run_id: str):
    st = pl.run_status(run_id)
    if st is None:
        raise not_found("Pipeline run")
    return st


def _get_pipe(pipeline_id: str) -> dict:
    require_uuid(pipeline_id, "Pipeline")
    r = q(f"SELECT {PIPE_COLS} FROM pipeline WHERE id = :id", id=pipeline_id).mappings().first()
    if not r:
        raise not_found("Pipeline")
    return _pipe(r)


@router.get("/pipelines/{pipeline_id}", tags=["pipelines"])
def get_pipeline(pipeline_id: str):
    return _get_pipe(pipeline_id)


@router.put("/pipelines/{pipeline_id}", tags=["pipelines"])
def update_pipeline(pipeline_id: str, body: PipelineUpdate):
    _get_pipe(pipeline_id)
    r = q(f"""UPDATE pipeline SET name = COALESCE(:n, name), graph = COALESCE(CAST(:g AS jsonb), graph),
              updated_at = now() WHERE id = :id RETURNING {PIPE_COLS}""",
          n=body.name, g=jdump(body.graph.model_dump()) if body.graph else None, id=pipeline_id).mappings().first()
    return _pipe(r)


@router.delete("/pipelines/{pipeline_id}", tags=["pipelines"], status_code=204)
def delete_pipeline(pipeline_id: str):
    require_uuid(pipeline_id, "Pipeline")
    if not q("DELETE FROM pipeline WHERE id = :id", id=pipeline_id).rowcount:
        raise not_found("Pipeline")
    return Response(status_code=204)


@router.post("/pipelines/{pipeline_id}/run", tags=["pipelines"])
def run_saved(pipeline_id: str, body: PipelineRunOptions | None = None):
    p = _get_pipe(pipeline_id)
    proj = optional_uuid(body.project_id, "Loyiha") if body and body.project_id else p["project_id"]
    return pl.run(p["graph"], project_id=proj, pipeline_id=pipeline_id)


