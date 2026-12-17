"""Worker supervisor: `python -m app.jobs.worker`

Tuzilishi:
- supervisor (shu jarayon) RSLAB_WORKERS ta worker jarayonini (multiprocessing, "spawn") ishga tushiradi va kuzatadi;
- har bir worker navbatdan vazifani `SELECT ... FOR UPDATE SKIP LOCKED` bilan oladi va tool'ni O'Z jarayonida
  bajaradi (og'ir raster hisoblash API jarayonida hech qachon bajarilmaydi);
- og'ir vazifalar (Tool.heavy=True) bir vaqtda RSLAB_HEAVY_WORKERS tadan oshmaydi — buni olish (claim)
  tranzaksiyasidagi advisory lock + hisoblash kafolatlaydi (worker o'ldirilsa ham "semafor" oqib ketmaydi);
- supervisor: vaqt limitidan (RSLAB_JOB_TIMEOUT_S) oshgan yoki bekor qilish so'ralganiga RSLAB_CANCEL_GRACE_S
  soniyadan oshgan vazifaning jarayonini o'ldiradi, vazifani failed/cancelled qiladi va yangi worker ochadi;
- kutilmaganda o'lgan worker'ning vazifasi failed bo'ladi; supervisor ishga tushganda o'lik supervisor'lardan
  qolgan 'running' vazifalar ham failed qilinadi;
- heartbeat `worker_heartbeat` jadvaliga yoziladi (/api/health ko'rsatadi);
- har RSLAB_CLEANUP_INTERVAL_MIN daqiqada storage tozalanadi (app/jobs/cleanup.py, alohida oqimda).
"""
from __future__ import annotations

import logging
import multiprocessing as mp
import os
import signal
import socket
import sys
import time
import uuid

from sqlalchemy import text

from ..config import get_settings
from ..db import engine, init_db, jdump, q

log = logging.getLogger("rslab.worker")

STALE_AFTER_S = 30.0


# ======================================================================== worker jarayoni
def _claim(sup_id: str, name: str, heavy_limit: int) -> str | None:
    with engine().begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:s))"), {"s": sup_id})
        running_heavy = conn.execute(text("""SELECT count(*) FROM job WHERE status = 'running' AND heavy
                                             AND split_part(worker, '/', 1) = :s"""), {"s": sup_id}).scalar()
        allow_heavy = running_heavy < heavy_limit
        row = conn.execute(text("""SELECT id::text FROM job WHERE status = 'queued' AND (:ah OR NOT heavy)
                                   ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1"""),
                           {"ah": allow_heavy}).first()
        if not row:
            return None
        conn.execute(text("""UPDATE job SET status = 'running', worker = :w, started_at = now(), heartbeat_at = now(),
                             progress = 0, message = 'Bajarilmoqda', error = NULL WHERE id = :id"""),
                     {"w": name, "id": row[0]})
        return row[0]


def worker_main(sup_id: str, slot: int, parent_pid: int) -> None:
    """Bitta worker jarayoni: navbatdan vazifa oladi va bajaradi."""
    logging.basicConfig(level=logging.INFO, format=f"%(asctime)s [w{slot}] %(levelname)s %(name)s: %(message)s")
    signal.signal(signal.SIGINT, signal.SIG_IGN)       # Ctrl+C ni supervisor boshqaradi
    from ..tools import registry
    from .runner import run_job
    registry.load_all()
    s = get_settings()
    name = f"{sup_id}/w{slot}/{os.getpid()}"
    log.info("Worker ishga tushdi: %s", name)
    while True:
        if os.getppid() != parent_pid:
            log.warning("Supervisor yo'q — worker to'xtaydi")
            return
        try:
            jid = _claim(sup_id, name, s.heavy_workers)
        except Exception:  # noqa: BLE001
            log.exception("Navbatdan olishda xato")
            time.sleep(2)
            continue
        if not jid:
            time.sleep(s.worker_poll_s)
            continue
        log.info("Vazifa olindi: %s", jid)
        try:
            st = run_job(jid)
            log.info("Vazifa %s: %s", jid, st)
        except Exception:  # noqa: BLE001 — run_job xatolarni o'zi saqlaydi; bu faqat favqulodda holat
            log.exception("run_job kutilmagan xato")


