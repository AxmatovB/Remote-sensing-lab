"""Umumiy STAC API klienti (`POST /search`, sahifalash `rel=next` havolasi orqali).

STAC API — Item Search spetsifikatsiyasi (v1.0.0):
https://github.com/radiantearth/stac-api-spec/tree/release/v1.0.0/item-search
- So'rov tanasi: `collections`, `intersects` (GeoJSON geometriya) yoki `bbox`, `datetime` (RFC 3339 oraliq,
  masalan "2025-08-01T00:00:00Z/2025-08-31T23:59:59Z"), `limit` (bitta sahifadagi item soni).
- Query extension: `{"query": {"eo:cloud_cover": {"lte": 20}}}`
  https://github.com/stac-api-extensions/query
- Filter extension (CQL2-JSON): `{"filter-lang": "cql2-json", "filter": {"op": "<=", "args": [{"property":
  "eo:cloud_cover"}, 20]}}`  https://github.com/stac-api-extensions/filter
- Sort extension: `{"sortby": [{"field": "properties.datetime", "direction": "desc"}]}`
  https://github.com/stac-api-extensions/sort
- Sahifalash: javobdagi `links[rel=next]`. POST uchun havolada `method: "POST"`, `body` (va ixtiyoriy
  `merge: true` — u holda body asl so'rov bilan birlashtiriladi), `headers` bo'lishi mumkin; GET uchun `href`.
  https://github.com/radiantearth/stac-api-spec/blob/release/v1.0.0/item-search/README.md#pagination
"""
from __future__ import annotations

import logging
from typing import Any, Callable

import httpx

log = logging.getLogger(__name__)
USER_AGENT = "RemoteSensingLab/1.0 (+stac-client)"


def cloud_filter(max_cloud: float | None, mode: str = "query") -> dict:
    """Bulutlilik sharti: `query` (Query extension) yoki `filter` (CQL2-JSON)."""
    if max_cloud is None or max_cloud >= 100:
        return {}
    if mode == "filter":
        return {"filter-lang": "cql2-json",
                "filter": {"op": "<=", "args": [{"property": "eo:cloud_cover"}, float(max_cloud)]}}
    return {"query": {"eo:cloud_cover": {"lte": float(max_cloud)}}}


def build_search_body(collections: list[str], aoi: dict, datetime: str, *, max_cloud: float | None = None,
                      limit: int = 50, page_size: int = 100, sort_field: str = "properties.datetime",
                      extra_query: dict | None = None, filter_mode: str = "query") -> dict:
    body: dict[str, Any] = {
        "collections": collections,
        "intersects": aoi,
        "datetime": datetime,
        "limit": max(1, min(limit, page_size)),
    }
    if sort_field:
        body["sortby"] = [{"field": sort_field, "direction": "desc"}]
    cf = cloud_filter(max_cloud, filter_mode)
    if filter_mode == "query":
        q = dict(cf.get("query", {}))
        q.update(extra_query or {})
        if q:
            body["query"] = q
    else:
        body.update(cf)
        if extra_query:
            body["query"] = extra_query
    return body


def search_items(url: str, body: dict, *, max_items: int, timeout: float = 60.0,
                 headers: dict | None = None, max_pages: int = 20,
                 client: httpx.Client | None = None,
                 accept: Callable[[dict], bool] | None = None) -> list[dict]:
    """`POST {url}/search` va `next` havolalari bo'yicha sahifalab, `max_items` gacha item qaytaradi.

    `accept(item)` — mijoz tomonida qo'shimcha filtr (masalan bulutlilik qayta tekshiruvi); rad etilganlar
    hisobga kirmaydi, shuning uchun keyingi sahifa so'raladi.
    """
    own = client is None
    c = client or httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT, **(headers or {})},
                               follow_redirects=True)
    out: list[dict] = []
    seen: set[str] = set()
    try:
        method, href, payload = "POST", url.rstrip("/") + "/search", body
        for _ in range(max_pages):
            if method == "POST":
                r = c.post(href, json=payload)
            else:
                r = c.get(href)
            r.raise_for_status()
            j = r.json()
            for f in j.get("features", []):
                if f.get("id") in seen:
                    continue
                seen.add(f.get("id"))
                if accept is None or accept(f):
                    out.append(f)
            if len(out) >= max_items:
                break
            nxt = next((l for l in j.get("links", []) if l.get("rel") == "next"), None)
            if not nxt or not j.get("features"):
                break
            href = nxt["href"]
            method = (nxt.get("method") or "GET").upper()
            if method == "POST":
                nb = nxt.get("body")
                if nb is None:
                    payload = payload       # ba'zi serverlar token'ni href ichida beradi
                elif nxt.get("merge"):
                    payload = {**payload, **nb}
                else:
                    payload = nb
            if nxt.get("headers"):
                c.headers.update(nxt["headers"])
    finally:
        if own:
            c.close()
    return out[:max_items]


def get_item(url: str, collection: str, item_id: str, *, timeout: float = 60.0,
             headers: dict | None = None) -> dict:
    with httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT, **(headers or {})},
                      follow_redirects=True) as c:
        r = c.get(f"{url.rstrip('/')}/collections/{collection}/items/{item_id}")
        r.raise_for_status()
        return r.json()
