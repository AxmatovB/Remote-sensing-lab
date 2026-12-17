"""O'quv namunalari (training samples): foydalanuvchi xaritada chizadigan, sinf bilan belgilangan poligon/nuqtalar.

Nazoratli klassifikatsiya (classify.random_forest, classify.svm) `training` vektor kirishida har obyektda
`class_code` (butun son 1..255) va `class_name` atributlarini kutadi. Bu modul:
  * to'plam (`training_set`) va uning sinflar ro'yxatini boshqaradi (nom/rang tahrirlanadi),
  * namunalarni PostGIS `training_sample` jadvalida saqlaydi (EPSG:4326, shapely `make_valid` bilan tekshirilgan),
  * sinflar bo'yicha xulosa va ogohlantirishlar beradi (poligonlar soni, maydon, ustma-ust tushish),
  * to'plamni oddiy vektor dataset (GeoJSON) sifatida eksport qiladi — u to'g'ridan-to'g'ri RF/SVM'ga beriladi,
  * mavjud vektor datasetdan (masalan classify.sample_reference natijasi) namunalarni import qiladi.

Maydon geodezik: PostGIS `ST_Area(geom::geography)` (WGS84 sferoidi bo'yicha). Faqat parametrlangan SQL.
Ilmiy izoh (ogohlantirishlar uchun): poligon bo'yicha train/test bo'linishi fazoviy avtokorrelyatsiya
ta'sirini kamaytiradi — Karasiak N. et al., 2022, Machine Learning 111, 2715–2740.
"""
from __future__ import annotations

import json
import math
import re
import uuid
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Response
from shapely import make_valid
from shapely.geometry import GeometryCollection, MultiPoint, MultiPolygon, Polygon, mapping, shape
from shapely.ops import unary_union
from sqlalchemy import text

from ..config import get_settings
from ..db import engine, jdump, json_safe, q
from ..jobs import geo
from ..jobs.store import abs_path, dataset_out, get_dataset_row, insert_dataset, is_uuid, storage_dir
from .common import not_found, optional_uuid, page

router = APIRouter(tags=["training"])

# Standart sinflar (foydalanuvchi nomini/rangini o'zgartirishi mumkin). Kodlar classify.sample_reference
# (ESA WorldCover asosidagi 5 sinf: 1 Water, 2 Vegetation, 3 Urban Area, 4 Bare Soil, 5 Agriculture) bilan mos.
DEFAULT_CLASSES = [
    {"code": 1, "name": "Suv", "color": "#2b6cb0"},
    {"code": 2, "name": "O'simlik", "color": "#2f855a"},
    {"code": 3, "name": "Shahar hududi", "color": "#c53030"},
    {"code": 4, "name": "Ochiq tuproq", "color": "#b7791f"},
    {"code": 5, "name": "Qishloq xo'jaligi", "color": "#d69e2e"},
]
# Import paytida yangi sinflar uchun ranglar (bir-biridan yaxshi ajraladigan to'plam)
EXTRA_COLORS = ["#6b46c1", "#319795", "#d53f8c", "#718096", "#2c5282", "#9c4221", "#276749", "#b83280",
                "#4a5568", "#00a3c4"]
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_CLASSES = 50
MAX_SAMPLES_PER_SET = 20_000
MAX_VERTICES = 10_000
DEFAULT_TEST_SIZE = 0.3          # classify.random_forest / svm standart test ulushi
PIXEL_HA = 0.01                   # Sentinel-2 10 m piksel = 100 m² = 0.01 ga

SET_COLS = """s.id::text AS id, s.project_id::text AS project_id, s.name, s.classes, s.created_at, s.updated_at,
    s.export_dataset_id::text AS export_dataset_id, s.exported_at,
    (SELECT count(*) FROM training_sample t WHERE t.set_id = s.id) AS samples,
    (SELECT count(*) FROM training_sample t WHERE t.set_id = s.id AND ST_Dimension(t.geom) = 2) AS polygons,
    (SELECT count(*) FROM training_sample t WHERE t.set_id = s.id AND ST_Dimension(t.geom) = 0) AS points"""

SAMPLE_COLS = """id::text AS id, class_code, class_name, source, created_at, ST_AsGeoJSON(geom, 9) AS geometry,
    CASE WHEN ST_Dimension(geom) = 2 THEN ST_Area(geom::geography) / 1e4 END AS area_ha"""


