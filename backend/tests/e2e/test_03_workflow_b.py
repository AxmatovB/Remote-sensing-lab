"""3. Ish oqimi B: yuklangan real fikstura → cloudmask → composite → CLAHE → NDVI → K-Means → majority →
raster_to_vector → class_area; eksport (tif/png/geojson)."""
from __future__ import annotations

import io
import json

import numpy as np
import pytest

from .conftest import PARK_PT


def test_upload_dataset(chain):
    d = chain["upload"]
    assert d["kind"] == "raster" and d["crs"] == "EPSG:32642"
    assert [b["name"] for b in d["bands"]][:4] == ["coastal", "blue", "green", "red"]
    assert d["width"] == 840 and d["height"] == 781 and d["pixel_size"] == 10.0
    # yuklangan fayl manbasi tekshirib bo'lmaydi → real deb belgilanmasligi kerak (halollik)
    assert d["provenance"]["real"] is False and d["provenance"]["source"] == "upload"


def test_cloudmask_report(chain):
    rep = chain["cloudmask"]["result"]["report"]["cloudmask"]
    assert rep["sensor"] == "sentinel-2"
    codes = {c["code"]: c for c in rep["classes"]}
    assert {0, 1, 3, 8, 9, 10} == {c for c, x in codes.items() if x["masked"]}
    assert codes[4]["pixels"] > 0 and codes[5]["pixels"] > 0
    assert sum(c["percent"] for c in rep["classes"]) == pytest.approx(100, abs=0.1)


def test_composite_cir(chain):
    rep = chain["composite"]["result"]["report"]["composite"]
    assert rep["rgb_bands"] == ["nir", "red", "green"]


def test_clahe(chain):
    assert "clahe" in chain["clahe"]["result"]["outputs"]


def test_ndvi_pixel_trace_math(chain):
    rep = chain["ndvi"]["result"]["report"]["ndvi"]
    tr = rep["trace"]
    nir, red = tr["inputs"]["nir"], tr["inputs"]["red"]
    assert tr["value"] == pytest.approx((nir - red) / (nir + red), rel=1e-6)
    assert tr["raster_value"] == pytest.approx(tr["value"], abs=1e-6)
    assert tr["bands"] == {"nir": "B08", "red": "B04"}
    assert tr["lon"] == pytest.approx(PARK_PT[0]) and tr["selected_by"] == "user_point"
    st = rep["stats"]
    assert -1 <= st["min"] <= st["max"] <= 1
    cs = rep["class_shares"]
    assert sum(c["pixels"] for c in cs["classes"]) + cs["outside_range"]["pixels"] == cs["total_pixels"] == st["count"]


def test_kmeans_majority_classarea(chain):
    km = chain["kmeans"]["result"]["report"]
    assert km["summary"]["clusters"] == 5 and len(km["clusters"]) == 5
    mj = chain["majority"]["result"]["report"]["summary"]
    assert mj["isolated_pixels_after"] < mj["isolated_pixels_before"]
    rows = chain["class_area"]["result"]["report"]["class_areas"]
    total = rows[-1]
    body = rows[:-1]
    assert total["code"] is None
    assert sum(r["pixels"] for r in body) == total["pixels"]
    assert sum(r["area_ha"] for r in body) == pytest.approx(total["area_ha"], abs=0.05)
    assert total["area_km2"] == pytest.approx(total["pixels"] * 100 / 1e6)
    # majority filtri yaroqli piksellar sonini o'zgartirmaydi
    assert total["pixels"] == km["summary"]["valid_pixels"]
    # yaroqli maydon AOI maydoniga yaqin (fikstura AOI'dan bir oz kattaroq gridga kesilgan, chetlari NaN)
    assert 60 < total["area_km2"] < 70


def test_vectorization(api, chain):
    rep = chain["polygons"]["result"]["report"]
    vid = chain["polygons"]["result"]["outputs"]["polygons"]
    fc = api.get(f"/datasets/{vid}/geojson").json()
    assert fc["type"] == "FeatureCollection" and len(fc["features"]) > 10
    from shapely.geometry import shape
    b = shape(fc["features"][0]["geometry"]).bounds
    assert 69.19 < b[0] < 69.31 and 41.27 < b[1] < 41.36, "GeoJSON EPSG:4326 da emas"
    # min_area 0 bo'lsa poligonlar maydoni raster sinf maydoniga teng bo'lishi kerak
    poly = {r["code"]: r["area_ha"] for r in rep["polygons_by_class"]}
    ras = {r["code"]: r["area_ha"] for r in rep["raster_class_areas"]}
    for c, a in ras.items():
        assert poly.get(c, 0) == pytest.approx(a, rel=0.01), (c, poly.get(c), a)


def test_downloads(api, chain):
    import rasterio
    from PIL import Image
    nid = chain["ndvi"]["result"]["outputs"]["ndvi"]
    r = api.get(f"/datasets/{nid}/download", params={"format": "tif"})
    assert r.status_code == 200 and r.headers["content-type"] == "image/tiff"
    with rasterio.MemoryFile(r.content) as mf, mf.open() as ds:
        assert ds.crs.to_epsg() == 32642 and ds.count == 1 and ds.res == (10.0, 10.0)
        a = ds.read(1, masked=True).astype("float64")
        a = a.filled(np.nan) if np.ma.isMaskedArray(a) else a
        v = a[np.isfinite(a)]
        assert v.size > 600_000 and v.min() >= -1 and v.max() <= 1 and 0.1 < np.median(v) < 0.4
    r = api.get(f"/datasets/{nid}/download", params={"format": "png"})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    im = Image.open(io.BytesIO(r.content))
    assert im.width > 100 and im.height > 100
    vid = chain["polygons"]["result"]["outputs"]["polygons"]
    r = api.get(f"/datasets/{vid}/download", params={"format": "geojson"})
    assert r.status_code == 200 and json.loads(r.content)["type"] == "FeatureCollection"
    # turi mos kelmasa — tushunarli 422
    r = api.get(f"/datasets/{vid}/download", params={"format": "tif"})
    assert r.status_code == 422


def test_class_raster_style_and_identify(api, chain):
    cid = chain["majority"]["result"]["outputs"]["classes"]
    d = api.get(f"/datasets/{cid}").json()
    assert d["style"]["type"] == "classes" and len(d["style"]["classes"]) == 5
    v = api.get(f"/datasets/{cid}/identify", params={"lon": PARK_PT[0], "lat": PARK_PT[1]}).json()
    assert v["class"]["label"]


def test_preview_endpoint(api, chain):
    nid = chain["ndvi"]["result"]["outputs"]["ndvi"]
    p = api.get(f"/datasets/{nid}/preview").json()
    assert len(p["coordinates"]) == 4
    # qaytgan url backend prefiksi (/api/...) bilan — backend bazaviy manziliga nisbatan ochiladi
    assert p["url"].startswith("/api/datasets/")
    base = api.base[: -len("/api")]
    import httpx
    r = httpx.get(base + p["url"], timeout=60)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
