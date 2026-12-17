"""Katalog xizmati: kolleksiyalar, qidiruv (avtomatik zaxira bilan), sahna keshlash (PostGIS + xotira),
asset URL imzolash/tekshirish, metadata va nuqtadagi spektr (spectral signature).

Boshqa modullar uchun ochiq API:
    collections() -> [{id, title, provider, requires_key, kind, notes}]
    search(collection, aoi, start, end, max_cloud, limit) -> {provider, count, notes, scenes}
    get_scene(scene_id) -> normalizatsiya qilingan sahna (assets, band_assets, properties ...)
    summary(scene) -> SceneSummary (frontend types.ts)
    metadata(scene) -> foydalanuvchiga ko'rsatiladigan metadata
    asset_href(scene, key) -> o'qishga tayyor URL (PC uchun SAS imzo, xost tekshiruvi)
    gdal_env_for(scene) -> GDAL muhiti (kalitli manbalar uchun; kalit yo'q bo'lsa MissingKeyError)
    spectrum(scene_id, lon, lat) -> nuqtadagi barcha reflectance kanallari + SCL/QA sinfi
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import httpx
import numpy as np

from ..config import get_settings
from . import cdse, earth_search, earthdata, planetary, s3_sentinel
from .base import as_geometry, coverage_pct, sensor_family, validate_href
from .keys import MissingKeyError, setting
from .sensors import (DEFAULT_BANDS, EXTRA_BANDS, HLS_FMASK_BITS, LANDSAT_QA_BITS, S2_SCL_CLASSES, band_assets_for,
                      describe_band_for_platform)

log = logging.getLogger(__name__)

# ------------------------------------------------------------------------------------------------
# Kolleksiyalar
# ------------------------------------------------------------------------------------------------

COLLECTIONS = [
    {"id": "sentinel-2-l2a", "title": "Sentinel-2 L2A (yuza reflectance'i, 10–60 m)",
     "provider": "Element 84 Earth Search STAC → zaxira: AWS sentinel-cogs", "requires_key": False,
     "kind": "optical", "notes": "Kalitsiz. STAC API ishlamasa, AWS bucket orqali avtomatik qidiriladi."},
    {"id": "landsat-c2-l2", "title": "Landsat 8/9 Collection 2 Level-2 (SR + ST, 30 m)",
     "provider": "Microsoft Planetary Computer STAC", "requires_key": False, "kind": "optical",
     "notes": "Kalitsiz (anonim SAS token). Reflectance = DN×0.0000275−0.2; ST (K) = DN×0.00341802+149."},
    {"id": "sentinel-1-grd", "title": "Sentinel-1 GRD (SAR radar, VV/VH, Level-1)",
     "provider": "Microsoft Planetary Computer STAC → zaxira: CDSE STAC", "requires_key": False, "kind": "sar",
     "notes": "Radar (SAR): optik indeks/klassifikatsiya tool'lari qo'llanmaydi. 'SAR' bo'limidagi tool'lar bilan "
              "sigma0 ga kalibrlanadi (DN²/A²), GCP bo'yicha geokodlanadi, dB, speckle filtr, VV/VH kompozit. "
              "CDSE'dan topilgan sahnani o'qish uchun RSLAB_CDSE_S3_* kalitlari kerak."},
    {"id": "sentinel-1-rtc", "title": "Sentinel-1 RTC (gamma0, relyef bo'yicha tuzatilgan, 10 m)",
     "provider": "Microsoft Planetary Computer STAC", "requires_key": False, "kind": "sar",
     "notes": "Kalitsiz. Allaqachon kalibrlangan va relyef (terrain) bo'yicha tekislangan gamma0, UTM COG. "
              "Tog'li hududlar uchun GRD dan aniqroq."},
    {"id": "cdse-sentinel-2-l2a", "title": "Sentinel-2 L2A — Copernicus Data Space (to'liq arxiv)",
     "provider": "Copernicus Data Space Ecosystem STAC", "requires_key": True, "kind": "optical",
     "notes": "Qidiruv kalitsiz; fayllarni o'qish uchun .env ga RSLAB_CDSE_S3_ACCESS_KEY va "
              "RSLAB_CDSE_S3_SECRET_KEY kerak."},
    {"id": "hls-s30", "title": "HLS S30 v2.0 (Sentinel-2 asosida, 30 m, NASA)",
     "provider": "NASA Earthdata CMR-STAC (LP DAAC)", "requires_key": True, "kind": "optical",
     "notes": "Qidiruv kalitsiz; fayllarni o'qish uchun .env ga RSLAB_EARTHDATA_TOKEN kerak."},
    {"id": "hls-l30", "title": "HLS L30 v2.0 (Landsat 8/9 asosida, 30 m, NASA)",
     "provider": "NASA Earthdata CMR-STAC (LP DAAC)", "requires_key": True, "kind": "optical",
     "notes": "Qidiruv kalitsiz; fayllarni o'qish uchun .env ga RSLAB_EARTHDATA_TOKEN kerak."},
]


def collections() -> list[dict]:
    out = []
    for c in COLLECTIONS:
        d = dict(c)
        if c["id"] == "cdse-sentinel-2-l2a":
            d["key_configured"] = bool(setting("cdse_s3_access_key") and setting("cdse_s3_secret_key"))
        elif c["id"].startswith("hls"):
            d["key_configured"] = bool(setting("earthdata_token"))
        out.append(d)
    return out


# ------------------------------------------------------------------------------------------------
# Ishlamayotgan xostlar uchun qisqa muddatli "circuit breaker"
# ------------------------------------------------------------------------------------------------

_down: dict[str, tuple[float, str]] = {}
DOWN_TTL = 300


def _is_down(name: str) -> str | None:
    t = _down.get(name)
    if t and time.time() - t[0] < DOWN_TTL:
        return t[1]
    return None


def _mark_down(name: str, e: Exception) -> str:
    msg = f"{type(e).__name__}: {str(e)[:120]}"
    _down[name] = (time.time(), msg)
    return msg


# ------------------------------------------------------------------------------------------------
# Manba (provayder) xatolari: foydalanuvchiga QAYSI manba ishlamaganini aytamiz
# ------------------------------------------------------------------------------------------------

# Tarmoq / javob xatolari (proksi rad etishi, timeout, HTTP 5xx, buzilgan JSON)
NETWORK_ERRORS = (httpx.HTTPError, OSError, TimeoutError, json.JSONDecodeError)

SOURCE_AWS_S2 = "AWS sentinel-cogs (Sentinel-2 L2A)"
SOURCE_CDSE = "Copernicus Data Space Ecosystem (CDSE STAC)"
SOURCE_EARTHDATA = "NASA Earthdata CMR-STAC (HLS)"
SOURCE_EARTH_SEARCH = "Element 84 Earth Search STAC (Sentinel-2 L2A)"


def error_reason(e: BaseException) -> str:
    """Xatoning qisqa, o'qiladigan sababi: "HTTP 503", "ProxyError: ...", "ConnectTimeout: ..."."""
    if isinstance(e, httpx.HTTPStatusError):
        return f"HTTP {e.response.status_code}"
    msg = str(e).strip().replace("\n", " ")
    return f"{type(e).__name__}: {msg[:150]}" if msg else type(e).__name__


