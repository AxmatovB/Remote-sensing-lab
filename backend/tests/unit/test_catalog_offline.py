"""Katalog: tarmoqsiz testlar (normalizatsiya, offset'lar, xost whitelist, MGRS, STAC so'rov formati,
sahifalash, dedupe). Item tuzilmalari real Earth Search / Planetary Computer item'lari shaklida; ular
faqat kod mantiqini tekshirish uchun (piksel ma'lumoti emas)."""
from __future__ import annotations

from pathlib import Path

import httpx
import numpy as np
import pytest

from app.catalog import base, earth_search, planetary, s3_sentinel, sensors, service, stac_client
from app.tools.base import read_raster_file

FIX = Path("/data/fixtures")
TASHKENT = {"type": "Polygon", "coordinates": [[[69.2, 41.28], [69.3, 41.28], [69.3, 41.35], [69.2, 41.35], [69.2, 41.28]]]}


@pytest.fixture(autouse=True)
def _no_db(monkeypatch):
    monkeypatch.setattr(service, "_db_off_until", float("inf"))


def _s2_item(boa: bool | None, baseline: str, offset=-0.1, seq="0", dt="2025-08-31T06:28:04.978Z"):
    rb = [{"nodata": 0, "data_type": "uint16", "spatial_resolution": 10, "scale": 0.0001, "offset": offset}]
    props = {"datetime": dt, "platform": "sentinel-2c", "instruments": ["msi"], "eo:cloud_cover": 1.0,
             "proj:epsg": 32642, "s2:processing_baseline": baseline, "s2:product_type": "S2MSI2A",
             "grid:code": "MGRS-42TWL", "s2:sequence": seq,
             "s2:datatake_id": f"GS2C_20250831T061651_005152_N{baseline}", "created": "2025-08-31T11:52:41Z"}
    if boa is not None:
        props["earthsearch:boa_offset_applied"] = boa
    sid = f"S2C_42TWL_20250831_{seq}_L2A"
    base_url = f"https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/42/T/WL/2025/8/{sid}"
    assets = {k: {"href": f"{base_url}/{f}.tif", "roles": ["data", "reflectance"], "raster:bands": rb,
                  "eo:bands": [{"name": f}]}
              for k, f in [("blue", "B02"), ("green", "B03"), ("red", "B04"), ("nir", "B08")]}
    assets["red-jp2"] = {"href": "s3://sentinel-s2-l2a/tiles/42/T/WL/2025/8/31/0/R10m/B04.jp2", "roles": ["data"]}
    assets["scl"] = {"href": f"{base_url}/SCL.tif", "roles": ["data"], "raster:bands": [{"nodata": 0}]}
    return {"type": "Feature", "id": sid, "collection": "sentinel-2-l2a", "properties": props,
            "geometry": {"type": "Polygon", "coordinates": [[[69, 40.5], [70.3, 40.5], [70.3, 41.6], [69, 41.6], [69, 40.5]]]},
            "bbox": [69, 40.5, 70.3, 41.6], "assets": assets,
            "links": [{"rel": "self", "href": f"s3://sentinel-cogs/sentinel-s2-l2a-cogs/42/T/WL/2025/8/{sid}/{sid}.json"},
                      {"rel": "license", "href": "https://sentinel.esa.int/documents/247904/690755/Sentinel_Data_Legal_Notice"}]}


# ---------------------------------------------------------------- normalizatsiya / offset

def test_boa_offset_applied_forces_zero_offset():
    sc = base.normalize_item(_s2_item(True, "05.11"), "s3-sentinel-cogs")
    red = sc["assets"]["red"]
    assert red["scale"] == 0.0001 and red["offset"] == 0.0 and red["offset_in_metadata"] == -0.1
    assert sc["processing_level"] == "L2A" and sc["processing_baseline"] == "05.11"
    assert sc["real"] is True and sc["kind"] == "optical"
    assert sc["self_href"].startswith("https://sentinel-cogs.s3.us-west-2.amazonaws.com/")
    assert "red-jp2" not in sc["assets"]                 # JP2 nusxa tashlanadi
    assert sc["band_assets"]["red"] == "red" and sc["band_assets"]["qa"] == "scl"
    assert sc["bands"] == ["blue", "green", "red", "nir"]


