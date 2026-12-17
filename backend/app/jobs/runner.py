"""Bitta vazifani worker jarayonida bajarish: kirishlarni yuklash -> tool.run -> natijalarni saqlash."""
from __future__ import annotations

import logging
import shutil
import time
import traceback

from sqlalchemy import text

from ..db import engine, jdump, json_safe, q
from ..tools.base import Cancelled, ToolError, coerce_params
from . import inputs as inp
from .context import DbToolContext
from .store import get_job_row, insert_dataset, storage_dir

log = logging.getLogger(__name__)


def job_workdir(job_id: str):
    return storage_dir() / "jobs" / job_id


def _finish(job_id: str, status: str, *, error: str | None = None, message: str | None = None,
            logs: list | None = None, exec_ms: int | None = None, result: dict | None = None,
            only_if_running: bool = True) -> bool:
    cond = "AND status = 'running'" if only_if_running else ""
    n = q(f"""UPDATE job SET status = :st, error = :err, message = COALESCE(:msg, message),
               log = COALESCE(CAST(:log AS jsonb), log), exec_ms = COALESCE(:ms, exec_ms),
               result = COALESCE(CAST(:res AS jsonb), result), finished_at = now(),
               progress = CASE WHEN :st = 'done' THEN 100 ELSE progress END
           WHERE id = :id {cond}""",
          st=status, err=error, msg=message, log=jdump(logs) if logs is not None else None, ms=exec_ms,
          res=jdump(result) if result is not None else None, id=job_id).rowcount
    return bool(n)


def run_job(job_id: str) -> str:
    """Vazifani bajaradi (worker 'running' qilib olgandan keyin). Yakuniy holatni qaytaradi."""
    from . import pipeline
    row = get_job_row(job_id)
    if row is None or row["status"] != "running":
        return row["status"] if row else "missing"
    wd = job_workdir(job_id)
    if wd.exists():
        shutil.rmtree(wd, ignore_errors=True)
    t0 = time.perf_counter()
    ctx = None
    status = "failed"
    try:
        tool = inp.get_tool_or_raise(row["tool_id"])
        params = coerce_params(tool, row["params"] or {})
        loaded = inp.load_inputs(tool, row["inputs"] or {}, params)
        ctx = DbToolContext(tool, params, loaded, wd, job_id=job_id)
        ctx.log(f"Algoritm: {tool.name} ({tool.id}, v{tool.version})")
        ctx.check_cancelled()
        tool.run(ctx)
        ctx.progress(100, "Natijalar saqlanmoqda...")
        ctx.flush(force=True)
        _save_outputs(job_id, ctx, t0)
        status = "done"
    except _Aborted:
        status = "aborted"
    except Cancelled:
        status = "cancelled"
        logs = (ctx.logs if ctx else []) + [{"t": round(time.perf_counter() - t0, 3), "level": "warning",
                                             "msg": "Vazifa foydalanuvchi so'rovi bilan to'xtatildi."}]
        _finish(job_id, "cancelled", error="Foydalanuvchi tomonidan bekor qilindi.", message="Bekor qilindi",
                logs=logs, exec_ms=int((time.perf_counter() - t0) * 1000))
    except ToolError as e:
        logs = (ctx.logs if ctx else []) + [{"t": round(time.perf_counter() - t0, 3), "level": "error", "msg": str(e)}]
        _finish(job_id, "failed", error=str(e), message="Xato", logs=logs,
                exec_ms=int((time.perf_counter() - t0) * 1000))
    except Exception as e:  # noqa: BLE001 — har qanday xato vazifada saqlanadi, jim yutilmaydi
        tb = traceback.format_exc(limit=8)
        log.error("Vazifa %s kutilmagan xato bilan tugadi:\n%s", job_id, tb)
        msg = f"Ichki xato ({type(e).__name__}): {e}"
        logs = (ctx.logs if ctx else []) + [{"t": round(time.perf_counter() - t0, 3), "level": "error", "msg": msg},
                                            {"t": round(time.perf_counter() - t0, 3), "level": "debug", "msg": tb}]
        _finish(job_id, "failed", error=msg, message="Xato", logs=logs,
                exec_ms=int((time.perf_counter() - t0) * 1000))
    if status != "done":
        shutil.rmtree(wd, ignore_errors=True)
    if status != "aborted":
        pipeline.on_job_finished(job_id)
    return status


