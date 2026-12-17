"""Interfeys tillari: uz (asosiy, yangi lotin alifbosi), ru, en.

Vositalar nomlari, parametrlar va natijalar `tools_tr.json` lug'ati bo'yicha tarjima qilinadi
(kalit — o'zbekcha manba matn). Lug'atda bo'lmagan matn (masalan `edu` o'quv bo'limi)
o'zbekcha qoladi va yangi alifboga keltiriladi.
"""
from __future__ import annotations

import copy
import json
import re
from functools import lru_cache
from pathlib import Path

LANGS = ("uz", "ru", "en")
DEFAULT_LANG = "uz"

_OG = re.compile(r"([OoGg])['‘’`](?=[A-Za-z])")
_APOS = re.compile(r"([A-Za-z\u02BB])['’](?=[A-Za-z])")


def uz_latin(s: str) -> str:
    """o' / g' → oʻ / gʻ (U+02BB), so'zlar ichidagi tutuq belgisi → ʼ (U+02BC)."""
    if not s:
        return s
    return _APOS.sub("\\1\u02BC", _OG.sub("\\1\u02BB", s))


def pick_lang(value: str | None) -> str:
    """`?lang=` yoki Accept-Language sarlavhasidan tilni tanlaydi."""
    if not value:
        return DEFAULT_LANG
    for part in value.split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in LANGS:
            return code
    return DEFAULT_LANG


@lru_cache(maxsize=1)
def _dicts() -> dict[str, dict[str, str]]:
    return json.loads((Path(__file__).with_name("tools_tr.json")).read_text(encoding="utf-8"))


def t(text: str, lang: str) -> str:
    if not isinstance(text, str) or not text:
        return text
    if lang in ("ru", "en"):
        hit = _dicts()[lang].get(text)
        if hit is not None:
            return hit
    return uz_latin(text)


def _edu(v, lang):
    if isinstance(v, str):
        return uz_latin(v)
    if isinstance(v, list):
        return [_edu(x, lang) for x in v]
    if isinstance(v, dict):
        return {k: _edu(x, lang) for k, x in v.items()}
    return v


def translate_spec(spec: dict, lang: str) -> dict:
    """Vosita spetsifikatsiyasining foydalanuvchiga ko'rinadigan matnlarini tarjima qiladi."""
    d = copy.deepcopy(spec)
    for k in ("name", "description"):
        if k in d:
            d[k] = t(d[k], lang)
    for p in d.get("params") or []:
        for k in ("label", "description"):
            if p.get(k):
                p[k] = t(p[k], lang)
        opts = p.get("options")
        if isinstance(opts, list):
            for o in opts:
                if isinstance(o, dict) and isinstance(o.get("label"), str):
                    o["label"] = t(o["label"], lang)
    for o in d.get("outputs") or []:
        if o.get("label"):
            o["label"] = t(o["label"], lang)
    if d.get("edu"):
        d["edu"] = _edu(d["edu"], lang)
    d["lang"] = lang
    return d


def coverage(specs: list[dict]) -> list[str]:
    """Lug'atda yo'q matnlar (test uchun)."""
    miss = []
    dic = _dicts()["en"]

    def chk(s):
        if isinstance(s, str) and s and s not in dic:
            miss.append(s)
    for sp in specs:
        chk(sp.get("name")); chk(sp.get("description"))
        for p in sp.get("params") or []:
            chk(p.get("label")); chk(p.get("description"))
            for o in p.get("options") or []:
                if isinstance(o, dict):
                    chk(o.get("label"))
        for o in sp.get("outputs") or []:
            chk(o.get("label"))
    return miss
