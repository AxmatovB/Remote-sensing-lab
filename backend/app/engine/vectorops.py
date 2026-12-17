"""Vektor amallari (EPSG:4326 GeoJSON): buffer, dissolve, geodezik maydon/perimetr, clip.

- Geodezik maydon va perimetr: pyproj.Geod (WGS84 ellipsoidi, Karney 2013 algoritmi —
  "Algorithms for geodesics", J. Geodesy 87). Bu proyeksiya xatosisiz "haqiqiy" maydon.
- Buffer: metrdagi masofa uchun har bir obyekt o'z markazidagi UTM zonasiga o'tkaziladi (shu zonada
  masshtab xatosi ≤0.1%), buferlanadi va EPSG:4326 ga qaytariladi.
"""
from __future__ import annotations

import numpy as np
import shapely
from pyproj import CRS, Geod, Transformer
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

GEOD = Geod(ellps="WGS84")
WGS84 = "EPSG:4326"


def features_of(obj) -> list[dict]:
    """FeatureCollection | Feature | geometry | [Feature] -> Feature ro'yxati (geometriyasiz obyektlar tashlanadi)."""
    if obj is None:
        return []
    if isinstance(obj, list):
        feats = obj
    elif obj.get("type") == "FeatureCollection":
        feats = obj.get("features") or []
    elif obj.get("type") == "Feature":
        feats = [obj]
    elif obj.get("type") in ("Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon",
                             "GeometryCollection"):
        feats = [{"type": "Feature", "geometry": obj, "properties": {}}]
    else:
        raise ValueError("GeoJSON tushunarsiz: FeatureCollection, Feature yoki geometriya kutilgan.")
    out = []
    for f in feats:
        if f.get("geometry"):
            out.append({"type": "Feature", "geometry": f["geometry"], "properties": dict(f.get("properties") or {})})
    return out


def fc(features: list[dict]) -> dict:
    return {"type": "FeatureCollection", "features": features}


def check_lonlat(features: list[dict]) -> None:
    for f in features:
        b = shape(f["geometry"]).bounds
        if b[0] < -180.0001 or b[2] > 180.0001 or b[1] < -90.0001 or b[3] > 90.0001:
            raise ValueError("Vektor koordinatalari EPSG:4326 (lon/lat, gradus) da bo'lishi kerak.")