def test_offset_kept_when_not_applied_and_default_by_baseline():
    sc = base.normalize_item(_s2_item(False, "05.10"), "earth-search")
    assert sc["assets"]["red"]["offset"] == -0.1
    it = _s2_item(None, "04.00", offset=None)             # metadata'da offset yo'q -> baseline bo'yicha
    for a in it["assets"].values():
        for rb in a.get("raster:bands", []):
            rb.pop("offset", None)
    assert base.normalize_item(it, "cdse")["assets"]["red"]["offset"] == -0.1
    it = _s2_item(None, "02.14", offset=None)
    for a in it["assets"].values():
        for rb in a.get("raster:bands", []):
            rb.pop("offset", None)
    assert base.normalize_item(it, "cdse")["assets"]["red"]["offset"] == 0.0


def test_stac_11_bands_and_proj_code():
    it = _s2_item(None, "05.11")
    it["properties"].pop("proj:epsg")
    it["properties"]["proj:code"] = "EPSG:32642"
    a = it["assets"]["red"]
    a.pop("raster:bands")
    a.pop("eo:bands")
    a["bands"] = [{"name": "B04", "eo:common_name": "red", "raster:scale": 0.0001, "raster:offset": -0.1, "nodata": 0}]
    sc = base.normalize_item(it, "cdse")
    assert sc["epsg"] == 32642 and sc["assets"]["red"]["scale"] == 0.0001 and sc["assets"]["red"]["offset"] == -0.1


def test_landsat_scale_offset_from_item_and_usgs_defaults():
    # Planetary Computer landsat-c2-l2 item tuzilmasi (hujjatdagi shakl)
    href = "https://landsateuwest.blob.core.windows.net/landsat-c2/level-2/standard/oli-tirs/2025/151/031/X/X_SR_B4.TIF"
    it = {"type": "Feature", "id": "LC09_L2SP_151031_20250828_02_T1", "collection": "landsat-c2-l2",
          "properties": {"datetime": "2025-08-28T06:10:00Z", "platform": "landsat-9", "instruments": ["oli", "tirs"],
                         "eo:cloud_cover": 2.0, "proj:epsg": 32642, "landsat:correction": "L2SP",
                         "landsat:wrs_path": "151", "landsat:wrs_row": "031", "landsat:collection_number": "02",
                         "landsat:collection_category": "T1"},
          "geometry": TASHKENT, "assets": {
              "red": {"href": href, "roles": ["data", "reflectance"], "eo:bands": [{"name": "OLI_B4", "common_name": "red"}],
                      "raster:bands": [{"scale": 2.75e-05, "offset": -0.2, "nodata": 0, "data_type": "uint16",
                                        "spatial_resolution": 30}]},
              "nir08": {"href": href.replace("B4", "B5"), "roles": ["data", "reflectance"],
                        "eo:bands": [{"name": "OLI_B5", "common_name": "nir08"}]},       # raster:bands yo'q
              "lwir11": {"href": href.replace("SR_B4", "ST_B10"), "roles": ["data", "temperature"],
                         "eo:bands": [{"name": "TIRS_B10", "common_name": "lwir11"}]},
              "qa_pixel": {"href": href.replace("SR_B4", "QA_PIXEL"), "roles": ["cloud", "cloud-shadow"]}},
          "links": []}
    sc = base.normalize_item(it, "planetary-computer", api_url="https://planetarycomputer.microsoft.com/api/stac/v1")
    assert sc["assets"]["red"]["scale"] == 2.75e-05 and sc["assets"]["red"]["offset"] == -0.2
    assert sc["assets"]["nir08"]["scale"] == 0.0000275 and sc["assets"]["nir08"]["offset"] == -0.2
    assert sc["assets"]["lwir11"]["scale"] == 0.00341802 and sc["assets"]["lwir11"]["offset"] == 149.0
    assert sc["assets"]["lwir11"]["unit"] == "kelvin"
    assert sc["band_assets"]["nir"] == "nir08" and sc["band_assets"]["qa"] == "qa_pixel"
    assert sc["processing_level"] == "L2SP" and sc["pixel_size_m"] == 30
    assert sc["self_href"].endswith("/collections/landsat-c2-l2/items/LC09_L2SP_151031_20250828_02_T1")
    # DN -> reflectance / Kelvin (USGS formulalari)
    assert abs(10000 * 2.75e-05 - 0.2 - 0.075) < 1e-12
    assert abs(44000 * 0.00341802 + 149.0 - 299.39288) < 1e-5
    assert service.default_bands(sc) == ["red", "nir"]
    assert "lwir11" in service.readable_bands(sc)
    assert sensors.describe_band("landsat-c2-l2", "nir")["description"] == "B5 NIR 865 nm"


