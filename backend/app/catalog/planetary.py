"""Microsoft Planetary Computer STAC — Landsat 8/9 Collection 2 Level-2 va Sentinel-1 GRD (faqat qidiruv).

API: https://planetarycomputer.microsoft.com/api/stac/v1  (pgstac; Query, Filter (CQL2), Sort kengaytmalari)
Hujjat: https://planetarycomputer.microsoft.com/docs/reference/stac/
Kolleksiyalar:
- `landsat-c2-l2` — Landsat 4–9 C2 L2 (biz `platform in [landsat-8, landsat-9]` bilan cheklaymiz).
  https://planetarycomputer.microsoft.com/dataset/landsat-c2-l2
- `sentinel-1-grd` — Sentinel-1 Level-1 GRD (SAR). https://planetarycomputer.microsoft.com/dataset/sentinel-1-grd

Kalit talab qilinmaydi. Fayllar Azure Blob'da; o'qish uchun anonim SAS token olinadi:
    GET https://planetarycomputer.microsoft.com/api/sas/v1/token/{collection}
    -> {"msft:expiry": "2025-09-01T12:00:00Z", "token": "st=...&se=...&sp=rl&sv=...&sr=c&sig=..."}
    imzolangan URL = href + "?" + token
https://planetarycomputer.microsoft.com/docs/concepts/sas/

Landsat C2 L2 koeffitsientlari item'dagi `raster:bands` dan olinadi (PC item'larida bor):
    SR (coastal..swir22): scale 2.75e-05, offset −0.2  -> reflectance
    ST (lwir11):          scale 0.00341802, offset 149.0 -> Kelvin
Agar item'da bo'lmasa — USGS rasmiy qiymatlari (base.LANDSAT_SR / LANDSAT_ST).
https://www.usgs.gov/landsat-missions/landsat-collection-2-level-2-science-products
"""
from __future__ import annotations

import threading
import time

import httpx

from ..config import get_settings
from . import stac_client
from .base import as_geometry, datetime_range, normalize_item, parse_dt

LANDSAT = "landsat-c2-l2"
S1_GRD = "sentinel-1-grd"
S1_RTC = "sentinel-1-rtc"
PROVIDER = "planetary-computer"
LABEL = "Microsoft Planetary Computer STAC"
# Xato xabarlarida foydalanuvchiga qaysi manba ishlamaganini aytish uchun
SOURCE_NAMES = {LANDSAT: "Microsoft Planetary Computer (Landsat C2 L2)",
                S1_GRD: "Microsoft Planetary Computer (Sentinel-1 GRD)",
                S1_RTC: "Microsoft Planetary Computer (Sentinel-1 RTC)"}


def source_name(collection: str | None = None) -> str:
    """Manbaning foydalanuvchiga ko'rsatiladigan nomi, masalan "Microsoft Planetary Computer (Landsat C2 L2)"."""
    return SOURCE_NAMES.get(collection or "", "Microsoft Planetary Computer")
_token_cache: dict[str, tuple[str, float]] = {}
_lock = threading.Lock()


def _token(collection: str) -> str:
    with _lock:
        tok, exp = _token_cache.get(collection, ("", 0))
        if tok and exp - time.time() > 300:
            return tok
        s = get_settings()
        with httpx.Client(timeout=30, headers={"User-Agent": stac_client.USER_AGENT}) as c:
            r = c.get(f"{s.planetary_computer_sas_url.rstrip('/')}/{collection}")
            r.raise_for_status()
            j = r.json()
        tok = j["token"]
        try:
            exp = parse_dt(j["msft:expiry"]).timestamp()
        except (KeyError, ValueError):
            exp = time.time() + 45 * 60
        _token_cache[collection] = (tok, exp)
        return tok


def sign(href: str, collection: str = LANDSAT) -> str:
    """Azure Blob URL'ga anonim SAS token qo'shadi (allaqachon imzolangan bo'lsa o'zgartirmaydi)."""
    if ".blob.core.windows.net" not in href or "?" in href:
        return href
    return f"{href}?{_token(collection)}"


def landsat_body(aoi: dict, start: str, end: str, max_cloud: float, limit: int = 50,
                 platforms: tuple[str, ...] = ("landsat-8", "landsat-9")) -> dict:
    return stac_client.build_search_body(
        [LANDSAT], as_geometry(aoi), datetime_range(start, end), max_cloud=max_cloud, limit=limit,
        page_size=100, sort_field="properties.datetime",
        extra_query={"platform": {"in": list(platforms)}})


def search(aoi: dict, start: str, end: str, max_cloud: float, limit: int = 50,
           platforms: tuple[str, ...] = ("landsat-8", "landsat-9"), timeout: float = 30) -> list[dict]:
    """Landsat 8/9 C2 L2 qidiruvi."""
    s = get_settings()

    def ok(f):
        p = f.get("properties") or {}
        cc = p.get("eo:cloud_cover")
        return p.get("platform") in platforms and (cc is None or cc <= max_cloud)

    feats = stac_client.search_items(s.planetary_computer_url, landsat_body(aoi, start, end, max_cloud, limit, platforms),
                                     max_items=limit, timeout=timeout, accept=ok)
    return [normalize_item(f, PROVIDER, provider_label=LABEL, api_url=s.planetary_computer_url) for f in feats]


def search_s1(aoi: dict, start: str, end: str, limit: int = 50, timeout: float = 30,
              collection: str = S1_GRD) -> list[dict]:
    """Sentinel-1 GRD yoki RTC qidiruvi (SAR: bulutlilik filtri yo'q, optik kanallar yo'q)."""
    s = get_settings()
    body = stac_client.build_search_body([collection], as_geometry(aoi), datetime_range(start, end),
                                         max_cloud=None, limit=limit, sort_field="properties.datetime")
    feats = stac_client.search_items(s.planetary_computer_url, body, max_items=limit, timeout=timeout)
    return [normalize_item(f, PROVIDER, provider_label=LABEL, api_url=s.planetary_computer_url, kind="sar")
            for f in feats]


def get_item(item_id: str, collection: str = LANDSAT, timeout: float = 30) -> dict:
    s = get_settings()
    it = stac_client.get_item(s.planetary_computer_url, collection, item_id, timeout=timeout)
    return normalize_item(it, PROVIDER, provider_label=LABEL, api_url=s.planetary_computer_url,
                          kind="sar" if collection.startswith("sentinel-1") else None)