# ------------------------------------------------------------------ yordamchilar
def _iso(v):
    return v.isoformat() if v is not None else None


def _set_out(r: dict) -> dict:
    stale = r["export_dataset_id"] is None or r["exported_at"] is None or r["updated_at"] > r["exported_at"]
    return {
        "id": r["id"], "project_id": r["project_id"], "name": r["name"], "classes": r["classes"] or [],
        "samples": int(r["samples"]), "polygons": int(r["polygons"]), "points": int(r["points"]),
        "export_dataset_id": r["export_dataset_id"], "exported_at": _iso(r["exported_at"]),
        "export_stale": bool(stale), "created_at": _iso(r["created_at"]), "updated_at": _iso(r["updated_at"]),
    }


def _set_row(set_id: str) -> dict:
    if not is_uuid(set_id):
        raise not_found("O'quv namunalari to'plami")
    row = q(f"SELECT {SET_COLS} FROM training_set s WHERE s.id = :id", id=set_id).mappings().first()
    if row is None:
        raise not_found("O'quv namunalari to'plami")
    return dict(row)


def _class_map(row: dict) -> dict[int, dict]:
    return {int(c["code"]): c for c in row["classes"] or []}


def _int_code(v: Any, where: str = "class_code") -> int:
    if isinstance(v, bool):
        raise HTTPException(422, f"{where} butun son bo'lishi kerak (1..255), berilgani: {v!r}")
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, str) and v.strip().lstrip("-").isdigit():
        v = int(v.strip())
    if not isinstance(v, int):
        raise HTTPException(422, f"{where} butun son bo'lishi kerak (1..255), berilgani: {v!r}")
    if not 1 <= v <= 255:
        raise HTTPException(422, f"{where} 1 dan 255 gacha bo'lishi kerak (0 — nodata uchun band), berilgani: {v}")
    return v


def validate_classes(classes: Any) -> list[dict]:
    """Sinflar ro'yxatini tekshiradi: kod 1..255 (takrorlanmaydi), nom 1..60 belgi (takrorlanmaydi), rang #rrggbb."""
    if not isinstance(classes, list) or not classes:
        raise HTTPException(422, "Sinflar ro'yxati bo'sh bo'lmasligi kerak.")
    if len(classes) > MAX_CLASSES:
        raise HTTPException(422, f"Sinflar soni ko'pi bilan {MAX_CLASSES} ta bo'lishi mumkin.")
    out, codes, names = [], set(), set()
    for i, c in enumerate(classes):
        if not isinstance(c, dict):
            raise HTTPException(422, f"{i + 1}-sinf obyekt bo'lishi kerak: {{code, name, color}}.")
        code = _int_code(c.get("code"), f"{i + 1}-sinf kodi")
        name = str(c.get("name") or "").strip()
        if not name or len(name) > 60:
            raise HTTPException(422, f"Sinf {code} nomi 1–60 belgidan iborat bo'lishi kerak.")
        color = str(c.get("color") or "").strip()
        if not HEX.match(color):
            raise HTTPException(422, f"'{name}' sinfi rangi #rrggbb ko'rinishida bo'lishi kerak, berilgani: {color!r}")
        if code in codes:
            raise HTTPException(422, f"Sinf kodi {code} takrorlangan — har sinf kodi noyob bo'lishi kerak.")
        if name.lower() in names:
            raise HTTPException(422, f"'{name}' nomli sinf takrorlangan — sinf nomlari noyob bo'lishi kerak.")
        codes.add(code)
        names.add(name.lower())
        out.append({"code": code, "name": name, "color": color.lower()})
    return sorted(out, key=lambda c: c["code"])


def _finite(geom) -> bool:
    try:
        x0, y0, x1, y1 = geom.bounds
    except (ValueError, TypeError):
        return False
    return all(math.isfinite(v) for v in (x0, y0, x1, y1))


