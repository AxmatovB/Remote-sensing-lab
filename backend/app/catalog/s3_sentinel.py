"""Zaxira qidiruv: STAC API'siz, to'g'ridan-to'g'ri AWS `sentinel-cogs` bucket'idan (Sentinel-2 L2A COG).

Earth Search har bir sahna papkasiga STAC item JSON'ni ham yozadi, shuning uchun natija STAC qidiruv bilan
bir xil real metadata bo'ladi. Bucket tuzilmasi (AWS Open Data Registry, "Sentinel-2 Cloud-Optimized GeoTIFFs"):
    s3://sentinel-cogs/sentinel-s2-l2a-cogs/{utm_zone}/{lat_band}/{grid_sq}/{yyyy}/{m}/{ID}/{ID}.json
    ID = S2{A|B|C}_{tile}_{yyyymmdd}_{seq}_L2A
https://registry.opendata.aws/sentinel-2-l2a-cogs/

Ishlash tartibi:
1. AOI bilan kesishadigan Sentinel-2 MGRS kataklari aniq hisoblanadi: AOI (+12 km bufer) nuqtalar bilan
   qoplanadi, UTM zona va kenglik chegaralari bo'ylab ham nuqta olinadi (zona chegarasidagi "ingichka"
   kataklar tushib qolmasligi uchun), keyin har bir katakning haqiqiy izi (109.8 × 109.8 km, UL burchagi
   100 km katak burchagidan −20 m / +20 m siljigan — real COG'lardan tekshirilgan) AOI bilan kesishtiriladi.
2. Har bir katak va oy uchun bucket ro'yxati (ListObjectsV2, delimiter="/", continuation-token bilan) olinadi.
   Oylar eng yangisidan boshlab, kerakli `limit` to'lgunча ko'rib chiqiladi.
3. Sana oralig'idagi sahnalarning item JSON'i parallel o'qiladi, qayta ishlangan nusxalar (bir xil olingan
   vaqt, masalan `_0_` baseline 02.12 va `_2_` baseline 05.00) bittaga keltiriladi — eng yangi processing
   baseline (teng bo'lsa eng keyin yaratilgani) qoldiriladi. Bir kunning turli datastrip bo'laklari
   (olingan vaqti farq qiladi) alohida sahna bo'lib qoladi.
4. Bulutlilik (`eo:cloud_cover`, butun katak bo'yicha) va AOI qoplami (%) bo'yicha filtrlanadi.
"""
from __future__ import annotations

import logging
import math
import re
import time
import warnings
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import httpx
import mgrs
import numpy as np
from pyproj import Transformer
from shapely.geometry import Point, Polygon, box, shape

from ..config import get_settings
from .base import as_geometry, coverage_pct, normalize_item, parse_dt, s2_baseline

log = logging.getLogger(__name__)

PREFIX = "sentinel-s2-l2a-cogs"
PROVIDER = "s3-sentinel-cogs"
LABEL = "AWS sentinel-cogs (Earth Search STAC item'lari)"
NAME_RE = re.compile(r"(S2[ABCD])_(\d{1,2}[C-X][A-Z]{2})_(\d{8})_(\d+)_L2A")
_NS = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
TILE_SIZE_M = 109_800
MAX_TILES = 24
_mgrs = mgrs.MGRS()


# ------------------------------------------------------------------------------------------------
# MGRS kataklari
# ------------------------------------------------------------------------------------------------

def tile_epsg(tile: str) -> int:
    zone = int(tile[:-3])
    north = tile[-3] >= "N"
    return (32600 if north else 32700) + zone


def tile_footprint(tile: str) -> tuple[int, Polygon, Polygon]:
    """Sentinel-2 katagining izi: (EPSG, UTM poligon, lon/lat poligon)."""
    z = tile if len(tile) == 5 else tile.zfill(5)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        zone, hemi, e, n = _mgrs.MGRSToUTM(z + "0000000000")
    e, n = math.floor(e), math.floor(n)
    left, top = e - 20, n + 100_000 + 20
    utm = box(left, top - TILE_SIZE_M, left + TILE_SIZE_M, top)
    epsg = (32600 if hemi == "N" else 32700) + int(zone)
    tr = Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True)
    ring = []
    xs = np.linspace(utm.bounds[0], utm.bounds[2], 12)
    ys = np.linspace(utm.bounds[1], utm.bounds[3], 12)
    for x in xs:
        ring.append((x, ys[0]))
    for y in ys[1:]:
        ring.append((xs[-1], y))
    for x in xs[::-1][1:]:
        ring.append((x, ys[-1]))
    for y in ys[::-1][1:]:
        ring.append((xs[0], y))
    ll = Polygon([tr.transform(x, y) for x, y in ring])
    return epsg, utm, ll


