"""Kirish ma'lumotlari uchun xavfsizlik cheklovlari (M5).

- `BodySizeLimitMiddleware` — so'rov tanasi hajmi (upload uchun RSLAB_MAX_UPLOAD_MB, qolganlari uchun
  RSLAB_MAX_JSON_BODY_MB); Content-Length bo'lmasa ham (chunked) oqim davomida sanaladi.
- `count_vertices` / `check_geojson` — GeoJSON'dagi koordinata juftliklari soni va ichma-ich chuqurligi
  (rekursiyasiz, shuning uchun juda chuqur JSON RecursionError bermaydi).
- `kml_prescan` — KML faylini GDAL'ga berishdan oldin stdlib expat bilan oqimli tekshirish: DOCTYPE/ENTITY
  (XXE, "billion laughs") rad etiladi, tashqi entity'lar hech qachon yuklanmaydi, ildiz element `kml` bo'lishi
  shart (masalan `.kml` nomli OGR VRT — lokal fayllarga havola — rad etiladi), koordinatalar soni cheklanadi.
- `json_size` — job parametrlari hajmini o'lchash.

defusedxml/lxml o'rnatilmagan; expat (Python stdlib) yetarli: biz DOCTYPE'ni umuman qabul qilmaymiz.
"""
from __future__ import annotations

import json
from pathlib import Path
from xml.parsers import expat

from fastapi import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import get_settings

MAX_GEOJSON_DEPTH = 64          # FeatureCollection → Feature → geometry → MultiPolygon: ~8 daraja yetarli
UPLOAD_PATHS = ("/api/datasets/upload",)


class InputTooLarge(ValueError):
    """Kirish cheklovdan oshdi (422 sifatida qaytariladi)."""