def clean_sample_geometry(g: Any) -> tuple[Any, bool]:
    """GeoJSON geometriyani tekshiradi: Polygon/MultiPolygon yoki Point/MultiPoint, EPSG:4326 lon/lat oralig'ida.

    Noto'g'ri poligon (o'zini kesib o'tgan va h.k.) shapely `make_valid` bilan tuzatiladi va faqat
    poligonal qismi olinadi. (geometriya, tuzatildimi) qaytaradi; xato bo'lsa 422 (o'zbekcha).
    """
    if not isinstance(g, dict) or "type" not in g:
        raise HTTPException(422, "Namuna geometriyasi berilmagan: GeoJSON Polygon yoki Point kerak.")
    if g.get("type") not in ("Polygon", "MultiPolygon", "Point", "MultiPoint"):
        raise HTTPException(422, f"Namuna geometriyasi Polygon/MultiPolygon yoki Point/MultiPoint bo'lishi kerak, "
                                 f"berilgani: {str(g.get('type'))[:40]}")
    try:
        geom = shape(g)
    except Exception as e:  # noqa: BLE001 — shapely turli xatolar beradi
        raise HTTPException(422, f"Geometriya o'qilmadi (koordinatalar noto'g'ri): {e}") from e
    if geom.is_empty:
        raise HTTPException(422, "Geometriya bo'sh.")
    if not _finite(geom):
        raise HTTPException(422, "Geometriyada son bo'lmagan koordinatalar bor (NaN/Infinity).")
    x0, y0, x1, y1 = geom.bounds
    if x0 < -180 or x1 > 180 or y0 < -90 or y1 > 90:
        raise HTTPException(422, "Koordinatalar EPSG:4326 da bo'lishi kerak: uzunlik −180…180, kenglik −90…90 "
                                 "(GeoJSON tartibi: [lon, lat]).")
    fixed = False
    if isinstance(geom, (Polygon, MultiPolygon)):
        nverts = sum(len(p.exterior.coords) + sum(len(r.coords) for r in p.interiors)
                     for p in (geom.geoms if isinstance(geom, MultiPolygon) else [geom]))
        if nverts > MAX_VERTICES:
            raise HTTPException(422, f"Poligonda uchlar juda ko'p ({nverts}); ko'pi bilan {MAX_VERTICES}.")
        if not geom.is_valid:
            geom = make_valid(geom)
            fixed = True
            if isinstance(geom, GeometryCollection) and not isinstance(geom, (Polygon, MultiPolygon)):
                polys = [p for p in geom.geoms if isinstance(p, (Polygon, MultiPolygon))]
                geom = unary_union(polys) if polys else Polygon()
        if not isinstance(geom, (Polygon, MultiPolygon)) or geom.is_empty or geom.area <= 0:
            raise HTTPException(422, "Poligon yaroqsiz: tuzatilgandan keyin ham maydoni nolga teng "
                                     "(masalan, barcha uchlar bitta chiziqda yoki nuqtada).")
        area_km2, _ = geo.geodesic_area_perimeter(geom)
        area_km2 /= 1e6
        max_km2 = get_settings().max_aoi_km2
        if area_km2 > max_km2:
            raise HTTPException(422, f"Namuna poligoni juda katta ({area_km2:,.1f} km²; maksimal {max_km2:,.0f} km²). "
                                     f"O'quv namunasi bir jinsli kichik hudud bo'lishi kerak.")
    elif isinstance(geom, MultiPoint) and len(geom.geoms) > MAX_VERTICES:
        raise HTTPException(422, f"MultiPoint'da nuqtalar juda ko'p; ko'pi bilan {MAX_VERTICES}.")
    return geom, fixed


def _sample_feature(r: dict) -> dict:
    a = r["area_ha"]
    return {"type": "Feature", "id": r["id"], "geometry": json.loads(r["geometry"]),
            "properties": {"sample_id": r["id"], "class_code": int(r["class_code"]), "class_name": r["class_name"],
                           "area_ha": round(float(a), 6) if a is not None else None, "source": r["source"],
                           "created_at": _iso(r["created_at"])}}


def _samples(set_id: str) -> list[dict]:
    rows = q(f"SELECT {SAMPLE_COLS} FROM training_sample WHERE set_id = :s ORDER BY created_at, id", s=set_id).mappings()
    return [_sample_feature(dict(r)) for r in rows]


def _touch(conn, set_id: str) -> None:
    conn.execute(text("UPDATE training_set SET updated_at = clock_timestamp() WHERE id = :id"), {"id": set_id})


def _count_samples(conn, set_id: str) -> int:
    return int(conn.execute(text("SELECT count(*) FROM training_sample WHERE set_id = :s"), {"s": set_id}).scalar())


