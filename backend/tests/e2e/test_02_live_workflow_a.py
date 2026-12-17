"""2. Real ma'lumot ish oqimi A (jonli AWS sentinel-cogs): AOI → katalog → sahna → spektr → acquire → tile → identify."""
from __future__ import annotations

import io
import re

import pytest

from .conftest import LIVE_SCENE_2025, PARK_PT, WATER_PT, is_uzbek, tile_xy

pytestmark = pytest.mark.live
REQUIRED_META = ["Acquisition Date", "Satellite ID", "Sensor", "Scene ID", "Cloud Cover", "CRS", "Pixel Size",
                 "Bands", "Processing Level"]


def _meta_get(meta: dict, key: str):
    for k, v in meta.items():
        if k == key or k.startswith(key + " ") or k.startswith(key + "("):
            return v
    raise KeyError(key)


def test_aoi_describe_matches_geod(api, aoi):
    from pyproj import Geod
    from shapely.geometry import shape
    r = api.post("/aoi/describe", json={"geometry": aoi})
    assert r.status_code == 200, r.text
    info = r.json()
    area, perim = Geod(ellps="WGS84").geometry_area_perimeter(shape(aoi))
    assert abs(info["area_km2"] - abs(area) / 1e6) < 1e-3 * abs(area) / 1e6
    assert abs(info["perimeter_km"] - perim / 1e3) < 1e-3 * perim / 1e3
    assert info["utm_crs"] == "EPSG:32642"
    assert info["processable"] is True
    assert info["bbox"] == pytest.approx([69.2, 41.28, 69.3, 41.35])


@pytest.fixture(scope="module")
def search(api, aoi):
    r = api.post("/catalog/search", json={"collection": "sentinel-2-l2a", "aoi": aoi, "start": "2025-08-01",
                                          "end": "2025-08-31", "max_cloud": 20, "limit": 20})
    if r.status_code == 502:
        pytest.skip(f"Katalog manbasi tarmoqda mavjud emas: {r.json().get('detail')}")
    assert r.status_code == 200, r.text
    return r.json()


def test_catalog_search_s3_fallback(search):
    assert search["count"] == len(search["scenes"]) > 0
    notes = " ".join(search["notes"])
    # Earth Search STAC API bu muhitda yopiq — zaxira S3 qidiruvi haqida halol eslatma bo'lishi shart
    assert "sentinel-cogs" in notes or "S3" in notes or "bucket" in notes.lower(), search["notes"]
    ids = [s["id"] for s in search["scenes"]]
    assert LIVE_SCENE_2025 in ids
    for s in search["scenes"]:
        assert re.fullmatch(r"S2[ABC]_\d{2}[A-Z]{3}_\d{8}_\d_L2A", s["id"]), s["id"]
        assert s["real"] is True
        assert s["cloud_cover"] <= 20
        assert "2025-08-01" <= s["datetime"][:10] <= "2025-08-31"
        assert s["epsg"] == 32642


def test_scene_metadata_fields(api, search):
    r = api.get(f"/scenes/{LIVE_SCENE_2025}")
    assert r.status_code == 200, r.text
    meta = r.json()["metadata"]
    missing = [k for k in REQUIRED_META if not any(m == k or m.startswith(k) for m in meta)]
    assert not missing, f"metadata'da yo'q: {missing}; bor: {list(meta)}"
    assert _meta_get(meta, "Scene ID") == LIVE_SCENE_2025
    assert _meta_get(meta, "Acquisition Date").startswith("2025-08-31")
    assert _meta_get(meta, "Satellite ID") == "sentinel-2c"
    assert _meta_get(meta, "CRS") == "EPSG:32642"
    assert _meta_get(meta, "Pixel Size") == 10
    assert _meta_get(meta, "Processing Level") == "L2A"
    assert {"blue", "green", "red", "nir", "swir16", "swir22"} <= set(_meta_get(meta, "Bands"))
    assert meta.get("Real Data") is True
    # Earth Search COG: BOA offset allaqachon qo'llangan → reflectance offset 0
    assert meta.get("BOA Offset Applied in COG") is True
    assert meta["Reflectance Scale/Offset"]["nir"] == [0.0001, 0.0]


