"""Element 84 Earth Search (STAC API v1) — Sentinel-2 L2A, kalitsiz.

API: https://earth-search.aws.element84.com/v1  (stac-server; Query, Sort, Filter, Fields kengaytmalari)
Hujjat: https://element84.com/earth-search/  va  https://github.com/Element84/earth-search
Kolleksiya: `sentinel-2-l2a` (COG'lar AWS Open Data `sentinel-cogs` bucket'ida).

So'rov (STAC API Item Search, POST /search):
    {"collections": ["sentinel-2-l2a"], "intersects": <GeoJSON>, "datetime": "2025-08-01T00:00:00Z/2025-08-31T23:59:59Z",
     "query": {"eo:cloud_cover": {"lte": 20}}, "sortby": [{"field": "properties.datetime", "direction": "desc"}],
     "limit": 50}
Sahifalash: javobdagi `links[rel=next]` (stac-server POST uchun `method: POST` va `body` beradi).
"""
from __future__ import annotations

from ..config import get_settings
from . import stac_client
from .base import as_geometry, datetime_range, normalize_item

COLLECTION = "sentinel-2-l2a"
PROVIDER = "earth-search"
LABEL = "Element 84 Earth Search STAC"


def search_body(aoi: dict, start: str, end: str, max_cloud: float, limit: int = 50) -> dict:
    return stac_client.build_search_body([COLLECTION], as_geometry(aoi), datetime_range(start, end),
                                         max_cloud=max_cloud, limit=limit, page_size=100,
                                         sort_field="properties.datetime")


def search(aoi: dict, start: str, end: str, max_cloud: float, limit: int = 50, timeout: float = 30) -> list[dict]:
    s = get_settings()

    def ok(f):   # server tomonidagi filtrga qo'shimcha himoya
        cc = (f.get("properties") or {}).get("eo:cloud_cover")
        return cc is None or cc <= max_cloud

    feats = stac_client.search_items(s.earth_search_url, search_body(aoi, start, end, max_cloud, limit),
                                     max_items=limit, timeout=timeout, accept=ok)
    return [normalize_item(f, PROVIDER, provider_label=LABEL, api_url=s.earth_search_url) for f in feats]


def get_item(item_id: str, timeout: float = 30) -> dict:
    s = get_settings()
    it = stac_client.get_item(s.earth_search_url, COLLECTION, item_id, timeout=timeout)
    return normalize_item(it, PROVIDER, provider_label=LABEL, api_url=s.earth_search_url)
