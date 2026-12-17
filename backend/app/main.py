"""Remote Sensing Lab — FastAPI ilova.

Ishga tushirish (backend papkasidan):
    uvicorn app.main:app --reload            # API
    python -m app.jobs.worker                # worker supervisor (alohida jarayon)
yoki RSLAB_INLINE_WORKER=true bilan faqat uvicorn (ishlab chiqish uchun: supervisor subprocess bo'lib ochiladi).
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from .api import boundaries, catalog, datasets, jobs, system
from .api import training as training_api
from .config import get_settings
from .db import init_db
from .security import BodySizeLimitMiddleware, OriginGuardMiddleware
from .jobs.inputs import ToolNotFound
from .jobs.pipeline import PipelineInvalid
from .jobs.queue import JobStateError
from .tools import registry
from .tools.base import ToolError

log = logging.getLogger("rslab")
BACKEND_DIR = Path(__file__).resolve().parent.parent


def _start_inline_worker() -> subprocess.Popen | None:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    log.info("RSLAB_INLINE_WORKER=true — worker supervisor subprocess sifatida ishga tushirilmoqda")
    return subprocess.Popen([sys.executable, "-m", "app.jobs.worker"], cwd=str(BACKEND_DIR), env=env)


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    init_db()
    if s.autoload_boundaries:
        try:
            from .boundaries.loader import autoload_if_empty
            n = autoload_if_empty()
            if n:
                log.info("Ma'muriy chegaralar avtomatik yuklandi: %s ta obyekt", n)
        except Exception:  # noqa: BLE001 — chegaralarsiz ham API ishlashi kerak
            log.exception("Chegaralarni avtomatik yuklab bo'lmadi")
    registry.load_all()
    st = registry.status()
    if st["unavailable"]:
        log.warning("Yuklanmagan tool modullari: %s", st["unavailable"])
    proc = _start_inline_worker() if s.inline_worker else None
    app.state.worker_proc = proc
    try:
        yield
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(15)
            except subprocess.TimeoutExpired:
                proc.kill()


app = FastAPI(title="Remote Sensing Lab API", version="1.0", lifespan=lifespan,
              description="Masofaviy zondlash laboratoriyasi: real sun'iy yo'ldosh ma'lumotlari, Processing Toolbox, "
                          "job navbati, pipeline'lar.")

_origins = [o.strip() for o in get_settings().cors_origins.split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_credentials="*" not in _origins,
                   allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["X-Deleted-Datasets", "X-Deleted-Files", "X-Deleted-Jobs", "X-Cancelled-Jobs",
                                   "X-Detached-Jobs", "X-Detached-Datasets"])
app.add_middleware(GZipMiddleware, minimum_size=2048)
# so'rov tanasi hajmi (413) — eng tashqi qatlam, tana o'qilishidan oldin tekshiradi
app.add_middleware(BodySizeLimitMiddleware)
# CSRF: boshqa saytdan kelgan yozuvchi so'rovlar (Origin tekshiruvi) — docs/SECURITY.md
app.add_middleware(OriginGuardMiddleware, allowed=_origins, enabled=get_settings().origin_check)


# ------------------------------------------------------------------ xatolar (o'zbekcha, hech qachon jim emas)
@app.exception_handler(PipelineInvalid)
async def _pipeline_invalid(_: Request, e: PipelineInvalid):
    return JSONResponse({"detail": str(e), "errors": e.errors}, status_code=422)


@app.exception_handler(ToolNotFound)
async def _tool_not_found(_: Request, e: ToolNotFound):
    return JSONResponse({"detail": str(e)}, status_code=404)


@app.exception_handler(JobStateError)
async def _job_state(_: Request, e: JobStateError):
    return JSONResponse({"detail": str(e)}, status_code=409)


@app.exception_handler(ToolError)
async def _tool_error(_: Request, e: ToolError):
    return JSONResponse({"detail": str(e)}, status_code=422)


@app.exception_handler(RequestValidationError)
async def _validation(_: Request, e: RequestValidationError):
    errs = []
    for er in e.errors():
        loc = ".".join(str(x) for x in er.get("loc", []) if x not in ("body", "query", "path"))
        errs.append({"field": loc, "message": er.get("msg"), "type": er.get("type")})
    fields = ", ".join(x["field"] for x in errs if x["field"]) or "so'rov"
    return JSONResponse({"detail": f"So'rov noto'g'ri: {fields} maydon(lar)ini tekshiring.", "errors": errs},
                        status_code=422)


@app.exception_handler(Exception)
async def _unhandled(request: Request, e: Exception):
    log.exception("Kutilmagan xato: %s %s", request.method, request.url.path)
    return JSONResponse({"detail": f"Ichki server xatosi ({type(e).__name__}). Batafsil ma'lumot server log'ida."},
                        status_code=500)


# ------------------------------------------------------------------ router'lar
for r in (system.router, catalog.router, boundaries.router, jobs.router, datasets.router):
    app.include_router(r, prefix="/api")
app.include_router(training_api.router, prefix="/api")   # o'quv namunalari (M4)


@app.get("/", include_in_schema=False)
def root():
    return {"name": "Remote Sensing Lab API", "docs": "/docs", "health": "/api/health"}