class ProviderError(ConnectionError):
    """Tashqi ma'lumot manbasiga ulanib bo'lmadi. Xabar manba nomini aytadi (o'zbekcha).

    ConnectionError (OSError) voris klassi — tarmoq xatolarini ushlaydigan eski kod ham uni ushlaydi.
    API buni 502 sifatida qaytaradi (`app/api/catalog.py`).
    """

    def __init__(self, source: str, cause: BaseException | str, extra: str | None = None):
        self.source = source
        self.reason = cause if isinstance(cause, str) else error_reason(cause)
        msg = f"{source} bilan bog'lanib bo'lmadi: {self.reason}"
        if extra:
            msg += f". {extra}"
        super().__init__(msg)


def _from_source(source: str, fn, *args, **kwargs):
    """`fn` ni chaqiradi; tarmoq xatosini manba nomi bilan ProviderError'ga aylantiradi."""
    try:
        return fn(*args, **kwargs)
    except ProviderError:
        raise
    except NETWORK_ERRORS as e:
        log.warning("%s ishlamadi: %s", source, error_reason(e))
        raise ProviderError(source, e) from e


# ------------------------------------------------------------------------------------------------
# Qidiruv
# ------------------------------------------------------------------------------------------------


def search(collection: str, aoi: dict, start: str, end: str, max_cloud: float = 100, limit: int = 30) -> dict:
    aoi = as_geometry(aoi)
    limit = max(1, min(int(limit), 200))
    max_cloud = float(100 if max_cloud is None else max_cloud)
    notes: list[str] = []
    provider = ""
    if collection == "sentinel-2-l2a":
        scenes = None
        if get_settings().sentinel2_search_mode == "stac":
            why = _is_down("earth-search")
            if why:
                notes.append(f"Earth Search STAC API yaqinda javob bermagan ({why}); AWS sentinel-cogs "
                             f"bucket orqali qidirildi.")
            else:
                try:
                    scenes = earth_search.search(aoi, start, end, max_cloud, limit)
                    provider = earth_search.LABEL
                except Exception as e:  # noqa: BLE001
                    why = _mark_down("earth-search", e)
                    log.warning("Earth Search ishlamadi, S3 zaxirasiga o'tildi: %s", why)
                    notes.append(f"Earth Search STAC API javob bermadi ({why}); AWS sentinel-cogs bucket "
                                 f"orqali qidirildi (natija o'sha Earth Search STAC item'lari).")
        else:
            notes.append("Sozlama: RSLAB_SENTINEL2_SEARCH_MODE=s3 — to'g'ridan-to'g'ri AWS bucket qidiruvi.")
        if scenes is None:
            try:
                scenes, n2 = s3_sentinel.search_with_notes(aoi, start, end, max_cloud, limit)
            except NETWORK_ERRORS as e:
                prev = (" Earth Search STAC API ham javob bermadi."
                        if get_settings().sentinel2_search_mode == "stac" else None)
                raise ProviderError(SOURCE_AWS_S2, e, prev and prev.strip()) from e
            notes += n2
            provider = s3_sentinel.LABEL
    elif collection == "landsat-c2-l2":
        scenes = _from_source(planetary.source_name(planetary.LANDSAT), planetary.search,
                              aoi, start, end, max_cloud, limit)
        provider = planetary.LABEL
    elif collection == "sentinel-1-grd":
        pc_name = planetary.source_name(planetary.S1_GRD)
        try:
            scenes = planetary.search_s1(aoi, start, end, limit)
            provider = planetary.LABEL
        except Exception as e:  # noqa: BLE001
            pc_why = error_reason(e)
            notes.append(f"{pc_name} javob bermadi ({pc_why}); CDSE STAC orqali qidirildi.")
            try:
                scenes = cdse.search("sentinel-1-grd", aoi, start, end, None, limit)
            except NETWORK_ERRORS as e2:
                raise ProviderError(f"{pc_name} va {SOURCE_CDSE}", f"{pc_why}; {error_reason(e2)}") from e2
            provider = cdse.LABEL
        notes.append("Sentinel-1 — radar (SAR): bulutlilik filtri va optik tool'lar qo'llanmaydi.")
    elif collection == "sentinel-1-rtc":
        scenes = _from_source(planetary.source_name(planetary.S1_RTC), planetary.search_s1,
                              aoi, start, end, limit, 30, planetary.S1_RTC)
        provider = planetary.LABEL
        notes.append("Sentinel-1 RTC — gamma0 (chiziqli quvvat), relyef bo'yicha tuzatilgan.")
    elif collection == "cdse-sentinel-2-l2a":
        scenes = _from_source(SOURCE_CDSE, cdse.search, "sentinel-2-l2a", aoi, start, end, max_cloud, limit)
        provider = cdse.LABEL
        if not (setting("cdse_s3_access_key") and setting("cdse_s3_secret_key")):
            notes.append("Fayllarni o'qish uchun kalit sozlanmagan: .env ga RSLAB_CDSE_S3_ACCESS_KEY va "
                         "RSLAB_CDSE_S3_SECRET_KEY qo'shing (qidiruv kalitsiz ishlaydi).")
    elif collection in ("hls-s30", "hls-l30"):
        scenes = _from_source(SOURCE_EARTHDATA, earthdata.search, collection, aoi, start, end, max_cloud, limit)
        provider = earthdata.LABEL
        if not setting("earthdata_token"):
            notes.append("Fayllarni o'qish uchun kalit sozlanmagan: .env ga RSLAB_EARTHDATA_TOKEN qo'shing.")
    else:
        raise ValueError(f"Noma'lum kolleksiya: {collection}. Mavjudlari: "
                         + ", ".join(c["id"] for c in COLLECTIONS))
    for sc in scenes:
        sc["aoi_coverage_pct"] = sc.get("aoi_coverage_pct") or coverage_pct(aoi, sc["geometry"])
        _remember(sc)
        cache_scene(sc)
    return {"provider": provider, "collection": collection, "count": len(scenes), "notes": notes,
            "scenes": [summary(s) for s in scenes]}