# ------------------------------------------------------------------ so'rov tanasi hajmi
class BodySizeLimitMiddleware:
    """Juda katta so'rov tanasini 413 bilan rad etadi (xotirani to'ldirishdan himoya)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    @staticmethod
    def limit_for(path: str) -> tuple[int, str]:
        s = get_settings()
        if path in UPLOAD_PATHS:
            # fayl chegarasi + multipart sarlavhalari/forma maydonlari uchun 1 MB zaxira
            return s.max_upload_mb * 1024 * 1024 + 1024 * 1024, f"{s.max_upload_mb} MB"
        return int(s.max_json_body_mb * 1024 * 1024), f"{s.max_json_body_mb} MB"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        limit, human = self.limit_for(scope.get("path", ""))
        detail = f"So'rov tanasi juda katta: maksimal {human}."
        for k, v in scope.get("headers") or []:
            if k == b"content-length":
                try:
                    if int(v) > limit:
                        await JSONResponse({"detail": detail}, status_code=413)(scope, receive, send)
                        return
                except ValueError:
                    await JSONResponse({"detail": "Content-Length noto'g'ri."}, status_code=400)(scope, receive, send)
                    return
        seen = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal seen
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > limit:
                    # FastAPI tana o'qishdagi HTTPException'ni o'zgartirmay qaytaradi → 413 JSON
                    raise HTTPException(413, detail)
            return msg

        async def tracking_send(msg: Message) -> None:
            nonlocal started
            if msg["type"] == "http.response.start":
                started = True
            await send(msg)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except HTTPException as e:
            if e.status_code != 413 or started:
                raise
            await JSONResponse({"detail": e.detail}, status_code=413)(scope, receive, send)


# ------------------------------------------------------------------ CSRF: begona Origin'dan yozuvchi so'rovlar
class OriginGuardMiddleware:
    """Brauzerdan kelgan, holatni o'zgartiruvchi so'rovlar (POST/PUT/PATCH/DELETE) faqat ruxsat etilgan
    Origin'lardan (RSLAB_CORS_ORIGINS) yoki shu serverning o'zidan (masalan /docs) qabul qilinadi.

    CORS faqat javobni o'qishni to'sadi; "oddiy" so'rovlar (masalan multipart forma POST /datasets/upload)
    baribir yuboriladi. Shu sababli boshqa sayt foydalanuvchi brauzeri orqali lokal API'ga fayl yuklashi yoki
    o'chirish so'rovi yuborishi mumkin edi (CSRF). Origin sarlavhasi yo'q so'rovlar (curl, skriptlar, testlar)
    o'tkaziladi — bu autentifikatsiya emas, faqat brauzer orqali hujumga qarshi himoya.
    """

    UNSAFE = ("POST", "PUT", "PATCH", "DELETE")

    def __init__(self, app: ASGIApp, allowed: list[str], enabled: bool = True) -> None:
        self.app = app
        self.allowed = {o.rstrip("/").lower() for o in allowed}
        self.enabled = enabled and "*" not in self.allowed

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self.enabled or scope["type"] != "http" or scope.get("method") not in self.UNSAFE:
            await self.app(scope, receive, send)
            return
        headers = {k: v for k, v in scope.get("headers") or []}
        origin = headers.get(b"origin", b"").decode("latin-1").strip().rstrip("/").lower()
        if origin:
            host = headers.get(b"host", b"").decode("latin-1").strip().lower()
            same = bool(host) and origin.split("://", 1)[-1] == host
            if origin not in self.allowed and not same:
                await JSONResponse({"detail": f"So'rov ruxsat etilmagan manbadan ({origin}). Frontend manzilini "
                                              "RSLAB_CORS_ORIGINS ga qo'shing."}, status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


# ------------------------------------------------------------------ GeoJSON
def count_vertices(obj, limit: int | None = None, max_depth: int = MAX_GEOJSON_DEPTH) -> int:
    """GeoJSON obyektidagi koordinata pozitsiyalari soni (rekursiyasiz). Chegaradan oshsa InputTooLarge."""
    n = 0
    stack: list[tuple[object, int]] = [(obj, 0)]
    while stack:
        o, d = stack.pop()
        if d > max_depth:
            raise InputTooLarge(f"GeoJSON juda chuqur ichma-ich tuzilgan (>{max_depth} daraja).")
        if isinstance(o, dict):
            if "coordinates" in o:
                stack.append((o["coordinates"], d + 1))
            for k in ("features", "geometry", "geometries"):
                if k in o:
                    stack.append((o[k], d + 1))
        elif isinstance(o, list):
            if o and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in o):
                n += 1                      # [lon, lat(, z)] — bitta pozitsiya
                if limit is not None and n > limit:
                    raise InputTooLarge(f"Geometriya juda murakkab: {limit:,} dan ortiq nuqta (vertex). "
                                        "Soddalashtiring yoki kichikroq qismlarga bo'ling.")
            else:
                stack.extend((x, d + 1) for x in o)
    return n


def check_geojson(obj, what: str = "GeoJSON") -> int:
    """Sozlamalardagi vertex chegarasi bilan tekshiradi; nuqtalar sonini qaytaradi."""
    try:
        return count_vertices(obj, get_settings().max_vector_vertices)
    except InputTooLarge as e:
        raise InputTooLarge(f"{what}: {e}") from None


def json_size(obj) -> int:
    return len(json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))


# ------------------------------------------------------------------ KML
class _KmlReject(Exception):
    pass


def kml_prescan(path: Path, max_vertices: int | None = None) -> int:
    """KML'ni xavfsiz oqimli tekshiradi; koordinatalar sonini qaytaradi. Muammo bo'lsa InputTooLarge/ValueError."""
    limit = max_vertices if max_vertices is not None else get_settings().max_vector_vertices
    p = expat.ParserCreate(namespace_separator=" ")
    p.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    state = {"root": None, "in_coords": 0, "n": 0, "buf": []}

    def reject_doctype(*_a):
        raise _KmlReject("KML faylida DOCTYPE/ENTITY e'lonlari ruxsat etilmaydi (XXE himoyasi).")

    def reject_entity(*_a):
        raise _KmlReject("KML faylida ENTITY e'lonlari ruxsat etilmaydi (XXE himoyasi).")

    def local(name: str) -> str:
        return name.rsplit(" ", 1)[-1]

    def flush():
        txt = "".join(state["buf"])
        state["buf"] = []
        # <coordinates>lon,lat[,alt] lon,lat ...</coordinates>; gx:coord — "lon lat alt" bitta nuqta
        state["n"] += len(txt.split()) if state["in_coords"] == 1 else (1 if txt.strip() else 0)
        if state["n"] > limit:
            raise InputTooLarge(f"KML juda murakkab: {limit:,} dan ortiq nuqta (vertex).")

    def start(name, _attrs):
        ln = local(name)
        if state["root"] is None:
            state["root"] = ln
            if ln.lower() != "kml":
                raise _KmlReject(f"Bu KML fayl emas (ildiz element: <{ln}>).")
        if ln == "coordinates":
            state["in_coords"] = 1
        elif ln == "coord":
            state["in_coords"] = 2

    def end(name):
        if state["in_coords"] and local(name) in ("coordinates", "coord"):
            flush()
            state["in_coords"] = 0

    def chars(data):
        if state["in_coords"]:
            state["buf"].append(data)
            if sum(len(x) for x in state["buf"]) > 1_000_000:   # juda uzun koordinata matni — bo'lib sanaymiz
                txt = "".join(state["buf"])
                cut = txt.rfind(" ")
                if cut > 0:
                    state["n"] += len(txt[:cut].split())
                    state["buf"] = [txt[cut:]]
                    if state["n"] > limit:
                        raise InputTooLarge(f"KML juda murakkab: {limit:,} dan ortiq nuqta (vertex).")

    p.StartDoctypeDeclHandler = reject_doctype
    p.EntityDeclHandler = reject_entity
    p.UnparsedEntityDeclHandler = reject_entity
    p.ExternalEntityRefHandler = lambda *_a: 0     # tashqi entity hech qachon yuklanmaydi (0 = xato)
    p.StartElementHandler = start
    p.EndElementHandler = end
    p.CharacterDataHandler = chars
    try:
        with open(path, "rb") as f:
            p.ParseFile(f)
    except _KmlReject as e:
        raise ValueError(str(e)) from None
    except expat.ExpatError as e:
        raise ValueError(f"KML (XML) o'qilmadi: {expat.ErrorString(e.code)} (qator {e.lineno}).") from None
    if state["root"] is None:
        raise ValueError("KML fayl bo'sh.")
    return state["n"]
