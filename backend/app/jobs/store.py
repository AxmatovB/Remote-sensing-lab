"""DB qatorlarini API ko'rinishiga o'girish, dataset/job o'qish, storage yo'llari."""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from ..config import get_settings
from ..db import jdump, q

JOB_COLS = """id::text AS id, project_id::text AS project_id, tool_id, status, params, inputs, cache_key, progress,
    message, pipeline_run_id::text AS pipeline_run_id, pipeline_step, cancel_requested, cancel_requested_at, worker,
    created_at, started_at, finished_at, exec_ms, error, log, result, heavy, cached_from::text AS cached_from"""

DATASET_COLS = """id::text AS id, project_id::text AS project_id, name, kind, format, path, crs, bands, width, height,
    pixel_size, stats, style, provenance, job_id::text AS job_id, created_at,
    CASE WHEN bounds IS NULL THEN NULL ELSE
      json_build_array(ST_XMin(bounds), ST_YMin(bounds), ST_XMax(bounds), ST_YMax(bounds)) END AS bounds_lonlat"""

TERMINAL = ("done", "failed", "cancelled")


def is_uuid(v: Any) -> bool:
    if not isinstance(v, str):
        return False
    try:
        uuid.UUID(v)
        return True
    except ValueError:
        return False


def _iso(v):
    return v.isoformat() if v is not None else None


def job_out(row: dict, cached: bool = False) -> dict:
    r = dict(row)
    return {
        "id": r["id"], "tool_id": r["tool_id"], "status": r["status"], "progress": float(r["progress"] or 0),
        "message": r["message"], "params": r["params"] or {}, "inputs": r["inputs"] or {},
        "cached": bool(cached or r.get("cached_from")), "heavy": bool(r.get("heavy")),
        "project_id": r["project_id"], "pipeline_run_id": r["pipeline_run_id"], "pipeline_step": r["pipeline_step"],
        "cancel_requested": bool(r["cancel_requested"]), "worker": r["worker"],
        "created_at": _iso(r["created_at"]), "started_at": _iso(r["started_at"]),
        "finished_at": _iso(r["finished_at"]), "exec_ms": r["exec_ms"], "error": r["error"],
        "log": r["log"] or [], "result": r["result"] or {}, "cache_key": r.get("cache_key"),
        "cached_from": r.get("cached_from"),
    }


def get_job_row(job_id: str) -> dict | None:
    if not is_uuid(job_id):
        return None
    row = q(f"SELECT {JOB_COLS} FROM job WHERE id = :id", id=job_id).mappings().first()
    return dict(row) if row else None


def dataset_out(row: dict) -> dict:
    r = dict(row)
    return {
        "id": r["id"], "name": r["name"], "kind": r["kind"], "format": r["format"], "crs": r["crs"],
        "bands": r["bands"] or [], "width": r["width"], "height": r["height"], "pixel_size": r["pixel_size"],
        "bounds_lonlat": r["bounds_lonlat"], "stats": r["stats"] or {}, "style": r["style"] or {},
        "provenance": r["provenance"] or {}, "job_id": r["job_id"], "project_id": r["project_id"],
        "created_at": _iso(r["created_at"]),
    }


def get_dataset_row(dataset_id: str) -> dict | None:
    if not is_uuid(dataset_id):
        return None
    row = q(f"SELECT {DATASET_COLS} FROM dataset WHERE id = :id", id=dataset_id).mappings().first()
    return dict(row) if row else None


def band_names(row: dict) -> list[str]:
    return [b.get("name") for b in (row.get("bands") or []) if b.get("name")]


# --- storage yo'llari ---
def storage_dir() -> Path:
    return get_settings().storage_dir


def rel_path(p: Path | str) -> str:
    """Storage ichidagi nisbiy yo'l (DB'da shunday saqlanadi)."""
    p = Path(p).resolve()
    return p.relative_to(storage_dir()).as_posix()


def abs_path(rel: str) -> Path:
    """Nisbiy yo'lni storage ichidagi absolyut yo'lga aylantiradi. Path traversal'ni rad etadi."""
    base = storage_dir()
    p = (base / rel).resolve()
    if not p.is_relative_to(base):
        raise PermissionError("Ruxsat etilmagan fayl yo'li")
    return p


def insert_dataset(rec: dict, *, job_id: str | None, project_id: str | None, conn=None) -> str:
    """ToolContext.save_raster/save_vector yozuvini yoki yuklangan fayl yozuvini `dataset` jadvaliga qo'shadi."""
    from sqlalchemy import text
    b = rec.get("bounds_lonlat")
    params = dict(
        id=rec["id"], project_id=project_id, name=str(rec.get("name") or rec.get("output") or "dataset")[:200],
        kind=rec["kind"], format=rec.get("format") or ("GTiff" if rec["kind"] == "raster" else "GeoJSON"),
        path=rel_path(rec["path"]), crs=rec.get("crs"), bands=jdump(rec.get("bands") or []),
        width=rec.get("width"), height=rec.get("height"), pixel_size=rec.get("pixel_size"),
        has_b=b is not None, x0=b[0] if b else 0, y0=b[1] if b else 0, x1=b[2] if b else 0, y1=b[3] if b else 0,
        stats=jdump(rec.get("stats") or {}), style=jdump(rec.get("style") or {}),
        prov=jdump(rec.get("provenance") or {}), job_id=job_id,
    )
    sql = text("""INSERT INTO dataset (id, project_id, name, kind, format, path, crs, bands, width, height, pixel_size,
                  bounds, stats, style, provenance, job_id)
           VALUES (:id, :project_id, :name, :kind, :format, :path, :crs, CAST(:bands AS jsonb), :width, :height,
                  :pixel_size,
                  CASE WHEN :has_b THEN ST_MakeEnvelope(:x0, :y0, :x1, :y1, 4326) ELSE NULL END,
                  CAST(:stats AS jsonb), CAST(:style AS jsonb), CAST(:prov AS jsonb), :job_id)""")
    if conn is not None:
        conn.execute(sql, params)
    else:
        from ..db import engine
        with engine().begin() as c:
            c.execute(sql, params)
    return rec["id"]
