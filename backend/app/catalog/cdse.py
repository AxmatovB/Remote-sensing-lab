"""Copernicus Data Space Ecosystem (CDSE) — Sentinel-1/2 to'liq arxivi.

Qidiruv kalitsiz (ochiq STAC API):
    https://stac.dataspace.copernicus.eu/v1   (STAC API 1.0, Item Search + Sort + Filter (CQL2))
    Hujjat: https://documentation.dataspace.copernicus.eu/APIs/STAC.html
    Kolleksiyalar: `sentinel-2-l2a`, `sentinel-1-grd` (va boshqalar).
Fayllarni o'qish KALIT bilan:
- Asset'lar `s3://eodata/...` (JP2/COG) — CDSE S3 kalitlari kerak (RSLAB_CDSE_S3_ACCESS_KEY,
  RSLAB_CDSE_S3_SECRET_KEY; https://documentation.dataspace.copernicus.eu/APIs/S3.html,
  endpoint https://eodata.dataspace.copernicus.eu). GDAL /vsis3/ orqali o'qiladi.
- To'liq mahsulot (SAFE zip) yuklab olish — OData + OAuth2 token (RSLAB_CDSE_CLIENT_ID / RSLAB_CDSE_CLIENT_SECRET):
    token: POST https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token
           grant_type=client_credentials
    fayl:  GET https://download.dataspace.copernicus.eu/odata/v1/Products({Id})/$value  (Authorization: Bearer)
    https://documentation.dataspace.copernicus.eu/APIs/OData.html#product-download
Platforma hech qachon akkaunt ochmaydi: kalitlarni foydalanuvchi o'zi .env ga yozadi.

Eslatma: ishlab chiqish muhitida (sandbox) CDSE hostlari tekshirilmagan — kod rasmiy hujjat bo'yicha yozilgan.
"""
from __future__ import annotations

import time
from pathlib import Path

import httpx

from . import stac_client
from .base import as_geometry, datetime_range, normalize_item
from .keys import MissingKeyError, require, setting

DEFAULT_STAC = "https://stac.dataspace.copernicus.eu/v1"
TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
ODATA_URL = "https://download.dataspace.copernicus.eu/odata/v1"
S3_ENDPOINT = "eodata.dataspace.copernicus.eu"
PROVIDER = "cdse"
LABEL = "Copernicus Data Space Ecosystem STAC"
COLLECTIONS = {"sentinel-2-l2a": "sentinel-2-l2a", "sentinel-1-grd": "sentinel-1-grd"}
_token: tuple[str, float] = ("", 0.0)


def stac_url() -> str:
    return setting("cdse_stac_url", DEFAULT_STAC)


def search(collection: str, aoi: dict, start: str, end: str, max_cloud: float | None, limit: int = 50,
           timeout: float = 30) -> list[dict]:
    coll = COLLECTIONS.get(collection, collection)
    sar = coll.startswith("sentinel-1")
    body = stac_client.build_search_body([coll], as_geometry(aoi), datetime_range(start, end),
                                         max_cloud=None if sar else max_cloud, limit=limit,
                                         sort_field="properties.datetime", filter_mode="filter")

    def ok(f):
        cc = (f.get("properties") or {}).get("eo:cloud_cover")
        return sar or max_cloud is None or cc is None or cc <= max_cloud

    feats = stac_client.search_items(stac_url(), body, max_items=limit, timeout=timeout, accept=ok)
    return [normalize_item(f, PROVIDER, collection=coll, provider_label=LABEL, api_url=stac_url(),
                           kind="sar" if sar else None) for f in feats]


def get_item(item_id: str, collection: str = "sentinel-2-l2a", timeout: float = 30) -> dict:
    it = stac_client.get_item(stac_url(), collection, item_id, timeout=timeout)
    return normalize_item(it, PROVIDER, collection=collection, provider_label=LABEL, api_url=stac_url(),
                          kind="sar" if collection.startswith("sentinel-1") else None)


# ---- kalit talab qiladigan yo'llar ----

def gdal_env() -> dict:
    """`s3://eodata/...` asset'larini GDAL bilan o'qish uchun muhit (CDSE S3 kalitlari kerak)."""
    ak, sk = require("cdse_s3_access_key", "cdse_s3_secret_key")
    return {"AWS_S3_ENDPOINT": S3_ENDPOINT, "AWS_ACCESS_KEY_ID": ak, "AWS_SECRET_ACCESS_KEY": sk,
            "AWS_HTTPS": "YES", "AWS_VIRTUAL_HOSTING": "FALSE", "AWS_REGION": "default"}


