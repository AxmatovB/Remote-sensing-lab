"""PostgreSQL + PostGIS ulanishi. Sxema manbasi: backend/sql/*.sql (tartib bo'yicha, idempotent).

Faqat parametrlangan SQL (`text()` + bind parametrlar) ishlatiladi — SQL injection'dan himoya.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from .config import get_settings

_engine: Engine | None = None
_engine_pid: int | None = None
SQL_DIR = Path(__file__).resolve().parent.parent / "sql"

# init_db parallel ishga tushsa (API + worker bir vaqtda) bir-birini kutadi
_INIT_LOCK_KEY = 7_311_2024


def engine() -> Engine:
    """Jarayon uchun bitta engine. fork qilingan jarayonda ulanishlar pool'i qayta yaratiladi."""
    global _engine, _engine_pid
    if _engine is None or _engine_pid != os.getpid():
        _engine = create_engine(get_settings().database_url, pool_pre_ping=True, future=True,
                                pool_size=5, max_overflow=10)
        _engine_pid = os.getpid()
    return _engine


def dispose() -> None:
    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None


def init_db() -> None:
    """Sxemani idempotent tarzda yaratadi (CREATE ... IF NOT EXISTS). Barcha sql/*.sql nom tartibida."""
    with engine().begin() as conn:
        conn.exec_driver_sql(f"SELECT pg_advisory_xact_lock({_INIT_LOCK_KEY})")
        for f in sorted(SQL_DIR.glob("*.sql")):
            conn.exec_driver_sql(f.read_text(encoding="utf-8"))


def q(sql: str, **params):
    """Bitta tranzaksiyada so'rov bajaradi. Natija to'liq xotiraga olinadi (ulanish yopilgandan keyin ham o'qiladi)."""
    with engine().begin() as conn:
        res = conn.execute(text(sql), params)
        if res.returns_rows:
            return res.freeze()()
        return res


def jdump(v: Any) -> str:
    """jsonb parametri uchun JSON matn (numpy/Path kabi turlarni ham)."""
    return json.dumps(json_safe(v), default=_json_default, allow_nan=False)


def _json_default(o: Any):
    try:
        import numpy as np
        if isinstance(o, np.generic):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
    except ImportError:  # pragma: no cover
        pass
    if isinstance(o, Path):
        return str(o)
    if hasattr(o, "isoformat"):
        return o.isoformat()
    return str(o)


def json_safe(v: Any) -> Any:
    """NaN/inf -> None (Postgres jsonb va brauzer JSON NaN'ni qabul qilmaydi)."""
    import math
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, dict):
        return {str(k): json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [json_safe(x) for x in v]
    try:
        import numpy as np
        if isinstance(v, np.generic):
            return json_safe(v.item())
        if isinstance(v, np.ndarray):
            return json_safe(v.tolist())
    except ImportError:  # pragma: no cover
        pass
    return v
