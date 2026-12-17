"""Raster geometriya amallari: clip, reproject, resample, mosaic, layer stack.

Barcha amallar kanal-ma-kanal bajariladi (xotira tejaladi). Nodata = NaN.
Qayta proyeksiyalash GDAL warper (rasterio.warp.reproject) orqali; kategoriyali kanallar
(`qa` — SCL sinflari yoki QA_PIXEL bitlari) har doim `nearest` bilan qayta namunalanadi,
chunki o'rtacha yoki interpolatsiya qilingan sinf kodi ma'nosiz (masalan, 4 va 6 o'rtasi 5 emas).

Manbalar:
- GDAL warp: https://gdal.org/programs/gdalwarp.html (resampling usullari, -tap)
- rasterio.features.geometry_mask: https://rasterio.readthedocs.io/en/stable/api/rasterio.features.html
"""
from __future__ import annotations

import math
from typing import Callable, Iterable

import numpy as np
from affine import Affine
from pyproj import CRS
from pyproj.exceptions import CRSError
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.warp import calculate_default_transform, reproject, transform_bounds, transform_geom
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

from .grid import Grid

CATEGORICAL_BANDS = {"qa", "scl", "qa_pixel", "class", "classes", "mask"}

RESAMPLING = {
    "nearest": Resampling.nearest,
    "bilinear": Resampling.bilinear,
    "cubic": Resampling.cubic,
    "average": Resampling.average,
    "mode": Resampling.mode,
}


class OpsError(ValueError):
    """Foydalanuvchiga ko'rsatiladigan xato (o'zbekcha)."""


def is_categorical(name: str, meta: dict | None = None) -> bool:
    if name.lower() in CATEGORICAL_BANDS:
        return True
    return bool(meta and (meta.get("categorical") or meta.get("kind") == "classes"))


# ---------------------------------------------------------------- CRS
def parse_crs(text: str | int) -> str:
    """'EPSG:4326', '4326', 'epsg:32642' → 'EPSG:xxxx'. pyproj bilan tekshiriladi."""
    s = str(text).strip()
    if s.isdigit():
        s = f"EPSG:{s}"
    try:
        crs = CRS.from_user_input(s)
    except CRSError as e:
        raise OpsError(f"Noto'g'ri koordinata tizimi (CRS): '{text}'. Masalan: EPSG:4326 yoki EPSG:32642.") from e
    epsg = crs.to_epsg()
    return f"EPSG:{epsg}" if epsg else crs.to_wkt()


def crs_is_geographic(crs: str) -> bool:
    return CRS.from_user_input(crs).is_geographic


# ---------------------------------------------------------------- geometriya
def geometry_from_geojson(obj: dict) -> dict:
    """FeatureCollection / Feature / Geometry → bitta (birlashtirilgan) Geometry (EPSG:4326)."""
    if not isinstance(obj, dict):
        raise OpsError("Maska GeoJSON obyekt bo'lishi kerak.")
    t = obj.get("type")
    if t == "FeatureCollection":
        geoms = [shape(f["geometry"]) for f in obj.get("features", []) if f.get("geometry")]
    elif t == "Feature":
        geoms = [shape(obj["geometry"])] if obj.get("geometry") else []
    elif t in ("Polygon", "MultiPolygon", "GeometryCollection"):
        geoms = [shape(obj)]
    elif t in ("Point", "MultiPoint", "LineString", "MultiLineString"):
        raise OpsError("Kesish uchun poligon kerak (nuqta yoki chiziq emas).")
    else:
        raise OpsError("Maska GeoJSON formatida emas (FeatureCollection, Feature yoki Polygon kutiladi).")
    geoms = [g for g in geoms if not g.is_empty and g.geom_type in ("Polygon", "MultiPolygon", "GeometryCollection")]
    if not geoms:
        raise OpsError("Maskada poligon topilmadi.")
    g = unary_union([x if x.is_valid else x.buffer(0) for x in geoms])
    if g.is_empty or g.area == 0:
        raise OpsError("Maska poligoni bo'sh (maydoni 0).")
    return mapping(g)


