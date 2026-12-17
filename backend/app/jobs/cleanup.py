"""Storage tozalash: `python -m app.jobs.cleanup [--dry-run] [--json]` yoki worker supervisor (davriy).

Nima o'chiriladi (faqat RSLAB_STORAGE_DIR ICHIDA):
1. **Yetim fayllar** — `uploads/`, `jobs/<id>/`, `training/` dagi, hech bir `dataset.path` ga tegishli bo'lmagan
   va `RSLAB_CLEANUP_ORPHAN_HOURS` soatdan eski fayllar (masalan, uzilib qolgan yuklash `.part` fayllari,
   DB'dan qo'lda o'chirilgan datasetlar fayllari).
2. **failed/cancelled vazifa papkalari** — vazifa tugaganidan `RSLAB_CLEANUP_FAILED_JOB_HOURS` soat o'tgach
   (ulardagi datasetga tegishli bo'lmagan fayllar).
3. **Bo'sh vazifa papkalari** (`jobs/<id>/`) — faol bo'lmagan vazifalar uchun.
4. **Preview keshi** (`previews/`) — `RSLAB_CLEANUP_PREVIEW_DAYS` kundan eski PNG/JSON, yoki dataseti
   o'chirilgan preview'lar (kerak bo'lsa qayta chiziladi).

Hech qachon o'chirilmaydi:
- `dataset.path` ga tegishli fayl va uning yon fayllari (`<fayl>.aux.xml`, `.ovr`, `.msk`);
- faol (queued / waiting / running) vazifa papkasidagi hech narsa;
- symlink'lar (kuzatilmaydi ham, o'chirilmaydi ham — `skipped_symlinks` da hisobot beriladi);
- storage ildizidagi fayllar va noma'lum papkalar (faqat yuqoridagi to'rt papka ko'riladi).
Har bir o'chirishdan oldin yo'l `resolve()` qilinib storage ichida ekanligi qayta tekshiriladi.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import stat
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..config import get_settings
from ..db import q

log = logging.getLogger("rslab.cleanup")

ACTIVE_STATUSES = ("queued", "waiting", "running")
FINISHED_BAD = ("failed", "cancelled")
SCANNED_DIRS = ("uploads", "jobs", "training")
SIDECAR_SUFFIXES = (".aux.xml", ".ovr", ".msk")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_CLEANUP_LOCK_KEY = 7_311_2025
MAX_ITEMS_REPORTED = 200


@dataclass
class CleanupReport:
    dry_run: bool
    storage_dir: str
    deleted_files: int = 0
    deleted_dirs: int = 0
    freed_bytes: int = 0
    orphan_files: int = 0
    failed_job_dirs: int = 0
    empty_job_dirs: int = 0
    preview_files: int = 0
    skipped_symlinks: int = 0
    skipped_active_jobs: int = 0
    kept_referenced: int = 0
    errors: list[str] = field(default_factory=list)
    items: list[dict] = field(default_factory=list)      # birinchi MAX_ITEMS_REPORTED ta (nisbiy yo'l, sabab)
    elapsed_s: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


class _Cleaner:
    def __init__(self, root: Path, dry_run: bool, orphan_s: float, preview_s: float, failed_s: float,
                 now: float | None = None):
        self.root = root.resolve()
        self.dry = dry_run
        self.orphan_s = orphan_s
        self.preview_s = preview_s
        self.failed_s = failed_s
        self.now = time.time() if now is None else now
        self.r = CleanupReport(dry_run=dry_run, storage_dir=str(self.root))

    # ------------------------------------------------------------------ xavfsizlik
    def _inside(self, p: Path) -> bool:
        """Yo'lning o'zi symlink emas va (ota papkalari resolve qilingandan keyin) storage ichida."""
        try:
            if p.is_symlink():
                return False
            rp = p.parent.resolve(strict=True) / p.name
        except OSError:
            return False
        return rp != self.root and rp.is_relative_to(self.root)

    def _note(self, p: Path, reason: str, size: int) -> None:
        if len(self.r.items) < MAX_ITEMS_REPORTED:
            try:
                rel = p.relative_to(self.root).as_posix()
            except ValueError:
                rel = str(p)
            self.r.items.append({"path": rel, "reason": reason, "bytes": size})

    def _rm_file(self, p: Path, reason: str) -> bool:
        if not self._inside(p):
            self.r.errors.append(f"storage tashqarisida yoki symlink, tegilmadi: {p}")
            return False
        try:
            st = p.lstat()
        except FileNotFoundError:
            return False
        if not stat.S_ISREG(st.st_mode):
            return False
        self._note(p, reason, st.st_size)
        if not self.dry:
            try:
                p.unlink()
            except OSError as e:
                self.r.errors.append(f"{p.name}: {e}")
                return False
        self.r.deleted_files += 1
        self.r.freed_bytes += st.st_size
        return True

    def _rm_empty_dir(self, d: Path, reason: str) -> bool:
        if not self._inside(d) or d == self.root:
            return False
        try:
            if any(d.iterdir()):
                return False
        except OSError:
            return False
        self._note(d, reason, 0)
        if not self.dry:
            try:
                d.rmdir()
            except OSError as e:
                self.r.errors.append(f"{d.name}: {e}")
                return False
        self.r.deleted_dirs += 1
        return True

    def _age(self, st: os.stat_result) -> float:
        return self.now - st.st_mtime

    # ------------------------------------------------------------------ DB holati
    def _referenced(self) -> set[Path]:
        out: set[Path] = set()
        for rel in q("SELECT path FROM dataset").scalars().all():
            if not rel:
                continue
            p = (self.root / rel)
            try:
                p = p.resolve()
            except OSError:
                continue
            if p.is_relative_to(self.root):
                out.add(p)
        return out

    def _jobs(self) -> dict[str, dict]:
        rows = q("""SELECT id::text AS id, status, extract(epoch from finished_at) AS fin FROM job""").mappings().all()
        return {r["id"]: {"status": r["status"], "finished": r["fin"]} for r in rows}

    def _is_referenced(self, p: Path, refs: set[Path]) -> bool:
        if p in refs:
            return True
        name = p.name
        for suf in SIDECAR_SUFFIXES:
            if name.endswith(suf) and p.with_name(name[: -len(suf)]) in refs:
                return True
        return False

    # ------------------------------------------------------------------ fayllarni aylanib chiqish
    def _walk_files(self, top: Path):
        """top ichidagi oddiy fayllar (symlink'larga kirmaydi); har biri (Path, stat)."""
        for dirpath, dirnames, filenames in os.walk(top, followlinks=False):
            d = Path(dirpath)
            keep = []
            for dn in dirnames:
                if (d / dn).is_symlink():
                    self.r.skipped_symlinks += 1
                else:
                    keep.append(dn)
            dirnames[:] = keep
            for fn in filenames:
                p = d / fn
                try:
                    st = p.lstat()
                except OSError:
                    continue
                if stat.S_ISLNK(st.st_mode):
                    self.r.skipped_symlinks += 1
                    continue
                if stat.S_ISREG(st.st_mode):
                    yield p, st

    def run(self) -> CleanupReport:
        t0 = time.perf_counter()
        # avval vazifalar, keyin datasetlar: oraliqda tugagan vazifaning natija datasetlari refs'ga tushadi
        jobs = self._jobs()
        refs = self._referenced()
        for sub in SCANNED_DIRS:
            top = self.root / sub
            if not top.is_dir() or top.is_symlink():
                if top.is_symlink():
                    self.r.skipped_symlinks += 1
                continue
            if sub == "jobs":
                self._clean_jobs(top, refs, jobs)
            else:
                for p, st in self._walk_files(top):
                    self._orphan(p, st, refs)
                self._prune_empty_subdirs(top)
        self._clean_previews()
        self.r.elapsed_s = round(time.perf_counter() - t0, 3)
        return self.r

    def _orphan(self, p: Path, st: os.stat_result, refs: set[Path]) -> None:
        if self._is_referenced(p.resolve(), refs):
            self.r.kept_referenced += 1
            return
        if self._age(st) >= self.orphan_s and self._rm_file(p, "yetim fayl (dataset yozuvi yo'q)"):
            self.r.orphan_files += 1

    def _prune_empty_subdirs(self, top: Path) -> None:
        for dirpath, dirnames, _ in os.walk(top, topdown=False, followlinks=False):
            d = Path(dirpath)
            if d != top and not d.is_symlink():
                self._rm_empty_dir(d, "bo'sh papka")

    def _clean_jobs(self, top: Path, refs: set[Path], jobs: dict[str, dict]) -> None:
        for entry in sorted(top.iterdir()):
            if entry.is_symlink():
                self.r.skipped_symlinks += 1
                continue
            if not entry.is_dir():
                try:
                    self._orphan(entry, entry.lstat(), refs)
                except OSError:
                    pass
                continue
            jid = entry.name
            job = jobs.get(jid) if _UUID.match(jid) else None
            if job and job["status"] in ACTIVE_STATUSES:
                self.r.skipped_active_jobs += 1
                continue
            failed_old = bool(job and job["status"] in FINISHED_BAD and job["finished"] is not None
                              and self.now - float(job["finished"]) >= self.failed_s)
            had_failed_files = False
            for p, st in self._walk_files(entry):
                if failed_old and not self._is_referenced(p.resolve(), refs):
                    had_failed_files |= self._rm_file(p, "failed/cancelled vazifa fayli")
                else:
                    self._orphan(p, st, refs)
            if had_failed_files:
                self.r.failed_job_dirs += 1
            # bo'sh qolgan ichki papkalar va vazifa papkasining o'zi
            self._prune_empty_subdirs(entry)
            if self.dry:
                empty = self._would_be_empty(entry)
            else:
                try:
                    empty = not any(entry.iterdir())
                except OSError:
                    empty = False
            if empty:
                if self.dry:
                    self._note(entry, "bo'sh vazifa papkasi", 0)
                    self.r.deleted_dirs += 1
                    self.r.empty_job_dirs += 1
                elif self._rm_empty_dir(entry, "bo'sh vazifa papkasi"):
                    self.r.empty_job_dirs += 1

    def _would_be_empty(self, d: Path) -> bool:
        """dry-run: papkadagi barcha fayllar o'chirish ro'yxatidami."""
        listed = {self.root / it["path"] for it in self.r.items}
        for p, _ in self._walk_files(d):
            if p not in listed:
                return False
        return len(self.r.items) < MAX_ITEMS_REPORTED

    def _clean_previews(self) -> None:
        top = self.root / "previews"
        if not top.is_dir() or top.is_symlink():
            return
        ids = set(q("SELECT id::text FROM dataset").scalars().all())
        for p, st in self._walk_files(top):
            m = re.match(r"^\.?([0-9a-f-]{36})_", p.name)
            gone = m is not None and m.group(1) not in ids
            old = self._age(st) >= self.preview_s
            tmp_stale = ".tmp." in p.name and self._age(st) >= 3600
            if gone or old or tmp_stale:
                reason = "preview: dataset o'chirilgan" if gone else ("preview: eski" if old else "preview: tmp")
                if self._rm_file(p, reason):
                    self.r.preview_files += 1


def run_cleanup(*, dry_run: bool | None = None, orphan_hours: float | None = None,
                preview_days: float | None = None, failed_job_hours: float | None = None,
                now: float | None = None) -> CleanupReport:
    """Tozalashni bajaradi. Bir vaqtda faqat bitta jarayon (PostgreSQL advisory lock) — ikkinchisi kutmaydi,
    `errors` da "band" deb qaytadi."""
    s = get_settings()
    dry = s.cleanup_dry_run if dry_run is None else dry_run
    c = _Cleaner(s.storage_dir, dry,
                 orphan_s=(s.cleanup_orphan_hours if orphan_hours is None else orphan_hours) * 3600,
                 preview_s=(s.cleanup_preview_days if preview_days is None else preview_days) * 86400,
                 failed_s=(s.cleanup_failed_job_hours if failed_job_hours is None else failed_job_hours) * 3600,
                 now=now)
    from ..db import engine
    from sqlalchemy import text
    with engine().connect() as conn:
        got = conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": _CLEANUP_LOCK_KEY}).scalar()
        conn.commit()
        if not got:
            c.r.errors.append("Boshqa tozalash jarayoni hozir ishlayapti — o'tkazib yuborildi.")
            return c.r
        try:
            rep = c.run()
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _CLEANUP_LOCK_KEY})
            conn.commit()
    log.info("Storage tozalash%s: %d fayl, %d papka, %.1f MB (yetim %d, failed %d, bo'sh %d, preview %d), "
             "symlink o'tkazildi %d, xatolar %d", " (dry-run)" if rep.dry_run else "", rep.deleted_files,
             rep.deleted_dirs, rep.freed_bytes / 1e6, rep.orphan_files, rep.failed_job_dirs, rep.empty_job_dirs,
             rep.preview_files, rep.skipped_symlinks, len(rep.errors))
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.jobs.cleanup",
                                 description="Remote Sensing Lab storage tozalash (faqat RSLAB_STORAGE_DIR ichida).")
    ap.add_argument("--dry-run", action="store_true", help="hech narsa o'chirmaydi, faqat nima o'chishini ko'rsatadi")
    ap.add_argument("--orphan-hours", type=float, default=None, help="RSLAB_CLEANUP_ORPHAN_HOURS o'rniga")
    ap.add_argument("--preview-days", type=float, default=None, help="RSLAB_CLEANUP_PREVIEW_DAYS o'rniga")
    ap.add_argument("--failed-job-hours", type=float, default=None, help="RSLAB_CLEANUP_FAILED_JOB_HOURS o'rniga")
    ap.add_argument("--json", action="store_true", help="hisobotni JSON qilib chiqarish")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [cleanup] %(levelname)s: %(message)s")
    rep = run_cleanup(dry_run=True if a.dry_run else None, orphan_hours=a.orphan_hours, preview_days=a.preview_days,
                      failed_job_hours=a.failed_job_hours)
    if a.json:
        print(json.dumps(rep.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"Storage: {rep.storage_dir}{'  (DRY-RUN: hech narsa o‘chirilmadi)' if rep.dry_run else ''}")
        print(f"O'chirildi: {rep.deleted_files} fayl, {rep.deleted_dirs} papka, {rep.freed_bytes / 1e6:.2f} MB")
        print(f"  yetim: {rep.orphan_files}, failed/cancelled: {rep.failed_job_dirs} papka, bo'sh vazifa papkalari: "
              f"{rep.empty_job_dirs}, preview: {rep.preview_files}")
        print(f"Saqlandi (datasetga tegishli): {rep.kept_referenced}; faol vazifa papkalari: {rep.skipped_active_jobs}; "
              f"symlink (tegilmadi): {rep.skipped_symlinks}")
        for it in rep.items[:50]:
            print(f"  - {it['path']}  [{it['reason']}]")
        for e in rep.errors:
            print(f"  ! {e}")
    return 1 if rep.errors and not rep.deleted_files else 0


if __name__ == "__main__":
    sys.exit(main())