# ------------------------------------------------------------------ to'plamlar CRUD
@router.get("/training-sets")
def list_sets(project_id: str | None = None, limit: int = 50, offset: int = 0):
    lim, off = page(limit, offset)
    pid = optional_uuid(project_id, "Loyiha")
    w = "WHERE s.project_id = CAST(:p AS uuid)" if pid else ""
    total = q(f"SELECT count(*) FROM training_set s {w}", p=pid).scalar()
    rows = q(f"SELECT {SET_COLS} FROM training_set s {w} ORDER BY s.updated_at DESC LIMIT :l OFFSET :o",
             p=pid, l=lim, o=off).mappings()
    return {"items": [_set_out(dict(r)) for r in rows], "total": total, "limit": lim, "offset": off}


@router.post("/training-sets", status_code=201)
def create_set(body: dict = Body(default_factory=dict)):
    name = str(body.get("name") or "").strip() or "O'quv namunalari"
    if len(name) > 200:
        raise HTTPException(422, "To'plam nomi 200 belgidan oshmasligi kerak.")
    pid = optional_uuid(body.get("project_id"), "Loyiha")
    if pid and not q("SELECT 1 FROM project WHERE id = :id", id=pid).first():
        raise HTTPException(422, "Ko'rsatilgan loyiha topilmadi.")
    classes = validate_classes(body["classes"]) if body.get("classes") is not None else DEFAULT_CLASSES
    sid = str(uuid.uuid4())
    q("INSERT INTO training_set (id, project_id, name, classes) VALUES (:id, :p, :n, CAST(:c AS jsonb))",
      id=sid, p=pid, n=name, c=jdump(classes))
    return _set_out(_set_row(sid))


@router.get("/training-sets/{set_id}")
def get_set(set_id: str):
    return _set_out(_set_row(set_id))


@router.patch("/training-sets/{set_id}")
def patch_set(set_id: str, body: dict = Body(...)):
    row = _set_row(set_id)
    name = body.get("name")
    if name is not None:
        name = str(name).strip()
        if not name or len(name) > 200:
            raise HTTPException(422, "To'plam nomi 1–200 belgidan iborat bo'lishi kerak.")
    classes = None
    with engine().begin() as conn:
        if body.get("classes") is not None:
            classes = validate_classes(body["classes"])
            new_codes = {c["code"] for c in classes}
            used = conn.execute(text("SELECT class_code, count(*) FROM training_sample WHERE set_id = :s "
                                     "GROUP BY class_code"), {"s": set_id}).all()
            old = _class_map(row)
            gone = [(int(c), int(n)) for c, n in used if int(c) not in new_codes]
            if gone:
                desc = ", ".join(f"'{old.get(c, {}).get('name', c)}' (kod {c}) — {n} ta" for c, n in gone)
                raise HTTPException(422, f"Namunasi bor sinfni o'chirib bo'lmaydi: {desc}. Avval shu sinf "
                                         f"namunalarini o'chiring.")
            # nom o'zgargan sinflar: namunalardagi class_name ham yangilanadi
            for c in classes:
                conn.execute(text("UPDATE training_sample SET class_name = :n WHERE set_id = :s AND class_code = :c "
                                  "AND class_name <> :n"), {"n": c["name"], "s": set_id, "c": c["code"]})
        conn.execute(text("""UPDATE training_set SET name = COALESCE(:n, name),
                               classes = COALESCE(CAST(:c AS jsonb), classes), updated_at = clock_timestamp()
                             WHERE id = :id"""),
                     {"n": name, "c": jdump(classes) if classes is not None else None, "id": set_id})
    return _set_out(_set_row(set_id))


@router.delete("/training-sets/{set_id}", status_code=204)
def delete_set(set_id: str):
    _set_row(set_id)
    q("DELETE FROM training_set WHERE id = :id", id=set_id)    # namunalar ON DELETE CASCADE
    return Response(status_code=204)


# ------------------------------------------------------------------ namunalar
@router.get("/training-sets/{set_id}/samples")
def list_samples(set_id: str):
    _set_row(set_id)
    return {"type": "FeatureCollection", "features": _samples(set_id)}