class _Aborted(Exception):
    pass


def _lock_project_for_save(conn, job_id: str) -> str | None:
    """Natija saqlanadigan paytdagi loyiha id'si (vazifa boshlangandagi emas!).

    Vazifa ishlayotganda loyiha o'chirilishi mumkin (DELETE /projects/{id}, `keep_data` bilan yoki usiz) — eski
    project_id bilan dataset yozish FK xatosi beradi. Qulf tartibi `delete_project` bilan bir xil (avval loyiha,
    keyin vazifa), shuning uchun deadlock bo'lmaydi:
      1) loyiha qatoriga FOR KEY SHARE — o'chirish tranzaksiyasi tugashini kutadi (yoki bizni kuttiradi);
      2) vazifa qatorini FOR UPDATE bilan qayta o'qiymiz — o'chirish bo'lgan bo'lsa project_id endi NULL.
    """
    pid = conn.execute(text("SELECT project_id::text FROM job WHERE id = :id"), {"id": job_id}).scalar()
    for _ in range(3):
        if pid is not None:
            alive = conn.execute(text("SELECT 1 FROM project WHERE id = :p FOR KEY SHARE"), {"p": pid}).first()
            if not alive:
                pid = None
        cur = conn.execute(text("SELECT project_id::text FROM job WHERE id = :id FOR UPDATE"),
                           {"id": job_id}).scalar()
        if cur == pid or cur is None:
            return None if cur is None else pid
        pid = cur          # vazifa boshqa loyihaga o'tkazilgan (kamdan-kam) — o'shani qulflab qayta tekshiramiz
    return None


def _save_outputs(job_id: str, ctx: DbToolContext, t0: float) -> None:
    """Natija datasetlari + 'done' holati bitta tranzaksiyada. Loyiha shu orada o'chirilgan bo'lsa (FK xatosi)
    datasetlar loyihasiz (project_id = NULL) saqlanadi — natija yo'qolmaydi."""
    from sqlalchemy.exc import IntegrityError
    for attempt in (1, 2):
        outputs: dict[str, str] = {}
        try:
            with engine().begin() as conn:
                pid = _lock_project_for_save(conn, job_id) if attempt == 1 else None
                if attempt == 2:
                    conn.execute(text("UPDATE job SET project_id = NULL WHERE id = :id"), {"id": job_id})
                for name, rec in ctx.outputs.items():
                    rec = json_safe(rec)
                    insert_dataset(rec, job_id=job_id, project_id=pid, conn=conn)
                    outputs[name] = rec["id"]
                ms = int((time.perf_counter() - t0) * 1000)
                ctx.log(f"Tayyor: {len(outputs)} ta natija, {ms} ms")
                res = conn.execute(text("""UPDATE job SET status = 'done', progress = 100, exec_ms = :ms,
                           result = CAST(:res AS jsonb), log = CAST(:log AS jsonb), finished_at = now(), message = :msg,
                           error = NULL
                       WHERE id = :id AND status = 'running'"""),
                                   {"ms": ms, "res": jdump({"outputs": outputs, "report": ctx.reports}),
                                    "log": jdump(ctx.logs), "msg": "Bajarildi", "id": job_id})
                if res.rowcount == 0:
                    # supervisor bu orada vazifani to'xtatgan (timeout/cancel) — natijani yozmaymiz
                    raise _Aborted()
            return
        except IntegrityError as e:
            fk = "project" in str(getattr(e, "orig", e)).lower() and "foreign key" in str(e).lower()
            if attempt == 2 or not fk:
                raise
            log.warning("Vazifa %s: loyiha saqlash paytida o'chirilgan — natija loyihasiz saqlanadi", job_id)
            ctx.logs = [x for x in ctx.logs if not str(x.get("msg", "")).startswith("Tayyor:")]