def utm_crs_of(geom) -> str:
    c = geom.centroid if not geom.is_empty else None
    lon, lat = (c.x, c.y) if c is not None else (0.0, 0.0)
    zone = int((lon + 180) // 6) % 60 + 1
    return f"EPSG:{(32600 if lat >= 0 else 32700) + zone}"


def _tf(src: str, dst: str):
    t = Transformer.from_crs(CRS(src), CRS(dst), always_xy=True)

    def f(coords: np.ndarray) -> np.ndarray:
        x, y = t.transform(coords[:, 0], coords[:, 1])
        return np.column_stack([x, y])
    return f


def reproject_geom(geom, src: str, dst: str):
    return shapely.transform(geom, _tf(src, dst))


def geodesic_measures(geom) -> dict:
    """Geodezik maydon (m²), perimetr (m) yoki uzunlik (m)."""
    gt = geom.geom_type
    if gt in ("Polygon", "MultiPolygon"):
        area, perim = GEOD.geometry_area_perimeter(geom)
        return {"area_m2": abs(area), "perimeter_m": perim}
    if gt in ("LineString", "MultiLineString", "LinearRing"):
        return {"length_m": GEOD.geometry_length(geom)}
    if gt == "GeometryCollection":
        a = p = l = 0.0
        for g in geom.geoms:
            m = geodesic_measures(g)
            a += m.get("area_m2", 0)
            p += m.get("perimeter_m", 0)
            l += m.get("length_m", 0)
        return {"area_m2": a, "perimeter_m": p, "length_m": l}
    return {}


def add_area(features: list[dict], prefix: str = "") -> list[dict]:
    out = []
    for f in features:
        g = shape(f["geometry"])
        m = geodesic_measures(g)
        p = dict(f["properties"])
        if "area_m2" in m:
            p[prefix + "area_m2"] = round(m["area_m2"], 2)
            p[prefix + "area_ha"] = round(m["area_m2"] / 1e4, 4)
            p[prefix + "area_km2"] = round(m["area_m2"] / 1e6, 6)
            p[prefix + "perimeter_m"] = round(m["perimeter_m"], 2)
        if m.get("length_m"):
            p[prefix + "length_m"] = round(m["length_m"], 2)
        out.append({"type": "Feature", "geometry": f["geometry"], "properties": p})
    return out


def buffer_features(features: list[dict], distance_m: float, resolution: int = 16, dissolve: bool = False,
                    cap_style: str = "round") -> list[dict]:
    """Metrdagi bufer. Manfiy masofa poligonni ichkariga qisqartiradi (nuqta/chiziq uchun bo'sh natija)."""
    out = []
    for f in features:
        g = shape(f["geometry"])
        if g.is_empty:
            continue
        utm = utm_crs_of(g)
        gp = reproject_geom(g, WGS84, utm)
        b = gp.buffer(distance_m, quad_segs=resolution, cap_style=cap_style)
        if b.is_empty:
            continue
        bg = reproject_geom(b, utm, WGS84)
        p = dict(f["properties"])
        p["buffer_m"] = distance_m
        out.append({"type": "Feature", "geometry": mapping(bg), "properties": p})
    if dissolve and out:
        u = unary_union([shape(f["geometry"]) for f in out])
        out = [{"type": "Feature", "geometry": mapping(u), "properties": {"buffer_m": distance_m, "count": len(out)}}]
    return add_area(out)


def dissolve(features: list[dict], field: str | None = None) -> list[dict]:
    """Bir xil atribut qiymatiga ega obyektlarni bitta geometriyaga birlashtiradi (field bo'sh — hammasini)."""
    groups: dict = {}
    for f in features:
        key = f["properties"].get(field) if field else None
        if field and field not in f["properties"]:
            raise ValueError(f"'{field}' atributi barcha obyektlarda bo'lishi kerak.")
        groups.setdefault(key if not isinstance(key, (list, dict)) else str(key), []).append(f)
    out = []
    for key, lst in groups.items():
        u = unary_union([shape(f["geometry"]).buffer(0) if shape(f["geometry"]).geom_type in ("Polygon", "MultiPolygon")
                         else shape(f["geometry"]) for f in lst])
        props = {"count": len(lst)}
        if field:
            props[field] = key
        out.append({"type": "Feature", "geometry": mapping(u), "properties": props})
    return add_area(out)


def clip(features: list[dict], mask_features: list[dict]) -> tuple[list[dict], int]:
    """Obyektlarni maska poligon(lar)i bilan kesadi. Natija: (kesilgan obyektlar, tashlab yuborilganlar soni)."""
    polys = [shape(f["geometry"]) for f in mask_features
             if shape(f["geometry"]).geom_type in ("Polygon", "MultiPolygon")]
    if not polys:
        raise ValueError("Kesish uchun maskada kamida bitta poligon bo'lishi kerak.")
    m = unary_union([p.buffer(0) for p in polys])
    shapely.prepare(m)
    out, dropped = [], 0
    for f in features:
        g = shape(f["geometry"])
        if not g.is_valid:
            g = g.buffer(0) if g.geom_type in ("Polygon", "MultiPolygon") else g
        if not m.intersects(g):
            dropped += 1
            continue
        if m.contains(g):
            out.append({"type": "Feature", "geometry": f["geometry"], "properties": dict(f["properties"])})
            continue
        r = g.intersection(m)
        if r.is_empty:
            dropped += 1
            continue
        # turli o'lchamli qoldiqlarni (masalan poligon kesimidagi chiziq) tashlash
        if r.geom_type == "GeometryCollection":
            dim = shapely.get_dimensions(g)
            parts = [p for p in r.geoms if shapely.get_dimensions(p) == dim]
            if not parts:
                dropped += 1
                continue
            r = unary_union(parts)
        out.append({"type": "Feature", "geometry": mapping(r), "properties": dict(f["properties"])})
    return out, dropped