def gdal_path(href: str) -> str:
    if href.startswith("s3://"):
        return "/vsis3/" + href[len("s3://"):]
    return href


def s3_get(href: str, timeout: float = 60) -> bytes:
    """Kichik faylni (masalan, Sentinel-1 calibration XML) CDSE S3'dan o'qish — AWS Signature V4 (path-style).

    href: `s3://eodata/...` yoki `/vsis3/eodata/...`. Kalitlar: RSLAB_CDSE_S3_ACCESS_KEY / _SECRET_KEY."""
    import datetime as _dt
    import hashlib
    import hmac
    from urllib.parse import quote

    ak, sk = require("cdse_s3_access_key", "cdse_s3_secret_key")
    path = href
    for pre in ("s3://", "/vsis3/"):
        if path.startswith(pre):
            path = path[len(pre):]
    canonical_uri = "/" + quote(path, safe="/-_.~")
    now = _dt.datetime.now(_dt.timezone.utc)
    amz_date, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    region, service = "default", "s3"
    payload_hash = hashlib.sha256(b"").hexdigest()
    headers = {"host": S3_ENDPOINT, "x-amz-content-sha256": payload_hash, "x-amz-date": amz_date}
    signed = ";".join(sorted(headers))
    canonical = "\n".join(["GET", canonical_uri, "",
                           "".join(f"{k}:{headers[k]}\n" for k in sorted(headers)), signed, payload_hash])
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])

    def _h(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode(), hashlib.sha256).digest()

    k = _h(_h(_h(_h(("AWS4" + sk).encode(), day), region), service), "aws4_request")
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    auth = f"AWS4-HMAC-SHA256 Credential={ak}/{scope}, SignedHeaders={signed}, Signature={sig}"
    with httpx.Client(timeout=timeout) as c:
        r = c.get(f"https://{S3_ENDPOINT}{canonical_uri}",
                  headers={"x-amz-content-sha256": payload_hash, "x-amz-date": amz_date, "Authorization": auth})
        r.raise_for_status()
        return r.content


def token_request() -> dict:
    """OData uchun token so'rovi tanasi.

    Rasmiy usul (documentation.dataspace.copernicus.eu/APIs/Token.html): grant_type=password,
    client_id=cdse-public + RSLAB_CDSE_USERNAME / RSLAB_CDSE_PASSWORD. 2FA yoqilgan akkauntda bu usul ishlamaydi
    (har safar yangi TOTP kerak). Zaxira: RSLAB_CDSE_CLIENT_ID / _SECRET (client_credentials) — CDSE hujjatida
    OData yuklash uchun kafolatlanmagan."""
    if setting("cdse_username") and setting("cdse_password"):
        return {"grant_type": "password", "client_id": "cdse-public",
                "username": setting("cdse_username"), "password": setting("cdse_password")}
    if setting("cdse_client_id") and setting("cdse_client_secret"):
        return {"grant_type": "client_credentials", "client_id": setting("cdse_client_id"),
                "client_secret": setting("cdse_client_secret")}
    raise MissingKeyError("kalit sozlanmagan: CDSE'dan mahsulot yuklash uchun .env ga RSLAB_CDSE_USERNAME va "
                          "RSLAB_CDSE_PASSWORD qo'shing (fayllarni o'qish uchun esa RSLAB_CDSE_S3_ACCESS_KEY/SECRET_KEY "
                          "yetarli)")


def access_token() -> str:
    """CDSE OData access token (60 soniya zaxira bilan keshlanadi)."""
    global _token
    if _token[0] and _token[1] - time.time() > 60:
        return _token[0]
    with httpx.Client(timeout=30) as c:
        r = c.post(TOKEN_URL, data=token_request())
        r.raise_for_status()
        j = r.json()
    _token = (j["access_token"], time.time() + float(j.get("expires_in", 600)))
    return _token[0]


def download_product(product_uuid: str, dest: Path, chunk: int = 1 << 20) -> Path:
    """To'liq mahsulotni (SAFE zip) OData orqali yuklab oladi. Katta fayl (≈ 0.5–1 GB)!"""
    tok = access_token()
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=None, follow_redirects=True,
                      headers={"Authorization": f"Bearer {tok}"}) as c:
        with c.stream("GET", f"{ODATA_URL}/Products({product_uuid})/$value") as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for b in r.iter_bytes(chunk):
                    f.write(b)
    return dest
