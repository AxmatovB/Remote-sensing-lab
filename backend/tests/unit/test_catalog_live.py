"""Katalog: jonli (tarmoq) testlar. AWS sentinel-cogs bucket ishlamasa — skip.
Planetary Computer / Earth Search / CDSE / NASA hostlari yopiq bo'lsa — tegishli testlar skip bo'ladi."""
from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
import pytest

from app.catalog import earth_search, planetary, s3_sentinel, service
from app.config import get_settings

AOI = json.loads(Path("/data/fixtures/tashkent_aoi.geojson").read_text())


def _reachable(url: str) -> bool:
    try:
        r = httpx.get(url, timeout=10)
        return r.status_code < 500
    except Exception:  # noqa: BLE001
        return False


@pytest.fixture(scope="module")
def s3_ok():
    if not _reachable(get_settings().sentinel_cogs_bucket_url + "/?list-type=2&max-keys=1&prefix=sentinel-s2-l2a-cogs/42/T/WL/2025/8/"):
        pytest.skip("AWS sentinel-cogs bucket'iga ulanib bo'lmadi")


@pytest.fixture(scope="module")
def pc_ok():
    if not _reachable(f"{get_settings().planetary_computer_url}/collections/landsat-c2-l2"):
        pytest.skip("Planetary Computer STAC API ga ulanib bo'lmadi (sandbox proksisi yopgan bo'lishi mumkin)")


@pytest.fixture(autouse=True)
def _no_db(monkeypatch):
    monkeypatch.setattr(service, "_db_off_until", float("inf"))


def test_s3_search_tashkent_aug_2025(s3_ok):
    t0 = time.perf_counter()
    scenes, notes = s3_sentinel.search_with_notes(AOI, "2025-08-01", "2025-08-31", 20, limit=10)
    dt = time.perf_counter() - t0
    assert dt < 30
    ids = [s["id"] for s in scenes]
    assert "S2C_42TWL_20250831_0_L2A" in ids
    assert len(scenes) == 10
    dts = [s["datetime"] for s in scenes]
    assert dts == sorted(dts, reverse=True)
    for s in scenes:
        assert s["epsg"] == 32642 and s["crs"] == "EPSG:32642"
        assert s["cloud_cover"] <= 20
        assert "2025-08-01" <= s["datetime"][:10] <= "2025-08-31"
        assert s["aoi_coverage_pct"] == 100.0
        assert s["real"] is True and s["provider"] == "s3-sentinel-cogs"
        assert s["self_href"].startswith("https://sentinel-cogs.s3.us-west-2.amazonaws.com/")
        assert s["processing_level"] == "L2A"
    top = next(s for s in scenes if s["id"] == "S2C_42TWL_20250831_0_L2A")
    assert abs(top["cloud_cover"] - 0.011093) < 1e-6
    assert any("42TWL" in n for n in notes)


def test_s3_cloud_filter_and_limit(s3_ok):
    scenes = s3_sentinel.search(AOI, "2025-04-01", "2025-05-31", 1.0, limit=3)
    assert 1 <= len(scenes) <= 3
    assert all(s["cloud_cover"] <= 1.0 for s in scenes)


def test_s3_dedupe_reprocessed_versions(s3_ok):
    scenes, notes = s3_sentinel.search_with_notes(AOI, "2019-07-04", "2019-07-04", 100, limit=10)
    ids = [s["id"] for s in scenes]
    # _0_ (baseline 02.12) va _2_ (05.00) — bir xil granula; eng yangisi qoladi
    assert "S2A_42TWL_20190704_2_L2A" in ids and "S2A_42TWL_20190704_0_L2A" not in ids
    kept = next(s for s in scenes if s["id"] == "S2A_42TWL_20190704_2_L2A")
    assert kept["processing_baseline"] == "05.00" and "S2A_42TWL_20190704_0_L2A" in kept["superseded_ids"]
    assert any("qayta ishlangan" in n for n in notes)


def test_s3_search_across_utm_zones(s3_ok):
    aoi = {"type": "Polygon", "coordinates": [[[71.9, 41.2], [72.1, 41.2], [72.1, 41.3], [71.9, 41.3], [71.9, 41.2]]]}
    scenes = s3_sentinel.search(aoi, "2025-08-10", "2025-08-20", 30, limit=10)
    epsgs = {s["epsg"] for s in scenes}
    assert epsgs == {32642, 32643}


def test_get_item_s3(s3_ok):
    sc = s3_sentinel.get_item("S2C_42TWL_20250831_0_L2A")
    assert sc["id"] == "S2C_42TWL_20250831_0_L2A" and sc["epsg"] == 32642
    assert sc["properties"]["earthsearch:boa_offset_applied"] is True
    assert sc["assets"]["red"]["offset"] == 0.0 and sc["assets"]["red"]["scale"] == 0.0001
    assert sc["band_assets"]["qa"] == "scl"
    with pytest.raises(KeyError):
        s3_sentinel.get_item("S2C_42TWL_20250832_0_L2A")


def test_service_search_falls_back_and_says_so(s3_ok):
    res = service.search("sentinel-2-l2a", AOI, "2025-08-25", "2025-08-31", 20, 5)
    assert res["count"] >= 1
    if res["provider"] == earth_search.LABEL:      # Earth Search ochiq muhitda (Bobur serveri)
        assert res["scenes"][0]["provider"] == "earth-search"
    else:
        assert res["provider"] == s3_sentinel.LABEL
        assert any("sentinel-cogs" in n for n in res["notes"])
    s = res["scenes"][0]
    for k in ("id", "collection", "provider", "platform", "datetime", "cloud_cover", "epsg", "crs", "pixel_size_m",
              "processing_level", "bbox", "geometry", "bands", "aoi_coverage_pct", "self_href"):
        assert k in s
    sc = service.get_scene(s["id"])
    md = service.metadata(sc)
    assert md["Scene ID"] == s["id"] and md["CRS"] == "EPSG:32642" and md["Real Data"] is True


def test_earth_search_live_if_reachable():
    if not _reachable(get_settings().earth_search_url + "/collections/sentinel-2-l2a"):
        pytest.skip("Earth Search STAC API ga ulanib bo'lmadi (sandbox proksisi yopgan)")
    scenes = earth_search.search(AOI, "2025-08-01", "2025-08-31", 20, limit=5)
    assert scenes and all(s["cloud_cover"] <= 20 for s in scenes)


def test_planetary_landsat_live(pc_ok):
    scenes = planetary.search(AOI, "2025-07-01", "2025-08-31", 30, limit=5)
    assert scenes
    for s in scenes:
        assert s["platform"] in ("landsat-8", "landsat-9")
        assert s["assets"]["red"]["scale"] == pytest.approx(2.75e-05)
        assert s["assets"]["red"]["offset"] == pytest.approx(-0.2)
    signed = service.asset_href(scenes[0], "red")
    assert "?" in signed and ".blob.core.windows.net" in signed


def test_planetary_s1_live(pc_ok):
    res = service.search("sentinel-1-grd", AOI, "2025-08-01", "2025-08-31", 100, 3)
    assert all(s["kind"] == "sar" and s["bands"] == [] for s in res["scenes"])