def clip(bands: dict[str, np.ndarray], grid: Grid, geom4326: dict, crop: bool = True,
         all_touched: bool = False) -> tuple[dict[str, np.ndarray], Grid, np.ndarray, dict]:
    """Poligon bo'yicha kesish. Tashqari → NaN. crop=True bo'lsa grid poligon chegarasigacha qisqartiriladi."""
    g_native = transform_geom("EPSG:4326", grid.crs, geom4326)
    gs = shape(g_native)
    rb = grid.bounds
    minx, miny, maxx, maxy = gs.bounds
    if maxx <= rb[0] or minx >= rb[2] or maxy <= rb[1] or miny >= rb[3]:
        raise OpsError("Maska poligoni raster bilan kesishmaydi (ular boshqa-boshqa joyda).")
    out_grid, r0, c0 = grid, 0, 0
    if crop:
        t = grid.transform
        inv = ~t
        cols, rows = [], []
        for x, y in ((minx, maxy), (maxx, miny)):
            c, r = inv @ (x, y)
            cols.append(c)
            rows.append(r)
        c0 = max(0, int(math.floor(min(cols))))
        c1 = min(grid.width, int(math.ceil(max(cols))))
        r0 = max(0, int(math.floor(min(rows))))
        r1 = min(grid.height, int(math.ceil(max(rows))))
        if c1 <= c0 or r1 <= r0:
            raise OpsError("Maska poligoni raster bilan kesishmaydi.")
        out_grid = Grid(grid.crs, t @ Affine.translation(c0, r0), c1 - c0, r1 - r0)
    inside = ~geometry_mask([g_native], out_shape=(out_grid.height, out_grid.width),
                            transform=out_grid.transform, all_touched=all_touched)
    out = {}
    for n, a in bands.items():
        sub = a[r0:r0 + out_grid.height, c0:c0 + out_grid.width].astype("float32", copy=True)
        sub[~inside] = np.nan
        out[n] = sub
    info = {"window": {"row": r0, "col": c0, "height": out_grid.height, "width": out_grid.width},
            "inside_pixels": int(inside.sum()), "area_km2": round(float(inside.sum()) * grid.pixel_area_m2 / 1e6, 4)}
    return out, out_grid, inside, info


# ---------------------------------------------------------------- warp
def warp_band(arr: np.ndarray, src: Grid, dst: Grid, method: str = "bilinear") -> np.ndarray:
    out = np.full((dst.height, dst.width), np.nan, dtype="float32")
    reproject(arr.astype("float32", copy=False), out, src_transform=src.transform, src_crs=src.crs,
              src_nodata=np.nan, dst_transform=dst.transform, dst_crs=dst.crs, dst_nodata=np.nan,
              resampling=RESAMPLING[method])
    return out


def target_grid_reproject(src: Grid, dst_crs: str, resolution: float | None = None,
                          align: bool = True) -> Grid:
    left, bottom, right, top = src.bounds
    kw = {"resolution": resolution} if resolution else {}
    tr, w, h = calculate_default_transform(src.crs, dst_crs, src.width, src.height, left, bottom, right, top, **kw)
    if align and resolution:
        # gdalwarp -tap: chegaralar piksel o'lchamiga karrali (boshqa gridlar bilan mos tushishi uchun)
        b = transform_bounds(src.crs, dst_crs, left, bottom, right, top, densify_pts=21)
        res = float(resolution)
        x0 = math.floor(b[0] / res) * res
        y1 = math.ceil(b[3] / res) * res
        x1 = math.ceil(b[2] / res) * res
        y0 = math.floor(b[1] / res) * res
        w, h = int(round((x1 - x0) / res)), int(round((y1 - y0) / res))
        tr = Affine(res, 0, x0, 0, -res, y1)
    return Grid(dst_crs, tr, int(w), int(h))


def target_grid_resample(src: Grid, res: float) -> Grid:
    """Shu CRS, shu chap-yuqori burchak, yangi piksel o'lchami (chegara qamrab olinadi)."""
    left, bottom, right, top = src.bounds
    w = int(math.ceil(round((right - left) / res, 9)))
    h = int(math.ceil(round((top - bottom) / res, 9)))
    return Grid(src.crs, Affine(res, 0, left, 0, -res, top), w, h)


