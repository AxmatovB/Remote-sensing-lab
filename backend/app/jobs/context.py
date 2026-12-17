"""DB bilan ishlaydigan ToolContext: progress/log PostgreSQL'ga yoziladi, bekor qilish DB'dan o'qiladi."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ..db import jdump, q
from ..tools.base import Cancelled, Tool, ToolContext

FLUSH_EVERY_S = 0.5        # progress/log yozish chastotasi (throttling)
CANCEL_CHECK_EVERY_S = 0.5
MAX_LOG_LINES = 500


class DbToolContext(ToolContext):
    def __init__(self, tool: Tool, params: dict, inputs: dict[str, Any], workdir: Path, job_id: str):
        super().__init__(tool, params, inputs, workdir, job_id=job_id)
        self._last_flush = 0.0
        self._last_cancel_check = 0.0
        self._dirty = False

    def log(self, msg: str, level: str = "info") -> None:
        super().log(msg, level)
        if len(self.logs) > MAX_LOG_LINES:
            self.logs = self.logs[:50] + [{"t": self.logs[50]["t"], "level": "info",
                                           "msg": "... (log qisqartirildi) ..."}] + self.logs[-(MAX_LOG_LINES - 60):]
        self._dirty = True
        self.flush()

    def progress(self, pct: float, msg: str | None = None) -> None:
        super().progress(pct, msg)
        self._dirty = True
        self.flush()

    def flush(self, force: bool = False) -> None:
        now = time.monotonic()
        if not self._dirty or (not force and now - self._last_flush < FLUSH_EVERY_S):
            return
        msg = self.logs[-1]["msg"] if self.logs else None
        q("""UPDATE job SET progress = :p, message = COALESCE(:m, message), log = CAST(:log AS jsonb),
                heartbeat_at = now() WHERE id = :id AND status = 'running'""",
          p=self.pct, m=msg, log=jdump(self.logs), id=self.job_id)
        self._last_flush = now
        self._dirty = False

    def check_cancelled(self) -> None:
        now = time.monotonic()
        if now - self._last_cancel_check < CANCEL_CHECK_EVERY_S:
            return
        self._last_cancel_check = now
        v = q("SELECT cancel_requested FROM job WHERE id = :id", id=self.job_id).scalar()
        if v:
            raise Cancelled()