@router.post("/training-sets/{set_id}/samples", status_code=201)
def add_sample(set_id: str, body: dict = Body(...)):
    """Body: GeoJSON Feature (properties.class_code) yoki {geometry, class_code}. Geometriya EPSG:4326."""
    row = _set_row(set_id)
    props = body.get("properties") if isinstance(body.get("properties"), dict) else {}
    raw_code = body.get("class_code", props.get("class_code"))
    if raw_code is None:
        raise HTTPException(422, "class_code berilmagan: namuna qaysi sinfga tegishli ekanini ko'rsating.")
    code = _int_code(raw_code)
    cmap = _class_map(row)
    if code not in cmap:
        have = ", ".join(f"{c} {v['name']}" for c, v in sorted(cmap.items()))
        raise HTTPException(422, f"Sinf kodi {code} bu to'plamda yo'q. Mavjud sinflar: {have}. "
                                 f"Yangi sinfni avval sinflar ro'yxatiga qo'shing.")
    gj = body.get("geometry") if body.get("type") in (None, "Feature") else body
    geom, fixed = clean_sample_geometry(gj)
    with engine().begin() as conn:
        n = _count_samples(conn, set_id)
        if n >= MAX_SAMPLES_PER_SET:
            raise HTTPException(422, f"To'plamda namunalar soni chegarasiga yetildi ({MAX_SAMPLES_PER_SET}).")
        sid = conn.execute(text("""INSERT INTO training_sample (set_id, class_code, class_name, geom, source)
                                   VALUES (:s, :c, :n, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326), 'user')
                                   RETURNING id::text"""),
                           {"s": set_id, "c": code, "n": cmap[code]["name"], "g": json.dumps(mapping(geom))}).scalar()
        _touch(conn, set_id)
    r = q(f"SELECT {SAMPLE_COLS} FROM training_sample WHERE id = :id", id=sid).mappings().first()
    f = _sample_feature(dict(r))
    f["properties"]["fixed"] = fixed
    if fixed:
        f["properties"]["message"] = ("Geometriya noto'g'ri edi (masalan, o'zini kesib o'tgan) va avtomatik "
                                      "tuzatildi (make_valid).")
    return f


@router.delete("/training-sets/{set_id}/samples/{sample_id}", status_code=204)
def delete_sample(set_id: str, sample_id: str):
    _set_row(set_id)
    if not is_uuid(sample_id):
        raise not_found("Namuna")
    with engine().begin() as conn:
        res = conn.execute(text("DELETE FROM training_sample WHERE id = :id AND set_id = :s"),
                           {"id": sample_id, "s": set_id})
        if res.rowcount == 0:
            raise not_found("Namuna")
        _touch(conn, set_id)
    return Response(status_code=204)


def _feature_collection(set_id: str, classes: list[dict] | None = None) -> dict:
    """RF/SVM formatidagi FeatureCollection. `classes` berilsa har obyektga `class_color` (#rrggbb) qo'shiladi —
    klassifikatsiya natijasi to'plamdagi sinf ranglarini oladi (fayl yuklab olinib qayta yuklansa ham)."""
    colors = {int(c["code"]): c["color"] for c in classes or []}
    feats = []
    for f in _samples(set_id):
        p = f["properties"]
        props = {"class_code": p["class_code"], "class_name": p["class_name"],
                 "area_ha": p["area_ha"], "sample_id": p["sample_id"], "source": p["source"]}
        if int(p["class_code"]) in colors:
            props["class_color"] = colors[int(p["class_code"])]
        feats.append({"type": "Feature", "geometry": f["geometry"], "properties": props})
    return {"type": "FeatureCollection", "features": feats}


@router.get("/training-sets/{set_id}/geojson")
def set_geojson(set_id: str):
    row = _set_row(set_id)
    return _feature_collection(set_id, row["classes"] or [])


