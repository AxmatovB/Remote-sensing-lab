"""NASA Earthdata — HLS (Harmonized Landsat Sentinel-2) v2.0, LP DAAC.

Qidiruv kalitsiz: NASA CMR-STAC
    https://cmr.earthdata.nasa.gov/stac/LPCLOUD   (STAC API; POST /search)
    Hujjat: https://cmr.earthdata.nasa.gov/stac/docs/  va  https://lpdaac.usgs.gov/products/hlss30v002/
    Kolleksiyalar: `HLSS30_2.0` (Sentinel-2 MSI asosida, 30 m), `HLSL30_2.0` (Landsat 8/9 OLI asosida, 30 m).
Fayllarni o'qish KALIT bilan: COG'lar `data.lpdaac.earthdatacloud.nasa.gov` da, Earthdata Login
bearer token kerak (RSLAB_EARTHDATA_TOKEN; https://urs.earthdata.nasa.gov -> "Generate Token").
GDAL'ga `GDAL_HTTP_HEADERS: Authorization: Bearer <token>` orqali beriladi.

HLS v2.0 User Guide (https://lpdaac.usgs.gov/documents/1698/HLS_User_Guide_V2.pdf):
    reflectance = DN × 0.0001 (offset yo'q), nodata = −9999; L30 termal B10/B11 = °C × 0.01;
    Fmask bitlari: 1 bulut, 2 bulut/soya yonida, 3 bulut soyasi, 4 qor/muz, 5 suv.

Eslatma: ishlab chiqish muhitida bu hostlar tekshirilmagan — kod rasmiy hujjat bo'yicha yozilgan.
"""
from __future__ import annotations

import httpx

from . import stac_client
from .base import as_geometry, datetime_range, normalize_item
from .keys import require, setting

DEFAULT_STAC = "https://cmr.earthdata.nasa.gov/stac/LPCLOUD"
PROVIDER = "nasa-earthdata"
LABEL = "NASA CMR-STAC (LP DAAC)"
COLLECTIONS = {"hls-s30": "HLSS30_2.0", "hls-l30": "HLSL30_2.0", "HLSS30_2.0": "HLSS30_2.0",
               "HLSL30_2.0": "HLSL30_2.0"}


def stac_url() -> str:
    return setting("earthdata_stac_url", DEFAULT_STAC)


def search(collection: str, aoi: dict, start: str, end: str, max_cloud: float, limit: int = 50,
           timeout: float = 30) -> list[dict]:
    coll = COLLECTIONS[collection]

    def ok(f):
        cc = (f.get("properties") or {}).get("eo:cloud_cover")
        return cc is None or cc <= max_cloud

    body = stac_client.build_search_body([coll], as_geometry(aoi), datetime_range(start, end),
                                         max_cloud=max_cloud, limit=limit, sort_field="")
    try:
        feats = stac_client.search_items(stac_url(), body, max_items=limit, timeout=timeout, accept=ok)
    except httpx.HTTPStatusError as e:
        if e.response.status_code != 400:
            raise
        body.pop("query", None)          # CMR-STAC query kengaytmasini qo'llamasa — mijoz tomonida filtr
        feats = stac_client.search_items(stac_url(), body, max_items=limit, timeout=timeout, accept=ok)
    out = [normalize_item(f, PROVIDER, collection=coll, provider_label=LABEL, api_url=stac_url()) for f in feats]
    out.sort(key=lambda x: x["datetime"] or "", reverse=True)
    return out


def get_item(item_id: str, timeout: float = 30) -> dict:
    coll = "HLSS30_2.0" if ".S30." in item_id else "HLSL30_2.0"
    it = stac_client.get_item(stac_url(), coll, item_id, timeout=timeout)
    return normalize_item(it, PROVIDER, collection=coll, provider_label=LABEL, api_url=stac_url())


def gdal_env() -> dict:
    (tok,) = require("earthdata_token")
    return {"GDAL_HTTP_HEADERS": f"Authorization: Bearer {tok}",
            "GDAL_HTTP_COOKIEFILE": "/tmp/rslab_earthdata_cookies", "GDAL_HTTP_COOKIEJAR": "/tmp/rslab_earthdata_cookies"}
