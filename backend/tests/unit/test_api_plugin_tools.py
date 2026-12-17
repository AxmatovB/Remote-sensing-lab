"""FAQAT TESTLAR UCHUN tool'lar (ilova kodida emas).

Worker jarayoni ularni `RSLAB_EXTRA_TOOL_MODULES=tests.unit.test_api_plugin_tools` orqali yuklaydi (conftest.py).
Bu fayl pytest tomonidan ham import qilinadi — unda test funksiyasi yo'q.
`test.ndvi` haqiqiy NDVI hisoblaydi (engine.indices.compute), soxta natija emas.
"""
from __future__ import annotations

import time

import numpy as np

from app.engine import indices
from app.tools.base import REGISTRY, Output, Param, Tool, ToolContext, ToolError, register


def _ndvi(ctx: ToolContext) -> None:
    r = ctx.raster("input")
    ctx.progress(10, "NDVI hisoblanmoqda")
    nd = indices.compute("ndvi", {"nir": r["nir"], "red": r["red"]})
    nd[~r.valid] = np.nan
    ctx.save_raster("ndvi", nd, r.grid, style={"type": "singleband", "band": "ndvi", "min": -0.2, "max": 0.8,
                                                "cmap": "ndvi"})
    ctx.report("mean", float(np.nanmean(nd)))


def _ndvi_slow(ctx: ToolContext) -> None:
    t0 = time.time()
    while time.time() - t0 < ctx.params["seconds"]:
        ctx.check_cancelled()
        time.sleep(0.1)
    if ctx.params.get("fail"):
        raise ToolError("Sinov: NDVI qadami ataylab xato bilan tugadi.")
    _ndvi(ctx)


def _threshold(ctx: ToolContext) -> None:
    r = ctx.raster("input")
    a = r[r.band_names[0]]
    t = ctx.params["threshold"]
    cls = np.where(np.isfinite(a), np.where(a >= t, 2, 1), 0).astype("uint8")
    ctx.save_raster("classes", cls, r.grid, dtype="uint8", nodata=0,
                    style={"type": "classes", "band": "classes",
                           "classes": [{"value": 1, "label": "Past", "color": "#d73027"},
                                       {"value": 2, "label": "Yuqori", "color": "#1a9850"}]})
    ctx.report("high_pct", float((cls == 2).sum() / max(1, (cls > 0).sum()) * 100))


def _sleep(ctx: ToolContext) -> None:
    secs = ctx.params["seconds"]
    t0 = time.time()
    while time.time() - t0 < secs:
        if not ctx.params.get("ignore_cancel"):
            ctx.check_cancelled()
        ctx.progress((time.time() - t0) / secs * 100)
        time.sleep(0.1)
    ctx.report("slept", secs)


def _fail(ctx: ToolContext) -> None:
    raise ToolError("Sinov xatosi: ataylab muvaffaqiyatsiz tool.")


def _crash(ctx: ToolContext) -> None:
    raise RuntimeError("kutilmagan ichki xato")


TOOLS = [
    Tool("test.ndvi", "Test", "Test NDVI", "NDVI (faqat testlar uchun)",
         [Param("input", "raster", "Kirish rasteri", requires_bands=["nir", "red"])],
         [Output("ndvi", "raster")], _ndvi),
    Tool("test.ndvi_slow", "Test", "Test sekin NDVI", "Kutib, keyin NDVI (yoki xato)",
         [Param("input", "raster", "Kirish rasteri", requires_bands=["nir", "red"]),
          Param("seconds", "number", "Soniya", default=1), Param("fail", "bool", "Xato", default=False, required=False),
          Param("nonce", "string", "n", required=False)],
         [Output("ndvi", "raster")], _ndvi_slow),
    Tool("test.threshold", "Test", "Test chegaralash", "Bir kanalli rasterni 2 sinfga ajratish",
         [Param("input", "raster", "Kirish rasteri"), Param("threshold", "number", "Chegara", default=0.3)],
         [Output("classes", "raster")], _threshold),
    Tool("test.sleep", "Test", "Test kutish", "Kutish (bekor qilish testi uchun)",
         [Param("seconds", "number", "Soniya", default=5, min=0, max=600),
          Param("ignore_cancel", "bool", "Bekor qilishni e'tiborsiz qoldirish", default=False, required=False),
          Param("nonce", "string", "Kesh kaliti uchun", required=False),
          Param("aoi", "aoi", "Hudud", required=False)],
         [Output("report", "report")], _sleep),
    Tool("test.heavy_sleep", "Test", "Test og'ir kutish", "Og'ir vazifa (heavy) limiti testi",
         [Param("seconds", "number", "Soniya", default=2), Param("nonce", "string", "Kesh", required=False)],
         [Output("report", "report")], _sleep, heavy=True),
    Tool("test.fail", "Test", "Test xato", "Har doim ToolError beradi", [Param("nonce", "string", "n", required=False)],
         [Output("report", "report")], _fail),
    Tool("test.crash", "Test", "Test ichki xato", "Kutilmagan exception", [Param("nonce", "string", "n", required=False)],
         [Output("report", "report")], _crash),
]

for _t in TOOLS:
    if _t.id not in REGISTRY:
        register(_t)