# ------------------------------------------------------------------ xulosa va ogohlantirishlar
def summarize(set_id: str, row: dict | None = None) -> dict:
    row = row or _set_row(set_id)
    stats = {int(r["class_code"]): dict(r) for r in q(
        """SELECT class_code, count(*) FILTER (WHERE ST_Dimension(geom) = 2) AS polygons,
                  count(*) FILTER (WHERE ST_Dimension(geom) = 0) AS points,
                  COALESCE(sum(ST_Area(geom::geography)) FILTER (WHERE ST_Dimension(geom) = 2), 0) / 1e4 AS area_ha,
                  count(*) FILTER (WHERE ST_Dimension(geom) = 2 AND ST_Area(geom::geography) < :px) AS tiny
           FROM training_sample WHERE set_id = :s GROUP BY class_code""", s=set_id, px=PIXEL_HA * 1e4).mappings()}
    classes = []
    for c in row["classes"] or []:
        s = stats.get(int(c["code"]), {})
        classes.append({"code": int(c["code"]), "name": c["name"], "color": c["color"],
                        "polygons": int(s.get("polygons") or 0), "points": int(s.get("points") or 0),
                        "samples": int((s.get("polygons") or 0) + (s.get("points") or 0)),
                        "area_ha": round(float(s.get("area_ha") or 0), 4), "tiny_polygons": int(s.get("tiny") or 0)})
    W: list[dict] = []

    def warn(level: str, code: str, msg: str, cls: int | None = None):
        W.append({"level": level, "code": code, "message": msg, "class_code": cls})

    with_samples = [c for c in classes if c["samples"] > 0]
    total = sum(c["samples"] for c in classes)
    if total == 0:
        warn("error", "empty", "Hali birorta namuna yo'q. Har sinf uchun hudud bo'ylab tarqalgan, bir jinsli joylarga "
                              "bir nechta poligon chizing (yoki nuqta qo'ying).")
    elif len(with_samples) < 2:
        warn("error", "few_classes", f"Random Forest/SVM uchun kamida ikki xil sinfda namuna bo'lishi kerak "
                                     f"(hozir: {len(with_samples)} ta sinf).")
    for c in classes:
        n = c["samples"]
        if n == 0:
            if total:
                warn("info", "class_empty", f"'{c['name']}' sinfida namuna yo'q — natija xaritasida bu sinf "
                                            f"bo'lmaydi.", c["code"])
        elif n == 1:
            warn("warning", "single_sample",
                 f"'{c['name']}' sinfida faqat 1 ta namuna obyekti (poligon yoki nuqta) bor — poligon bo'yicha "
                 f"train/test bo'linishi mumkin emas. Algoritm bu sinf uchun bitta poligon piksellarini tasodifiy "
                 f"train va test'ga bo'ladi. Qo'shni piksellar fazoviy avtokorrelyatsiya tufayli deyarli bir xil, "
                 f"shuning uchun test piksellar o'qitish piksellarining 'qo'shnisi' bo'lib qoladi va aniqlik "
                 f"(OA, Kappa) sun'iy ravishda yuqori chiqadi. Kamida 2 ta, yaxshisi 5+ ta, hudud bo'ylab "
                 f"tarqalgan alohida poligon chizing.", c["code"])
        elif n < 5:
            n_test = min(n - 1, max(1, int(round(n * DEFAULT_TEST_SIZE))))
            warn("info", "few_samples",
                 f"'{c['name']}': {n} ta namuna — standart test ulushi {DEFAULT_TEST_SIZE} da testga faqat "
                 f"{n_test} ta poligon ajratiladi, aniqlik bahosi beqaror bo'ladi. Har sinf uchun 5+ ta "
                 f"poligon tavsiya etiladi.", c["code"])
        if c["tiny_polygons"]:
            warn("info", "tiny_polygons",
                 f"'{c['name']}' sinfidagi {c['tiny_polygons']} ta poligon bitta Sentinel-2 pikselidan (10 m × 10 m "
                 f"= {PIXEL_HA} ga) kichik — rasterlashda u bitta (chegaradagi, aralash) pikselga aylanadi.", c["code"])
    areas = [c for c in classes if c["area_ha"] > 0]
    if len(areas) >= 2:
        big = max(areas, key=lambda c: c["area_ha"])
        small = min(areas, key=lambda c: c["area_ha"])
        if big["area_ha"] > 10 * small["area_ha"]:
            warn("warning", "imbalance",
                 f"Sinflar maydoni juda notekis: '{big['name']}' {big['area_ha']:.2f} ga, '{small['name']}' esa "
                 f"{small['area_ha']:.2f} ga (>10 marta farq). Kichik sinf kam o'rganiladi va kam aniqlanadi; "
                 f"unga ko'proq namuna qo'shing.")
    names = {int(c["code"]): c["name"] for c in classes}
    for r in q("""SELECT a.class_code AS ca, b.class_code AS cb, count(*) AS n
                  FROM training_sample a JOIN training_sample b
                    ON b.set_id = a.set_id AND a.id < b.id AND a.class_code <> b.class_code
                   AND ST_Intersects(a.geom, b.geom) AND NOT ST_Touches(a.geom, b.geom)
                  WHERE a.set_id = :s GROUP BY 1, 2 ORDER BY 3 DESC""", s=set_id).mappings():
        warn("warning", "overlap",
             f"'{names.get(int(r['ca']), r['ca'])}' va '{names.get(int(r['cb']), r['cb'])}' sinflari namunalari "
             f"{r['n']} joyda ustma-ust tushadi — bir piksel ikki sinfga tegishli bo'lib qoladi (rasterlashda "
             f"faqat bittasi hisobga olinadi). Ustma-ust namunalarni o'chiring yoki qayta chizing.")
    order = {"error": 0, "warning": 1, "info": 2}
    W.sort(key=lambda w: order[w["level"]])
    return {"set_id": set_id, "classes": classes,
            "totals": {"samples": total, "polygons": sum(c["polygons"] for c in classes),
                       "points": sum(c["points"] for c in classes),
                       "area_ha": round(sum(c["area_ha"] for c in classes), 4),
                       "classes_with_samples": len(with_samples)},
            "ready": not any(w["level"] == "error" for w in W), "warnings": W}


