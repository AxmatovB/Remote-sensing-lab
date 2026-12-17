"""Real ma'muriy chegaralarni yuklash (admin_boundary jadvaliga).

Manbalar:
- geoBoundaries gbOpen (Uzbekiston ADM0/ADM1/ADM2): API `https://www.geoboundaries.org/api/current/gbOpen/UZB/ADM1/`
  JSON qaytaradi; undagi `gjDownloadURL` / `simplifiedGeometryGeoJSON` — GitHub'dagi GeoJSON fayllar.
  Litsenziya: CC BY 4.0. Iqtibos: Runfola D. et al. (2020) geoBoundaries: A global database of political
  administrative boundaries. PLoS ONE 15(4): e0231866. https://doi.org/10.1371/journal.pone.0231866
- Dunyo davlatlari (ADM0): Natural Earth 1:50m Admin 0 Countries (public domain, https://www.naturalearthdata.com)
  yoki geoBoundaries CGAZ ADM0 (CC BY 4.0).

Tarmoq qoidasi: har bir host bir marta sinanadi; proksi/tarmoq hostni rad etsa, shu hostdagi qolgan
yuklamalar o'tkazib yuboriladi va boshqa (zaxira) hostlar avtomatik sinab ko'rilmaydi.
Internet bo'lmasa — fayllarni qo'lda yuklab `--from-dir` bilan yuklang.
"""
from __future__ import annotations

import json
import logging
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import httpx
from sqlalchemy import text

from ..db import engine

log = logging.getLogger(__name__)

GB_API = "https://www.geoboundaries.org/api/current/gbOpen/{iso}/ADM{level}/"
NE_ADM0_URL = "https://naciscdn.org/naturalearth/50m/cultural/ne_50m_admin_0_countries.zip"
CGAZ_ADM0_URL = "https://github.com/wmgeolab/geoBoundaries/raw/main/releaseData/CGAZ/geoBoundariesCGAZ_ADM0.geojson"

GB_LICENSE = ("CC BY 4.0 — geoBoundaries (William & Mary geoLab). Iqtibos: Runfola D. et al. (2020) geoBoundaries: "
              "A global database of political administrative boundaries. PLoS ONE 15(4): e0231866.")
NE_LICENSE = "Public domain — Natural Earth (naturalearthdata.com)"


BUNDLE_PATH = Path(__file__).resolve().parents[2] / "data" / "boundaries" / "central_asia_overture.geojson.gz"
OVERTURE_SOURCE = "Overture Maps divisions"
OVT_LICENSE_NOTE = ("© OpenStreetMap contributors (ODbL 1.0) via Overture Maps Foundation divisions theme. "
                    "https://www.openstreetmap.org/copyright · https://docs.overturemaps.org/attribution/")


class HostRefused(Exception):
    pass


@dataclass
class Fetcher:
    timeout: float = 120.0
    refused: dict[str, str] = field(default_factory=dict)
    tried: dict[str, str] = field(default_factory=dict)

    def _client(self) -> httpx.Client:
        # Proksi va CA sozlamalari muhit o'zgaruvchilaridan (HTTPS_PROXY, SSL_CERT_FILE) olinadi
        return httpx.Client(timeout=self.timeout, follow_redirects=True, trust_env=True,
                            headers={"User-Agent": "RemoteSensingLab/1.0 (boundary loader)"})

    def get(self, url: str) -> bytes:
        host = urlparse(url).hostname or ""
        if host in self.refused:
            raise HostRefused(f"{host} avvalroq rad etilgan ({self.refused[host]}) — qayta urinilmaydi")
        try:
            with self._client() as c:
                r = c.get(url)
        except httpx.ProxyError as e:
            self.refused[host] = f"proksi rad etdi: {e}"
            raise HostRefused(self.refused[host]) from e
        except httpx.HTTPError as e:
            self.refused[host] = f"{type(e).__name__}: {e}"
            raise HostRefused(self.refused[host]) from e
        final_host = r.url.host
        if r.status_code in (403, 407) or r.status_code >= 500:
            self.refused[final_host] = f"HTTP {r.status_code}"
            if final_host != host:
                self.refused.setdefault(host, f"yo'naltirilgan host {final_host} rad etdi")
            raise HostRefused(f"{final_host}: HTTP {r.status_code}")
        if r.status_code != 200:
            raise HostRefused(f"{final_host}: HTTP {r.status_code} ({url})")
        self.tried[host] = "ok"
        if final_host != host:
            self.tried[final_host] = "ok"
        return r.content


