"""M5: RF/SVM chiqish rasteri sinf ranglari/nomlarini o'quv namunalaridan oladi (bo'lmasa — LANDCOVER palitrasi)."""
from __future__ import annotations

import copy
from pathlib import Path

import pytest
import rasterio

import app.tools.classification  # noqa: F401
from app.tools.base import REGISTRY, read_raster_file, run_tool_local
from app.tools.classification import training_class_style

from .test_analytics import F2020, F2025, scl_training

pytestmark = pytest.mark.skipif(not F2025.exists() or not F2020.exists(), reason="real fixture'lar topilmadi")

GEOM = {"type": "Point", "coordinates": [69.25, 41.3]}


@pytest.fixture(scope="module")
def r2025():
    return read_raster_file(F2025, "ds2025", provenance={"real": True, "collection": "sentinel-2-l2a",
                                                         "scene_ids": ["S2C_42TWL_20250831_0_L2A"]})


def test_training_class_style_sources():
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": GEOM, "properties": {"class_code": 1, "class_color": "#ff0000"}},
        {"type": "Feature", "geometry": GEOM, "properties": {"class_code": "2", "color": "0f0"}},
        {"type": "Feature", "geometry": GEOM, "properties": {"class_code": 3, "class_color": "not-a-colour"}},
        {"type": "Feature", "geometry": GEOM, "properties": {"class_code": None, "class_color": "#123456"}},
    ], "style": {"by": "class_code", "classes": [
        {"value": 1, "label": "Suv", "color": "#0000ff"},       # atributdagi rang ustun
        {"value": 3, "label": "Qum", "color": "#c2b280"},
    ]}}
    colors, labels = training_class_style(fc)
    assert colors == {1: (255, 0, 0), 2: (0, 255, 0), 3: (0xc2, 0xb2, 0x80)}
    assert labels == {1: "Suv", 3: "Qum"}
    # uslub boshqa atribut bo'yicha bo'lsa — e'tiborga olinmaydi
    fc["style"]["by"] = "other"
    assert training_class_style(fc)[1] == {}
    assert training_class_style(None) == ({}, {})
    assert training_class_style({"type": "weird"}) == ({}, {})


@pytest.mark.parametrize("tid", ["classify.random_forest", "classify.svm"])
def test_supervised_uses_training_colors(r2025, tmp_path, tid):
    train = scl_training(r2025)
    custom = {1: "#112233", 2: "#44aa55", 3: "#ddcc00"}
    for f in train["features"]:
        f["properties"]["class_color"] = custom[f["properties"]["class_code"]]
    params = {"n_trees": 40} if tid.endswith("forest") else {}
    ctx = run_tool_local(REGISTRY[tid], {"raster": r2025, "training": train}, params, tmp_path)
    rec = ctx.outputs["classes"]
    got = {c["value"]: c["color"].lower() for c in rec["style"]["classes"]}
    assert got == custom
    with rasterio.open(rec["path"]) as ds:
        cmap = ds.colormap(1)
    for code, hx in custom.items():
        rgb = tuple(int(hx[i:i + 2], 16) for i in (1, 3, 5))
        assert cmap[code][:3] == rgb
    assert any("namunalaridan olindi" in m["msg"] for m in ctx.logs)


def test_supervised_style_labels_and_fallback(r2025, tmp_path):
    train = scl_training(r2025)
    # nomlar yo'q (Sinf N), ranglar va nomlar faqat style'da — eksport qilingan vektor dataset kabi
    t2 = copy.deepcopy(train)
    for f in t2["features"]:
        f["properties"].pop("class_name", None)
    t2["style"] = {"by": "class_code", "classes": [{"value": 1, "label": "Ko'l", "color": "#0000ff"},
                                                    {"value": 2, "label": "Bog'", "color": "#00ff00"}]}
    ctx = run_tool_local(REGISTRY["classify.random_forest"], {"raster": r2025, "training": t2}, {"n_trees": 30},
                         tmp_path / "a")
    cls = {c["value"]: c for c in ctx.outputs["classes"]["style"]["classes"]}
    assert cls[1]["label"] == "Ko'l" and cls[1]["color"].lower() == "#0000ff"
    assert cls[2]["label"] == "Bog'" and cls[2]["color"].lower() == "#00ff00"
    assert cls[3]["label"] == "Sinf 3"               # rangsiz sinf — standart palitradan rang oladi
    assert cls[3]["color"].startswith("#") and len(cls[3]["color"]) == 7
    # hech qanday rang yo'q — LANDCOVER palitrasi (nom bo'yicha)
    ctx = run_tool_local(REGISTRY["classify.random_forest"], {"raster": r2025, "training": train}, {"n_trees": 30},
                         tmp_path / "b")
    assert ctx.outputs["classes"]["style"]["classes"][0]["color"] == "#2166ac"