@router.get("/training-sets/{set_id}/summary")
def summary(set_id: str):
    return summarize(set_id)


# ------------------------------------------------------------------ eksport / import
@router.post("/training-sets/{set_id}/export")
def export_set(set_id: str, body: dict = Body(default_factory=dict)):
    """To'plamni vektor dataset (GeoJSON, EPSG:4326) sifatida saqlaydi — RF/SVM `training` kirishi uchun.

    To'plam oxirgi eksportdan keyin o'zgarmagan bo'lsa (va dataset hali bor bo'lsa) o'sha dataset qaytariladi
    (`reused: true`) — bir xil kirish bilan ishga tushirilgan vazifalar keshdan olinadi.
    """
    row = _set_row(set_id)
    if row["samples"] == 0:
        raise HTTPException(422, "To'plamda namuna yo'q — eksport qilish uchun avval namunalar chizing.")
    if not body.get("force") and not _set_out(row)["export_stale"]:
        old = get_dataset_row(row["export_dataset_id"])
        if old is not None:
            try:
                ok = abs_path(old["path"]).exists()
            except PermissionError:
                ok = False
            if ok:
                return {"dataset": dataset_out(old), "reused": True, "features": row["samples"]}
    fc = _feature_collection(set_id, row["classes"] or [])
    did = str(uuid.uuid4())
    outdir = storage_dir() / "training"
    outdir.mkdir(parents=True, exist_ok=True)
    path = outdir / f"{did}.geojson"
    path.write_text(json.dumps(fc), encoding="utf-8")
    b = q("SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e) FROM (SELECT ST_Extent(geom) AS e "
          "FROM training_sample WHERE set_id = :s) x", s=set_id).first()
    bounds = [float(v) for v in b]
    if bounds[0] == bounds[2] or bounds[1] == bounds[3]:          # bitta nuqta — kichik konvert
        bounds = [bounds[0] - 1e-5, bounds[1] - 1e-5, bounds[2] + 1e-5, bounds[3] + 1e-5]
    classes = row["classes"] or []
    used = sorted({f["properties"]["class_code"] for f in fc["features"]})
    name = str(body.get("name") or "").strip()[:200] or f"{row['name']} (o'quv namunalari)"
    prov = {"real": False, "demo": False, "source": "user_training", "training_set_id": set_id,
            "training_set_name": row["name"], "exported_at_samples": row["samples"],
            "note": "Foydalanuvchi xaritada qo'lda belgilagan o'quv namunalari (reference/ground truth emas, "
                    "vizual talqin). Sun'iy yo'ldosh ma'lumotidan hisoblanmagan; sifati chizgan odamning "
                    "talqiniga bog'liq."}
    rec = {"id": did, "kind": "vector", "format": "GeoJSON", "path": str(path), "crs": "EPSG:4326", "bands": [],
           "name": name, "bounds_lonlat": bounds,
           "stats": {"features": len(fc["features"]), "polygons": row["polygons"], "points": row["points"],
                     "geometry_types": sorted({f["geometry"]["type"] for f in fc["features"]}),
                     "class_codes": used},
           "style": {"type": "vector", "by": "class_code", "fill": "#3b82f6", "stroke": "#1d4ed8",
                     "classes": [{"value": int(c["code"]), "label": c["name"], "color": c["color"]} for c in classes]},
           "provenance": prov}
    try:
        insert_dataset(json_safe(rec), job_id=None, project_id=row["project_id"])
    except Exception:
        path.unlink(missing_ok=True)
        raise
    # exported_at = updated_at: keyingi o'zgarish updated_at'ni oshiradi va eksport "eskirgan" bo'ladi
    q("UPDATE training_set SET export_dataset_id = :d, exported_at = updated_at WHERE id = :id", d=did, id=set_id)
    return {"dataset": dataset_out(get_dataset_row(did)), "reused": False, "features": len(fc["features"])}