SUMMARY_KEYS = ("id", "collection", "provider", "provider_label", "kind", "real", "platform", "sensor", "datetime",
                "cloud_cover", "epsg", "crs", "pixel_size_m", "processing_level", "processing_baseline", "bbox",
                "geometry", "bands", "thumbnail", "aoi_coverage_pct", "self_href", "superseded_ids")


def summary(sc: dict) -> dict:
    return {k: sc.get(k) for k in SUMMARY_KEYS}


# ------------------------------------------------------------------------------------------------
# Kesh: xotira (LRU) + PostGIS `scene` jadvali (ixtiyoriy)
# ------------------------------------------------------------------------------------------------

_MEM: OrderedDict[str, dict] = OrderedDict()
_MEM_LOCK = threading.Lock()
_db_off_until = 0.0


def _remember(sc: dict) -> None:
    with _MEM_LOCK:
        _MEM[sc["id"]] = sc
        _MEM.move_to_end(sc["id"])
        while len(_MEM) > 1000:
            _MEM.popitem(last=False)


def _db_available() -> bool:
    return time.time() >= _db_off_until


def _db_failed(e: Exception) -> None:
    global _db_off_until
    _db_off_until = time.time() + 60
    log.warning("Sahna keshi (DB) ishlamadi, 60 s o'tkazib yuboriladi: %s", e)