# ------------------------------------------------------------------ yozish
def store_features(features: list[dict], *, country_of, level: int | None, id_of, name_of, name_en_of, source: str,
                   license_: str, source_url: str | None, replace_where: dict, name_ru_of=None, name_local_of=None,
                   level_of=None) -> int:
    """Obyektlarni admin_boundary ga yozadi (oldingi shu daraja/manba yozuvlari almashtiriladi)."""
    n = 0
    with engine().begin() as conn:
        if replace_where.get("all_from_source_prefix"):
            conn.execute(text("DELETE FROM admin_boundary WHERE source LIKE :p"),
                         {"p": replace_where["all_from_source_prefix"] + "%"})
        elif replace_where.get("country"):
            conn.execute(text("DELETE FROM admin_boundary WHERE country = :c AND level = :l"),
                         {"c": replace_where["country"], "l": level})
        else:
            conn.execute(text("DELETE FROM admin_boundary WHERE level = :l AND source = :s"),
                         {"l": level, "s": source})
        for f in features:
            g = f.get("geometry")
            if not g:
                continue
            props = f.get("properties") or {}
            fid = str(id_of(props))
            if not fid:
                continue
            conn.execute(text("""
                INSERT INTO admin_boundary (id, country, level, name, name_en, name_ru, name_local, parent_id, source, license,
                                            source_url, geom)
                VALUES (:id, :country, :level, :name, :name_en, :name_ru, :name_local, NULL, :source, :license, :url,
                        ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326)), 3)))
                ON CONFLICT (id) DO UPDATE SET country = EXCLUDED.country, level = EXCLUDED.level,
                    name = EXCLUDED.name, name_en = EXCLUDED.name_en, name_ru = EXCLUDED.name_ru,
                    name_local = EXCLUDED.name_local, source = EXCLUDED.source,
                    license = EXCLUDED.license, source_url = EXCLUDED.source_url, geom = EXCLUDED.geom,
                    loaded_at = now()"""),
                         {"id": fid, "country": str(country_of(props)).upper(),
                          "level": int(level_of(props)) if level_of else level,
                          "name": str(name_of(props) or fid), "name_en": name_en_of(props),
                          "name_ru": name_ru_of(props) if name_ru_of else None,
                          "name_local": name_local_of(props) if name_local_of else None, "source": source,
                          "license": license_(props) if callable(license_) else license_, "url": source_url,
                          "g": json.dumps(g)})
            n += 1
    return n


def set_parents(country: str) -> None:
    """ADMn -> ADM(n-1) ota-hududni eng katta kesishma maydoni bo'yicha belgilaydi."""
    with engine().begin() as conn:
        for lvl in (1, 2, 3):
            conn.execute(text("""
                UPDATE admin_boundary c SET parent_id = (
                    SELECT p.id FROM admin_boundary p
                    WHERE p.country = c.country AND p.level = c.level - 1 AND p.geom && c.geom
                    ORDER BY ST_Area(ST_Intersection(ST_MakeValid(p.geom), ST_MakeValid(c.geom))) DESC
                    LIMIT 1)
                WHERE c.country = :c AND c.level = :l"""), {"c": country.upper(), "l": lvl})


# ------------------------------------------------------------------ manbalar
def _gb_store(fc: dict, iso: str, level: int, meta: dict, url: str | None) -> int:
    year = meta.get("boundaryYearRepresented") or ""
    src = f"geoBoundaries gbOpen {iso} ADM{level}" + (f" ({year})" if year else "")
    if meta.get("boundarySource"):
        src += f"; asl manba: {meta['boundarySource']}"
    lic = GB_LICENSE
    if meta.get("boundaryLicense"):
        lic += f" Asl ma'lumot litsenziyasi: {meta['boundaryLicense']}."
    return store_features(
        fc.get("features") or [], country_of=lambda p: iso, level=level,
        id_of=lambda p: p.get("shapeID") or f"{iso}-ADM{level}-{p.get('shapeName')}",
        name_of=lambda p: p.get("shapeName"), name_en_of=lambda p: p.get("shapeName"),
        source=src, license_=lic, source_url=url, replace_where={"country": iso})


def load_geoboundaries(fetcher: Fetcher, iso: str, level: int, simplified: bool = True) -> int:
    api = GB_API.format(iso=iso.upper(), level=level)
    meta = json.loads(fetcher.get(api))
    if isinstance(meta, list):
        meta = meta[0]
    url = meta.get("simplifiedGeometryGeoJSON") if simplified else None
    url = url or meta.get("gjDownloadURL")
    if not url:
        raise HostRefused(f"geoBoundaries API javobida GeoJSON havolasi yo'q ({api})")
    fc = json.loads(fetcher.get(url))
    return _gb_store(fc, iso.upper(), level, meta, url)


def load_world_adm0(fetcher: Fetcher, source: str = "naturalearth") -> int:
    if source == "cgaz":
        fc = json.loads(fetcher.get(CGAZ_ADM0_URL))
        return _store_cgaz(fc, CGAZ_ADM0_URL)
    data = fetcher.get(NE_ADM0_URL)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "ne_50m_admin_0_countries.zip"
        p.write_bytes(data)
        return _store_naturalearth_file(p, NE_ADM0_URL)


def _store_cgaz(fc: dict, url: str | None) -> int:
    return store_features(
        fc.get("features") or [], country_of=lambda p: p.get("shapeGroup") or "WLD", level=0,
        id_of=lambda p: f"CGAZ-{p.get('shapeGroup')}-{p.get('shapeID') or ''}".rstrip("-"),
        name_of=lambda p: p.get("shapeName"), name_en_of=lambda p: p.get("shapeName"),
        source="geoBoundaries CGAZ ADM0", license_=GB_LICENSE, source_url=url,
        replace_where={})


