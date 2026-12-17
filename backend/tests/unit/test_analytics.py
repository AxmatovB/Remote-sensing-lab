"""Classification & Analytics tool'lari testlari — REAL Sentinel-2 L2A fixture'larida (Toshkent).

Fixture'lar: /data/fixtures/ (2025-08-31 va 2020-08-22, bir xil 10 m grid, EPSG:32642, qa = SCL).
Ishga tushirish:  cd backend && PYTHONPATH=. .venv/bin/python -m pytest tests/unit/test_analytics.py -q

O'quv poligonlari TEST UCHUN 2025 sahnasining SCL (Scene Classification Layer) sinflaridan halol yasaladi:
SCL 6 = water, 4 = vegetation, 5 = not-vegetated. Bu haqiqiy ground truth emas (SCL — ESA Sen2Cor'ning o'z
avtomatik klassifikatsiyasi), faqat algoritmlar va accuracy hisobotining ichki izchilligini tekshirish uchun.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
from rasterio.features import geometry_mask
from rasterio.warp import transform_geom
from scipy import ndimage
from sklearn.metrics import cohen_kappa_score, confusion_matrix

import app.tools.change  # noqa: F401  (ro'yxatga olish)
import app.tools.classification  # noqa: F401
import app.tools.statistics  # noqa: F401
import app.tools.vector  # noqa: F401
from app.engine import accuracy as A
from app.engine import postprocess as P
from app.engine.indices import compute
from app.tools.base import REGISTRY, RasterData, ToolError, read_raster_file, run_tool_local

FIX = Path("/data/fixtures")
F2025 = FIX / "S2C_42TWL_20250831_0_L2A_tashkent.tif"
F2020 = FIX / "S2B_42TWL_20200822_0_L2A_tashkent.tif"

pytestmark = pytest.mark.skipif(not F2025.exists() or not F2020.exists(), reason="real fixture'lar topilmadi")


# ---------------------------------------------------------------- fixtures / yordamchilar

@pytest.fixture(scope="module")
def r2025() -> RasterData:
    return read_raster_file(F2025, "ds2025", provenance={"real": True, "collection": "sentinel-2-l2a",
                                                         "scene_ids": ["S2C_42TWL_20250831_0_L2A"]})


@pytest.fixture(scope="module")
def r2020() -> RasterData:
    return read_raster_file(F2020, "ds2020", provenance={"real": True, "collection": "sentinel-2-l2a",
                                                         "scene_ids": ["S2B_42TWL_20200822_0_L2A"]})


@pytest.fixture()
def wd(tmp_path) -> Path:
    return tmp_path


def run(tid, inputs, params, wd):
    return run_tool_local(REGISTRY[tid], inputs, params, wd)


def load_output(rec: dict, name: str = "") -> RasterData:
    return read_raster_file(Path(rec["path"]), rec["id"], band_meta=rec["bands"], provenance=rec["provenance"],
                            name=name or rec["name"])


def feature_valid(r: RasterData) -> np.ndarray:
    from app.engine.classify import default_feature_bands
    ok = r.valid.copy()
    for b in default_feature_bands(r.band_names):
        ok &= np.isfinite(r.bands[b])
    return ok


def pixel_square(r: RasterData, row: int, col: int, half: int) -> dict:
    """(row, col) markazli (2·half+1)² piksel kvadrati poligoni (EPSG:4326), chegaradan 0.2 piksel ichkarida."""
    t = r.grid.transform
    x0 = t.c + (col - half + 0.2) * t.a
    x1 = t.c + (col + half + 0.8) * t.a
    y0 = t.f + (row - half + 0.2) * t.e
    y1 = t.f + (row + half + 0.8) * t.e
    ring = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
    return transform_geom(r.grid.crs, "EPSG:4326", {"type": "Polygon", "coordinates": [ring]})


SCL_TRAINING = [(1, "Suv (Water)", 6, 1, 10), (2, "O'simlik (Vegetation)", 4, 2, 12), (3, "O'simliksiz (Not vegetated)", 5, 2, 12)]


def scl_training(r: RasterData, seed: int = 0, offset: int = 0) -> dict:
    """TEST UCHUN o'quv poligonlari: SCL bir jinsli joylaridan har sinfga bir nechta kvadrat.

    (kod, nom, SCL kodi, yarim o'lcham, poligonlar soni). `offset` — boshqa (mustaqil) poligonlar to'plami uchun.
    """
    scl = np.nan_to_num(r["qa"], nan=0).astype(np.uint8)
    ok = feature_valid(r)
    rng = np.random.default_rng(seed)
    feats = []
    for code, name, scl_code, half, n in SCL_TRAINING:
        size = 2 * half + 1
        m = (scl == scl_code) & ok
        homog = ndimage.minimum_filter(m.astype(np.uint8), size, mode="constant", cval=0) == 1
        rows, cols = np.nonzero(homog)
        assert rows.size > n, f"SCL {scl_code} uchun bir jinsli joy kam"
        order = rng.permutation(rows.size)
        chosen: list[tuple[int, int]] = []
        skipped = 0
        for i in order:
            rr, cc = int(rows[i]), int(cols[i])
            if all(max(abs(rr - a), abs(cc - b)) > size * 3 for a, b in chosen):
                if skipped < offset:
                    skipped += 1
                    continue
                chosen.append((rr, cc))
            if len(chosen) == n:
                break
        for rr, cc in chosen:
            feats.append({"type": "Feature", "geometry": pixel_square(r, rr, cc, half),
                          "properties": {"class_code": code, "class_name": name}})
    return {"type": "FeatureCollection", "features": feats}


# ---------------------------------------------------------------- accuracy engine

def test_accuracy_matches_sklearn():
    rng = np.random.default_rng(1)
    y_true = rng.integers(1, 6, 5000)
    y_pred = np.where(rng.random(5000) < 0.7, y_true, rng.integers(1, 6, 5000))
    labels = [1, 2, 3, 4, 5]
    rep = A.assess(y_true, y_pred, labels)
    cm = np.array(rep["matrix"])
    assert np.array_equal(cm, confusion_matrix(y_true, y_pred, labels=labels))
    assert rep["kappa"] == pytest.approx(cohen_kappa_score(y_true, y_pred, labels=labels), abs=1e-6)
    assert rep["overall_accuracy"] == pytest.approx(np.trace(cm) / cm.sum(), abs=1e-6)
    for i, pc in enumerate(rep["per_class"]):
        assert pc["producers_accuracy"] == pytest.approx(cm[i, i] / cm[i].sum(), abs=1e-6)
        assert pc["users_accuracy"] == pytest.approx(cm[i, i] / cm[:, i].sum(), abs=1e-6)
    # kod ro'yxatida yo'q qiymatlar sklearn kabi tashlanadi
    rep2 = A.assess(np.array([1, 2, 9]), np.array([1, 2, 2]), [1, 2])
    assert rep2["n"] == 2 and rep2["overall_accuracy"] == 1.0


# ---------------------------------------------------------------- unsupervised

@pytest.mark.parametrize("tid,params", [("classify.kmeans", {"n_clusters": 6}),
                                        ("classify.isodata", {"k_init": 5, "k_min": 3, "k_max": 10})])
def test_unsupervised_labels_on_valid_pixels_only(r2025, wd, tid, params):
    ctx = run(tid, {"raster": r2025}, params, wd)
    rec = ctx.outputs["classes"]
    out = load_output(rec)
    cls, names, classes = P.classes_from_raster(out)
    ok = feature_valid(r2025)
    assert np.array_equal(cls > 0, ok), "klaster belgisi faqat (va barcha) yaroqli piksellarda bo'lishi kerak"
    k = len(ctx.reports["clusters"])
    assert set(np.unique(cls[ok])) == set(range(1, k + 1))
    if tid == "classify.isodata":
        assert 3 <= k <= 10 and ctx.reports["iterations"]
    else:
        assert k == 6
    # markazlar = har klaster piksellarining haqiqiy o'rtachasi
    c1 = ctx.reports["clusters"][0]
    assert c1["mean"]["nir"] == pytest.approx(float(np.mean(r2025["nir"][cls == 1].astype(np.float64))), abs=1e-4)
    # maydonlar yig'indisi = yaroqli maydon
    tot = sum(a["area_ha"] for a in ctx.reports["class_areas"])
    assert tot == pytest.approx(ok.sum() * 100 / 1e4, rel=1e-4)
    assert rec["style"]["type"] == "classes" and len(rec["style"]["classes"]) == k
    assert rec["provenance"]["real"] is True


# ---------------------------------------------------------------- supervised

def _check_accuracy(acc: dict):
    cm = np.array(acc["matrix"])
    assert cm.sum() == acc["n"] == acc["test_pixels"] > 0
    assert acc["overall_accuracy"] == pytest.approx(np.trace(cm) / cm.sum(), abs=1e-6)
    # Kappa'ni sklearn bilan tekshirish: matritsadan y_true/y_pred ni tiklab
    labels = acc["labels"]
    yt, yp = [], []
    for i, a in enumerate(labels):
        for j, b in enumerate(labels):
            yt += [a] * int(cm[i, j])
            yp += [b] * int(cm[i, j])
    assert acc["kappa"] == pytest.approx(cohen_kappa_score(yt, yp, labels=labels), abs=1e-6)
    for i, pc in enumerate(acc["per_class"]):
        if cm[i].sum():
            assert pc["producers_accuracy"] == pytest.approx(cm[i, i] / cm[i].sum(), abs=1e-6)
        if cm[:, i].sum():
            assert pc["users_accuracy"] == pytest.approx(cm[i, i] / cm[:, i].sum(), abs=1e-6)
    assert acc["row_totals"] == cm.sum(1).tolist() and acc["col_totals"] == cm.sum(0).tolist()


@pytest.mark.parametrize("tid", ["classify.random_forest", "classify.svm"])
def test_supervised_scl_polygons(r2025, wd, tid):
    train = scl_training(r2025)
    ctx = run(tid, {"raster": r2025, "training": train}, {"n_trees": 100} if tid.endswith("forest") else {}, wd)
    acc = ctx.reports["accuracy"]
    _check_accuracy(acc)
    assert acc["split"] == "polygon"
    assert acc["overall_accuracy"] > 0.8, acc["overall_accuracy"]
    rec = ctx.outputs["classes"]
    labels = {c["value"]: c["label"] for c in rec["style"]["classes"]}
    assert labels == {1: "Suv (Water)", 2: "O'simlik (Vegetation)", 3: "O'simliksiz (Not vegetated)"}
    assert rec["style"]["classes"][0]["color"] == "#2166ac"   # LANDCOVER_COLORS Water
    out = load_output(rec)
    cls, _, _ = P.classes_from_raster(out)
    assert np.array_equal(cls > 0, feature_valid(r2025))
    if tid.endswith("forest"):
        fi = ctx.reports["feature_importance"]
        assert sum(f["importance"] for f in fi) == pytest.approx(1.0, abs=1e-3)
    # test va train poligonlari kesishmaydi: har sinfda train ham, test ham bor
    for row in ctx.reports["training"]:
        assert row["train_pixels"] > 0 and row["test_pixels"] > 0


def test_random_forest_independent_validation(r2025, wd):
    train = scl_training(r2025, seed=0)
    val = scl_training(r2025, seed=7, offset=3)
    ctx = run("classify.random_forest", {"raster": r2025, "training": train, "validation": val}, {"n_trees": 60}, wd)
    acc = ctx.reports["accuracy"]
    _check_accuracy(acc)
    assert acc["split"] == "validation"
    vm = np.zeros(r2025.valid.shape, bool)
    for f in val["features"]:
        g = transform_geom("EPSG:4326", r2025.grid.crs, f["geometry"])
        vm |= geometry_mask([g], out_shape=vm.shape, transform=r2025.grid.transform, invert=True)
    assert acc["n"] == int((vm & feature_valid(r2025)).sum())


def test_supervised_bad_training(r2025, wd):
    one = scl_training(r2025)
    one["features"] = [f for f in one["features"] if f["properties"]["class_code"] == 2]
    with pytest.raises(ToolError):
        run("classify.random_forest", {"raster": r2025, "training": one}, {}, wd)
    bad = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": one["features"][0]["geometry"], "properties": {"class_code": "x"}}]}
    with pytest.raises(ToolError):
        run("classify.svm", {"raster": r2025, "training": bad}, {}, wd)


# ---------------------------------------------------------------- threshold, majority, sieve

def _ndvi_raster(r: RasterData) -> RasterData:
    nd = compute("ndvi", r.bands)
    return RasterData("ndvi1", r.grid, {"ndvi": nd}, [{"name": "ndvi"}], r.valid & np.isfinite(nd),
                      {"real": True, "tool_id": "indices.ndvi"}, "NDVI 2025")


def test_threshold_ndvi_defaults(r2025, wd):
    nd = _ndvi_raster(r2025)
    ctx = run("classify.threshold", {"raster": nd}, {}, wd)
    assert ctx.reports["thresholds"]["breaks"] == [0.0, 0.2, 0.5]
    cls, names, _ = P.classes_from_raster(load_output(ctx.outputs["classes"]))
    v = nd.valid
    exp = np.digitize(nd["ndvi"][v], [0.0, 0.2, 0.5]) + 1
    assert np.array_equal(cls[v], exp) and (cls[~v] == 0).all()
    assert names[4].startswith("Zich")
    ctx2 = run("classify.threshold", {"raster": nd}, {"breaks": "0.3", "labels": "Past; Yuqori"}, wd)
    cls2, names2, _ = P.classes_from_raster(load_output(ctx2.outputs["classes"]))
    assert names2 == {1: "Past", 2: "Yuqori"} and np.array_equal(cls2[v], (nd["ndvi"][v] >= 0.3) + 1)


@pytest.fixture(scope="module")
def kmeans_out(r2025, tmp_path_factory):
    ctx = run("classify.kmeans", {"raster": r2025}, {"n_clusters": 6}, tmp_path_factory.mktemp("km"))
    return load_output(ctx.outputs["classes"], "kmeans2025")


def test_majority_filter_reduces_isolated(kmeans_out, wd):
    cls0, _, _ = P.classes_from_raster(kmeans_out)
    ctx = run("classify.majority_filter", {"raster": kmeans_out}, {"size": 3}, wd)
    s = ctx.reports["summary"]
    assert s["isolated_pixels_after"] < s["isolated_pixels_before"]
    assert s["isolated_pixels_before"] == int((P.component_sizes(cls0) == 1).sum())
    cls1, names1, _ = P.classes_from_raster(load_output(ctx.outputs["classes"]))
    assert np.array_equal(cls1 > 0, cls0 > 0)     # nodata o'zgarmaydi
    assert s["changed_pixels"] == int((cls1 != cls0).sum()) > 0
    assert names1[1] == "Klaster 1"               # nomlar saqlanadi
    # qo'lda tekshiruv: yakka piksel atrofidagilar sinfini oladi
    toy = np.full((5, 5), 2, np.uint8)
    toy[2, 2] = 1
    toy[0, 0] = 0
    out = P.majority_filter(toy, 3)
    assert out[2, 2] == 2 and out[0, 0] == 0


def test_sieve_removes_small_components(kmeans_out, wd):
    cls0, _, _ = P.classes_from_raster(kmeans_out)
    ctx = run("classify.sieve", {"raster": kmeans_out}, {"min_pixels": 12, "connectivity": 8}, wd)
    cls1, _, _ = P.classes_from_raster(load_output(ctx.outputs["classes"]))
    assert np.array_equal(cls1 > 0, cls0 > 0)
    sizes = P.component_sizes(cls1, 8)
    s = ctx.reports["summary"]
    assert s["small_components_before"] > 1000
    assert int((sizes < 12).sum()) == s["small_components_after"]
    assert s["small_components_after"] <= 0.01 * s["small_components_before"]   # faqat nodata bilan o'ralganlar qolishi mumkin


# ---------------------------------------------------------------- raster -> vector

def test_raster_to_vector_areas(kmeans_out, wd):
    ctx0 = run("classify.sieve", {"raster": kmeans_out}, {"min_pixels": 20}, wd)
    sv = load_output(ctx0.outputs["classes"])
    cls, names, _ = P.classes_from_raster(sv)
    ctx = run("vector.raster_to_vector", {"raster": sv}, {}, wd)
    fc = json.loads(Path(ctx.outputs["polygons"]["path"]).read_text())
    by = {}
    for f in fc["features"]:
        by[f["properties"]["class_code"]] = by.get(f["properties"]["class_code"], 0) + f["properties"]["area_m2"]
    for c in names:
        assert by.get(c, 0) == pytest.approx((cls == c).sum() * 100.0, rel=1e-6)
    assert fc["features"][0]["properties"]["class_name"].startswith("Klaster")
    # dissolve rejimi: sinf boshiga bitta obyekt, maydonlar bir xil
    ctx2 = run("vector.raster_to_vector", {"raster": sv}, {"dissolve": True, "simplify_m": 5}, wd)
    fc2 = json.loads(Path(ctx2.outputs["polygons"]["path"]).read_text())
    assert len(fc2["features"]) == len(names)
    for f in fc2["features"]:
        assert f["properties"]["area_m2"] == pytest.approx(by[f["properties"]["class_code"]], rel=1e-6)


# ---------------------------------------------------------------- zonal / histogram / class area

def test_zonal_mean_equals_numpy(r2025, wd):
    t = r2025.grid.transform
    r0, r1, c0, c1 = 200, 260, 300, 380
    ring = [[t.c + (c0 + 0.25) * t.a, t.f + (r0 + 0.25) * t.e], [t.c + (c1 - 0.25) * t.a, t.f + (r0 + 0.25) * t.e],
            [t.c + (c1 - 0.25) * t.a, t.f + (r1 - 0.25) * t.e], [t.c + (c0 + 0.25) * t.a, t.f + (r1 - 0.25) * t.e]]
    ring.append(ring[0])
    zone = transform_geom(r2025.grid.crs, "EPSG:4326", {"type": "Polygon", "coordinates": [ring]})
    zones = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": zone, "properties": {"name": "A"}}]}
    ctx = run("stats.zonal", {"raster": r2025, "zones": zones}, {"band": "nir"}, wd)
    row = ctx.reports["zonal"][0]
    win = r2025["nir"][r0:r1, c0:c1].astype(np.float64)
    vm = r2025.valid[r0:r1, c0:c1] & np.isfinite(win)
    assert row["count"] == int(vm.sum()) == (r1 - r0) * (c1 - c0)
    assert row["mean"] == pytest.approx(win[vm].mean(), abs=2e-6)
    assert row["std"] == pytest.approx(win[vm].std(), abs=2e-6)
    assert row["median"] == pytest.approx(np.median(win[vm]), abs=2e-6)
    fc = json.loads(Path(ctx.outputs["zones"]["path"]).read_text())
    assert fc["features"][0]["properties"]["nir_mean"] == pytest.approx(win[vm].mean(), rel=1e-5)
    assert fc["features"][0]["properties"]["zone_area_ha"] == pytest.approx(59.5 * 79.5 * 100 / 1e4, rel=0.003)


def test_zonal_classes_and_class_area(kmeans_out, wd):
    aoi = json.loads((FIX / "tashkent_aoi.geojson").read_text())
    ctx = run("stats.zonal", {"raster": kmeans_out, "zones": aoi}, {}, wd)
    assert ctx.reports["mode"] == "classes"
    cls, names, _ = P.classes_from_raster(kmeans_out)
    row = ctx.reports["zonal"][0]
    ctx2 = run("stats.class_area", {"raster": kmeans_out}, {}, wd)
    tab = ctx2.reports["class_areas"]
    assert tab[-1]["pixels"] == int((cls > 0).sum())
    assert sum(t["area_ha"] for t in tab[:-1]) == pytest.approx(tab[-1]["area_ha"], abs=0.05)
    # AOI raster bilan deyarli bir xil — zonadagi maydon jami maydonga yaqin
    assert row["total_ha"] == pytest.approx(tab[-1]["area_ha"], rel=0.02)


def test_histogram(r2025, wd):
    ctx = run("stats.histogram", {"raster": r2025}, {"band": "red", "bins": 50}, wd)
    h, s = ctx.reports["histogram"], ctx.reports["statistics"]
    assert sum(h["counts"]) == s["count"] == int((r2025.valid & np.isfinite(r2025["red"])).sum())
    assert len(h["edges"]) == 51


# ---------------------------------------------------------------- change detection

def test_index_difference_2020_2025(r2020, r2025, wd):
    ctx = run("change.index_difference", {"before": r2020, "after": r2025}, {"index": "ndvi"}, wd)
    tab = ctx.reports["change_areas"]
    total = tab[-1]
    assert sum(t["pixels"] for t in tab[:-1]) == total["pixels"]
    assert sum(t["area_ha"] for t in tab[:-1]) == pytest.approx(total["area_ha"], abs=0.05)
    # umumiy yaroqli maydon: ikkala sahnada ham bulutsiz (SCL maskasi) va NDVI aniqlangan piksellar
    from app.engine.cloudmask import s2_scl_mask
    ok = r2020.valid & r2025.valid
    for r in (r2020, r2025):
        ok &= ~s2_scl_mask(np.nan_to_num(r["qa"]).astype(np.uint8)) & np.isfinite(compute("ndvi", r.bands))
    assert total["pixels"] == int(ok.sum())
    assert total["area_km2"] == pytest.approx(ok.sum() * 100 / 1e6, rel=1e-4)
    d = load_output(ctx.outputs["difference"])
    exp = compute("ndvi", r2025.bands) - compute("ndvi", r2020.bands)
    assert np.allclose(d["delta"][ok], exp[ok], atol=1e-6)
    assert sum(ctx.reports["histogram"]["counts"]) <= total["pixels"]
    assert ctx.outputs["difference"]["style"]["cmap"] == "change"
    assert any("sun'iy yo'ldosh" in l["msg"] for l in ctx.logs)    # S2B va S2C ogohlantirishi


def test_image_difference(r2020, r2025, wd):
    ctx = run("change.image_difference", {"before": r2020, "after": r2025}, {"band": "swir16", "method": "std", "k_std": 2}, wd)
    th = ctx.reports["thresholds"]
    s = ctx.reports["difference_stats"]
    assert th["low"] == pytest.approx(s["mean"] - 2 * s["std"], rel=1e-4)
    tab = ctx.reports["change_areas"]
    assert sum(t["pixels"] for t in tab[:-1]) == tab[-1]["pixels"]


def test_landcover_transition(r2020, r2025, wd):
    nd20, nd25 = _ndvi_raster(r2020), _ndvi_raster(r2025)
    a = load_output(run("classify.threshold", {"raster": nd20}, {}, wd).outputs["classes"], "lc2020")
    b = load_output(run("classify.threshold", {"raster": nd25}, {}, wd).outputs["classes"], "lc2025")
    ctx = run("change.landcover", {"before": a, "after": b}, {}, wd)
    tm = ctx.reports["transition_matrix"]
    m = np.array(tm["matrix_ha"])
    ca, _, _ = P.classes_from_raster(a)
    cb, _, _ = P.classes_from_raster(b)
    both = (ca > 0) & (cb > 0)
    assert m.sum() == pytest.approx(both.sum() * 0.01, abs=0.05)
    assert np.array(tm["matrix_pixels"]).sum() == int(both.sum())
    for i, c in enumerate(tm["codes"]):
        assert m[i].sum() == pytest.approx(((ca == c) & both).sum() * 0.01, abs=0.05)
        assert m[:, i].sum() == pytest.approx(((cb == c) & both).sum() * 0.01, abs=0.05)
    pc = ctx.reports["per_class"]
    assert sum(p["gain_ha"] for p in pc) == pytest.approx(sum(p["loss_ha"] for p in pc), abs=0.1)
    assert tm["changed_ha"] + tm["unchanged_ha"] == pytest.approx(tm["total_ha"], abs=0.01)
    out = load_output(ctx.outputs["change"])
    oc, onames, _ = P.classes_from_raster(out)
    assert np.array_equal(oc[both], (ca[both].astype(int) * 10 + cb[both]).astype(np.uint8))
    assert "→" in onames[34] if 34 in onames else True


# ---------------------------------------------------------------- vector

def test_buffer_point_area(wd):
    pt = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [69.2401, 41.2995]}, "properties": {"id": 1}}
    ctx = run("vector.buffer", {"vector": pt}, {"distance_m": 1000}, wd)
    fc = json.loads(Path(ctx.outputs["buffer"]["path"]).read_text())
    a = fc["features"][0]["properties"]["area_km2"]
    assert a == pytest.approx(math.pi, rel=0.01)
    assert fc["features"][0]["properties"]["id"] == 1


def test_area_dissolve_clip(r2025, wd):
    # 1 km × 1 km UTM kvadrati — geodezik maydon ≈ 1 km² (UTM masshtab xatosi ≤0.1%)
    t = r2025.grid.transform
    x0, y0 = t.c + 1000, t.f - 3000

    def sq(x, y, s=1000.0):
        return transform_geom(r2025.grid.crs, "EPSG:4326",
                              {"type": "Polygon", "coordinates": [[[x, y], [x + s, y], [x + s, y - s], [x, y - s], [x, y]]]})
    feats = [{"type": "Feature", "geometry": sq(x0, y0), "properties": {"k": "a"}},
             {"type": "Feature", "geometry": sq(x0 + 500, y0), "properties": {"k": "a"}},
             {"type": "Feature", "geometry": sq(x0 + 3000, y0), "properties": {"k": "b"}}]
    fc_in = {"type": "FeatureCollection", "features": feats}
    ctx = run("vector.area", {"vector": fc_in}, {}, wd)
    m = json.loads(Path(ctx.outputs["measured"]["path"]).read_text())["features"]
    assert m[0]["properties"]["area_km2"] == pytest.approx(1.0, rel=0.002)
    assert m[0]["properties"]["perimeter_m"] == pytest.approx(4000, rel=0.002)
    ctx = run("vector.dissolve", {"vector": fc_in}, {"field": "k"}, wd)
    d = {f["properties"]["k"]: f["properties"] for f in json.loads(Path(ctx.outputs["dissolved"]["path"]).read_text())["features"]}
    assert d["a"]["count"] == 2 and d["a"]["area_km2"] == pytest.approx(1.5, rel=0.003)
    mask = {"type": "Feature", "geometry": sq(x0 + 250, y0), "properties": {}}
    ctx = run("vector.clip", {"vector": fc_in, "mask": mask}, {}, wd)
    c = json.loads(Path(ctx.outputs["clipped"]["path"]).read_text())["features"]
    assert len(c) == 2 and ctx.reports["summary"]["outside_mask"] == 1
    from app.engine.vectorops import geodesic_measures
    from shapely.geometry import shape
    assert geodesic_measures(shape(c[0]["geometry"]))["area_m2"] == pytest.approx(0.75e6, rel=0.003)


# ---------------------------------------------------------------- tool spec / edu

def test_specs_and_edu():
    ids = ["classify.kmeans", "classify.isodata", "classify.random_forest", "classify.svm", "classify.threshold",
           "classify.majority_filter", "classify.sieve", "classify.sample_reference", "change.image_difference",
           "change.index_difference", "change.landcover", "vector.raster_to_vector", "vector.buffer", "vector.dissolve",
           "vector.area", "vector.clip", "stats.zonal", "stats.histogram", "stats.class_area"]
    for i in ids:
        t = REGISTRY[i]
        s = t.spec()
        json.dumps(s)
        for k in ("what", "why", "inputs", "formula", "interpretation", "limitations", "references"):
            assert t.edu.get(k), (i, k)
        assert isinstance(t.edu["references"], list)


# ---------------------------------------------------------------- ESA WorldCover (tarmoq)

def _worldcover_reachable() -> bool:
    try:
        import httpx
        r = httpx.head("https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N39E069_Map.tif",
                       timeout=15, follow_redirects=True)
        return r.status_code == 200
    except Exception:
        return False


def test_sample_reference_worldcover(r2025, wd):
    if not _worldcover_reachable():
        pytest.skip("esa-worldcover.s3.eu-central-1.amazonaws.com ga ulanib bo'lmadi (proksi/tarmoq)")
    ctx = run("classify.sample_reference", {"raster": r2025}, {"n_per_class": 40}, wd)
    rec = ctx.outputs["training"]
    assert rec["provenance"]["source"] == "ESA WorldCover 2021 v200" and rec["provenance"]["real"] is True
    fc = json.loads(Path(rec["path"]).read_text())
    s = {x["code"]: x for x in ctx.reports["samples"]}
    assert len(fc["features"]) == sum(x["sampled"] for x in s.values()) > 0
    for f in fc["features"]:
        p = f["properties"]
        assert {80: 1, 10: 2, 20: 2, 30: 2, 50: 3, 60: 4, 40: 5}[p["worldcover_code"]] == p["class_code"]
        lon, lat = f["geometry"]["coordinates"]
        assert 69.19 < lon < 69.31 and 41.27 < lat < 41.36
    assert s[3]["sampled"] == 40   # Toshkentda Built-up ko'p
    # namunalar bilan RF ishlaydi (kamida ikki sinf bo'lsa)
    if sum(1 for x in s.values() if x["sampled"] >= 5) >= 2:
        ctx2 = run("classify.random_forest", {"raster": r2025, "training": fc}, {"n_trees": 50}, wd)
        _check_accuracy(ctx2.reports["accuracy"])


def test_cell_area_geographic_and_non_class_input(r2025, wd):
    from affine import Affine
    from app.engine.grid import Grid
    g = Grid("EPSG:4326", Affine(1 / 12000, 0, 69.0, 0, -1 / 12000, 41.3), 10, 4)
    a = P.cell_area_m2(g)
    assert a.shape == (4, 1)
    # ~ (111.32 km · cos φ / 12000) × (110.95 km / 12000) ≈ 64.5 m² (41.3° kenglikda)
    assert float(a[0, 0]) == pytest.approx(64.5, rel=0.01)
    assert P.cell_area_m2(r2025.grid) == 100.0
    with pytest.raises(ToolError):
        run("classify.majority_filter", {"raster": r2025}, {"size": 3}, wd)