def _sample_points(g, buffer_km: float = 12.0, max_points: int = 6000) -> list[tuple[float, float]]:
    minx, miny, maxx, maxy = g.bounds
    lat_c = max(abs(miny), abs(maxy))
    dlat = buffer_km / 111.0
    dlon = buffer_km / (111.0 * max(math.cos(math.radians(min(lat_c + dlat, 84))), 0.05))
    minx, maxx = max(minx - dlon, -180), min(maxx + dlon, 180)
    miny, maxy = max(miny - dlat, -80), min(maxy + dlat, 84)
    area = (maxx - minx) * (maxy - miny)
    step = min(0.2, max(0.02, math.sqrt(area / max_points)))
    xs = np.append(np.arange(minx, maxx, step), maxx)
    ys = np.append(np.arange(miny, maxy, step), maxy)
    pts = [(float(x), float(y)) for x in xs for y in ys]
    eps = 1e-6
    for k in range(int(minx // 6) - 1, int(maxx // 6) + 2):     # UTM zona chegaralari
        lon = -180 + 6 * k
        if minx < lon < maxx:
            pts += [(lon - eps, float(y)) for y in ys] + [(lon + eps, float(y)) for y in ys]
    for lat in range(-80, 85, 8):                                # MGRS kenglik zonalari chegaralari
        if miny < lat < maxy:
            pts += [(float(x), lat - eps) for x in xs] + [(float(x), lat + eps) for x in xs]
    return pts


def mgrs_tiles(aoi: dict, with_coverage: bool = False):
    """AOI bilan kesishadigan Sentinel-2 kataklari (masalan ['42TWL', '43TBF']).

    with_coverage=True bo'lsa [(tile, AOI ning necha % i shu katak ichida)] qaytaradi.
    """
    g = shape(as_geometry(aoi))
    cands = set()
    for x, y in _sample_points(g):
        if -80 <= y <= 84:
            try:
                cands.add(_mgrs.toMGRS(y, x, MGRSPrecision=0))
            except Exception:  # noqa: BLE001 — qutb hududlari (UPS) Sentinel-2 da yo'q
                continue
    out = []
    for t in sorted(cands):
        try:
            _, _, ll = tile_footprint(t)
        except Exception:  # noqa: BLE001
            continue
        if ll.intersects(g):
            cov = 100.0 if g.area == 0 else round(100 * ll.intersection(g).area / g.area, 1)
            out.append((t, cov))
    return out if with_coverage else [t for t, _ in out]


# ------------------------------------------------------------------------------------------------
# Bucket ro'yxati
# ------------------------------------------------------------------------------------------------

def _months(start: date, end: date):
    y, mth = start.year, start.month
    while (y, mth) <= (end.year, end.month):
        yield y, mth
        mth += 1
        if mth == 13:
            y, mth = y + 1, 1


def _get(client: httpx.Client, url: str, params: dict | None = None, tries: int = 3) -> httpx.Response:
    for i in range(tries):
        try:
            r = client.get(url, params=params)
            if r.status_code < 500:
                return r
        except (httpx.TimeoutException, httpx.TransportError):
            if i == tries - 1:
                raise
        time.sleep(0.5 * (i + 1))
    return r


def _list_prefixes(client: httpx.Client, prefix: str) -> list[str]:
    """ListObjectsV2 (delimiter='/'): papka nomlari, NextContinuationToken bo'yicha sahifalab."""
    s = get_settings()
    out, token = [], None
    for _ in range(100):
        params = {"list-type": "2", "prefix": prefix, "delimiter": "/", "max-keys": "1000"}
        if token:
            params["continuation-token"] = token
        r = _get(client, s.sentinel_cogs_bucket_url + "/", params)
        r.raise_for_status()
        root = ET.fromstring(r.text)
        out += [e.text for e in root.findall("s3:CommonPrefixes/s3:Prefix", _NS)]
        trunc = root.find("s3:IsTruncated", _NS)
        nxt = root.find("s3:NextContinuationToken", _NS)
        if nxt is None or (trunc is not None and trunc.text == "false"):
            break
        token = nxt.text
    return out


def _tile_path(tile: str) -> str:
    return f"{int(tile[:-3])}/{tile[-3]}/{tile[-2:]}"


def _parse(prefix: str):
    mm = NAME_RE.search(prefix)
    if not mm:
        return None
    d = mm[3]
    return {"prefix": prefix, "id": mm[0], "sat": mm[1], "tile": mm[2],
            "date": date(int(d[:4]), int(d[4:6]), int(d[6:])), "seq": int(mm[4])}


# ------------------------------------------------------------------------------------------------
# Qayta ishlangan nusxalarni birlashtirish
# ------------------------------------------------------------------------------------------------

def _version_rank(sc: dict) -> tuple:
    p = sc["properties"]
    try:
        bl = float(s2_baseline(p) or 0)
    except ValueError:
        bl = 0.0
    return (bl, p.get("created") or p.get("updated") or "", int(p.get("s2:sequence") or 0))


def _datatake(sc: dict) -> str:
    dt = sc["properties"].get("s2:datatake_id") or ""
    return re.sub(r"_N\d{2}\.\d{2}$", "", dt)


def dedupe(scenes: list[dict]) -> tuple[list[dict], dict[str, list[str]]]:
    """Bir xil olingan granulaning (sun'iy yo'ldosh, katak, datatake, olingan vaqt ±3 s) bir nechta qayta
    ishlangan nusxasidan eng yangisini qoldiradi. Qaytaradi: (sahnalar, {qoldirilgan_id: [tashlanganlar]})."""
    groups: list[list[dict]] = []
    for sc in scenes:
        mm = NAME_RE.search(sc["id"])
        key = (mm[1], mm[2], mm[3]) if mm else (sc["id"],)
        t = parse_dt(sc["datetime"]).timestamp() if sc.get("datetime") else 0
        for g in groups:
            h = g[0]
            hm = NAME_RE.search(h["id"])
            hkey = (hm[1], hm[2], hm[3]) if hm else (h["id"],)
            if hkey == key and _datatake(h) == _datatake(sc) and abs(parse_dt(h["datetime"]).timestamp() - t) < 3:
                g.append(sc)
                break
        else:
            groups.append([sc])
    out, dropped = [], {}
    for g in groups:
        best = max(g, key=_version_rank)
        others = [x["id"] for x in g if x is not best]
        if others:
            best["superseded_ids"] = others
            dropped[best["id"]] = others
        out.append(best)
    return out, dropped


# ------------------------------------------------------------------------------------------------
# Qidiruv
# ------------------------------------------------------------------------------------------------

def _client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(30, connect=15), follow_redirects=False,
                        limits=httpx.Limits(max_connections=32, max_keepalive_connections=32))


def search_with_notes(aoi: dict, start: str, end: str, max_cloud: float, limit: int = 50,
                      workers: int = 16) -> tuple[list[dict], list[str]]:
    s = get_settings()
    geom = as_geometry(aoi)
    d0, d1 = date.fromisoformat(start[:10]), date.fromisoformat(end[:10])
    if d1 < d0:
        raise ValueError("Boshlanish sanasi tugash sanasidan keyin bo'lmasligi kerak.")
    tiles = mgrs_tiles(geom, with_coverage=True)
    if not tiles:
        return [], ["AOI hech bir Sentinel-2 katagi bilan kesishmadi."]
    if len(tiles) > MAX_TILES:
        raise ValueError(f"AOI juda katta: {len(tiles)} ta Sentinel-2 katagi (ko'pi bilan {MAX_TILES}). "
                         f"Hududni kichraytiring.")
    notes = ["Sentinel-2 kataklari (MGRS): " + ", ".join(f"{t} (AOI ning {c}%)" for t, c in tiles)]
    months = list(_months(d0, d1))[::-1]
    t0 = time.perf_counter()
    found: dict[str, dict] = {}
    n_list = n_items = 0

    def fetch(info):
        p = info["prefix"]
        r = _get(c, f"{s.sentinel_cogs_bucket_url}/{p}{info['id']}.json")
        if r.status_code != 200:
            return None
        try:
            return normalize_item(r.json(), PROVIDER, provider_label=LABEL)
        except Exception as e:  # noqa: BLE001 — buzilgan item qidiruvni to'xtatmaydi
            log.warning("Item JSON o'qilmadi %s: %s", info["id"], e)
            return None

    accepted: list[dict] = []
    dropped: dict[str, list[str]] = {}
    with _client() as c, ThreadPoolExecutor(workers) as ex:
        for i in range(0, len(months), 3):
            chunk = months[i:i + 3]
            jobs = [f"{PREFIX}/{_tile_path(t)}/{y}/{m}/" for (t, _) in tiles for (y, m) in chunk]
            n_list += len(jobs)
            infos = [x for lst in ex.map(lambda pr: _list_prefixes(c, pr), jobs) for x in map(_parse, lst) if x]
            infos = [x for x in infos if d0 <= x["date"] <= d1 and x["id"] not in found]
            infos.sort(key=lambda x: (x["date"], x["seq"]), reverse=True)
            # sanalar bo'yicha guruhlab, partiyalarda o'qish (bir sananing barcha nusxalari bitta partiyada)
            by_date: dict[date, list[dict]] = {}
            for x in infos:
                by_date.setdefault(x["date"], []).append(x)
            batch: list[dict] = []
            dates = list(by_date)
            for j, d in enumerate(dates):
                batch += by_date[d]
                if len(batch) < 32 and j < len(dates) - 1:
                    continue
                items = [it for it in ex.map(fetch, batch) if it]
                n_items += len(batch)
                batch = []
                for it in items:
                    found[it["id"]] = it
                uniq, dr = dedupe(items)
                dropped.update(dr)
                for it in uniq:
                    if it["cloud_cover"] is not None and it["cloud_cover"] > max_cloud:
                        continue
                    it["aoi_coverage_pct"] = coverage_pct(geom, it["geometry"])
                    if it["aoi_coverage_pct"] > 0:
                        accepted.append(it)
                if len(accepted) >= limit:
                    break
            if len(accepted) >= limit:
                break
    accepted.sort(key=lambda x: (x["datetime"] or "", x.get("aoi_coverage_pct") or 0), reverse=True)
    if dropped:
        notes.append(f"{sum(len(v) for v in dropped.values())} ta qayta ishlangan (eski processing baseline) "
                     f"nusxa olib tashlandi; har bir granulaning eng yangi versiyasi qoldirildi.")
    notes.append(f"Bucket: {n_list} ta ro'yxat so'rovi, {n_items} ta item JSON, "
                 f"{round(time.perf_counter() - t0, 1)} s.")
    return accepted[:limit], notes


def search(aoi: dict, start: str, end: str, max_cloud: float, limit: int = 50) -> list[dict]:
    return search_with_notes(aoi, start, end, max_cloud, limit)[0]


def item_url(item_id: str) -> str:
    s = get_settings()
    mm = NAME_RE.search(item_id)
    if not mm or mm[0] != item_id:
        raise ValueError(f"Sentinel-2 L2A sahna nomi emas: {item_id}")
    tile, d = mm[2], mm[3]
    return f"{s.sentinel_cogs_bucket_url}/{PREFIX}/{_tile_path(tile)}/{d[:4]}/{int(d[4:6])}/{item_id}/{item_id}.json"


def get_item(item_id: str) -> dict:
    with _client() as c:
        r = _get(c, item_url(item_id))
        if r.status_code in (403, 404):
            raise KeyError(f"Sahna topilmadi: {item_id}")
        r.raise_for_status()
        return normalize_item(r.json(), PROVIDER, provider_label=LABEL)


def point_in_tile(tile: str, lon: float, lat: float) -> bool:
    return tile_footprint(tile)[2].contains(Point(lon, lat))
