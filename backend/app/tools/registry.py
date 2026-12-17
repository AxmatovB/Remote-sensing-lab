"""Tool registri: barcha Processing Toolbox modullarini yuklaydi.

Har bir modul alohida `try/except` ichida import qilinadi: bitta modul yo'q yoki buzilgan bo'lsa,
u log'ga yoziladi va `/api/health` da "unavailable" deb ko'rsatiladi, lekin ilova ishlashda davom etadi.

Qo'shimcha modullar (plaginlar, testlar) `RSLAB_EXTRA_TOOL_MODULES=pkg.mod1,pkg.mod2` orqali qo'shiladi.
"""
from __future__ import annotations

import importlib
import logging
import threading
import traceback

from ..config import get_settings
from .base import REGISTRY, Tool

log = logging.getLogger(__name__)

TOOL_MODULES = [
    "app.tools.data",
    "app.tools.raster",
    "app.tools.enhance",
    "app.tools.indices",
    "app.tools.classification",
    "app.tools.change",
    "app.tools.vector",
    "app.tools.statistics",
    "app.tools.sar",
]

CATEGORY_ORDER = ["Data", "Raster Analysis", "Image Enhancement", "Spectral Indices", "Classification",
                  "Change Detection", "SAR (Radar)", "Vector Analysis", "Geometry", "Conversion", "Statistics"]

_lock = threading.Lock()
_loaded = False
MODULE_STATUS: dict[str, dict] = {}   # modul -> {ok: bool, error?: str, tools: [...]}


def load_all(force: bool = False) -> dict[str, dict]:
    global _loaded
    with _lock:
        if _loaded and not force:
            return MODULE_STATUS
        extra = [m.strip() for m in get_settings().extra_tool_modules.split(",") if m.strip()]
        for mod in TOOL_MODULES + extra:
            if MODULE_STATUS.get(mod, {}).get("ok"):
                continue
            before = set(REGISTRY)
            try:
                importlib.import_module(mod)
                MODULE_STATUS[mod] = {"ok": True, "tools": sorted(set(REGISTRY) - before)}
            except ModuleNotFoundError as e:
                missing = e.name or ""
                if mod.startswith(missing) or missing.startswith(mod):
                    msg = "Modul hali mavjud emas"
                else:
                    msg = f"Modulga kerakli paket topilmadi: {missing}"
                MODULE_STATUS[mod] = {"ok": False, "error": msg, "tools": []}
                log.warning("Tool moduli yuklanmadi: %s (%s)", mod, msg)
            except Exception as e:  # noqa: BLE001 — buzilgan modul ilovani to'xtatmasligi kerak
                MODULE_STATUS[mod] = {"ok": False, "error": f"{type(e).__name__}: {e}", "tools": [],
                                      "traceback": traceback.format_exc(limit=5)}
                log.error("Tool moduli xato bilan yuklandi: %s\n%s", mod, traceback.format_exc())
        _loaded = True
        return MODULE_STATUS


def get_tool(tool_id: str) -> Tool | None:
    load_all()
    return REGISTRY.get(tool_id)


def all_tools() -> list[Tool]:
    load_all()

    def key(t: Tool):
        c = CATEGORY_ORDER.index(t.category) if t.category in CATEGORY_ORDER else len(CATEGORY_ORDER)
        return (c, t.category, t.id)
    return sorted(REGISTRY.values(), key=key)


def tool_spec(tool: Tool) -> dict:
    from ..db import json_safe
    return json_safe(tool.spec())


def status() -> dict:
    load_all()
    return {
        "available": sorted(m for m, s in MODULE_STATUS.items() if s["ok"]),
        "unavailable": {m: s["error"] for m, s in MODULE_STATUS.items() if not s["ok"]},
        "tool_count": len(REGISTRY),
    }