def test_sar_item_is_marked_and_not_readable():
    it = {"type": "Feature", "id": "S1A_IW_GRDH_1SDV_20250830T012345_20250830T012410_060000_077000_ABCD",
          "collection": "sentinel-1-grd",
          "properties": {"datetime": "2025-08-30T01:23:45Z", "platform": "SENTINEL-1A", "sar:instrument_mode": "IW",
                         "sar:polarizations": ["VV", "VH"], "sar:product_type": "GRD", "sat:orbit_state": "ascending"},
          "geometry": TASHKENT, "assets": {"vv": {"href": "https://sentinel1euwest.blob.core.windows.net/s1-grd/x/vv.tiff",
                                                  "roles": ["data"]}}, "links": []}
    sc = base.normalize_item(it, "planetary-computer")
    assert sc["kind"] == "sar" and sc["bands"] == [] and sc["processing_level"] == "GRD"
    with pytest.raises(ValueError, match="SAR"):
        service.ensure_readable(sc)
    md = service.metadata(sc)
    assert md["Polarizations"] == ["VV", "VH"] and md["Data Type"].startswith("SAR")


# ---------------------------------------------------------------- xavfsizlik

@pytest.mark.parametrize("href,ok", [
    ("https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/x/B04.tif", True),
    ("https://landsateuwest.blob.core.windows.net/landsat-c2/x.TIF", True),
    ("https://data.lpdaac.earthdatacloud.nasa.gov/lp-prod-protected/HLSS30.020/x.tif", True),
    ("s3://eodata/Sentinel-2/MSI/L2A/x.jp2", True),
    ("https://evil.example.com/B04.tif", False),
    ("https://evileuwest.blob.core.windows.net/x.tif", False),
    ("http://sentinel-cogs.s3.us-west-2.amazonaws.com/x.tif", False),
    ("https://user@sentinel-cogs.s3.us-west-2.amazonaws.com/x.tif", False),
    ("file:///etc/passwd", False),
    ("s3://other-bucket/x.tif", False),
])
def test_host_whitelist(href, ok):
    assert base.host_allowed(href) is ok
    if not ok:
        with pytest.raises(ValueError, match="Xavfsizlik"):
            base.validate_href(href)


def test_asset_href_rejects_foreign_host():
    sc = base.normalize_item(_s2_item(True, "05.11"), "s3-sentinel-cogs")
    sc["assets"]["red"]["href"] = "https://attacker.example.org/B04.tif"
    with pytest.raises(ValueError):
        service.asset_href(sc, "red")


# ---------------------------------------------------------------- AOI / MGRS

def test_as_geometry_accepts_feature_and_collection():
    f = {"type": "Feature", "properties": {}, "geometry": TASHKENT}
    assert base.as_geometry(f)["type"] == "Polygon"
    fc = {"type": "FeatureCollection", "features": [f]}
    assert base.as_geometry(fc)["type"] == "Polygon"
    with pytest.raises(ValueError):
        base.as_geometry({"type": "Polygon", "coordinates": [[[500000, 4500000], [500100, 4500000], [500100, 4500100], [500000, 4500000]]]})


def test_mgrs_tashkent_single_tile_and_footprint():
    assert s3_sentinel.mgrs_tiles(TASHKENT) == ["42TWL"]
    epsg, utm, ll = s3_sentinel.tile_footprint("42TWL")
    # real COG (S2C_42TWL_20250831_0_L2A/SCL.tif) chegaralari: 499980, 4490220, 609780, 4600020
    assert epsg == 32642 and utm.bounds == (499980.0, 4490220.0, 609780.0, 4600020.0)


