"""5. O'zgarishlarni aniqlash: 2020-08-22 va 2025-08-31 (bir xil grid, real fiksturalar)."""
from __future__ import annotations

import numpy as np
import pytest


def test_index_difference_ndvi(api, ds2020, ds2025):
    j = api.run("change.index_difference", {"before": ds2020["id"], "after": ds2025["id"]},
                {"index": "ndvi", "method": "fixed", "threshold": 0.1})
    rep = j["result"]["report"]
    rows = rep["change_areas"]
    total = rows[-1]
    assert total["code"] is None
    assert sum(r["pixels"] for r in rows[:-1]) == total["pixels"]
    assert sum(r["area_ha"] for r in rows[:-1]) == pytest.approx(total["area_ha"], abs=0.05)
    assert sum(r["percent"] for r in rows[:-1]) == pytest.approx(100, abs=0.05)
    # ikkala sanada ham yaroqli piksellar (bulut/nodata maskalangan) — AOI maydonidan oshmaydi
    assert 60 < total["area_km2"] <= 65.7
    s = rep["summary"]
    assert s["decrease_ha"] == rows[0]["area_ha"] and s["increase_ha"] == rows[2]["area_ha"]
    st = rep["difference_stats"]
    assert -2 <= st["min"] <= st["max"] <= 2
    assert rep["index_stats"]["after_mean"] - rep["index_stats"]["before_mean"] == pytest.approx(st["mean"], abs=0.01)
    # ΔNDVI rasterini mustaqil hisoblash bilan solishtirish (yuklab olingan GeoTIFF)
    import rasterio
    did = j["result"]["outputs"]["difference"]
    r = api.get(f"/datasets/{did}/download", params={"format": "tif"})
    from .conftest import S2_2020, S2_2025

    def ndvi(p):
        with rasterio.open(p) as ds:
            n = list(ds.descriptions)
            a = ds.read()
            nir, red, qa = a[n.index("nir")], a[n.index("red")], a[n.index("qa")]
            v = (nir - red) / (nir + red)
            v[np.isin(qa, [0, 1, 3, 8, 9, 10])] = np.nan
            return v
    exp = ndvi(S2_2025) - ndvi(S2_2020)
    with rasterio.MemoryFile(r.content) as mf, mf.open() as ds:
        got = ds.read(1).astype("float64")
    ok = np.isfinite(exp) & np.isfinite(got)
    assert ok.sum() == pytest.approx(total["pixels"], rel=0.002)
    assert np.nanmax(np.abs(got[ok] - exp[ok])) < 1e-4


def test_landcover_change_between_threshold_maps(api, ds2020, ds2025):
    cls = {}
    for k, d in (("before", ds2020), ("after", ds2025)):
        n = api.run("indices.ndvi", {"input": d["id"]})
        t = api.run("classify.threshold", {"raster": n["result"]["outputs"]["ndvi"]},
                    {"breaks": "0, 0.2, 0.5", "labels": "Suv; Ochiq yer; Siyrak o'simlik; Zich o'simlik"})
        names = [r["class"] for r in t["result"]["report"]["class_areas"]]
        assert names[:4] == ["Suv", "Ochiq yer", "Siyrak o'simlik", "Zich o'simlik"]
        cls[k] = t["result"]["outputs"]["classes"]
    j = api.run("change.landcover", cls)
    tm = j["result"]["report"]["transition_matrix"]
    m = np.array(tm["matrix_ha"])
    assert m.shape == (4, 4)
    assert m.sum() == pytest.approx(tm["total_ha"], abs=0.1)
    assert np.trace(m) == pytest.approx(tm["unchanged_ha"], abs=0.1)
    assert tm["changed_ha"] + tm["unchanged_ha"] == pytest.approx(tm["total_ha"], abs=0.05)
    assert list(m.sum(axis=1)) == pytest.approx(tm["row_totals_ha"], abs=0.05)
    assert list(m.sum(axis=0)) == pytest.approx(tm["col_totals_ha"], abs=0.05)
    for pc in tm["per_class"]:
        assert pc["gain_ha"] - pc["loss_ha"] == pytest.approx(pc["net_ha"], abs=0.02)
        assert pc["after_ha"] - pc["before_ha"] == pytest.approx(pc["net_ha"], abs=0.02)
    assert tm["names"][0] == "Suv"


@pytest.fixture(scope="module")
def ndvi_only(api, ds2025):
    return api.run("indices.ndvi", {"input": ds2025["id"]})["result"]["outputs"]["ndvi"]


def test_index_difference_prevalidates_bands(api, ds2025, ndvi_only):
    r = api.post("/jobs", json={"tool_id": "change.index_difference",
                                "inputs": {"before": ndvi_only, "after": ds2025["id"]},
                                "params": {"index": "ndvi", "threshold": 0.11}})
    assert r.status_code == 422, r.text


def test_index_difference_wrong_bands_fails_cleanly(api, ds2025, ndvi_only):
    from .conftest import is_uzbek
    r = api.post("/jobs", json={"tool_id": "change.index_difference",
                                "inputs": {"before": ndvi_only, "after": ds2025["id"]},
                                "params": {"index": "ndvi", "threshold": 0.12}})
    if r.status_code == 422:
        assert is_uzbek(r.json()["detail"])
        return
    j = api.wait(r.json())
    assert j["status"] == "failed" and is_uzbek(j["error"]) and "nir" in j["error"]