# ======================================================================== supervisor
class Supervisor:
    def __init__(self):
        self.s = get_settings()
        self.id = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self.ctx = mp.get_context("spawn")
        self.procs: dict[int, mp.Process] = {}
        self.stopping = False
        self._last_hb = 0.0
        self._last_reconcile = 0.0
        self._cleanup_thread = None
        # birinchi storage tozalash ishga tushgandan 2 daqiqa keyin, keyin har RSLAB_CLEANUP_INTERVAL_MIN
        self._next_cleanup = time.monotonic() + 120.0
        self.n = max(1, int(self.s.workers))
        self.heavy = max(0, min(int(self.s.heavy_workers), self.n))

    # --- ishga tushirish / to'xtatish
    def start(self) -> None:
        init_db()
        self.heartbeat()
        self.fail_stale(on_start=True)
        for slot in range(self.n):
            self.spawn(slot)
        log.info("Supervisor %s: %d worker (og'ir vazifalar uchun %d), timeout %ss", self.id, self.n, self.heavy,
                 self.s.job_timeout_s)

    def spawn(self, slot: int) -> None:
        # `python -m app.jobs.worker` da bu modul __main__ bo'ladi; spawn uchun funksiyani paket nomi orqali olamiz
        from . import worker as _mod
        p = self.ctx.Process(target=_mod.worker_main, args=(self.id, slot, os.getpid()), name=f"rslab-worker-{slot}")
        p.start()
        self.procs[slot] = p

    def _name_prefix(self, slot: int, p: mp.Process) -> str:
        return f"{self.id}/w{slot}/{p.pid}"

    def stop(self, *_):
        self.stopping = True

    def shutdown(self) -> None:
        log.info("Supervisor to'xtatilmoqda...")
        for p in self.procs.values():
            if p.is_alive():
                p.terminate()
        deadline = time.time() + 10
        for p in self.procs.values():
            p.join(max(0.1, deadline - time.time()))
            if p.is_alive():
                p.kill()
                p.join(1)
        # to'xtatilgan worker'lardagi vazifalar navbatga qaytariladi (keyingi ishga tushishda qayta bajariladi)
        q("""UPDATE job SET status = 'queued', worker = NULL, started_at = NULL, progress = 0,
                message = 'Worker to''xtatildi — vazifa navbatga qaytarildi',
                log = log || CAST(:l AS jsonb)
             WHERE status = 'running' AND split_part(worker, '/', 1) = :s AND NOT cancel_requested""",
          s=self.id, l=jdump([{"t": 0, "level": "warning", "msg": "Worker to'xtatildi, vazifa qayta navbatga qo'yildi."}]))
        q("""UPDATE job SET status = 'cancelled', finished_at = now(), error = 'Foydalanuvchi tomonidan bekor qilindi.'
             WHERE status = 'running' AND split_part(worker, '/', 1) = :s AND cancel_requested""", s=self.id)
        q("DELETE FROM worker_heartbeat WHERE id = :id", id=self.id)

    # --- kuzatuv
    def heartbeat(self) -> None:
        info = {"workers": self.n, "heavy_workers": self.heavy, "timeout_s": self.s.job_timeout_s,
                "alive": sum(1 for p in self.procs.values() if p.is_alive()), "pids": [p.pid for p in self.procs.values()]}
        q("""INSERT INTO worker_heartbeat (id, host, pid, info) VALUES (:id, :h, :pid, CAST(:i AS jsonb))
             ON CONFLICT (id) DO UPDATE SET last_seen = now(), info = EXCLUDED.info""",
          id=self.id, h=socket.gethostname(), pid=os.getpid(), i=jdump(info))
        self._last_hb = time.monotonic()

    def fail_stale(self, on_start: bool = False) -> None:
        """O'lik supervisor'lardan qolgan 'running' vazifalarni failed qiladi."""
        host = socket.gethostname()
        sups = q("SELECT id, host, pid, extract(epoch from now() - last_seen) AS age FROM worker_heartbeat").mappings().all()
        dead = set()
        for r in sups:
            if r["id"] == self.id:
                continue
            if r["age"] > max(STALE_AFTER_S, 6 * self.s.heartbeat_s):
                dead.add(r["id"])
            elif on_start and r["host"] == host and (r["pid"] == os.getpid() or not _pid_alive(r["pid"])):
                dead.add(r["id"])
        alive_ids = {r["id"] for r in sups} - dead
        rows = q("SELECT id::text AS id, worker FROM job WHERE status = 'running'").mappings().all()
        for r in rows:
            sup = (r["worker"] or "").split("/")[0]
            if sup == self.id or sup in alive_ids:
                continue
            self._mark(r["id"], "failed", "Worker jarayoni to'xtab qolgan (server qayta ishga tushirilgan yoki "
                                          "jarayon o'lgan). Vazifani qayta ishga tushiring.")
        if dead:
            q("DELETE FROM worker_heartbeat WHERE id = ANY(:ids)", ids=list(dead))

    def _mark(self, job_id: str, status: str, error: str) -> None:
        n = q("""UPDATE job SET status = :st, error = :e, finished_at = now(),
                    exec_ms = (extract(epoch from now() - started_at) * 1000)::int,
                    message = CASE WHEN :st = 'cancelled' THEN 'Bekor qilindi' ELSE 'Xato' END,
                    log = log || CAST(:l AS jsonb)
                 WHERE id = :id AND status = 'running'""",
              st=status, e=error, id=job_id,
              l=jdump([{"t": 0, "level": "error" if status == "failed" else "warning", "msg": error}])).rowcount
        if n:
            from ..jobs.runner import job_workdir
            import shutil
            shutil.rmtree(job_workdir(job_id), ignore_errors=True)
            from . import pipeline
            pipeline.on_job_finished(job_id)

    def check(self) -> None:
        # 1) o'lgan worker'lar
        for slot, p in list(self.procs.items()):
            if not p.is_alive():
                code = p.exitcode
                rows = q("""SELECT id::text AS id, cancel_requested FROM job WHERE status = 'running'
                            AND worker = :w""", w=self._name_prefix(slot, p)).mappings().all()
                for r in rows:
                    if r["cancel_requested"]:
                        self._mark(r["id"], "cancelled", "Foydalanuvchi tomonidan bekor qilindi.")
                    else:
                        self._mark(r["id"], "failed", f"Worker jarayoni kutilmaganda to'xtadi (exit code {code}). "
                                                      "Ehtimol xotira yetmadi (juda katta AOI yoki kanal soni).")
                if not self.stopping:
                    log.warning("Worker w%d to'xtadi (exit %s) — qayta ishga tushirilmoqda", slot, code)
                    self.spawn(slot)
        # 2) timeout va bekor qilish
        rows = q("""SELECT id::text AS id, worker, cancel_requested,
                        extract(epoch from now() - started_at) AS run_s,
                        extract(epoch from now() - cancel_requested_at) AS cancel_s
                    FROM job WHERE status = 'running' AND split_part(worker, '/', 1) = :s""", s=self.id).mappings().all()
        for r in rows:
            reason = None
            if r["cancel_requested"] and r["cancel_s"] is not None and r["cancel_s"] > self.s.cancel_grace_s:
                reason = ("cancelled", "Foydalanuvchi tomonidan bekor qilindi (algoritm o'zi to'xtamadi, jarayon "
                                       "majburan to'xtatildi).")
            elif r["run_s"] is not None and r["run_s"] > self.s.job_timeout_s:
                reason = ("failed", f"Vaqt limiti oshdi: vazifa {self.s.job_timeout_s} soniyadan ko'p davom etdi va "
                                    "to'xtatildi. AOI'ni kichraytiring yoki RSLAB_JOB_TIMEOUT_S ni oshiring.")
            if reason:
                self._kill_worker_of(r["worker"])
                self._mark(r["id"], *reason)
        # 3) heartbeat, eskirgan vazifalar, pipeline xavfsizlik to'ri
        now = time.monotonic()
        if now - self._last_hb >= self.s.heartbeat_s:
            self.heartbeat()
            self.fail_stale()
        if now - self._last_reconcile >= 10:
            self._last_reconcile = now
            from . import pipeline
            pipeline.reconcile_waiting()
        # 4) storage tozalash (alohida oqimda — timeout/cancel kuzatuvini to'xtatmaydi)
        self.maybe_cleanup(now)

    def maybe_cleanup(self, now: float) -> bool:
        iv = float(self.s.cleanup_interval_min or 0)
        if iv <= 0 or now < self._next_cleanup or self.stopping:
            return False
        if self._cleanup_thread is not None and self._cleanup_thread.is_alive():
            return False
        self._next_cleanup = now + iv * 60.0
        import threading

        def _run():
            try:
                from .cleanup import run_cleanup
                run_cleanup()
            except Exception:  # noqa: BLE001
                log.exception("Storage tozalashda xato")
        self._cleanup_thread = threading.Thread(target=_run, name="rslab-cleanup", daemon=True)
        self._cleanup_thread.start()
        return True

    def _kill_worker_of(self, worker_name: str | None) -> None:
        for slot, p in list(self.procs.items()):
            if worker_name and worker_name == self._name_prefix(slot, p):
                log.warning("Worker w%d (pid %s) majburan to'xtatilmoqda", slot, p.pid)
                p.kill()
                p.join(5)
                if not self.stopping:
                    self.spawn(slot)

    def loop(self) -> None:
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        try:
            while not self.stopping:
                try:
                    self.check()
                except Exception:  # noqa: BLE001
                    log.exception("Supervisor tekshiruvida xato")
                time.sleep(0.5)
        finally:
            self.shutdown()


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [supervisor] %(levelname)s %(name)s: %(message)s")
    sup = Supervisor()
    sup.start()
    sup.loop()


if __name__ == "__main__":
    sys.exit(main())
