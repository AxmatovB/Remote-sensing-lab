"""Health, ma'lumotnoma (reference), AOI tavsifi, tool'lar ro'yxati."""
from __future__ import annotations

import logging
import tempfile

from fastapi import APIRouter, Header, HTTPException

from .. import i18n
from ..config import get_settings
from ..db import json_safe, q
from ..jobs import geo
from ..schemas import AoiDescribeIn
from ..tools import registry
from ..tools.base import ToolError

log = logging.getLogger(__name__)
router = APIRouter()


@router.get("/health", tags=["system"])
def health():
    s = get_settings()
    out: dict = {"status": "ok"}
    # DB
    try:
        out["db"] = {"ok": True, "postgis": q("SELECT postgis_lib_version()").scalar(),
                     "postgres": q("SHOW server_version").scalar()}
    except Exception as e:  # noqa: BLE001
        out["db"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        out["status"] = "degraded"
    # storage
    try:
        with tempfile.NamedTemporaryFile(dir=s.storage_dir, prefix=".health_", delete=True) as f:
            f.write(b"ok")
        out["storage"] = {"ok": True, "path": str(s.storage_dir)}
    except Exception as e:  # noqa: BLE001
        out["storage"] = {"ok": False, "path": str(s.storage_dir), "error": str(e)}
        out["status"] = "degraded"
    # worker
    if out["db"]["ok"]:
        try:
            rows = q("""SELECT id, host, pid, info, last_seen, extract(epoch from now() - last_seen) AS age
                        FROM worker_heartbeat ORDER BY last_seen DESC""").mappings().all()
            alive = [r for r in rows if r["age"] <= max(30.0, 6 * s.heartbeat_s)]
            counts = dict(q("SELECT status, count(*) FROM job GROUP BY status").all())
            out["worker"] = {
                "ok": bool(alive),
                "supervisors": [{"id": r["id"], "host": r["host"], "pid": r["pid"], "info": r["info"],
                                 "last_seen": r["last_seen"].isoformat(), "age_s": round(float(r["age"]), 1)}
                                for r in alive],
                "queue": counts,
                "message": None if alive else ("Worker ishlamayapti: `python -m app.jobs.worker` ni ishga tushiring "
                                               "(yoki RSLAB_INLINE_WORKER=true)."),
            }
            if not alive:
                out["status"] = "degraded"
            out["boundaries"] = {"loaded": q("SELECT count(*) FROM admin_boundary").scalar()}
        except Exception as e:  # noqa: BLE001
            out["worker"] = {"ok": False, "error": str(e)}
            out["status"] = "degraded"
    out["tools"] = registry.status()
    out["limits"] = {"max_aoi_km2": s.max_aoi_km2, "large_aoi_km2": max(s.max_aoi_km2, s.large_aoi_km2), "max_pixels": s.max_pixels, "max_upload_mb": s.max_upload_mb,
                     "job_timeout_s": s.job_timeout_s, "workers": s.workers, "heavy_workers": s.heavy_workers,
                     "max_json_body_mb": s.max_json_body_mb, "max_vector_mb": s.max_vector_mb,
                     "max_vector_vertices": s.max_vector_vertices}
    from . import tile_cache
    out["tile_cache"] = tile_cache.stats()      # shu API jarayoni ichidagi kesh (hits/misses, ochiq fayllar)
    out["providers"] = {"cdse": bool(s.cdse_client_id and s.cdse_client_secret), "earthdata": bool(s.earthdata_token)}
    return out


# ------------------------------------------------------------------ reference
@router.get("/reference/satellites", tags=["reference"])
def ref_satellites():
    from ..catalog import sensors
    out = {"satellites": sensors.SATELLITES, "sources": sensors.SOURCES,
           "bands": {"sentinel-2": sensors.SENTINEL2_BANDS, "landsat-8-9": sensors.LANDSAT_BANDS}}
    for k in ("MODIS_LAND_BANDS", "HLS_L30_BANDS", "S2_SCL_CLASSES", "LANDSAT_QA_BITS", "DEFAULT_BANDS"):
        if hasattr(sensors, k):
            out[k.lower()] = getattr(sensors, k)
    return json_safe(out)


@router.get("/reference/indices", tags=["reference"])
def ref_indices():
    from ..engine.indices import INDICES
    return json_safe(INDICES)


@router.get("/reference/composites", tags=["reference"])
def ref_composites():
    from ..engine import composite
    return {"sentinel-2-l2a": composite.S2_PRESETS, "landsat-c2-l2": composite.LANDSAT_PRESETS}


# ------------------------------------------------------------------ AOI
@router.post("/aoi/describe", tags=["aoi"])
def aoi_describe(body: AoiDescribeIn):
    try:
        return geo.describe(body.geometry, *geo.processing_limits())
    except ToolError as e:
        raise HTTPException(422, str(e)) from e


# ------------------------------------------------------------------ tools
def _lang(lang: str | None, accept_language: str | None) -> str:
    return i18n.pick_lang(lang or accept_language)


@router.get("/tools", tags=["tools"])
def tools_list(category: str | None = None, lang: str | None = None,
               accept_language: str | None = Header(default=None)):
    lg = _lang(lang, accept_language)
    return [i18n.translate_spec(registry.tool_spec(t), lg)
            for t in registry.all_tools() if not category or t.category == category]


@router.get("/tools/{tool_id}", tags=["tools"])
def tools_get(tool_id: str, lang: str | None = None, accept_language: str | None = Header(default=None)):
    t = registry.get_tool(tool_id)
    if t is None:
        raise HTTPException(404, f"'{tool_id}' nomli algoritm topilmadi.")
    return i18n.translate_spec(registry.tool_spec(t), _lang(lang, accept_language))