@router.post("/training-sets/{set_id}/import")
def import_dataset(set_id: str, body: dict = Body(...)):
    """Mavjud vektor datasetdan (masalan classify.sample_reference natijasi) namunalarni qo'shadi.

    Body: {dataset_id, class_field="class_code", name_field="class_name", replace=false}.
    To'plamda yo'q sinf kodlari sinflar ro'yxatiga qo'shiladi (nomi name_field'dan yoki "Sinf N").
    Mavjud sinf nomi o'zgartirilmaydi. Poligon/nuqta bo'lmagan yoki yaroqsiz obyektlar o'tkazib yuboriladi.
    """
    row = _set_row(set_id)
    did = body.get("dataset_id")
    ds = get_dataset_row(did) if is_uuid(did) else None
    if ds is None:
        raise HTTPException(422, "Import uchun vektor dataset topilmadi (dataset_id noto'g'ri yoki o'chirilgan).")
    if ds["kind"] != "vector":
        raise HTTPException(422, f"'{ds['name']}' — raster dataset. Import faqat vektor (GeoJSON) datasetdan.")
    cf = str(body.get("class_field") or "class_code")
    nf = str(body.get("name_field") or "class_name")
    try:
        fc = json.loads(abs_path(ds["path"]).read_text(encoding="utf-8"))
    except (OSError, PermissionError, ValueError) as e:
        raise HTTPException(422, f"'{ds['name']}' dataset fayli o'qilmadi: {e}") from e
    feats = fc.get("features") if isinstance(fc, dict) else None
    if not isinstance(feats, list) or not feats:
        raise HTTPException(422, f"'{ds['name']}' datasetida obyektlar yo'q.")
    if len(feats) > MAX_SAMPLES_PER_SET:
        raise HTTPException(422, f"Obyektlar juda ko'p ({len(feats)}); ko'pi bilan {MAX_SAMPLES_PER_SET}.")
    cmap = _class_map(row)
    classes = list(row["classes"] or [])
    used_colors = {c["color"] for c in classes}
    added: list[dict] = []
    rows, skipped = [], {"no_class": 0, "bad_class": 0, "geometry": 0}
    for f in feats:
        props = (f or {}).get("properties") or {}
        if cf not in props or props[cf] is None:
            skipped["no_class"] += 1
            continue
        try:
            code = _int_code(props[cf])
        except HTTPException:
            skipped["bad_class"] += 1
            continue
        try:
            geom, _ = clean_sample_geometry((f or {}).get("geometry"))
        except HTTPException:
            skipped["geometry"] += 1
            continue
        if code not in cmap:
            nm = str(props.get(nf) or "").strip()[:60] or f"Sinf {code}"
            if nm.lower() in {c["name"].lower() for c in classes}:
                nm = f"{nm} ({code})"[:60]
            color = next((c for c in EXTRA_COLORS if c not in used_colors), "#718096")
            used_colors.add(color)
            cmap[code] = {"code": code, "name": nm, "color": color}
            classes.append(cmap[code])
            added.append(cmap[code])
        rows.append({"s": set_id, "c": code, "n": cmap[code]["name"], "g": json.dumps(mapping(geom)),
                     "src": f"dataset:{ds['id']}"})
    if not rows:
        raise HTTPException(422, f"'{ds['name']}' datasetidan birorta ham namuna olinmadi: '{cf}' atributli "
                                 f"poligon/nuqta obyektlari kerak (o'tkazib yuborildi: {skipped}).")
    classes = validate_classes(classes)
    with engine().begin() as conn:
        if body.get("replace"):
            conn.execute(text("DELETE FROM training_sample WHERE set_id = :s"), {"s": set_id})
        if _count_samples(conn, set_id) + len(rows) > MAX_SAMPLES_PER_SET:
            raise HTTPException(422, f"Import qilinganda namunalar soni {MAX_SAMPLES_PER_SET} dan oshadi.")
        conn.execute(text("""INSERT INTO training_sample (set_id, class_code, class_name, geom, source)
                             VALUES (:s, :c, :n, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326), :src)"""), rows)
        conn.execute(text("UPDATE training_set SET classes = CAST(:c AS jsonb), updated_at = clock_timestamp() "
                          "WHERE id = :id"), {"c": jdump(classes), "id": set_id})
    return {"imported": len(rows), "skipped": skipped, "added_classes": added, "set": _set_out(_set_row(set_id))}