def _store_naturalearth_file(path: Path, url: str | None) -> int:
    import geopandas as gpd
    gdf = gpd.read_file(path, engine="pyogrio")
    if gdf.crs is not None and gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs(4326)
    fc = json.loads(gdf.to_json(drop_id=True))

    def iso(p):
        for k in ("ADM0_A3", "ISO_A3", "SOV_A3"):
            v = p.get(k)
            if v and v != "-99":
                return v
        return "UNK"
    return store_features(
        fc.get("features") or [], country_of=iso, level=0, id_of=lambda p: f"NE-{iso(p)}",
        name_of=lambda p: p.get("NAME") or p.get("ADMIN"), name_en_of=lambda p: p.get("NAME_EN") or p.get("NAME"),
        source="Natural Earth 1:50m Admin 0 Countries", license_=NE_LICENSE, source_url=url, replace_where={})


def load_from_dir(d: Path, iso: str = "UZB") -> dict[str, int]:
    """Qo'lda yuklab olingan fayllardan: geoBoundaries-UZB-ADM{n}[_simplified].geojson,
    ne_*_admin_0_countries.zip yoki geoBoundariesCGAZ_ADM0.geojson."""
    res: dict[str, int] = {}
    for lvl in (0, 1, 2, 3):
        for name in (f"geoBoundaries-{iso}-ADM{lvl}_simplified.geojson", f"geoBoundaries-{iso}-ADM{lvl}.geojson"):
            p = d / name
            if p.exists():
                meta_p = d / f"geoBoundaries-{iso}-ADM{lvl}-metaData.json"
                meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
                res[f"{iso} ADM{lvl}"] = _gb_store(json.loads(p.read_text(encoding="utf-8")), iso, lvl, meta,
                                                   f"file:{p.name}")
                break
    for p in sorted(d.glob("ne_*admin_0_countries*.zip")) + sorted(d.glob("ne_*admin_0_countries*.shp")):
        res["world ADM0 (Natural Earth)"] = _store_naturalearth_file(p, f"file:{p.name}")
        break
    cg = d / "geoBoundariesCGAZ_ADM0.geojson"
    if cg.exists() and "world ADM0 (Natural Earth)" not in res:
        res["world ADM0 (CGAZ)"] = _store_cgaz(json.loads(cg.read_text(encoding="utf-8")), f"file:{cg.name}")
    if res:
        set_parents(iso)
    return res


# ------------------------------------------------------------------ repoga qo'shilgan to'plam (Overture Maps)
def load_bundled(path: Path | None = None) -> dict[str, int]:
    """Repodagi `backend/data/boundaries/central_asia_overture.geojson.gz` ni yuklaydi (internet shart emas).

    Tarkibi: O'zbekiston ADM0 (davlat), ADM1 (14 ta viloyat/respublika/shahar), ADM2 (tuman va shaharlar) va
    qo'shni davlatlar ADM0 — Overture Maps divisions (OpenStreetMap asosida, ODbL 1.0). Qanday yasalgani:
    `scripts/build_boundaries_bundle.py`."""
    import gzip
    p = Path(path or BUNDLE_PATH)
    fc = json.loads(gzip.decompress(p.read_bytes()))
    feats = fc.get("features") or []
    release = fc.get("source", OVERTURE_SOURCE)
    n = store_features(
        feats, country_of=lambda pr: pr["country"], level=None, level_of=lambda pr: pr["level"],
        id_of=lambda pr: pr["id"], name_of=lambda pr: pr.get("name"), name_en_of=lambda pr: pr.get("name_en"),
        name_ru_of=lambda pr: pr.get("name_ru"), name_local_of=lambda pr: pr.get("name_local"),
        source=f"{OVERTURE_SOURCE} — {release}", source_url=fc.get("source_url"),
        license_=lambda pr: f"{pr.get('license') or 'ODbL-1.0'} — {OVT_LICENSE_NOTE}",
        replace_where={"all_from_source_prefix": OVERTURE_SOURCE})
    countries = sorted({f["properties"]["country"] for f in feats})
    for c in countries:
        set_parents(c)
    out: dict[str, int] = {}
    for f in feats:
        k = f"{f['properties']['country']} ADM{f['properties']['level']}"
        out[k] = out.get(k, 0) + 1
    log.info("Chegaralar to'plamdan yuklandi: %s ta obyekt (%s)", n, out)
    return out


def autoload_if_empty() -> int:
    """admin_boundary bo'sh bo'lsa, repodagi to'plamni yuklaydi. Yuklangan obyektlar sonini qaytaradi."""
    from ..db import q
    if int(q("SELECT count(*) FROM admin_boundary").scalar() or 0) > 0 or not BUNDLE_PATH.exists():
        return 0
    return sum(load_bundled().values())