def _spec(api, pt):
    r = api.get(f"/scenes/{LIVE_SCENE_2025}/spectrum", params={"lon": pt[0], "lat": pt[1]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["provenance"]["real"] is True and d["provenance"]["demo"] is False
    return d, {b["common"]: b["value"] for b in d["bands"]}


def test_spectrum_park_vs_water(api, search):
    d, park = _spec(api, PARK_PT)
    assert d["qa"]["class"] == "Vegetation"
    assert park["nir"] > 4 * park["red"], park            # NIR ≫ RED (sog'lom o'simlik)
    assert park["nir"] > 0.3
    nm = {b["common"]: b["center_nm"] for b in d["bands"]}
    assert nm["nir"] == pytest.approx(832.8, abs=10) and nm["nir08"] == pytest.approx(864.7, abs=2)
    assert nm["swir16"] == pytest.approx(1613.7, abs=5) and nm["swir22"] == pytest.approx(2202.4, abs=5)
    d, water = _spec(api, WATER_PT)
    assert d["qa"]["class"] == "Water"
    assert water["nir"] < water["green"], water            # NIR < GREEN (suv)
    # BOA offset 2-marta qo'llanmaganini tekshirish: suvda NIR ≈ 0, manfiy emas (−0.1 qo'llansa ≈ −0.097 bo'lardi)
    assert 0 <= water["nir"] < 0.03


@pytest.fixture(scope="module")
def acquired(api, aoi, search):
    j = api.run("data.acquire", {"scene": LIVE_SCENE_2025, "aoi": aoi}, {}, timeout=600)
    did = j["result"]["outputs"]["reflectance"]
    return j, api.get(f"/datasets/{did}").json()


def test_acquire_provenance_and_bands(acquired):
    j, d = acquired
    prov = d["provenance"]
    assert prov["real"] is True and prov["demo"] is False
    assert LIVE_SCENE_2025 in (prov.get("scene_ids") or [prov.get("scene_id")])
    assert d["crs"] == "EPSG:32642" and d["pixel_size"] == 10.0
    bands = {b["name"]: b for b in d["bands"]}
    for n in ("blue", "green", "red", "nir", "nir08", "swir16", "swir22"):
        assert bands[n].get("center_nm"), f"{n}: center_nm yo'q"
    assert bands["nir"]["band_id"] == "B08" and bands["nir08"]["band_id"] == "B8A"
    assert bands["swir16"]["band_id"] == "B11" and bands["swir22"]["band_id"] == "B12"
    reads = j["result"]["report"]["acquisition"]["reads"]
    assert all(r["href"].startswith("https://sentinel-cogs.s3.us-west-2.amazonaws.com/") for r in reads)
    assert all(r["offset"] == 0.0 for r in reads if r["band"] != "qa")


def test_tiles_inside_and_outside(api, acquired):
    from PIL import Image
    import numpy as np
    _, d = acquired
    x, y = tile_xy(69.25, 41.315, 13)
    r = api.get(f"/datasets/{d['id']}/tiles/13/{x}/{y}.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    im = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGBA"))
    assert im.shape == (256, 256, 4)
    opaque = im[..., 3] > 0
    assert opaque.mean() > 0.2, "tile deyarli bo'sh"
    assert im[..., :3][opaque].std() > 5, "tile bir xil rangda (real tasvir emas)"
    x, y = tile_xy(10.0, 50.0, 13)
    r = api.get(f"/datasets/{d['id']}/tiles/13/{x}/{y}.png")
    assert r.status_code == 204
    r = api.get(f"/datasets/{d['id']}/tiles/13/99999/1.png")
    assert r.status_code == 422 and is_uzbek(r.json()["detail"])


def test_identify_values_and_ndvi(api, acquired):
    _, d = acquired
    r = api.get(f"/datasets/{d['id']}/identify", params={"lon": PARK_PT[0], "lat": PARK_PT[1]})
    assert r.status_code == 200, r.text
    v = r.json()
    nir, red = v["values"]["nir"], v["values"]["red"]
    assert v["indices"]["ndvi"] == pytest.approx((nir - red) / (nir + red), abs=1e-5)
    assert v["indices"]["ndvi"] > 0.8
    assert v["values"]["qa"] == 4


def test_live_acquire_equals_fixture(api, acquired):
    """Jonli o'qilgan raster QA uchun berilgan fiksturaga piksel-piksel mos (bir xil sahna, bir xil grid)."""
    import numpy as np
    import rasterio
    from .conftest import S2_2025
    _, d = acquired
    r = api.get(f"/datasets/{d['id']}/download", params={"format": "tif"})
    assert r.status_code == 200
    with rasterio.MemoryFile(r.content) as mf, mf.open() as live, rasterio.open(S2_2025) as fx:
        assert live.shape == fx.shape and live.transform == fx.transform
        for name in ("red", "nir", "swir16"):
            a = live.read(list(live.descriptions).index(name) + 1)
            b = fx.read(list(fx.descriptions).index(name) + 1)
            ok = np.isfinite(a) & np.isfinite(b)
            assert ok.mean() > 0.99
            assert np.nanmax(np.abs(a[ok] - b[ok])) < 1e-4, name
