"""admin_boundary jadvalidan o'qish (API uchun)."""
from __future__ import annotations

from ..db import q

NOT_LOADED = ("Ma'muriy chegaralar yuklanmagan. Odatda server ishga tushganda repodagi to'plam avtomatik yuklanadi "
              "(RSLAB_AUTOLOAD_BOUNDARIES=true). Qo'lda: `cd backend && python scripts/load_boundaries.py`.")


class NotLoaded(Exception):
    pass


def loaded_count() -> int:
    return int(q("SELECT count(*) FROM admin_boundary").scalar() or 0)


def _summary(r) -> dict:
    return {"id": r["id"], "name": r["name"], "name_en": r.get("name_en"), "name_ru": r.get("name_ru"),
            "country": r["country"],
            "level": r["level"], "parent_id": r["parent_id"], "bbox": r["bbox"], "source": r["source"],
            "license": r.get("license")}


_COLS = """id, name, name_en, name_ru, country, level, parent_id, source, license,
           json_build_array(ST_XMin(geom), ST_YMin(geom), ST_XMax(geom), ST_YMax(geom)) AS bbox"""


def list_boundaries(country: str | None, level: int | None, parent: str | None, bbox: list[float] | None,
                    limit: int) -> list[dict]:
    if loaded_count() == 0:
        raise NotLoaded(NOT_LOADED)
    where, params = [], {"lim": limit}
    if country:
        where.append("country = :c")
        params["c"] = country.upper()
    if level is not None:
        where.append("level = :lv")
        params["lv"] = level
    if parent:
        where.append("parent_id = :par")
        params["par"] = parent
    if bbox:
        where.append("geom && ST_MakeEnvelope(:x0, :y0, :x1, :y1, 4326)")
        params.update(x0=bbox[0], y0=bbox[1], x1=bbox[2], y1=bbox[3])
    w = ("WHERE " + " AND ".join(where)) if where else ""
    rows = q(f"SELECT {_COLS} FROM admin_boundary {w} ORDER BY level, name LIMIT :lim", **params).mappings().all()
    return [_summary(r) for r in rows]


def search(text_q: str, country: str | None, limit: int) -> list[dict]:
    if loaded_count() == 0:
        raise NotLoaded(NOT_LOADED)
    params = {"q": f"%{_esc(text_q.strip().lower())}%", "pre": f"{_esc(text_q.strip().lower())}%", "lim": limit}
    w = ""
    if country:
        w = "AND country = :c"
        params["c"] = country.upper()
    rows = q(f"""SELECT {_COLS} FROM admin_boundary
                 WHERE (lower(name) LIKE :q OR lower(coalesce(name_en, '')) LIKE :q
                        OR lower(coalesce(name_ru, '')) LIKE :q) {w}
                 ORDER BY (lower(name) LIKE :pre) DESC, level, name LIMIT :lim""", **params).mappings().all()
    return [_summary(r) for r in rows]


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def get(boundary_id: str, simplify: float | None) -> dict | None:
    if loaded_count() == 0:
        raise NotLoaded(NOT_LOADED)
    tol = float(simplify or 0)
    r = q(f"""SELECT {_COLS}, source_url,
                  ST_AsGeoJSON(CASE WHEN :tol > 0 THEN ST_Multi(ST_SimplifyPreserveTopology(geom, :tol)) ELSE geom END, 6)::json
                    AS geometry,
                  ST_Area(geom::geography) / 1e6 AS area_km2
              FROM admin_boundary WHERE id = :id""", id=boundary_id, tol=tol).mappings().first()
    if not r:
        return None
    props = _summary(r)
    props["area_km2"] = r["area_km2"]
    props["source_url"] = r["source_url"]
    props["simplify"] = tol or None
    return {"type": "Feature", "id": r["id"], "properties": props, "geometry": r["geometry"]}
