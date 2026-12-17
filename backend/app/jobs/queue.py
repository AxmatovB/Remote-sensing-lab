"""Navbatga qo'yish, kesh, bekor qilish."""
from __future__ import annotations

import logging
import uuid

from sqlalchemy import text

from ..db import engine, jdump, q
from ..tools.base import ToolError
from . import inputs as inp
from .store import JOB_COLS, TERMINAL, get_job_row, job_out

log = logging.getLogger(__name__)


class JobStateError(ToolError):
    """Vazifa holati amalga ruxsat bermaydi (masalan, tugagan vazifani bekor qilish)."""


def find_cached(cache_key: str) -> dict | None:
    """Shu cache_key bilan 'done' vazifa bo'lsa va uning barcha chiqish datasetlari hali mavjud bo'lsa — qaytaradi."""
    rows = q(f"""SELECT {JOB_COLS} FROM job WHERE cache_key = :k AND status = 'done'
                 ORDER BY finished_at DESC NULLS LAST LIMIT 5""", k=cache_key).mappings().all()
    for row in rows:
        outs = list(((row["result"] or {}).get("outputs") or {}).values())
        if outs:
            n = q("SELECT count(*) FROM dataset WHERE id = ANY(CAST(:ids AS uuid[]))", ids=outs).scalar()
            if n != len(outs):
                continue
            from .store import abs_path
            paths = q("SELECT path FROM dataset WHERE id = ANY(CAST(:ids AS uuid[]))", ids=outs).scalars().all()
            if not all(abs_path(p).exists() for p in paths):
                continue
        return dict(row)
    return None


def find_inflight(cache_key: str) -> dict | None:
    row = q(f"""SELECT {JOB_COLS} FROM job WHERE cache_key = :k AND status IN ('queued', 'running')
                AND NOT cancel_requested ORDER BY created_at LIMIT 1""", k=cache_key).mappings().first()
    return dict(row) if row else None


def insert_job(conn, *, tool_id: str, inputs: dict, params: dict, cache_key: str | None, heavy: bool,
               project_id: str | None, status: str = "queued", pipeline_run_id: str | None = None,
               pipeline_step: str | None = None, cached_from: dict | None = None, message: str | None = None) -> str:
    jid = str(uuid.uuid4())
    result, exec_ms, progress = {}, None, 0
    if cached_from:
        result = cached_from["result"]
        exec_ms = 0
        progress = 100
        status = "done"
        message = message or "Natija keshdan olindi (xuddi shu algoritm, kirish va parametrlar avval hisoblangan)."
    conn.execute(text("""INSERT INTO job (id, project_id, tool_id, status, params, inputs, cache_key, heavy, progress,
                message, pipeline_run_id, pipeline_step, result, exec_ms, cached_from, started_at, finished_at)
            VALUES (:id, :project_id, :tool_id, :status, CAST(:params AS jsonb), CAST(:inputs AS jsonb), :ck, :heavy,
                :progress, :message, :run, :step, CAST(:result AS jsonb), :exec_ms, :cached_from,
                CASE WHEN :done THEN now() ELSE NULL END, CASE WHEN :done THEN now() ELSE NULL END)"""),
                 dict(id=jid, project_id=project_id, tool_id=tool_id, status=status, params=jdump(params),
                      inputs=jdump(inputs), ck=cache_key, heavy=heavy, progress=progress, message=message,
                      run=pipeline_run_id, step=pipeline_step, result=jdump(result), exec_ms=exec_ms,
                      cached_from=cached_from["id"] if cached_from else None, done=bool(cached_from)))
    if status == "queued":
        conn.execute(text("SELECT pg_notify('rslab_jobs', :id)"), {"id": jid})
    return jid


def enqueue(tool_id: str, inputs: dict | None, params: dict | None, project_id: str | None = None) -> dict:
    """Kirishlarni tekshiradi, keshni qidiradi va vazifani navbatga qo'yadi. Job (API ko'rinishi) qaytaradi."""
    prep = inp.prepare(tool_id, inputs, params)
    cached = find_cached(prep["cache_key"])
    if cached:
        return job_out(cached, cached=True)
    inflight = find_inflight(prep["cache_key"])
    if inflight:
        out = job_out(inflight)
        out["deduplicated"] = True
        return out
    with engine().begin() as conn:
        jid = insert_job(conn, tool_id=tool_id, inputs=prep["inputs"], params=prep["params"],
                         cache_key=prep["cache_key"], heavy=prep["heavy"], project_id=project_id)
    return job_out(get_job_row(jid))


def cancel(job_id: str) -> dict:
    row = get_job_row(job_id)
    if row is None:
        raise KeyError(job_id)
    if row["status"] in TERMINAL:
        raise JobStateError(f"Vazifa allaqachon yakunlangan (holati: {row['status']}), uni bekor qilib bo'lmaydi.")
    with engine().begin() as conn:
        # navbatdagi yoki kutayotgan vazifa darhol bekor qilinadi
        n = conn.execute(text("""UPDATE job SET status = 'cancelled', cancel_requested = true,
                    cancel_requested_at = now(), finished_at = now(), message = 'Foydalanuvchi bekor qildi',
                    error = 'Foydalanuvchi tomonidan bekor qilindi.'
                 WHERE id = :id AND status IN ('queued', 'waiting')"""), {"id": job_id}).rowcount
        if not n:
            conn.execute(text("""UPDATE job SET cancel_requested = true,
                    cancel_requested_at = COALESCE(cancel_requested_at, now()),
                    message = 'Bekor qilish so''raldi, algoritm to''xtashini kutyapmiz...'
                 WHERE id = :id AND status = 'running'"""), {"id": job_id})
    if n:
        from . import pipeline
        pipeline.on_job_finished(job_id)
    return job_out(get_job_row(job_id))


def list_jobs(project_id: str | None, status: str | None, limit: int, offset: int,
              pipeline_run_id: str | None = None) -> dict:
    where, params = [], {"limit": limit, "offset": offset}
    if project_id:
        where.append("project_id = CAST(:project_id AS uuid)")
        params["project_id"] = project_id
    if status:
        sts = [s.strip() for s in status.split(",") if s.strip()]
        where.append("status = ANY(:statuses)")
        params["statuses"] = sts
    if pipeline_run_id:
        where.append("pipeline_run_id = CAST(:run AS uuid)")
        params["run"] = pipeline_run_id
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = q(f"SELECT count(*) FROM job {w}", **params).scalar()
    rows = q(f"SELECT {JOB_COLS} FROM job {w} ORDER BY created_at DESC LIMIT :limit OFFSET :offset",
             **params).mappings().all()
    return {"items": [job_out(r) for r in rows], "total": total, "limit": limit, "offset": offset}