def test_mgrs_aoi_crossing_utm_zones_42_43():
    aoi = {"type": "Polygon", "coordinates": [[[71.9, 41.2], [72.1, 41.2], [72.1, 41.3], [71.9, 41.3], [71.9, 41.2]]]}
    tiles = dict(s3_sentinel.mgrs_tiles(aoi, with_coverage=True))
    assert "42TYL" in tiles and "43TBF" in tiles
    assert {s3_sentinel.tile_epsg(t) for t in tiles} == {32642, 32643}
    assert tiles["43TBF"] == 100.0


def test_mgrs_sliver_at_zone_border_is_found():
    # Zona chegarasi (72°E) dan atigi ~1 km sharqdagi tor AOI — 43-zona kataklari topilishi kerak
    aoi = {"type": "Polygon", "coordinates": [[[72.0, 40.9], [72.012, 40.9], [72.012, 40.95], [72.0, 40.95], [72.0, 40.9]]]}
    tiles = s3_sentinel.mgrs_tiles(aoi)
    assert any(t.startswith("43") for t in tiles) and any(t.startswith("42") for t in tiles)


def test_mgrs_large_aoi_and_limit():
    big = {"type": "Polygon", "coordinates": [[[68.5, 40.5], [70.5, 40.5], [70.5, 42], [68.5, 42], [68.5, 40.5]]]}
    tiles = s3_sentinel.mgrs_tiles(big)
    assert {"42TVL", "42TWL", "42TXL", "42TWK", "42TWM"} <= set(tiles) and len(tiles) <= 16
    huge = {"type": "Polygon", "coordinates": [[[56, 37], [73, 37], [73, 46], [56, 46], [56, 37]]]}
    with pytest.raises(ValueError, match="juda katta"):
        s3_sentinel.search_with_notes(huge, "2025-08-01", "2025-08-02", 10, 5)


# ---------------------------------------------------------------- dedupe

def test_dedupe_keeps_latest_baseline_and_separate_datastrips():
    a = base.normalize_item(_s2_item(False, "02.12", seq="0", dt="2019-07-04T06:27:51.236Z"), "s3")
    b = base.normalize_item(_s2_item(True, "05.00", seq="2", dt="2019-07-04T06:27:51.237Z"), "s3")
    c = base.normalize_item(_s2_item(False, "02.12", seq="1", dt="2019-07-04T06:27:59.049Z"), "s3")
    for x, sid in ((a, "S2A_42TWL_20190704_0_L2A"), (b, "S2A_42TWL_20190704_2_L2A"), (c, "S2A_42TWL_20190704_1_L2A")):
        x["id"] = sid
    for x in (a, b, c):
        x["properties"]["s2:datatake_id"] = "GS2A_20190704T061641_021052_N" + x["processing_baseline"]
    out, dropped = s3_sentinel.dedupe([a, b, c])
    ids = sorted(x["id"] for x in out)
    assert ids == ["S2A_42TWL_20190704_1_L2A", "S2A_42TWL_20190704_2_L2A"]
    assert dropped == {"S2A_42TWL_20190704_2_L2A": ["S2A_42TWL_20190704_0_L2A"]}


# ---------------------------------------------------------------- STAC API so'rov formati

def test_earth_search_body_follows_stac_api_spec():
    b = earth_search.search_body({"type": "Feature", "geometry": TASHKENT, "properties": {}}, "2025-08-01", "2025-08-31", 20, 50)
    assert b["collections"] == ["sentinel-2-l2a"]
    assert b["intersects"]["type"] == "Polygon"
    assert b["datetime"] == "2025-08-01T00:00:00Z/2025-08-31T23:59:59Z"
    assert b["query"] == {"eo:cloud_cover": {"lte": 20.0}}
    assert b["sortby"] == [{"field": "properties.datetime", "direction": "desc"}]
    assert b["limit"] == 50


