"""Image Enhancement tool'lari — REAL Sentinel-2 L2A fixture (Toshkent, 2025-08-31) ustida."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest

from app.engine import enhance as en
from app.tools import enhance as enhance_tools  # noqa: F401
from app.tools.base import REGISTRY, RasterData, ToolError, read_raster_file, run_tool_local

F2025 = Path("/data/fixtures/S2C_42TWL_20250831_0_L2A_tashkent.tif")
pytestmark = pytest.mark.skipif(not F2025.exists(), reason="real fixture yo'q")
IDS = ["enhance.stretch", "enhance.histeq", "enhance.clahe", "enhance.gamma", "enhance.gaussian", "enhance.median",
       "enhance.bilateral", "enhance.dos"]
OUT = {"enhance.stretch": "stretched", "enhance.histeq": "equalized", "enhance.clahe": "clahe", "enhance.gamma": "gamma",
       "enhance.gaussian": "filtered", "enhance.median": "filtered", "enhance.bilateral": "filtered", "enhance.dos": "dos"}
DISPLAY = {"enhance.stretch", "enhance.histeq", "enhance.clahe", "enhance.gamma"}


@lru_cache(maxsize=None)
def load() -> RasterData:
    return read_raster_file(F2025, dataset_id="s2", provenance={"real": True, "collection": "sentinel-2-l2a",
                                                                 "processing_level": "L2A"})


def out_raster(ctx, name):
    return read_raster_file(Path(ctx.outputs[name]["path"]))


def test_registered_with_edu():
    for i in IDS:
        t = REGISTRY[i]
        assert t.category == "Image Enhancement"
        for k in ("what", "why", "inputs", "formula", "interpretation", "limitations", "references"):
            assert t.edu.get(k), (i, k)


@pytest.mark.parametrize("tid", IDS)
def test_preserves_shape_names_and_nan_mask(tmp_path, tid):
    r = load()
    ctx = run_tool_local(REGISTRY[tid], {"input": r}, {"bands": ["red", "nir"]}, tmp_path)
    json.dumps(ctx.reports, allow_nan=False)
    o = out_raster(ctx, OUT[tid])
    assert (o.grid.width, o.grid.height) == (r.grid.width, r.grid.height)
    for b in ("red", "nir"):
        assert b in o.band_names
        np.testing.assert_array_equal(np.isnan(o.bands[b]), np.isnan(r.bands[b]))
        if tid in DISPLAY:
            v = o.bands[b][np.isfinite(o.bands[b])]
            assert v.min() >= 0 and v.max() <= 1
            unit = next(m for m in ctx.outputs[OUT[tid]]["bands"] if m["name"] == b).get("unit", "")
            assert unit.startswith("0..1")
    if tid in DISPLAY:
        assert o.band_names == ["red", "nir"]
    else:                                        # filtr/DOS: qolgan kanallar (qa ham) o'zgarmay, asl tartibda
        assert o.band_names == r.band_names
        np.testing.assert_array_equal(o.bands["qa"], r.bands["qa"])
        np.testing.assert_array_equal(o.bands["green"], r.bands["green"])


def test_default_bands_skip_qa_and_qa_rejected(tmp_path):
    r = load()
    ctx = run_tool_local(REGISTRY["enhance.stretch"], {"input": r}, {}, tmp_path)
    assert "qa" not in ctx.reports["stretched"]["bands"] and len(ctx.reports["stretched"]["bands"]) == 11
    with pytest.raises(ToolError, match="qa"):
        run_tool_local(REGISTRY["enhance.gaussian"], {"input": r}, {"bands": ["qa"]}, tmp_path)


def test_histeq_uniform_cdf(tmp_path):
    r = load()
    ctx = run_tool_local(REGISTRY["enhance.histeq"], {"input": r}, {"bands": ["nir"]}, tmp_path)
    v = out_raster(ctx, "equalized").bands["nir"]
    v = v[np.isfinite(v)]
    for q in np.linspace(0.1, 0.9, 9):
        assert np.mean(v <= q) == pytest.approx(q, abs=0.02)
    hist, _ = np.histogram(v, bins=10, range=(0, 1))
    assert hist.min() > 0.07 * v.size and hist.max() < 0.13 * v.size


def test_stretch_percentile_limits(tmp_path):
    r = load()
    ctx = run_tool_local(REGISTRY["enhance.stretch"], {"input": r}, {"bands": ["red"], "method": "percentile"}, tmp_path)
    lim = ctx.reports["stretched"]["per_band"]["red"]
    v = r.bands["red"][np.isfinite(r.bands["red"])]
    assert lim["min"] == pytest.approx(float(np.percentile(v, 2)))
    assert lim["max"] == pytest.approx(float(np.percentile(v, 98)))
    o = out_raster(ctx, "stretched").bands["red"]
    assert np.mean(o[np.isfinite(o)] == 1.0) == pytest.approx(0.02, abs=0.01)


def test_gamma_math(tmp_path):
    r = load()
    p = {"bands": ["green"], "gamma": 2.0}
    g = out_raster(run_tool_local(REGISTRY["enhance.gamma"], {"input": r}, p, tmp_path), "gamma").bands["green"]
    s, _ = en.linear_stretch(r.bands["green"], "percentile", 2, 98)
    np.testing.assert_allclose(g, np.sqrt(s), atol=1e-6, equal_nan=True)


def test_filters_reduce_noise_keep_level(tmp_path):
    r = load()
    for tid, p in (("enhance.gaussian", {"sigma": 1.5}), ("enhance.median", {"size": 5}), ("enhance.bilateral", {})):
        o = out_raster(run_tool_local(REGISTRY[tid], {"input": r}, {"bands": ["red"], **p}, tmp_path / tid), "filtered")
        a, b = r.bands["red"], o.bands["red"]
        m = np.isfinite(a)
        assert float(np.std(np.diff(b[m]))) < float(np.std(np.diff(a[m])))  # silliqroq
        # median filtr qiyshiq taqsimotda (yorqin tomlar) o'rtachani siljitadi — uning uchun mediana taqqoslanadi
        stat = np.median if tid == "enhance.median" else np.mean
        assert float(stat(b[m])) == pytest.approx(float(stat(a[m])), rel=0.03)
    with pytest.raises(ToolError, match="toq"):
        run_tool_local(REGISTRY["enhance.median"], {"input": r}, {"bands": ["red"], "size": 4}, tmp_path / "x")


def test_gaussian_nan_neighbours_not_mixed():
    a = np.full((20, 20), 0.2, np.float32)
    a[:, :5] = np.nan
    out = en.gaussian(a, 2.0)
    np.testing.assert_allclose(out[:, 5:], 0.2, atol=1e-6)            # chekkada NaN o'rtachaga kirmagan
    assert np.isnan(out[:, :5]).all()


def test_dos_reports_dark_values(tmp_path):
    r = load()
    ctx = run_tool_local(REGISTRY["enhance.dos"], {"input": r}, {"bands": ["blue", "nir"], "percentile": 0.01}, tmp_path)
    rep = ctx.reports["dos"]
    assert "L2A" in rep["warning"] and "o'quv" in rep["warning"]
    o = out_raster(ctx, "dos")
    for b in ("blue", "nir"):
        v = r.bands[b][np.isfinite(r.bands[b])]
        dark = float(np.percentile(v, 0.01))
        assert rep["dark_values"][b] == pytest.approx(dark)
        exp = np.maximum(r.bands[b] - dark, 0)
        np.testing.assert_allclose(o.bands[b], exp, atol=1e-6, equal_nan=True)


def test_clahe_increases_local_contrast(tmp_path):
    r = load()
    o = out_raster(run_tool_local(REGISTRY["enhance.clahe"], {"input": r}, {"bands": ["red"], "clip_limit": 3},
                                  tmp_path), "clahe").bands["red"]
    s, _ = en.linear_stretch(r.bands["red"], "percentile", 0.5, 99.5)
    m = np.isfinite(o)
    assert float(np.std(o[m])) > float(np.std(s[m]))
