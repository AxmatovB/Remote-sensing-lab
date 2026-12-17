"""API uchun umumiy yordamchilar: pagination, 404, xavfsiz fayl nomi."""
from __future__ import annotations

import re
import unicodedata

from fastapi import HTTPException

from ..config import get_settings
from ..jobs.store import is_uuid


def page(limit: int | None, offset: int | None) -> tuple[int, int]:
    mx = get_settings().max_page_size
    lim = 50 if limit is None else int(limit)
    if lim < 1 or lim > mx:
        raise HTTPException(422, f"limit 1 dan {mx} gacha bo'lishi kerak.")
    off = 0 if offset is None else int(offset)
    if off < 0:
        raise HTTPException(422, "offset manfiy bo'lishi mumkin emas.")
    return lim, off


def not_found(what: str) -> HTTPException:
    return HTTPException(404, f"{what} topilmadi.")


def require_uuid(v: str, what: str) -> str:
    if not is_uuid(v):
        raise not_found(what)
    return v


def optional_uuid(v: str | None, what: str) -> str | None:
    if v in (None, ""):
        return None
    if not is_uuid(v):
        raise HTTPException(422, f"{what} id noto'g'ri formatda (UUID kerak).")
    return v


_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(name: str, default: str = "file") -> str:
    """Fayl nomini tozalaydi: faqat asosiy nom, lotin harflari, raqamlar, '.', '_' va '-'."""
    name = (name or "").replace("\\", "/").split("/")[-1]
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = _SAFE.sub("_", name).strip("._") or default
    return name[:120]