def test_planetary_landsat_body_and_cql2_filter():
    b = planetary.landsat_body(TASHKENT, "2025-08-01", "2025-08-31", 30, 500)
    assert b["collections"] == ["landsat-c2-l2"] and b["limit"] == 100
    assert b["query"] == {"eo:cloud_cover": {"lte": 30.0}, "platform": {"in": ["landsat-8", "landsat-9"]}}
    f = stac_client.cloud_filter(10, "filter")
    assert f == {"filter-lang": "cql2-json", "filter": {"op": "<=", "args": [{"property": "eo:cloud_cover"}, 10.0]}}
    assert stac_client.cloud_filter(100) == {}


def test_stac_pagination_post_next_link_and_merge():
    pages = {
        None: {"features": [{"id": "a", "properties": {"eo:cloud_cover": 1}}, {"id": "b", "properties": {"eo:cloud_cover": 90}}],
               "links": [{"rel": "next", "href": "https://stac.test/v1/search", "method": "POST",
                          "body": {"token": "next:2"}, "merge": True}]},
        "next:2": {"features": [{"id": "c", "properties": {"eo:cloud_cover": 2}}],
                   "links": [{"rel": "next", "href": "https://stac.test/v1/search?token=next:3", "method": "GET"}]},
        "next:3": {"features": [{"id": "d", "properties": {"eo:cloud_cover": 3}}], "links": []},
    }
    seen = []

    def handler(req: httpx.Request):
        import json
        if req.method == "POST":
            body = json.loads(req.content)
            seen.append(body)
            return httpx.Response(200, json=pages[body.get("token")])
        return httpx.Response(200, json=pages[req.url.params["token"]])

    c = httpx.Client(transport=httpx.MockTransport(handler))
    out = stac_client.search_items("https://stac.test/v1", {"collections": ["x"], "limit": 2}, max_items=3, client=c,
                                   accept=lambda f: f["properties"]["eo:cloud_cover"] <= 20)
    assert [f["id"] for f in out] == ["a", "c", "d"]
    assert seen[1] == {"collections": ["x"], "limit": 2, "token": "next:2"}     # merge=True


def test_collections_list():
    cols = {c["id"]: c for c in service.collections()}
    assert {"sentinel-2-l2a", "landsat-c2-l2", "sentinel-1-grd", "cdse-sentinel-2-l2a", "hls-s30", "hls-l30"} <= set(cols)
    for c in cols.values():
        assert {"id", "title", "provider", "requires_key", "notes"} <= set(c)
    assert cols["sentinel-2-l2a"]["requires_key"] is False and cols["hls-s30"]["requires_key"] is True
    assert cols["sentinel-1-grd"]["kind"] == "sar"


def test_missing_key_message_is_uzbek(monkeypatch):
    from app.catalog import earthdata, keys
    monkeypatch.delenv("RSLAB_EARTHDATA_TOKEN", raising=False)
    monkeypatch.setattr(keys, "get_settings", lambda: type("S", (), {"earthdata_token": None})())
    with pytest.raises(keys.MissingKeyError, match="kalit sozlanmagan: .env ga RSLAB_EARTHDATA_TOKEN qo'shing"):
        earthdata.gdal_env()


# ---------------------------------------------------------------- BOA offset tuzatishi real fixture'larda

def test_boa_offset_fix_stable_targets_comparable_2020_vs_2025():
    """2020 (baseline 02.14, offset yo'q) va 2025 (baseline 05.11, COG'da offset qo'llangan) sahnalarida
    ikkalasida ham 'Not vegetated' (SCL=5) bo'lgan piksellar medianasi bir-biriga yaqin bo'lishi kerak.
    Agar offset ikki marta qo'llanganda edi, 2025 qiymatlari ~0.1 ga kam bo'lardi."""
    a = read_raster_file(FIX / "S2C_42TWL_20250831_0_L2A_tashkent.tif")
    b = read_raster_file(FIX / "S2B_42TWL_20200822_0_L2A_tashkent.tif")
    m = (a["qa"] == 5) & (b["qa"] == 5)
    assert m.sum() > 100_000
    for band in ("blue", "green", "red", "nir"):
        d = abs(float(np.nanmedian(a[band][m])) - float(np.nanmedian(b[band][m])))
        assert d < 0.02, (band, d)
    assert float(np.nanmedian(a["blue"][m])) > 0.05
