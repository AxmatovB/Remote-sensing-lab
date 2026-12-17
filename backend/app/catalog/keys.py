"""Kalit talab qiladigan manbalar uchun sozlamalarni o'qish va tushunarli xato.

`config.Settings` (backend sozlamalari) da hali e'lon qilinmagan sozlamalar uchun muhit o'zgaruvchisi
`RSLAB_<NOM>` ham tekshiriladi. Eslatma: `.env` fayldagi qiymatlar faqat Settings'da e'lon qilingan
maydonlar uchun o'qiladi — yangi maydonlar config.py ga qo'shilishi kerak (hisobotda ro'yxat bor).
"""
from __future__ import annotations

import os

from ..config import get_settings


class MissingKeyError(RuntimeError):
    """Kalit sozlanmagan — foydalanuvchiga o'zbekcha xabar."""


def setting(name: str, default=None):
    v = getattr(get_settings(), name, None)
    if v in (None, ""):
        v = os.environ.get("RSLAB_" + name.upper())
    return v if v not in (None, "") else default


def require(*names: str) -> list[str]:
    vals = [setting(n) for n in names]
    missing = [n for n, v in zip(names, vals) if not v]
    if missing:
        env = ", ".join("RSLAB_" + n.upper() for n in missing)
        raise MissingKeyError(f"kalit sozlanmagan: .env ga {env} qo'shing")
    return vals