def cache_scene(sc: dict) -> None:
    if not _db_available() or not sc.get("datetime"):
        return
    try:
        from ..db import q
        q(
            """INSERT INTO scene (id, collection, provider, platform, sensor, datetime, cloud_cover, epsg,
                   processing_level, footprint, assets, properties, stac_self_href)
               VALUES (:id, :collection, :provider, :platform, :sensor, :datetime, :cloud, :epsg, :level,
                   ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326)), CAST(:assets AS jsonb),
                   CAST(:props AS jsonb), :self)
               ON CONFLICT (id) DO UPDATE SET assets = EXCLUDED.assets, properties = EXCLUDED.properties,
                   provider = EXCLUDED.provider, stac_self_href = EXCLUDED.stac_self_href, fetched_at = now()""",
            id=sc["id"], collection=sc["collection"], provider=sc["provider"], platform=sc["platform"],
            sensor=sc["sensor"], datetime=sc["datetime"], cloud=sc["cloud_cover"], epsg=sc["epsg"],
            level=sc["processing_level"], geom=json.dumps(sc["geometry"]) if sc.get("geometry") else None,
            assets=json.dumps(sc["assets"]), props=json.dumps(sc["properties"]), self=sc.get("self_href"),
        )
    except Exception as e:  # noqa: BLE001 — kesh ixtiyoriy, qidiruvni to'xtatmaydi
        _db_failed(e)