def union_grid(grids: list[Grid]) -> Grid:
    """Birinchi grid CRS va piksel o'lchamida, barcha kirishlarni qamrab oluvchi (birinchi gridga moslangan) grid."""
    g0 = grids[0]
    res_x, res_y = g0.transform.a, -g0.transform.e
    bx = [g0.bounds]
    for g in grids[1:]:
        bx.append(transform_bounds(g.crs, g0.crs, *g.bounds, densify_pts=21) if g.crs != g0.crs else g.bounds)
    left = min(b[0] for b in bx)
    bottom = min(b[1] for b in bx)
    right = max(b[2] for b in bx)
    top = max(b[3] for b in bx)
    ox, oy = g0.transform.c, g0.transform.f
    left = ox + math.floor(round((left - ox) / res_x, 6)) * res_x
    right = ox + math.ceil(round((right - ox) / res_x, 6)) * res_x
    top = oy + math.ceil(round((top - oy) / res_y, 6)) * res_y
    bottom = oy + math.floor(round((bottom - oy) / res_y, 6)) * res_y
    w, h = int(round((right - left) / res_x)), int(round((top - bottom) / res_y))
    if w * h > 400_000_000:
        raise OpsError("Mozaika juda katta (400 mln pikseldan ortiq). Kirishlar bir-biridan juda uzoqda bo'lishi mumkin.")
    return Grid(g0.crs, Affine(res_x, 0, left, 0, -res_y, top), w, h)


def mosaic_band(arrays: list[np.ndarray], method: str) -> np.ndarray:
    """Bir xil gridga keltirilgan massivlarni birlashtirish. NaN e'tiborga olinmaydi."""
    if method in ("first", "last"):
        seq = arrays if method == "last" else arrays[::-1]
        out = np.full(arrays[0].shape, np.nan, dtype="float32")
        for a in seq:                       # keyingisi ustiga yoziladi
            m = np.isfinite(a)
            out[m] = a[m]
        return out
    if method == "mean":
        s = np.zeros(arrays[0].shape, "float64")
        c = np.zeros(arrays[0].shape, "int32")
        for a in arrays:
            m = np.isfinite(a)
            s[m] += a[m]
            c[m] += 1
        with np.errstate(invalid="ignore", divide="ignore"):
            out = (s / c).astype("float32")
        out[c == 0] = np.nan
        return out
    if method in ("min", "max"):
        f = np.fmin if method == "min" else np.fmax
        out = arrays[0].astype("float32", copy=True)
        for a in arrays[1:]:
            out = f(out, a)
        return out
    raise OpsError(f"Noma'lum mozaika usuli: {method}")


def common_bands(names_list: list[list[str]], labels: list[str]) -> list[str]:
    first = names_list[0]
    for names, lab in zip(names_list[1:], labels[1:]):
        if set(names) != set(first):
            miss = sorted(set(first) - set(names))
            extra = sorted(set(names) - set(first))
            msg = [f"Mozaika uchun barcha rasterlarda kanallar bir xil bo'lishi kerak. '{lab}' birinchi rasterdan farq qiladi."]
            if miss:
                msg.append(f"Yo'q kanallar: {', '.join(miss)}.")
            if extra:
                msg.append(f"Ortiqcha kanallar: {', '.join(extra)}.")
            msg.append("Avval 'Kanallarni ajratish (Extract bands)' bilan bir xil kanallarni tanlang.")
            raise OpsError(" ".join(msg))
    return list(first)


def stack_names(names_list: list[list[str]]) -> list[list[str]]:
    """Layer stack: takrorlangan kanal nomlariga _2, _3 qo'shimchasi."""
    seen: dict[str, int] = {}
    out = []
    for names in names_list:
        row = []
        for n in names:
            if n in seen:
                seen[n] += 1
                nn = f"{n}_{seen[n]}"
                while nn in seen:
                    seen[n] += 1
                    nn = f"{n}_{seen[n]}"
                seen[nn] = 1
                row.append(nn)
            else:
                seen[n] = 1
                row.append(n)
        out.append(row)
    return out


def iter_with_progress(items: Iterable, n: int, cb: Callable[[float], None] | None, lo: float = 0, hi: float = 100):
    for i, x in enumerate(items):
        if cb:
            cb(lo + (hi - lo) * i / max(1, n))
        yield x
