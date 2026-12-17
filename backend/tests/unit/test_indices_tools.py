"""Spectral Indices tool'lari — REAL Sentinel-2 L2A fixture (Toshkent, 2025-08-31) ustida."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest

from app.engine import indices as ix
from app.tools import indices as indices_tools  # noqa: F401
from app.tools.base import (REGISTRY, RasterData, ToolError, read_raster_file, run_tool_local,
                            validate_band_requirements)
from app.tools.raster import pixel_lonlat

F2025 = Path("/data/fixtures/S2C_42TWL_20250831_0_L2A_tashkent.tif")
pytestmark = pytest.mark.skipif(not F2025.exists(), reason="real fixture yo'q")
KEYS = ["ndvi", "ndwi", "mndwi", "ndbi", "savi", "evi", "nbr"]


@lru_cache(maxsize=None)
def load() -> RasterData:
    return read_raster_file(F2025, dataset_id="s2", provenance={"real": True, "collection": "sentinel-2-l2a",
                                                                 "scene_ids": ["S2C_42TWL_20250831_0_L2A"]})


@lru_cache(maxsize=None)
def run_index(key: str, tmp: str):
    ctx = run_tool_local(REGISTRY[f"indices.{key}"], {"input": load()}, {}, Path(tmp) / key)
    return ctx, read_raster_file(Path(ctx.outputs[key]["path"]))


@pytest.fixture(scope="module")
def tmpdir_mod(tmp_path_factory):
    return str(tmp_path_factory.mktemp("idx"))


def test_registered_specs():
    for k in KEYS + ["custom"]:
        t = REGISTRY[f"indices.{k}"]
        assert t.category == "Spectral Indices"
        for f in ("what", "why", "inputs", "formula", "interpretation", "limitations", "references"):
            assert t.edu.get(f), (k, f)
    for k in KEYS:
        inp = REGISTRY[f"indices.{k}"].params[0]
        assert inp.type == "raster" and inp.requires_bands == ix.INDICES[k]["bands"]
    assert REGISTRY["indices.ndvi"].params[0].requires_bands == ["nir", "red"]


def test_ndvi_equals_manual_random_pixels(tmpdir_mod):
    r = load()
    ctx, o = run_index("ndvi", tmpdir_mod)
    nd = o.bands["ndvi"]
    rng = np.random.default_rng(42)
    rows, cols = np.nonzero(r.valid)
    pick = rng.choice(rows.size, 500, replace=False)
    for i in pick:
        y, x = rows[i], cols[i]
        nir, red = float(r.bands["nir"][y, x]), float(r.bands["red"][y, x])
        assert nd[y, x] == pytest.approx((nir - red) / (nir + red), abs=1e-6)
    assert np.isnan(nd[~r.valid]).all()
    rec = ctx.outputs["ndvi"]
    assert rec["style"] == {"type": "singleband", "band": "ndvi", "min": -1, "max": 1, "cmap": "ndvi"}
    assert rec["name"] == "NDVI" and rec["provenance"]["real"] is True


@pytest.mark.parametrize("key", KEYS)
def test_indices_within_theoretical_range(tmpdir_mod, key):
    _, o = run_index(key, tmpdir_mod)
    v = o.bands[key][np.isfinite(o.bands[key])]
    lo, hi = ix.INDICES[key]["range"]
    out = (v < lo - 1e-6) | (v > hi + 1e-6)
    if key == "evi":
        # EVI chegaralanmagan: maxraj NIR + 6·RED − 7.5·BLUE + 1 kichik bo'lgan juda yorqin yuzalarda (tomlar)
        # |EVI| > 1 bo'ladi. Real sahnada bular juda kam (bu sahnada ≈0.07%).
        assert out.mean() < 0.005
    else:
        assert out.sum() == 0, f"{key}: {out.sum()} piksel diapazondan tashqarida"


@pytest.mark.parametrize("key", KEYS)
def test_report_shares_and_trace(tmpdir_mod, key):
    r = load()
    ctx, o = run_index(key, tmpdir_mod)
    rep = ctx.reports[key]
    arr = o.bands[key]
    v = arr[np.isfinite(arr)]
    sh = rep["class_shares"]
    assert sh["total_pixels"] == v.size
    assert sum(c["pixels"] for c in sh["classes"]) == v.size
    assert sum(c["percent"] for c in sh["classes"]) == pytest.approx(100, abs=0.05)
    assert [c["label"] for c in sh["classes"]] == [t for _, _, t in ix.INDICES[key]["interpretation"]]
    assert rep["stats"]["count"] == v.size and len(rep["stats"]["histogram"]["counts"]) == 50
    tr = rep["trace"]
    assert tr["selected_by"] == "median_pixel"
    assert tr["value"] == pytest.approx(tr["raster_value"], abs=1e-5)
    assert abs(tr["raster_value"] - float(np.median(v))) < 0.01
    for b in ix.INDICES[key]["bands"]:
        assert tr["inputs"][b] == pytest.approx(float(r.bands[b][tr["row"], tr["col"]]))
    assert "→" in tr["summary"] and f"{tr['value']:.4f}" in tr["summary"]
    json.dumps(ctx.reports, allow_nan=False)


def test_pixel_trace_math_and_format():
    t = ix.pixel_trace("ndvi", {"nir": 0.3412, "red": 0.0521})
    assert t["value"] == pytest.approx((0.3412 - 0.0521) / (0.3412 + 0.0521))
    assert t["summary"] == "NIR = 0.3412, RED = 0.0521 → (0.3412−0.0521)/(0.3412+0.0521) = 0.7351"
    s = ix.pixel_trace("savi", {"nir": 0.4, "red": 0.1}, L=0.5)
    assert s["value"] == pytest.approx(1.5 * 0.3 / 1.0)
    e = ix.pixel_trace("evi", {"nir": 0.4, "red": 0.1, "blue": 0.05})
    assert e["value"] == pytest.approx(2.5 * 0.3 / (0.4 + 0.6 - 0.375 + 1))
    z = ix.pixel_trace("ndvi", {"nir": 0.0, "red": 0.0})
    assert z["value"] is None


def test_trace_at_user_point(tmp_path):
    r = load()
    row, col = 300, 400
    lon, lat = pixel_lonlat(r.grid, row, col)
    ctx = run_tool_local(REGISTRY["indices.ndvi"], {"input": r}, {"lon": lon, "lat": lat}, tmp_path)
    tr = ctx.reports["ndvi"]["trace"]
    assert (tr["row"], tr["col"], tr["selected_by"]) == (row, col, "user_point")
    nir, red = float(r.bands["nir"][row, col]), float(r.bands["red"][row, col])
    assert tr["value"] == pytest.approx((nir - red) / (nir + red), abs=1e-6)
    with pytest.raises(ToolError, match="tashqarida"):
        run_tool_local(REGISTRY["indices.ndvi"], {"input": r}, {"lon": 70.5, "lat": 41.3}, tmp_path / "b")


def test_savi_L_param_and_formula(tmp_path):
    r = load()
    ctx = run_tool_local(REGISTRY["indices.savi"], {"input": r}, {"L": 0.0}, tmp_path)
    s = read_raster_file(Path(ctx.outputs["savi"]["path"])).bands["savi"]
    nir, red = r.bands["nir"].astype("float64"), r.bands["red"].astype("float64")
    np.testing.assert_allclose(s, (nir - red) / (nir + red), atol=1e-5, equal_nan=True)   # L=0 → NDVI
    with pytest.raises(ToolError):
        run_tool_local(REGISTRY["indices.savi"], {"input": r}, {"L": 2}, tmp_path / "b")


def test_ndvi_rejected_without_nir(tmp_path):
    r = load()
    sub = RasterData("x", r.grid, {"red": r.bands["red"], "green": r.bands["green"]},
                     [{"name": "red"}, {"name": "green"}], r.valid, {}, "nir-siz")
    t = REGISTRY["indices.ndvi"]
    with pytest.raises(ToolError) as e:
        validate_band_requirements(t, t.params[0], sub.band_names)
    assert "nir" in str(e.value) and "kanal" in str(e.value)
    with pytest.raises(ToolError, match="nir"):
        run_tool_local(t, {"input": sub}, {}, tmp_path)


def test_custom_nd_and_formula(tmp_path):
    r = load()
    ctx = run_tool_local(REGISTRY["indices.custom"], {"input": r},
                         {"band_a": "nir", "band_b": "rededge1", "output_name": "NDRE"}, tmp_path / "a")
    o = read_raster_file(Path(ctx.outputs["index"]["path"]))
    assert o.band_names == ["ndre"]
    a, b = r.bands["nir"].astype("float64"), r.bands["rededge1"].astype("float64")
    np.testing.assert_allclose(o.bands["ndre"], (a - b) / (a + b), atol=1e-6, equal_nan=True)
    assert ctx.reports["ndre"]["trace"]["value"] == pytest.approx(ctx.reports["ndre"]["trace"]["raster_value"], abs=1e-5)
    ctx = run_tool_local(REGISTRY["indices.custom"], {"input": r},
                         {"mode": "formula", "expression": "(nir - swir16) / (nir + swir16)", "output_name": "ndmi"},
                         tmp_path / "b")
    tr = ctx.reports["ndmi"]["trace"]
    assert tr["value"] == pytest.approx((tr["inputs"]["nir"] - tr["inputs"]["swir16"]) /
                                        (tr["inputs"]["nir"] + tr["inputs"]["swir16"]), abs=1e-6)
    with pytest.raises(ToolError):
        run_tool_local(REGISTRY["indices.custom"], {"input": r}, {"mode": "formula", "expression": "__import__('os')"},
                       tmp_path / "c")
    with pytest.raises(ToolError, match="kanal"):
        run_tool_local(REGISTRY["indices.custom"], {"input": r}, {"band_a": "nir", "band_b": "lwir11"}, tmp_path / "d")


def test_physical_plausibility_tashkent_2025_08_31(tmpdir_mod):
    """SCL bo'yicha suv (6) piksellarining ko'pchiligida NDWI > 0, o'simlik (4) piksellarida NDVI medianasi > 0.4."""
    r = load()
    q = r.bands["qa"]
    _, w = run_index("ndwi", tmpdir_mod)
    _, n = run_index("ndvi", tmpdir_mod)
    water = q == 6
    veg = q == 4
    assert water.sum() > 500 and veg.sum() > 10000
    assert np.mean(w.bands["ndwi"][water] > 0) > 0.5
    assert float(np.median(n.bands["ndvi"][veg])) > 0.4
    # qo'shimcha: suvda MNDWI ham asosan musbat, o'simlikda NDBI asosan manfiy
    _, m = run_index("mndwi", tmpdir_mod)
    _, b = run_index("ndbi", tmpdir_mod)
    assert np.mean(m.bands["mndwi"][water] > 0) > 0.5
    assert np.mean(b.bands["ndbi"][veg] < 0) > 0.8