_LABELS = {"earth-search": earth_search.LABEL, "s3-sentinel-cogs": s3_sentinel.LABEL,
           "planetary-computer": planetary.LABEL, "cdse": cdse.LABEL, "nasa-earthdata": earthdata.LABEL}


def _from_row(row: dict) -> dict:
    sc = dict(row)
    sc["datetime"] = sc["datetime"].isoformat().replace("+00:00", "Z")
    sc["crs"] = f"EPSG:{sc['epsg']}" if sc["epsg"] else None
    sc["self_href"] = sc.pop("stac_self_href")
    p = sc["properties"] or {}
    fam = sensor_family(sc["collection"])
    sc["kind"] = "sar" if fam == "sentinel-1" or "sar:instrument_mode" in p else "optical"
    sc["band_assets"] = band_assets_for(sc["collection"], sc["assets"]) if sc["kind"] == "optical" else {}
    sc["bands"] = [b for b in sc["band_assets"] if b != "qa"]
    sc["pixel_size_m"] = {"sentinel-2": 10, "landsat": 30}.get(fam, 30 if fam.startswith("hls") else
                                                                (10 if sc["kind"] == "sar" else None))
    sc["provider_label"] = _LABELS.get(sc["provider"], sc["provider"])
    sc["real"] = True
    from .base import s2_baseline
    sc["processing_baseline"] = s2_baseline(p) if fam == "sentinel-2" else (
        f"Collection {p['landsat:collection_number']} {p.get('landsat:collection_category', '')}".strip()
        if p.get("landsat:collection_number") else None)
    g = sc.get("geometry")
    if isinstance(g, str):
        sc["geometry"] = json.loads(g)
    if sc.get("geometry"):
        from shapely.geometry import shape
        sc["bbox"] = list(shape(sc["geometry"]).bounds)
    return sc


S2_ES_RE = re.compile(r"^S2[A-D]_\d{1,2}[C-X][A-Z]{2}_\d{8}_\d+_L2A$")


def get_scene(scene_id: str) -> dict:
    """Avval xotira/PostGIS keshidan, bo'lmasa manbadan oladi. Topilmasa KeyError."""
    with _MEM_LOCK:
        if scene_id in _MEM:
            return _MEM[scene_id]
    row = None
    if _db_available():
        try:
            from ..db import q
            row = q("""SELECT id, collection, provider, platform, sensor, datetime, cloud_cover, epsg, processing_level,
                              ST_AsGeoJSON(footprint)::json AS geometry, assets, properties, stac_self_href
                       FROM scene WHERE id = :id""", id=scene_id).mappings().first()
        except Exception as e:  # noqa: BLE001
            _db_failed(e)
    if row:
        sc = _from_row(dict(row))
        _remember(sc)
        return sc
    sc = _fetch_scene(scene_id)
    _remember(sc)
    cache_scene(sc)
    return sc


def _fetch_scene(scene_id: str) -> dict:
    """Manbadan sahna. Topilmasa KeyError, manba ishlamasa ProviderError (manba nomi bilan)."""
    source = _scene_source(scene_id)
    try:
        return _fetch_scene_raw(scene_id)
    except (KeyError, ProviderError):
        raise
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            raise KeyError(f"Sahna topilmadi: {scene_id}") from e
        raise ProviderError(source, e) from e
    except NETWORK_ERRORS as e:
        raise ProviderError(source, e) from e


