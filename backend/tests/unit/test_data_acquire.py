"""data.acquire / data.cloud_stats / data.spectrum — real Sentinel-2 L2A COG'lar bilan (AWS sentinel-cogs).
Bucket'ga ulanib bo'lmasa — skip."""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import numpy as np
import pytest

from app.catalog import service
from app.config import get_settings
from app.tools.base import REGISTRY, ToolError, read_raster_file, run_tool_local

import app.tools.data  # noqa: F401  (tool'larni ro'yxatga oladi)

FIX = Path("/data/fixtures")
AOI = json.loads((FIX / "tashkent_aoi.geojson").read_text())
SCENE = "S2C_42TWL_20250831_0_L2A"
CLOUDY = "S2C_42TWL_20250430_0_L2A"     # katak bulutliligi 35.6%, AOI ichida ~20% bulut
VEG = (69.26924, 41.31747)              # Toshkent: zich daraxtzor (fixture'da NDVI ≈ 0.90)
WATER = (69.24183, 41.30177)            # Toshkent: suv havzasi (fixture'da SCL = 6)


@pytest.fixture(scope="module", autouse=True)
def s3_ok():
    try:
        r = httpx.get(get_settings().sentinel_cogs_bucket_url + "/?list-type=2&max-keys=1&prefix=sentinel-s2-l2a-cogs/42/", timeout=10)
        ok = r.status_code == 200
    except Exception:  # noqa: BLE001
        ok = False
    if not ok:
        pytest.skip("AWS sentinel-cogs bucket'iga ulanib bo'lmadi")


@pytest.fixture(autouse=True)
def _no_db(monkeypatch):
    monkeypatch.setattr(service, "_db_off_until", float("inf"))


@pytest.fixture(scope="module")
def acquired(tmp_path_factory):
    ctx = run_tool_local(REGISTRY["data.acquire"], {"scene": SCENE, "aoi": AOI}, {}, tmp_path_factory.mktemp("acq"))
    return ctx


def test_acquire_matches_architect_fixture(acquired):
    rec = acquired.outputs["reflectance"]
    got = read_raster_file(Path(rec["path"]))
    ref = read_raster_file(FIX / "S2C_42TWL_20250831_0_L2A_tashkent.tif")
    assert got.grid == ref.grid                         # bir xil grid (EPSG:32642, 10 m, 840×781)
    assert got.band_names == ref.band_names
    for b in ("red", "nir", "green", "swir16", "qa"):
        assert np.array_equal(np.isnan(got[b]), np.isnan(ref[b])), b
        np.testing.assert_allclose(got[b], ref[b], atol=1e-6, equal_nan=True)


def test_acquire_metadata_style_provenance(acquired):
    rec = acquired.outputs["reflectance"]
    bm = {b["name"]: b for b in rec["bands"]}
    assert bm["red"]["description"] == "B04 Red 664.6 nm" and bm["red"]["unit"] == "reflectance"
    assert bm["red"]["center_nm"] == 664.6 and bm["qa"]["unit"] == "class"
    st = rec["style"]
    assert st["type"] == "rgb" and st["bands"] == ["red", "green", "blue"] and st["min"][0] < st["max"][0]
    p = rec["provenance"]
    assert p["real"] is True and p["demo"] is False and p["scene_ids"] == [SCENE]
    assert p["collection"] == "sentinel-2-l2a" and p["provider"] in ("s3-sentinel-cogs", "earth-search")
    red = next(a for a in p["assets_read"] if a["band"] == "red")
    assert red["scale"] == 0.0001 and red["offset"] == 0.0 and red["offset_in_metadata"] == -0.1
    sw = next(a for a in p["assets_read"] if a["band"] == "swir16")
    assert sw["src_res_m"] == 20 and sw["resampling"] == "bilinear"
    assert all("?" not in a["href"] for a in p["assets_read"])
    rep = acquired.reports["acquisition"]
    assert rep["grid"]["width"] == 840 and rep["grid"]["height"] == 781
    assert rep["aoi_cloud"]["cloud_pct"] < 1 and rep["aoi_cloud"]["vegetation_pct"] > 5
    assert len(rep["reads"]) == 12 and rep["valid_pct"] > 99
    msgs = [l["msg"] for l in acquired.logs]
    assert sum("kanali o'qildi" in m for m in msgs) == 12
    assert "what" in REGISTRY["data.acquire"].edu and "limitations" in REGISTRY["data.acquire"].edu


