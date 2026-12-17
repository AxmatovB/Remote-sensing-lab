"""GeoJSON tekshiruvi va geodezik o'lchovlar (AOI, vektor kirishlar, yuklangan fayllar uchun).

Maydon/perimetr WGS84 ellipsoidida geodezik hisoblanadi (pyproj.Geod — Karney 2013 algoritmi),
ya'ni proyeksiya buzilishisiz.
"""
from __future__ import annotations

from typing import Any

from pyproj import Geod
from shapely import make_valid
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, mapping, shape
from shapely.ops import unary_union

from ..tools.base import ToolError

GEOD = Geod(ellps="WGS84")
GEOM_TYPES = {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon", "GeometryCollection"}


def _features(obj: dict) -> list[dict]:
    t = obj.get("type") if isinstance(obj, dict) else None
    if t == "FeatureCollection":
        return [f for f in obj.get("features") or [] if isinstance(f, dict)]
    if t == "Feature":
        return [obj]
    if t in GEOM_TYPES:
        return [{"type": "Feature", "properties": {}, "geometry": obj}]
    raise ToolError("GeoJSON noto'g'ri: 'type' maydoni Geometry, Feature yoki FeatureCollection bo'lishi kerak.")


def to_feature_collection(obj: dict) -> dict:
    feats = []
    for f in _features(obj):
        g = f.get("geometry")
        if not g:
            continue
        try:
            geom = shape(g)
        except Exception as e:  # noqa: BLE001
            raise ToolError(f"GeoJSON geometriyasi o'qilmadi: {e}") from e
        _check_lonlat(geom)
        if not geom.is_valid:
            geom = make_valid(geom)
        feats.append({"type": "Feature", "properties": f.get("properties") or {}, "geometry": mapping(geom)})
    if not feats:
        raise ToolError("GeoJSON'da birorta ham geometriya yo'q.")
    return {"type": "FeatureCollection", "features": feats}


def to_shape(obj: dict):
    geoms = []
    for f in _features(obj):
        if f.get("geometry"):
            try:
                geoms.append(shape(f["geometry"]))
            except Exception as e:  # noqa: BLE001
                raise ToolError(f"GeoJSON geometriyasi o'qilmadi: {e}") from e
    if not geoms:
        raise ToolError("Geometriya berilmagan.")
    return geoms[0] if len(geoms) == 1 else unary_union([make_valid(g) for g in geoms])


def _check_lonlat(geom) -> None:
    x0, y0, x1, y1 = geom.bounds
    if x0 < -180.0001 or x1 > 180.0001 or y0 < -90.0001 or y1 > 90.0001:
        raise ToolError("Koordinatalar EPSG:4326 (uzunlik −180…180, kenglik −90…90) oralig'ida bo'lishi kerak. "
                        "GeoJSON RFC 7946 bo'yicha WGS84 lon/lat tartibida bo'ladi.")


def clean_polygon(obj: dict) -> tuple[Any, bool]:
    """Poligonni tekshiradi va kerak bo'lsa tuzatadi (make_valid). (geometriya, tuzatildimi) qaytaradi."""
    geom = to_shape(obj)
    _check_lonlat(geom)
    fixed = False
    if not geom.is_valid:
        geom = make_valid(geom)
        fixed = True
    if isinstance(geom, GeometryCollection) and not isinstance(geom, (Polygon, MultiPolygon)):
        polys = [g for g in geom.geoms if isinstance(g, (Polygon, MultiPolygon))]
        geom = unary_union(polys) if polys else Polygon()
        fixed = True
    if not isinstance(geom, (Polygon, MultiPolygon)) or geom.is_empty:
        raise ToolError("AOI poligon (Polygon yoki MultiPolygon) bo'lishi kerak va bo'sh bo'lmasligi kerak.")
    return geom, fixed


def geodesic_area_perimeter(geom) -> tuple[float, float]:
    """(maydon m², perimetr m) — WGS84 ellipsoidi bo'yicha geodezik."""
    area, perim = GEOD.geometry_area_perimeter(geom)
    return abs(area), perim


def utm_epsg(lon: float, lat: float) -> int:
    zone = int((lon + 180) // 6) + 1
    zone = min(max(zone, 1), 60)
    return (32600 if lat >= 0 else 32700) + zone


def processing_limits() -> tuple[float, float]:
    """(asl piksel o'lchamidagi chegara km², kattalashtirilgan piksel bilan maksimal chegara km²)."""
    from ..config import get_settings
    s = get_settings()
    return s.max_aoi_km2, max(s.max_aoi_km2, s.large_aoi_km2)


def describe(obj: dict, max_km2: float, large_km2: float | None = None) -> dict:
    geom, fixed = clean_polygon(obj)
    area_m2, perim_m = geodesic_area_perimeter(geom)
    c = geom.centroid
    area_km2 = area_m2 / 1e6
    hard = max(max_km2, large_km2 or max_km2)
    ok = area_km2 <= hard
    full_res = area_km2 <= max_km2
    if not ok:
        msg = (f"AOI maydoni {area_km2:,.1f} km² — qayta ishlash uchun ruxsat etilgan maksimal "
               f"{hard:,.0f} km² dan katta. Hududni kichraytiring yoki bo'laklarga bo'ling.")
    elif not full_res:
        msg = (f"AOI maydoni {area_km2:,.1f} km² ({max_km2:,.0f} km² dan katta): ma'lumot sensorning asl piksel "
               f"o'lchamida emas, avtomatik kattalashtirilgan pikselda (COG overview) o'qiladi.")
    else:
        msg = None
    if fixed and ok:
        msg = ((msg + " ") if msg else "") + ("Geometriya noto'g'ri edi (masalan, o'z-o'zini kesib o'tgan) va "
                                              "avtomatik tuzatildi (make_valid).")
    return {"area_km2": area_km2, "perimeter_km": perim_m / 1000.0, "bbox": list(geom.bounds),
            "centroid": [c.x, c.y], "utm_crs": f"EPSG:{utm_epsg(c.x, c.y)}", "valid": not fixed, "fixed": fixed,
            "processable": ok, "full_resolution": full_res, "max_aoi_km2": max_km2, "large_aoi_km2": hard,
            "message": msg, "geometry": mapping(geom)}


def aoi_for_processing(obj: Any, label: str, max_km2: float | None = None) -> dict:
    """Tool'ga beriladigan AOI: tozalangan GeoJSON geometriya. Juda katta bo'lsa rad etiladi.

    max_km2 berilmasa — sozlamalardagi katta AOI chegarasi (RSLAB_LARGE_AOI_KM2)."""
    if not isinstance(obj, dict):
        raise ToolError(f"'{label}' GeoJSON geometriya bo'lishi kerak.")
    if max_km2 is None:
        full, large = processing_limits()
        info = describe(obj, full, large)
    else:
        info = describe(obj, max_km2)
    if not info["processable"]:
        raise ToolError(info["message"])
    return info["geometry"]