def _scene_source(scene_id: str) -> str:
    if S2_ES_RE.match(scene_id):
        return SOURCE_AWS_S2
    if scene_id.startswith(("LC08_", "LC09_")):
        return planetary.source_name(planetary.LANDSAT)
    if scene_id.startswith(("S1A_", "S1B_", "S1C_", "S1D_")) and scene_id.endswith("_rtc"):
        return planetary.source_name(planetary.S1_RTC)
    if scene_id.startswith(("S1A_", "S1B_", "S1C_", "S1D_")):
        return f"{planetary.source_name(planetary.S1_GRD)} / {SOURCE_CDSE}"
    if re.match(r"^S2[A-D]_MSIL2A_", scene_id):
        return SOURCE_CDSE
    if scene_id.startswith("HLS."):
        return SOURCE_EARTHDATA
    return "Ma'lumot manbasi"


def _fetch_scene_raw(scene_id: str) -> dict:
    if S2_ES_RE.match(scene_id):
        if get_settings().sentinel2_search_mode == "stac" and not _is_down("earth-search"):
            try:
                return earth_search.get_item(scene_id)
            except Exception as e:  # noqa: BLE001
                _mark_down("earth-search", e)
        return s3_sentinel.get_item(scene_id)
    if scene_id.startswith(("LC08_", "LC09_")):
        return planetary.get_item(scene_id, planetary.LANDSAT)
    if scene_id.startswith(("S1A_", "S1B_", "S1C_", "S1D_")) and scene_id.endswith("_rtc"):
        return planetary.get_item(scene_id, planetary.S1_RTC)
    if scene_id.startswith(("S1A_", "S1B_", "S1C_", "S1D_")):
        try:
            return planetary.get_item(scene_id, planetary.S1_GRD)
        except Exception:  # noqa: BLE001
            return cdse.get_item(scene_id, "sentinel-1-grd")
    if re.match(r"^S2[A-D]_MSIL2A_", scene_id):
        return cdse.get_item(scene_id, "sentinel-2-l2a")
    if scene_id.startswith("HLS."):
        return earthdata.get_item(scene_id)
    raise KeyError(f"Sahna identifikatori tanilmadi: {scene_id}")


# ------------------------------------------------------------------------------------------------
# Asset o'qish yordamchilari
# ------------------------------------------------------------------------------------------------


def asset_href(sc: dict, key: str) -> str:
    """Asset'ning o'qishga tayyor manzili. Xost ruxsat etilganlar ro'yxatida bo'lishi shart."""
    if key not in sc["assets"]:
        raise KeyError(f"'{sc['id']}' sahnasida '{key}' asset'i yo'q.")
    href = validate_href(sc["assets"][key]["href"])
    if sc["provider"] == "planetary-computer":
        href = _from_source(f"{planetary.source_name(sc['collection'])} SAS token xizmati", planetary.sign,
                            href, sc["collection"])
    elif href.startswith("s3://"):
        href = cdse.gdal_path(href)
    return href


def gdal_env_for(sc: dict) -> dict:
    """Kalitli manbalar uchun GDAL sozlamalari. Kalit yo'q bo'lsa MissingKeyError (o'zbekcha)."""
    if sc["provider"] == "cdse":
        return cdse.gdal_env()
    if sc["provider"] == "nasa-earthdata":
        return earthdata.gdal_env()
    return {}


def ensure_readable(sc: dict) -> None:
    """Sahnani piksel darajasida o'qish mumkinligini tekshiradi (SAR emas, kalit sozlangan)."""
    if sc.get("kind") == "sar":
        raise ValueError("Bu Sentinel-1 radar (SAR) sahnasi: optik kanallar (blue, red, nir ...) yo'q, "
                         "shuning uchun reflectance o'qish va optik qayta ishlash tool'lari qo'llanmaydi.")
    gdal_env_for(sc)


def default_bands(sc: dict) -> list[str]:
    fam = sensor_family(sc["collection"])
    return [b for b in DEFAULT_BANDS.get(fam, []) if b in sc.get("band_assets", {})]


