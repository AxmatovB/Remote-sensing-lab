"""STAC item'larni yagona ko'rinishga keltirish (normalizatsiya), AOI yordamchilari va xavfsizlik tekshiruvi.

Bu modul barcha provayderlar (Earth Search, AWS sentinel-cogs, Planetary Computer, CDSE, NASA CMR-STAC)
uchun umumiy. STAC 1.0 (`raster:bands`, `eo:bands`, `proj:epsg`) va STAC 1.1 (`bands`, `raster:scale`,
`eo:common_name`, `proj:code`) ko'rinishlarini qo'llab-quvvatlaydi.

Manbalar:
- STAC raster extension (scale, offset, nodata): https://github.com/stac-extensions/raster
- STAC 1.1 bands: https://github.com/radiantearth/stac-spec/blob/master/commons/common-metadata.md#bands
- Sentinel-2 L2A BOA_ADD_OFFSET (processing baseline 04.00, 2022-01-25 dan):
  https://sentiwiki.copernicus.eu/web/s2-processing  (BOA = (DN + BOA_ADD_OFFSET) / 10000, offset = −1000)
- Earth Search `earthsearch:boa_offset_applied=true`: COG'da offset allaqachon qo'llangan
  (https://github.com/Element84/earth-search). Bunday holda raster:bands dagi −0.1 yana qo'llanmaydi.
  Real tekshiruv: 2020 (baseline 02.14) va 2025 (baseline 05.11) sahnalarida barqaror (SCL=5) piksellar
  medianasi blue 0.105/0.104, red 0.155/0.156 — mos (tests/unit/test_catalog_offline.py).
- Landsat C2 L2: https://www.usgs.gov/landsat-missions/landsat-collection-2-level-2-science-products
  SR = DN × 0.0000275 − 0.2,  ST (K) = DN × 0.00341802 + 149.0
- HLS v2.0 (NASA LP DAAC) User Guide: reflectance = DN × 0.0001, nodata −9999.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from shapely.geometry import mapping, shape
from shapely.ops import unary_union

# --------------------------------------------------------------------------------------------------
# AOI yordamchilari
# --------------------------------------------------------------------------------------------------


def as_geometry(aoi: dict) -> dict:
    """GeoJSON Geometry / Feature / FeatureCollection -> bitta Geometry (EPSG:4326).

    Noto'g'ri (o'zini kesib o'tuvchi) poligonlar `buffer(0)` bilan tuzatiladi.
    """
    if not isinstance(aoi, dict) or "type" not in aoi:
        raise ValueError("AOI GeoJSON geometriya bo'lishi kerak.")
    t = aoi["type"]
    if t == "Feature":
        return as_geometry(aoi.get("geometry") or {})
    if t == "FeatureCollection":
        geoms = [shape(f["geometry"]) for f in aoi.get("features", []) if f.get("geometry")]
        if not geoms:
            raise ValueError("AOI FeatureCollection bo'sh.")
        g = unary_union(geoms)
    else:
        g = shape(aoi)
    if g.is_empty:
        raise ValueError("AOI geometriyasi bo'sh.")
    if not g.is_valid:
        g = g.buffer(0)
    minx, miny, maxx, maxy = g.bounds
    if minx < -180 or maxx > 180 or miny < -90 or maxy > 90:
        raise ValueError("AOI koordinatalari EPSG:4326 (lon/lat) da bo'lishi kerak.")
    return mapping(g)


def intersects(aoi_geojson: dict, item_geom: dict) -> bool:
    return shape(as_geometry(aoi_geojson)).intersects(shape(item_geom))


def coverage_pct(aoi_geojson: dict, item_geom: dict | None) -> float:
    """AOI maydonining necha foizi sahna izi (footprint) ichida (nisbat, lon/lat tekisligida)."""
    if not item_geom:
        return 0.0
    a = shape(as_geometry(aoi_geojson))
    g = shape(item_geom)
    if not g.is_valid:
        g = g.buffer(0)
    if a.area == 0:
        return 100.0 if a.intersects(g) else 0.0
    return round(100 * a.intersection(g).area / a.area, 1)


def parse_dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def datetime_range(start: str, end: str) -> str:
    """'2025-08-01', '2025-08-31' -> RFC 3339 oraliq (STAC API `datetime`, ikkala chet ham kiradi)."""
    s = start if "T" in start else f"{start}T00:00:00Z"
    e = end if "T" in end else f"{end}T23:59:59Z"
    return f"{s}/{e}"


# --------------------------------------------------------------------------------------------------
# Asset URL xavfsizligi: faqat ma'lum ochiq arxivlardan o'qiymiz
# --------------------------------------------------------------------------------------------------

ALLOWED_HOSTS = {
    # AWS Open Data: Sentinel-2 L2A COG (Element 84 / Sinergise)
    "sentinel-cogs.s3.us-west-2.amazonaws.com",
    "sentinel-cogs.s3.amazonaws.com",
    # Microsoft Planetary Computer blob storage (Landsat C2, Sentinel-1 GRD/RTC, Sentinel-2)
    "landsateuwest.blob.core.windows.net",
    "sentinel1euwest.blob.core.windows.net",
    "sentinel2l2a01.blob.core.windows.net",
    # Copernicus Data Space Ecosystem
    "eodata.dataspace.copernicus.eu",
    "download.dataspace.copernicus.eu",
    "zipper.dataspace.copernicus.eu",
    # NASA Earthdata (LP DAAC, HLS)
    "data.lpdaac.earthdatacloud.nasa.gov",
}
ALLOWED_S3_BUCKETS = {"sentinel-cogs", "eodata"}   # s3://sentinel-cogs/..., s3://eodata/... (CDSE)


def host_allowed(href: str) -> bool:
    u = urlparse(href)
    if u.scheme == "s3":
        return u.netloc in ALLOWED_S3_BUCKETS
    if u.scheme != "https" or u.username or u.port not in (None, 443):
        return False
    return (u.hostname or "").lower() in ALLOWED_HOSTS


def validate_href(href: str) -> str:
    """Asset manzili ruxsat etilgan arxivga tegishli ekanini tekshiradi (o'qishdan oldin)."""
    if not host_allowed(href):
        host = urlparse(href).hostname or href[:60]
        raise ValueError(f"Xavfsizlik: '{host}' ruxsat etilgan ma'lumot manbalari ro'yxatida yo'q. "
                         f"Faqat AWS sentinel-cogs, Planetary Computer, CDSE va NASA Earthdata fayllari o'qiladi.")
    return href


def s3_to_https(href: str | None) -> str | None:
    """s3://sentinel-cogs/key -> https://sentinel-cogs.s3.us-west-2.amazonaws.com/key"""
    if href and href.startswith("s3://sentinel-cogs/"):
        return "https://sentinel-cogs.s3.us-west-2.amazonaws.com/" + href[len("s3://sentinel-cogs/"):]
    return href


# --------------------------------------------------------------------------------------------------
# Asset normalizatsiyasi (STAC 1.0 va 1.1)
# --------------------------------------------------------------------------------------------------

# Landsat C2 L2 rasmiy koeffitsientlari (USGS) — item'da raster:bands bo'lmasa ishlatiladi
LANDSAT_SR = {"scale": 0.0000275, "offset": -0.2}
LANDSAT_ST = {"scale": 0.00341802, "offset": 149.0}
LANDSAT_SR_ASSETS = {"coastal", "blue", "green", "red", "nir08", "swir16", "swir22"}
LANDSAT_ST_ASSETS = {"lwir11", "lwir"}


def _raster_band(asset: dict) -> dict:
    """Asset'ning (birinchi kanal) scale/offset/nodata/res qiymatlari."""
    rb = (asset.get("raster:bands") or [{}])[0]
    b11 = (asset.get("bands") or [{}])[0] if isinstance(asset.get("bands"), list) and asset.get("bands") else {}

    def pick(k10, k11):
        for src, k in ((rb, k10), (b11, k11), (asset, k11)):
            if isinstance(src, dict) and src.get(k) is not None:
                return src[k]
        return None

    return {
        "scale": pick("scale", "raster:scale"),
        "offset": pick("offset", "raster:offset"),
        "nodata": pick("nodata", "nodata"),
        "res_m": pick("spatial_resolution", "raster:spatial_resolution") or asset.get("gsd"),
        "dtype": pick("data_type", "data_type"),
        "unit": pick("unit", "unit"),
    }


def _eo_bands(asset: dict) -> list[dict]:
    """eo:bands (STAC 1.0) yoki bands[] + eo:* (STAC 1.1) -> [{name, common_name, center_wavelength}]."""
    if asset.get("eo:bands"):
        return asset["eo:bands"]
    out = []
    for b in asset.get("bands") or []:
        if isinstance(b, dict) and ("eo:common_name" in b or "eo:center_wavelength" in b):
            out.append({"name": b.get("name"), "common_name": b.get("eo:common_name"),
                        "center_wavelength": b.get("eo:center_wavelength")})
    return out


def s2_baseline(p: dict) -> str | None:
    bl = p.get("s2:processing_baseline") or p.get("processing:version")
    if not bl:
        m = re.search(r"_N(\d{2})(\d{2})_", p.get("s2:product_uri", "") or "")
        bl = f"{m[1]}.{m[2]}" if m else None
    return bl


def _s2_offset_default(p: dict) -> float:
    """S2 L2A: baseline ≥ 04.00 bo'lsa DN da +1000 bor -> offset −0.1; Earth Search COG'da allaqachon
    olib tashlangan bo'lsa (boa_offset_applied) yoki eski baseline bo'lsa 0."""
    if p.get("earthsearch:boa_offset_applied"):
        return 0.0
    bl = s2_baseline(p)
    try:
        return -0.1 if bl and float(bl) >= 4.0 else 0.0
    except ValueError:
        return 0.0


def sensor_family(collection: str) -> str:
    c = (collection or "").lower()
    if c.startswith(("sentinel-2", "s2")):
        return "sentinel-2"
    if c.startswith("landsat"):
        return "landsat"
    if c.startswith(("sentinel-1", "s1")):
        return "sentinel-1"
    if c.startswith("hls"):
        return "hls-landsat" if "l30" in c else "hls-sentinel"
    return "other"


def normalize_item(item: dict[str, Any], provider: str, *, collection: str | None = None,
                   provider_label: str | None = None, api_url: str | None = None,
                   kind: str | None = None) -> dict[str, Any]:
    """Har qanday provayderning STAC item'ini platformaning yagona sahna ko'rinishiga keltiradi.

    Provenance uchun: provider, collection, self_href (https), processing_level/baseline,
    real=True (bu haqiqiy arxiv yozuvi, demo emas).
    """
    p = item.get("properties") or {}
    coll = collection or item.get("collection") or ""
    fam = sensor_family(coll)
    raw_assets = item.get("assets") or {}
    assets: dict[str, dict] = {}
    for k, a in raw_assets.items():
        href = a.get("href", "")
        if not href.startswith(("http", "s3://")):
            continue
        if k.endswith("-jp2") and k[:-4] in raw_assets:
            continue          # Earth Search: bir xil kanalning JP2 nusxasi (COG bor, u kerak emas)
        entry = {"href": s3_to_https(href), "type": a.get("type"), "title": a.get("title"),
                 "roles": a.get("roles", [])}
        entry.update(_raster_band(a))
        eob = _eo_bands(a)
        if eob:
            entry["eo:bands"] = eob
        is_refl = k != "visual" and ("reflectance" in entry["roles"] or bool(eob))
        if fam == "sentinel-2" and is_refl:
            if entry["scale"] is None:
                entry["scale"] = 0.0001
            # Earth Search: COG'larda BOA_ADD_OFFSET (−1000 DN) allaqachon qo'llangan bo'lsa,
            # raster:bands dagi offset −0.1 ni yana qo'llash reflectance'ni 0.1 ga kamaytirib yuboradi.
            if p.get("earthsearch:boa_offset_applied"):
                if entry.get("offset"):
                    entry["offset_in_metadata"] = entry["offset"]
                entry["offset"] = 0.0
            elif entry["offset"] is None:
                entry["offset"] = _s2_offset_default(p)
            if entry["nodata"] is None:
                entry["nodata"] = 0
        elif fam == "landsat":
            if k in LANDSAT_SR_ASSETS:
                entry["scale"] = LANDSAT_SR["scale"] if entry["scale"] is None else entry["scale"]
                entry["offset"] = LANDSAT_SR["offset"] if entry["offset"] is None else entry["offset"]
            elif k in LANDSAT_ST_ASSETS:
                entry["scale"] = LANDSAT_ST["scale"] if entry["scale"] is None else entry["scale"]
                entry["offset"] = LANDSAT_ST["offset"] if entry["offset"] is None else entry["offset"]
                entry["unit"] = entry.get("unit") or "kelvin"
            if entry["nodata"] is None and k in LANDSAT_SR_ASSETS | LANDSAT_ST_ASSETS:
                entry["nodata"] = 0
        elif fam.startswith("hls") and is_refl:
            # HLS v2.0: reflectance = DN × 0.0001 (offset yo'q); L30 termal B10/B11: °C, × 0.01
            if entry["scale"] is None:
                entry["scale"] = 0.01 if (k in ("B10", "B11") and fam == "hls-landsat") else 0.0001
            if entry["offset"] is None:
                entry["offset"] = 0.0
            if entry["nodata"] is None:
                entry["nodata"] = -9999
        assets[k] = entry

    level = (p.get("s2:product_type") or p.get("landsat:correction") or p.get("processing:level")
             or p.get("sar:product_type") or p.get("product:type"))
    if fam == "sentinel-2":
        level = level.replace("S2MSI", "L") if level else ("L2A" if "l2a" in coll.lower() else None)
    if fam.startswith("hls"):
        level = level or "HLS v2.0 (L30/S30)"
    epsg = p.get("proj:epsg")
    if epsg is None and str(p.get("proj:code", "")).startswith("EPSG:"):
        epsg = int(p["proj:code"].split(":")[1])
    if epsg is None:   # ba'zan proj:* asset darajasida bo'ladi
        for a in raw_assets.values():
            if a.get("proj:epsg"):
                epsg = a["proj:epsg"]
                break
            if str(a.get("proj:code", "")).startswith("EPSG:"):
                epsg = int(a["proj:code"].split(":")[1])
                break
    if kind is None:
        kind = "sar" if fam == "sentinel-1" or "sar:instrument_mode" in p else "optical"
    pixel = {"sentinel-2": 10, "landsat": 30, "hls-sentinel": 30, "hls-landsat": 30}.get(fam)
    if kind == "sar":
        pixel = 10 if any(x in coll.lower() for x in ("grd", "rtc")) else None
    if fam == "sentinel-2":
        baseline = s2_baseline(p)
    elif fam == "landsat" and p.get("landsat:collection_number"):
        baseline = f"Collection {p['landsat:collection_number']} {p.get('landsat:collection_category', '')}".strip()
    else:
        baseline = p.get("processing:version") or p.get("s1:processing_level")
    instruments = p.get("instruments") or []
    links = item.get("links", [])
    self_href = s3_to_https(next((l["href"] for l in links if l.get("rel") == "self"), None))
    if (not self_href or not self_href.startswith("http")) and api_url and coll:
        self_href = f"{api_url.rstrip('/')}/collections/{coll}/items/{item['id']}"
    thumb = None
    for tk in ("thumbnail", "rendered_preview", "preview", "QUICKLOOK", "browse"):
        h = (raw_assets.get(tk) or {}).get("href")
        if h and h.startswith("https"):
            thumb = h
            break
    from .sensors import band_assets_for   # aylana importdan qochish
    band_assets = band_assets_for(coll, assets) if kind == "optical" else {}
    platform = (p.get("platform") or "").lower() or None
    return {
        "id": item["id"],
        "collection": coll,
        "provider": provider,
        "provider_label": provider_label or provider,
        "kind": kind,                         # optical | sar
        "real": True,
        "platform": platform,
        "sensor": ",".join(instruments) if instruments else None,
        "datetime": p.get("datetime") or p.get("start_datetime"),
        "cloud_cover": p.get("eo:cloud_cover"),
        "epsg": epsg,
        "crs": f"EPSG:{epsg}" if epsg else None,
        "pixel_size_m": pixel,
        "processing_level": level,
        "processing_baseline": baseline,
        "bbox": item.get("bbox"),
        "geometry": item.get("geometry"),
        "assets": assets,
        "band_assets": band_assets,           # {kanal nomi (dataset'da): asset kaliti}
        "bands": [b for b in band_assets if b != "qa"],
        "properties": p,
        "self_href": self_href,
        "thumbnail": thumb,
        "license": next((l["href"] for l in links if l.get("rel") == "license"), None) or p.get("license"),
    }
