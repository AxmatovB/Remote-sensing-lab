"""Raster Analysis tool'lari — REAL Sentinel-2 L2A fixture (Toshkent, 2025-08-31 va 2020-08-22) ustida."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest
from rasterio.warp import transform_geom
from shapely.geometry import Point, shape

from app.engine import rastercalc
from app.tools import raster as raster_tools  # noqa: F401  (ro'yxatga olish)
from app.tools.base import REGISTRY, RasterData, ToolError, read_raster_file, run_tool_local

FIX = Path("/data/fixtures")
F2025 = FIX / "S2C_42TWL_20250831_0_L2A_tashkent.tif"
F2020 = FIX / "S2B_42TWL_20200822_0_L2A_tashkent.tif"
pytestmark = pytest.mark.skipif(not F2025.exists(), reason="real fixture yo'q")


@lru_cache(maxsize=None)
def load(path: Path = F2025) -> RasterData:
    return read_raster_file(path, dataset_id=path.stem, provenance={"real": True, "scene_ids": [path.stem],
                                                                     "collection": "sentinel-2-l2a"})


def run(tid, inputs, params, tmp_path):
    return run_tool_local(REGISTRY[tid], inputs, params, tmp_path)


def out_raster(ctx, name) -> RasterData:
    return read_raster_file(Path(ctx.outputs[name]["path"]))


POLY_A = {"type": "Polygon", "coordinates": [[[69.21, 41.29], [69.25, 41.29], [69.25, 41.33], [69.21, 41.33], [69.21, 41.29]]]}
POLY_B = {"type": "Polygon", "coordinates": [[[69.24, 41.29], [69.28, 41.29], [69.28, 41.33], [69.24, 41.33], [69.24, 41.29]]]}
SMALL = {"type": "Polygon", "coordinates": [[[69.230, 41.300], [69.245, 41.302], [69.242, 41.315], [69.228, 41.312], [69.230, 41.300]]]}


def offset(big, small):
    """small grid big gridning qaysi (row, col) siljishida turadi (bir xil piksel o'lchami)."""
    tb, ts = big.grid.transform, small.grid.transform
    return int(round((tb.f - ts.f) / tb.a)), int(round((ts.c - tb.c) / tb.a))


# ---------------------------------------------------------------- registry/spec
def test_all_tool_ids_registered_with_categories():
    ids = {"raster.clip", "raster.merge", "raster.mosaic", "raster.reproject", "raster.resample", "raster.calculator",
           "raster.extract_bands", "raster.composite", "raster.statistics", "raster.cloudmask"}
    assert ids <= set(REGISTRY)
    for i in ids:
        t = REGISTRY[i]
        assert t.category == "Raster Analysis"
        spec = t.spec()
        for k in ("what", "why", "inputs", "formula", "interpretation", "limitations", "references"):
            assert spec["edu"].get(k), f"{i} edu.{k} bo'sh"
        assert isinstance(spec["edu"]["references"], list)


# ---------------------------------------------------------------- clip
def test_clip_small_polygon_nan_outside(tmp_path):
    r = load()
    ctx = run("raster.clip", {"input": r, "mask": {"type": "Feature", "properties": {}, "geometry": SMALL}}, {}, tmp_path)
    c = out_raster(ctx, "clipped")
    assert c.grid.width < r.grid.width and c.grid.height < r.grid.height
    poly = shape(transform_geom("EPSG:4326", r.grid.crs, SMALL))
    r0, c0 = offset(r, c)
    nir = c.bands["nir"]
    rng = np.random.default_rng(1)
    rows = rng.integers(0, c.grid.height, 400)
    cols = rng.integers(0, c.grid.width, 400)
    for i, j in zip(rows, cols):
        x, y = c.grid.transform @ (j + 0.5, i + 0.5)
        inside = poly.contains(Point(x, y))
        if inside:
            assert nir[i, j] == pytest.approx(r.bands["nir"][r0 + i, c0 + j])
        else:
            assert np.isnan(nir[i, j])
    assert ctx.reports["clip"]["valid_pixels"] == int(np.isfinite(nir).sum()) <= ctx.reports["clip"]["pixels_inside"]
    # maydon ≈ poligon maydoni (±5%)
    assert ctx.reports["clip"]["area_km2"] == pytest.approx(poly.area / 1e6, rel=0.05)


def test_clip_no_overlap_rejected(tmp_path):
    far = {"type": "Polygon", "coordinates": [[[60, 40], [60.1, 40], [60.1, 40.1], [60, 40.1], [60, 40]]]}
    with pytest.raises(ToolError):
        run("raster.clip", {"input": load(), "mask": far}, {}, tmp_path)


def test_clip_with_aoi_param_no_crop(tmp_path):
    r = load()
    ctx = run("raster.clip", {"input": r}, {"aoi": SMALL, "crop": False}, tmp_path)
    c = out_raster(ctx, "clipped")
    assert (c.grid.width, c.grid.height) == (r.grid.width, r.grid.height)
    assert 0 < np.isfinite(c.bands["red"]).sum() < 0.05 * c.bands["red"].size


# ---------------------------------------------------------------- reproject
def test_reproject_4326_and_back(tmp_path):
    r = load()
    ctx = run("raster.reproject", {"input": r}, {"target_crs": "EPSG:4326", "resampling": "nearest"}, tmp_path / "a")
    g = out_raster(ctx, "reprojected")
    assert g.grid.crs == "EPSG:4326"
    lon0, lat0, lon1, lat1 = g.grid.bounds
    # AOI 69.20–69.30E, 41.28–41.35N qamrab olinishi kerak
    assert lon0 <= 69.2001 and lon1 >= 69.2999 and lat0 <= 41.2801 and lat1 >= 41.3499
    assert lon1 - lon0 < 0.11 and lat1 - lat0 < 0.08
    ctx2 = run("raster.reproject", {"input": g}, {"target_crs": "32642", "resolution": 10, "resampling": "nearest"},
               tmp_path / "b")
    b = out_raster(ctx2, "reprojected")
    assert b.grid.crs == "EPSG:32642" and b.grid.res == 10
    ob, orig = b.grid.bounds, r.grid.bounds
    assert all(abs(p - q) <= 50 for p, q in zip(ob, orig))          # ±5 piksel
    r0, c0 = offset(b, r)
    for band in ("nir", "red", "qa"):
        a = r.bands[band]
        x = b.bands[band][r0:r0 + r.grid.height, c0:c0 + r.grid.width]
        m = np.isfinite(a) & np.isfinite(x)
        assert m.sum() > 0.95 * np.isfinite(a).sum()
        assert np.mean(a[m] == x[m]) > 0.75                          # nearest ikki marta: ko'p piksel aynan bir xil
        assert float(np.mean(x[m])) == pytest.approx(float(np.mean(a[m])), rel=0.005)
    assert set(np.unique(x[m])) <= {2.0, 4.0, 5.0, 6.0, 7.0}        # qa kategoriyali qoldi


def test_reproject_invalid_crs(tmp_path):
    with pytest.raises(ToolError, match="CRS"):
        run("raster.reproject", {"input": load()}, {"target_crs": "EPSG:99999999"}, tmp_path)
    with pytest.raises(ToolError, match="gradus"):
        run("raster.reproject", {"input": load()}, {"target_crs": "EPSG:4326", "resolution": 10}, tmp_path)


# ---------------------------------------------------------------- resample
def test_resample_10_to_20_average_equals_block_mean(tmp_path):
    r = load()
    ctx = run("raster.resample", {"input": r}, {"pixel_size": 20, "method": "average"}, tmp_path)
    o = out_raster(ctx, "resampled")
    assert o.grid.res == 20 and o.grid.width == 420 and o.grid.height == 391
    assert o.grid.transform.c == r.grid.transform.c and o.grid.transform.f == r.grid.transform.f
    for band in ("red", "swir16"):
        blk = r.bands[band][:780, :840].reshape(390, 2, 420, 2).astype("float64")
        full = np.isfinite(blk).all(axis=(1, 3))
        bm = blk.mean(axis=(1, 3))
        np.testing.assert_allclose(o.bands[band][:390, :420][full], bm[full], atol=1e-6)
    # qa average emas, nearest bilan: qiymatlar faqat mavjud sinf kodlari
    q = o.bands["qa"][np.isfinite(o.bands["qa"])]
    assert set(np.unique(q)) <= {2.0, 4.0, 5.0, 6.0, 7.0}
    assert "qa" in ctx.reports["resample"]["nearest_forced_for"]


# ---------------------------------------------------------------- mosaic / merge
def test_mosaic_two_overlapping_clips(tmp_path):
    r = load()
    a = out_raster(run("raster.clip", {"input": r, "mask": POLY_A}, {}, tmp_path / "a"), "clipped")
    b = out_raster(run("raster.clip", {"input": r, "mask": POLY_B}, {}, tmp_path / "b"), "clipped")
    for method in ("mean", "first", "last", "max"):
        ctx = run("raster.mosaic", {"raster_1": a, "raster_2": b}, {"method": method}, tmp_path / method)
        m = out_raster(ctx, "mosaic")
        assert m.grid.width > max(a.grid.width, b.grid.width)
        rep = ctx.reports["mosaic"]
        assert rep["overlap_pixels"] > 1000
        r0, c0 = offset(r, m)
        orig = r.bands["nir"][r0:r0 + m.grid.height, c0:c0 + m.grid.width]
        mv = m.bands["nir"]
        fin = np.isfinite(mv)
        # ikkala klip ham bir xil sahnadan — har qanday usulda qiymat asl bilan teng
        np.testing.assert_allclose(mv[fin], orig[fin], rtol=1e-6)
        ca = int(np.isfinite(a.bands["nir"]).sum())
        cb = int(np.isfinite(b.bands["nir"]).sum())
        assert int(fin.sum()) == ca + cb - rep["overlap_pixels"]


def test_mosaic_two_dates_max(tmp_path):
    a, b = load(F2025), load(F2020)
    ctx = run("raster.mosaic", {"raster_1": a, "raster_2": b}, {"method": "max"}, tmp_path)
    m = out_raster(ctx, "mosaic")
    assert m.grid == a.grid
    np.testing.assert_allclose(m.bands["nir"], np.fmax(a.bands["nir"], b.bands["nir"]), equal_nan=True)


def test_mosaic_band_mismatch_uzbek_error(tmp_path):
    r = load()
    sub = RasterData("x", r.grid, {"red": r.bands["red"], "nir": r.bands["nir"]}, [{"name": "red"}, {"name": "nir"}],
                     r.valid, {}, "kichik")
    with pytest.raises(ToolError, match="kanallar bir xil"):
        run("raster.mosaic", {"raster_1": r, "raster_2": sub}, {}, tmp_path)
    with pytest.raises(ToolError, match="Kamida ikkita"):
        run("raster.mosaic", {"raster_1": r}, {}, tmp_path)


def test_merge_stack_renames_duplicates(tmp_path):
    a, b = load(F2025), load(F2020)
    ctx = run("raster.merge", {"raster_1": a, "raster_2": b}, {"mode": "stack"}, tmp_path)
    m = out_raster(ctx, "merged")
    assert len(m.band_names) == 24 and "nir_2" in m.band_names
    np.testing.assert_array_equal(m.bands["nir_2"], b.bands["nir"])


# ---------------------------------------------------------------- calculator
@pytest.mark.parametrize("expr", [
    "__import__('os')", "nir.__class__", "(lambda x: x)(nir)", "[x for x in nir]", "nir[0]", "'abc'",
    "open('/etc/passwd')", "exec('1')", "eval('1')", "red if nir else blue", "nir.real", "getattr(nir, 'T')",
    "sqrt(x=nir)", "where(nir)", "foo + 1", "nir @ red", "nir // red", "{1: 2}", "(1).__class__", "True",
])
def test_calculator_rejects_unsafe(expr):
    r = load()
    with pytest.raises(rastercalc.CalcError):
        rastercalc.parse(expr, r.band_names)


def test_calculator_tool_rejects_with_toolerror(tmp_path):
    with pytest.raises(ToolError):
        run("raster.calculator", {"input": load()}, {"expression": "__import__('os').system('echo hi')"}, tmp_path)


def test_calculator_correctness(tmp_path):
    r = load()
    ctx = run("raster.calculator", {"input": r}, {"expression": "(nir - red) / (nir + red)", "output_name": "my ndvi"},
              tmp_path / "a")
    o = out_raster(ctx, "result")
    assert o.band_names == ["my_ndvi"]
    nir, red = r.bands["nir"].astype("float64"), r.bands["red"].astype("float64")
    exp = (nir - red) / (nir + red)
    np.testing.assert_allclose(o.bands["my_ndvi"], exp, rtol=1e-5, atol=1e-6, equal_nan=True)
    ctx = run("raster.calculator", {"input": r}, {"expression": "where((nir - red) / (nir + red) > 0.3, 1, 0)"},
              tmp_path / "b")
    w = out_raster(ctx, "result").bands["calc"]
    v = r.valid
    np.testing.assert_array_equal(w[v], (exp[v] > 0.3).astype("float32"))
    assert np.isnan(w[~v]).all()
    assert ctx.reports["calculator"]["binary"] is True


def test_calculator_div_zero_nan_and_functions():
    r = load()
    b = {k: r.bands[k] for k in ("nir", "red", "green")}
    z = rastercalc.evaluate("nir / (nir - nir)", b)
    assert np.isnan(z).all()
    big = rastercalc.evaluate("9 ** 9 ** 9 + nir", b)        # ulkan butun son yo'q, tez inf → NaN
    assert np.isnan(big).all()
    x = rastercalc.evaluate("clip(maximum(nir, red) * 2, 0, 1) + abs(-1) - sqrt(4) + log10(100) - 1", b)
    exp = np.clip(np.fmax(b["nir"], b["red"]) * 2, 0, 1)
    np.testing.assert_allclose(x, exp, atol=1e-6, equal_nan=True)
    m = rastercalc.evaluate("(green > 0.1) & ~(nir < 0.2) | isnan(red)", b)
    with np.errstate(invalid="ignore"):
        e = ((b["green"] > 0.1) & ~(b["nir"] < 0.2)) | np.isnan(b["red"])
    np.testing.assert_array_equal(m, e.astype("float32"))
    assert rastercalc.evaluate_scalar("(nir - red) / (nir + red)", {"nir": 0.3412, "red": 0.0521}) == \
        pytest.approx((0.3412 - 0.0521) / (0.3412 + 0.0521), rel=1e-6)


# ---------------------------------------------------------------- extract / composite / statistics
def test_extract_bands(tmp_path):
    r = load()
    o = out_raster(run("raster.extract_bands", {"input": r}, {"bands": ["nir", "red"]}, tmp_path), "extracted")
    assert o.band_names == ["nir", "red"]
    np.testing.assert_array_equal(o.bands["nir"], r.bands["nir"])
    with pytest.raises(ToolError, match="kanal"):
        run("raster.extract_bands", {"input": r}, {"bands": ["nir", "thermal"]}, tmp_path)


@pytest.mark.parametrize("preset", ["natural", "cir", "swir", "agriculture", "geology", "urban"])
def test_composite_presets_three_bands_0_1(tmp_path, preset):
    r = load()
    ctx = run("raster.composite", {"input": r}, {"preset": preset}, tmp_path)
    rec = ctx.outputs["composite"]
    assert rec["style"]["type"] == "rgb" and len(rec["style"]["bands"]) == 3
    o = out_raster(ctx, "composite")
    assert len(o.band_names) == 3
    for n in o.band_names:
        a = o.bands[n]
        v = a[r.valid]
        assert np.nanmin(v) >= 0 and np.nanmax(v) <= 1
        assert np.isnan(a[~r.valid]).all()
    assert ctx.reports["composite"]["explanation"]


def test_composite_cir_band_order_and_8bit(tmp_path):
    r = load()
    ctx = run("raster.composite", {"input": r}, {"preset": "cir", "visual_8bit": True}, tmp_path)
    assert ctx.reports["composite"]["rgb_bands"] == ["nir", "red", "green"]
    o = out_raster(ctx, "composite")
    with __import__("rasterio").open(ctx.outputs["composite"]["path"]) as ds:
        assert ds.dtypes[0] == "uint8" and ds.nodata == 0
    with pytest.raises(ToolError, match="kanal"):
        sub = RasterData("x", r.grid, {"red": r.bands["red"]}, [{"name": "red"}], r.valid, {}, "faqat-red")
        run("raster.composite", {"input": sub}, {"preset": "cir"}, tmp_path / "x")
    assert o.band_names == ["nir", "red", "green"]


def test_statistics_report(tmp_path):
    r = load()
    ctx = run("raster.statistics", {"input": r}, {"bands": ["red", "nir", "qa"]}, tmp_path)
    assert ctx.outputs == {}
    st = ctx.reports["statistics"]["bands"]
    v = r.bands["red"][np.isfinite(r.bands["red"])]
    assert st["red"]["count"] == v.size
    assert st["red"]["mean"] == pytest.approx(float(v.mean()), rel=1e-5)
    assert st["red"]["percentiles"]["50"] == pytest.approx(float(np.median(v)), rel=1e-5)
    assert sum(st["red"]["histogram"]["counts"]) == v.size
    assert st["qa"]["categorical"] and {c["value"] for c in st["qa"]["classes"]} == {2.0, 4.0, 5.0, 6.0, 7.0}
    corr = ctx.reports["statistics"]["correlation"]
    assert corr["bands"] == ["red", "nir"] and corr["matrix"][0][0] == pytest.approx(1.0)


# ---------------------------------------------------------------- cloudmask
def test_cloudmask_percentage_equals_scl_count(tmp_path):
    r = load()
    q = r.bands["qa"]
    qv = r.valid & np.isfinite(q)
    ctx = run("raster.cloudmask", {"input": r}, {"scl_classes": [6, 7]}, tmp_path / "a")
    rep = ctx.reports["cloudmask"]
    n = int(np.isin(q[qv], [6, 7]).sum())
    assert rep["sensor"] == "sentinel-2"
    assert rep["masked_pixels"] == n == 1019
    assert rep["masked_percent"] == pytest.approx(100 * n / int(qv.sum()), abs=1e-4)
    o = out_raster(ctx, "masked")
    assert np.isnan(o.bands["nir"][q == 6]).all()
    np.testing.assert_array_equal(o.bands["nir"][q == 4], r.bands["nir"][q == 4])
    np.testing.assert_array_equal(o.bands["qa"], q)                     # qa o'zgarmaydi
    mk = read_raster_file(Path(ctx.outputs["mask"]["path"]))
    assert int((mk.bands["cloudmask"] == 1).sum()) == n
    # standart sinflar (bulut/soya) — bu sahnada bulut yo'q
    rep0 = run("raster.cloudmask", {"input": r}, {}, tmp_path / "b").reports["cloudmask"]
    assert rep0["masked_pixels"] == int(np.isin(q[qv], [0, 1, 3, 8, 9, 10]).sum()) == 0
    # bufer maskani kengaytiradi
    rep2 = run("raster.cloudmask", {"input": r}, {"scl_classes": [6], "buffer_pixels": 2}, tmp_path / "c").reports["cloudmask"]
    assert rep2["masked_pixels"] > rep2["masked_before_buffer"] == 999


def test_cloudmask_requires_qa(tmp_path):
    r = load()
    sub = RasterData("x", r.grid, {"red": r.bands["red"]}, [{"name": "red"}], r.valid, {}, "qa-siz")
    with pytest.raises(ToolError, match="qa"):
        run("raster.cloudmask", {"input": sub}, {}, tmp_path)


def test_cloudmask_landsat_bits():
    from app.engine import cloudmask as cm
    qa = np.array([[21824, 22280, 23888, 1]], dtype="float32")   # bit6 clear, bit3 cloud, bit4 shadow, bit0 fill
    m = cm.landsat_qa_mask(qa, [0, 1, 2, 3, 4])
    assert m.tolist() == [[False, True, True, True]]
    assert cm.detect_qa_kind(qa) == "landsat"
    assert cm.detect_qa_kind(np.array([[4.0, 6.0]])) == "sentinel-2"


def test_calculator_chunked_equals_full():
    r = load()
    b = {k: r.bands[k] for k in ("nir", "red")}
    full = rastercalc.evaluate("(nir - red) / (nir + red)", b, chunk_rows=10_000)
    seen = []
    part = rastercalc.evaluate("(nir - red) / (nir + red)", b, chunk_rows=37, on_chunk=seen.append)
    np.testing.assert_array_equal(full, part)
    assert seen[-1] == 1.0 and len(seen) == int(np.ceil(r.grid.height / 37))


def test_specs_and_reports_strict_json(tmp_path):
    r = load()
    for t in REGISTRY.values():
        json.dumps(t.spec(), allow_nan=False)
    for tid, inp, p in [("raster.statistics", {"input": r}, {}), ("raster.cloudmask", {"input": r}, {}),
                        ("raster.composite", {"input": r}, {"preset": "urban"}),
                        ("raster.calculator", {"input": r}, {"expression": "nir / (red - red)"}),
                        ("raster.mosaic", {"raster_1": r, "raster_2": load(F2020)}, {"method": "mean"})]:
        ctx = run(tid, inp, p, tmp_path / tid)
        json.dumps(ctx.reports, allow_nan=False)