def readable_bands(sc: dict) -> list[str]:
    fam = sensor_family(sc["collection"])
    return [b for b in DEFAULT_BANDS.get(fam, []) + list(EXTRA_BANDS.get(fam, {}))
            if b in sc.get("band_assets", {})]


# ------------------------------------------------------------------------------------------------
# Metadata
# ------------------------------------------------------------------------------------------------


def metadata(sc: dict) -> dict:
    """Foydalanuvchiga ko'rsatiladigan metadata (topshiriqdagi ro'yxat bo'yicha)."""
    p = sc["properties"]
    md = {
        "Acquisition Date": sc["datetime"],
        "Satellite ID": sc["platform"],
        "Sensor": sc["sensor"],
        "Scene ID": sc["id"],
        "Data Type": "SAR (radar)" if sc.get("kind") == "sar" else "Optik (multispektral)",
        "Cloud Cover (%)": sc.get("cloud_cover"),
        "CRS": sc.get("crs"),
        "Pixel Size (m)": sc.get("pixel_size_m"),
        "Bands": sc.get("bands"),
        "Processing Level": sc.get("processing_level"),
        "Processing Baseline": sc.get("processing_baseline"),
        "MGRS Tile / WRS Path-Row": p.get("grid:code") or (
            f"{p.get('landsat:wrs_path')}/{p.get('landsat:wrs_row')}" if p.get("landsat:wrs_path") else None),
        "Sun Elevation (°)": p.get("view:sun_elevation"),
        "Sun Azimuth (°)": p.get("view:sun_azimuth"),
        "Provider": sc.get("provider_label") or sc["provider"],
        "STAC": sc.get("self_href"),
        "License": sc.get("license"),
        "Real Data": True,
    }
    if sc.get("kind") == "sar":
        md.update({
            "Instrument Mode": p.get("sar:instrument_mode"),
            "Polarizations": p.get("sar:polarizations"),
            "Product Type": p.get("sar:product_type"),
            "Orbit State": p.get("sat:orbit_state"),
            "Relative Orbit": p.get("sat:relative_orbit"),
        })
    if sc.get("superseded_ids"):
        md["Superseded Versions"] = sc["superseded_ids"]
    if sensor_family(sc["collection"]) == "sentinel-2":
        md["BOA Offset Applied in COG"] = p.get("earthsearch:boa_offset_applied")
        md["Reflectance Scale/Offset"] = {b: [sc["assets"][k].get("scale"), sc["assets"][k].get("offset")]
                                          for b, k in sc.get("band_assets", {}).items() if b in ("red", "nir")}
    return md


# ------------------------------------------------------------------------------------------------
# Spektr (spectral signature) — nuqtadagi barcha kanallar
# ------------------------------------------------------------------------------------------------


def _sample_asset(href: str, lon: float, lat: float, env: dict) -> tuple[float | None, float | None, dict]:
    import rasterio
    from rasterio.warp import transform as warp_transform

    from ..engine.reader import GDAL_ENV
    with rasterio.Env(**{**GDAL_ENV, **env}):
        with rasterio.open(href) as src:
            xs, ys = warp_transform("EPSG:4326", src.crs, [lon], [lat])
            x, y = xs[0], ys[0]
            l, b, r, t = src.bounds
            if not (l <= x < r and b < y <= t):
                return None, src.nodata, {"x": x, "y": y, "crs": src.crs.to_string(), "res_m": src.res[0]}
            row, col = src.index(x, y)
            v = next(src.sample([(x, y)], indexes=1))[0]
            return float(v), src.nodata, {"x": x, "y": y, "row": int(row), "col": int(col),
                                          "crs": src.crs.to_string(), "res_m": src.res[0]}