def test_cloud_mask_sets_nan(tmp_path):
    base = run_tool_local(REGISTRY["data.acquire"], {"scene": CLOUDY, "aoi": AOI},
                          {"bands": ["red", "nir"], "resolution": 20}, tmp_path / "a")
    masked = run_tool_local(REGISTRY["data.acquire"], {"scene": CLOUDY, "aoi": AOI},
                            {"bands": ["red", "nir"], "resolution": 20, "cloud_mask": True}, tmp_path / "b")
    a = read_raster_file(Path(base.outputs["reflectance"]["path"]))
    b = read_raster_file(Path(masked.outputs["reflectance"]["path"]))
    assert a.grid.res == 20
    qa = b["qa"]
    cloudy = np.isin(qa, [3, 8, 9, 10])
    assert cloudy.sum() > 1000                                    # sahnada AOI ichida haqiqiy bulut bor
    assert np.all(np.isnan(b["red"][cloudy])) and np.all(np.isnan(b["nir"][cloudy]))
    assert np.all(np.isfinite(a["red"][cloudy]))                  # maskasiz versiyada qiymat bor
    clear = np.isin(qa, [4, 5, 6])
    np.testing.assert_allclose(a["red"][clear], b["red"][clear])
    rep = masked.reports["acquisition"]
    assert rep["cloud_mask"]["applied"] and rep["cloud_mask"]["masked_pct"] > 5
    assert rep["aoi_cloud"]["cloud_pct"] > 5


def test_cloud_stats(tmp_path):
    ctx = run_tool_local(REGISTRY["data.cloud_stats"], {"scene": CLOUDY, "aoi": AOI}, {}, tmp_path)
    r = ctx.reports["cloud_stats"]
    assert r["qa_res_m"] == 20 and r["source"].startswith("SCL")
    assert 5 < r["cloud_pct"] < 60 and r["scene_cloud_cover_pct"] > 30
    assert abs(sum(r["classes_pct"].values()) - 100) < 0.5
    assert not ctx.outputs


def test_spectrum_vegetation_and_water():
    veg = service.spectrum(SCENE, *VEG)
    v = {b["common"]: b["value"] for b in veg["bands"]}
    assert v["nir"] > 3 * v["red"] and v["nir"] > 0.2
    assert veg["qa"]["class"] == "Vegetation"
    assert [b["center_nm"] for b in veg["bands"]] == sorted(b["center_nm"] for b in veg["bands"])
    assert {"band_id", "common", "center_nm", "value"} <= set(veg["bands"][0])
    w = service.spectrum(SCENE, *WATER)
    wv = {b["common"]: b["value"] for b in w["bands"]}
    assert wv["nir"] < wv["green"]
    assert w["qa"]["class"] == "Water"
    assert w["provenance"]["real"] is True


def test_spectrum_tool_and_outside_point(tmp_path):
    ctx = run_tool_local(REGISTRY["data.spectrum"], {"scene": SCENE}, {"lon": VEG[0], "lat": VEG[1]}, tmp_path)
    assert ctx.reports["spectrum"]["qa"]["code"] == 4
    with pytest.raises(ValueError, match="footprint"):
        service.spectrum(SCENE, 75.0, 41.3)


def test_acquire_errors(tmp_path, monkeypatch):
    t = REGISTRY["data.acquire"]
    with pytest.raises(ToolError, match="kanal"):
        run_tool_local(t, {"scene": SCENE, "aoi": AOI}, {"bands": ["red", "lwir11"]}, tmp_path)
    far = {"type": "Polygon", "coordinates": [[[60, 40], [60.1, 40], [60.1, 40.1], [60, 40.1], [60, 40]]]}
    with pytest.raises(ToolError, match="kesishmaydi"):
        run_tool_local(t, {"scene": SCENE, "aoi": far}, {}, tmp_path)
    # Piksel chegarasidan oshsa — xato emas: piksel o'lchami avtomatik kattalashtiriladi (COG overview'dan)
    monkeypatch.setattr(get_settings(), "max_pixels", 1000)
    ctx = run_tool_local(t, {"scene": SCENE, "aoi": AOI}, {"bands": ["red"]}, tmp_path / "big")
    rep = ctx.reports["acquisition"]
    g = rep["grid"]
    assert g["width"] * g["height"] <= 1000 and rep["resolution_note"] and "kattalashtirildi" in rep["resolution_note"]
    big = {"type": "Polygon", "coordinates": [[[40, 30], [80, 30], [80, 55], [40, 55], [40, 30]]]}
    with pytest.raises(ToolError, match="juda katta"):
        run_tool_local(t, {"scene": SCENE, "aoi": big}, {"bands": ["red"]}, tmp_path / "huge")