def _qa_decode(collection: str, code: int) -> dict:
    fam = sensor_family(collection)
    if fam == "sentinel-2":
        return {"type": "SCL", "code": code, "class": S2_SCL_CLASSES.get(code, str(code))}
    bits_tab = LANDSAT_QA_BITS if fam == "landsat" else HLS_FMASK_BITS
    on = [name for b, name in bits_tab.items() if (code >> b) & 1]
    return {"type": "QA_PIXEL" if fam == "landsat" else "Fmask", "code": code, "flags": on,
            "class": ", ".join(on) if on else "—"}


def spectrum(scene_id: str, lon: float, lat: float, bands: list[str] | None = None) -> dict:
    """Nuqtadagi (lon, lat) har bir reflectance kanal qiymati — asl piksel (nearest), scale/offset qo'llangan.

    Qaytaradi: {scene_id, lon, lat, bands: [{band_id, common, name, center_nm, value, dn, res_m}],
                qa: {type, code, class}, extra: {lwir11: {...}}, provenance}
    """
    from shapely.geometry import Point, shape

    from .sensors import band_meta
    sc = get_scene(scene_id)
    ensure_readable(sc)
    lon, lat = float(lon), float(lat)
    if sc.get("geometry") and not shape(sc["geometry"]).buffer(1e-6).contains(Point(lon, lat)):
        raise ValueError(f"Nuqta ({lon:.5f}, {lat:.5f}) sahna izi (footprint) ichida emas.")
    env = gdal_env_for(sc)
    ba = sc["band_assets"]
    fam = sensor_family(sc["collection"])
    want = bands or [b for b in readable_bands(sc)]
    want = [b for b in want if b in ba]
    keys = want + (["qa"] if "qa" in ba else [])

    def job(name):
        return name, _sample_asset(asset_href(sc, ba[name]), lon, lat, env)

    with ThreadPoolExecutor(8) as ex:
        res = dict(ex.map(job, keys))
    out, extra, qa, loc = [], {}, None, None
    for name in keys:
        dn, nodata, info = res[name]
        loc = loc or info
        if name == "qa":
            qa = None if dn is None else _qa_decode(sc["collection"], int(dn))
            continue
        a = sc["assets"][ba[name]]
        nd = a.get("nodata", nodata)
        val = None
        if dn is not None and not (nd is not None and dn == nd) and np.isfinite(dn):
            val = round(dn * float(a.get("scale") or 1.0) + float(a.get("offset") or 0.0), 5)
        d = describe_band_for_platform(sc["collection"], name, sc.get("platform"))
        bm = band_meta(sc["collection"], name) or {}
        rec = {"band_id": bm.get("id") or d.get("band_id"), "common": name, "name": bm.get("name") or name,
               "center_nm": d.get("center_nm"), "srf_platform": d.get("srf_platform"),
               "value": val, "dn": dn, "unit": d.get("unit"),
               "scale": a.get("scale"), "offset": a.get("offset"), "res_m": info.get("res_m")}
        if d.get("unit") not in ("reflectance",):
            extra[name] = rec
        else:
            out.append(rec)
    out.sort(key=lambda r: r["center_nm"] or 0)
    if all(r["value"] is None for r in out):
        raise ValueError("Bu nuqtada ma'lumot yo'q (nodata): nuqta sahnaning bo'sh qismiga tushgan.")
    return {"scene_id": sc["id"], "collection": sc["collection"], "lon": lon, "lat": lat,
            "crs": (loc or {}).get("crs"), "x": (loc or {}).get("x"), "y": (loc or {}).get("y"),
            "bands": out, "qa": qa, "extra": extra, "sensor_family": fam,
            "note": "Qiymatlar asl piksel o'lchamida (10/20/60 m) eng yaqin piksel bo'yicha olingan.",
            "provenance": {"real": True, "demo": False, "provider": sc["provider"], "scene_ids": [sc["id"]],
                           "self_href": sc.get("self_href")}}


__all__ = ["collections", "search", "summary", "get_scene", "cache_scene", "asset_href", "gdal_env_for",
           "ensure_readable", "default_bands", "readable_bands", "metadata", "spectrum", "MissingKeyError",
           "ProviderError", "error_reason"]
