"""Raster datasetlarni xaritada ko'rsatish: XYZ tile (rio-tiler), butun dataset uchun PNG (EPSG:3857), identify.

Rang shkalalari `engine.render.CMAPS` dan; 'classes' uslubi — diskret ranglar; ma'lumot yo'q joy shaffof.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import uuid
import warnings
from pathlib import Path

import numpy as np
import rasterio
from affine import Affine
from fastapi import HTTPException
from PIL import Image
from rasterio.enums import Resampling
from rasterio.windows import Window

from ..engine import render
from ..engine.grid import Grid

STYLE_TYPES = ("rgb", "singleband", "classes", "vector")


def _floats(v: str | None) -> list[float] | None:
    if v is None or v == "":
        return None
    try:
        return [float(x) for x in str(v).split(",") if x.strip() != ""]
    except ValueError as e:
        raise HTTPException(422, f"min/max son bo'lishi kerak: {v}") from e


def _hex(c: str) -> tuple[int, int, int]:
    c = str(c).lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    except (ValueError, IndexError) as e:
        raise HTTPException(422, f"Rang noto'g'ri: #{c} (masalan #1a9850)") from e


def _stat(stats: dict, band: str, key: str, default: float) -> float:
    v = (stats or {}).get(band, {}).get(key)
    return float(v) if isinstance(v, (int, float)) and math.isfinite(v) else default


def resolve_style(row: dict, bands: str | None = None, vmin: str | None = None, vmax: str | None = None,
                  cmap: str | None = None) -> dict:
    """Dataset uslubi + so'rovdagi o'zgartirishlar -> to'liq aniqlangan uslub."""
    names = [b.get("name") for b in row.get("bands") or []]
    st = dict(row.get("style") or {})
    if bands:
        bl = [b.strip() for b in bands.split(",") if b.strip()]
        if len(bl) == 3:
            st = {"type": "rgb", "bands": bl}
        elif len(bl) == 1:
            st = {"type": "singleband", "band": bl[0], "cmap": st.get("cmap") if st.get("type") == "singleband" else None}
        else:
            raise HTTPException(422, "bands parametri 1 ta (bir kanalli) yoki 3 ta (RGB) kanal nomi bo'lishi kerak.")
    mins, maxs = _floats(vmin), _floats(vmax)
    if mins is not None:
        st["min"] = mins if len(mins) > 1 else mins[0]
    if maxs is not None:
        st["max"] = maxs if len(maxs) > 1 else maxs[0]
    if cmap:
        st["cmap"] = cmap
        if st.get("type") not in ("singleband",):
            st["type"] = "singleband"
    t = st.get("type") or ("rgb" if {"red", "green", "blue"} <= set(names) else "singleband")
    stats = row.get("stats") or {}
    if t == "rgb":
        bl = list(st.get("bands") or [])
        if len(bl) != 3:
            raise HTTPException(422, "RGB uslubi uchun 3 ta kanal kerak.")
        for b in bl:
            if b not in names:
                raise HTTPException(422, f"'{b}' kanali datasetda yo'q. Mavjud: {', '.join(names)}")

        def three(v, key, dflt):
            if isinstance(v, (int, float)):
                return [float(v)] * 3
            if isinstance(v, list) and len(v) == 3:
                return [float(x) for x in v]
            return [_stat(stats, b, key, d) for b, d in zip(bl, dflt)]
        return {"type": "rgb", "bands": bl, "min": three(st.get("min"), "p2", [0, 0, 0]),
                "max": three(st.get("max"), "p98", [1, 1, 1])}
    if t == "classes":
        b = st.get("band") or (names[0] if names else None)
        if b not in names:
            raise HTTPException(422, f"'{b}' kanali datasetda yo'q.")
        return {"type": "classes", "band": b, "classes": st.get("classes") or []}
    if t == "vector":
        raise HTTPException(422, "Bu vektor dataset: xaritada /geojson orqali ko'rsating.")
    b = st.get("band") or (st.get("bands") or [None])[0] or (names[0] if names else None)
    if b not in names:
        raise HTTPException(422, f"'{b}' kanali datasetda yo'q. Mavjud: {', '.join(names)}")
    cm = st.get("cmap") or "gray"
    if cm not in render.CMAPS:
        raise HTTPException(422, f"Noma'lum rang shkalasi '{cm}'. Mavjud: {', '.join(render.CMAPS)}")
    mn = st.get("min")
    mx = st.get("max")
    mn = float(mn[0] if isinstance(mn, list) else mn) if mn is not None else _stat(stats, b, "p2", 0.0)
    mx = float(mx[0] if isinstance(mx, list) else mx) if mx is not None else _stat(stats, b, "p98", 1.0)
    return {"type": "singleband", "band": b, "min": mn, "max": mx, "cmap": cm}


def style_key(style: dict) -> str:
    return hashlib.sha1(json.dumps(style, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _indexes(names: list[str], style: dict) -> list[int]:
    bl = style["bands"] if style["type"] == "rgb" else [style["band"]]
    return [names.index(b) + 1 for b in bl]


def _class_colors(style: dict, path: Path) -> dict[int, tuple[str, tuple[int, int, int]]]:
    if style.get("classes"):
        return {int(c["value"]): (str(c.get("label", c["value"])), _hex(c.get("color", "#888888")))
                for c in style["classes"]}
    try:
        with rasterio.open(path) as src:
            cmap = src.colormap(1)
        return {int(k): (str(k), tuple(v[:3])) for k, v in cmap.items() if v[3] > 0}
    except (ValueError, rasterio.errors.RasterioError):
        return dict(render.LANDCOVER_COLORS)


def to_rgba(data: np.ndarray, valid: np.ndarray, style: dict, path: Path) -> np.ndarray:
    """data: (n,H,W) float32 (NaN = ma'lumot yo'q) -> (4,H,W) uint8."""
    valid = valid & np.all(np.isfinite(data), axis=0)
    if style["type"] == "rgb":
        out = np.zeros((4,) + data.shape[1:], np.uint8)
        for i in range(3):
            mn, mx = style["min"][i], style["max"][i]
            out[i] = (np.clip((np.nan_to_num(data[i]) - mn) / ((mx - mn) or 1), 0, 1) * 255).astype(np.uint8)
        out[3] = valid * 255
        out[:3, ~valid] = 0
        return out
    if style["type"] == "classes":
        cls = np.where(valid, np.nan_to_num(data[0], nan=-2147483648), -2147483648).astype(np.int64)
        return render.rgba_from_classes(cls, _class_colors(style, path))
    return render.rgba_from_scalar(data[0], valid, style["min"], style["max"], style["cmap"])


def png_bytes(rgba: np.ndarray) -> bytes:
    # compress_level=4: o'lchami 6 bilan deyarli bir xil (Sentinel-2 RGB tile'da +0.1 %), lekin ~2 marta tez
    buf = io.BytesIO()
    Image.fromarray(np.moveaxis(rgba, 0, -1), "RGBA").save(buf, format="PNG", optimize=False, compress_level=4)
    return buf.getvalue()


LOW_ZOOM_FACTOR = 8.0     # tile pikseli raster pikselidan shuncha marta katta bo'lsa — "uzoqlashtirilgan" yo'l


def _low_zoom_tile(r, x: int, y: int, z: int, tilesize: int, indexes, resampling: str):
    """Uzoqlashtirilgan (past zoom) tile: faqat raster qoplagan qism o'qiladi va bo'sh tile'ga joylanadi.

    rio-tiler `tile()` butun tile chegarasini rasterning asl o'lchamidagi (masalan 10 m) chegarasiz oyna sifatida
    o'qiydi; past zoomda bu o'n minglab piksellik virtual oyna bo'lib, bitta tile daqiqalab chiziladi (Toshkent
    fiksturasida z6 > 15 s, z0 > 3 daqiqa — uvicorn oqimini band qiladi). Bu yerda faqat raster va tile kesishmasi
    kichik o'lchamda `part()` bilan o'qiladi (z0–z9: < 1 s).
    Yaqin zoomlarda None qaytaradi (oddiy `tile()` ishlatiladi)."""
    from rasterio.warp import transform_bounds
    tb = r.tms.xy_bounds(x, y, z)
    tres = (tb.right - tb.left) / tilesize
    try:
        db = transform_bounds(r.crs, "EPSG:3857", *r.bounds, densify_pts=21)
    except Exception:  # noqa: BLE001
        return None
    dres = max((db[2] - db[0]) / max(r.width, 1), (db[3] - db[1]) / max(r.height, 1))
    if not (dres > 0 and tres > LOW_ZOOM_FACTOR * dres):
        return None
    # raster va tile kesishmasi (aniq chegaralar — tile pikseliga kengaytirilmaydi, aks holda z0 da bitta piksel
    # 156 km bo'lib, yana ulkan oyna o'qiladi); joylashuv aniqligi — bitta tile pikseli (uzoqlashtirilganda sezilmaydi)
    pb = (max(db[0], tb.left), max(db[1], tb.bottom), min(db[2], tb.right), min(db[3], tb.top))
    if pb[2] <= pb[0] or pb[3] <= pb[1]:
        return None
    w = max(1, int(round((pb[2] - pb[0]) / tres)))
    h = max(1, int(round((pb[3] - pb[1]) / tres)))
    c0 = min(max(0, int(math.floor((pb[0] - tb.left) / tres))), tilesize - w)
    r0 = min(max(0, int(math.floor((tb.top - pb[3]) / tres))), tilesize - h)
    c1, r1 = c0 + w, r0 + h
    # kuchli kichraytirishda bilinear NaN chetlarini butun piksellarga yoyadi (GDAL) — uzluksiz qiymatlar
    # uchun "average" (NaN'ni hisobga olmaydi), sinflar uchun nearest
    img = r.part(pb, dst_crs="EPSG:3857", bounds_crs="EPSG:3857", width=w, height=h, indexes=indexes,
                 resampling_method="nearest" if resampling == "nearest" else "average", reproject_method="nearest")
    a = img.array
    out = np.ma.masked_all((a.shape[0], tilesize, tilesize), dtype=a.dtype)
    out[:, r0:r1, c0:c1] = a
    return out


def render_tile(path: Path, names: list[str], style: dict, z: int, x: int, y: int, tilesize: int = 256) -> bytes | None:
    """Bitta XYZ tile (PNG). Ochiq Reader keshdan olinadi (tile_cache.ReaderCache, oqimlar uchun xavfsiz)."""
    from .tile_cache import readers
    # Overview/decimatsiya: uzluksiz qiymatlar bilinear, sinflar nearest. Proyeksiyalash (UTM -> Web Mercator)
    # har doim nearest: piksellar asl qiymatini saqlaydi (QGIS standarti kabi) va GDAL warp yadrosi bilinear'dan
    # ~2 marta tez (Toshkent fiksturasi, 3 kanal: 20 ms o'rniga 42 ms / tile).
    resampling = "nearest" if style["type"] == "classes" else "bilinear"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with readers().checkout(path) as r:
            if not r.tile_exists(x, y, z):
                return None
            arr = _low_zoom_tile(r, x, y, z, tilesize, _indexes(names, style), resampling)
            if arr is None:
                img = r.tile(x, y, z, tilesize=tilesize, indexes=_indexes(names, style),
                             resampling_method=resampling, reproject_method="nearest")
                arr = img.array
    data = np.ma.filled(arr.astype("float32"), np.nan)
    valid = ~np.ma.getmaskarray(arr).any(axis=0)
    rgba = to_rgba(data, valid, style, path)
    if not rgba[3].any():
        return None
    return png_bytes(rgba)


def read_full(path: Path, names: list[str], style: dict, max_size: int) -> tuple[np.ndarray, np.ndarray, Grid]:
    with rasterio.open(path) as src:
        scale = max(1.0, max(src.width, src.height) / max_size)
        w, h = max(1, int(math.ceil(src.width / scale))), max(1, int(math.ceil(src.height / scale)))
        rs = Resampling.nearest if style["type"] == "classes" or scale == 1 else Resampling.average
        arr = src.read(_indexes(names, style), out_shape=(len(_indexes(names, style)), h, w), masked=True,
                       resampling=rs, out_dtype="float32")
        tr = src.transform @ Affine.scale(src.width / w, src.height / h)
        grid = Grid(crs=src.crs.to_string(), transform=tr, width=w, height=h)
    data = np.ma.filled(arr, np.nan)
    valid = ~np.ma.getmaskarray(arr).any(axis=0)
    return data, valid, grid


def render_preview(path: Path, names: list[str], style: dict, out_png: Path, max_size: int = 2048) -> dict:
    data, valid, grid = read_full(path, names, style, max_size)
    rgba = to_rgba(data, valid, style, path)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    # parallel so'rovlar bir-birining vaqtinchalik faylini buzmasin: noyob nom + atomik almashtirish
    tok = uuid.uuid4().hex[:8]
    tmp = out_png.with_name(f".{out_png.stem}.{tok}.tmp.png")
    tmpj = out_png.with_name(f".{out_png.stem}.{tok}.tmp.json")
    try:
        info = render.to_web_png(tmp, rgba, grid, max_size=max_size)
        tmpj.write_text(json.dumps(info), encoding="utf-8")
        tmp.replace(out_png)
        tmpj.replace(out_png.with_suffix(".json"))
    finally:
        tmp.unlink(missing_ok=True)
        tmpj.unlink(missing_ok=True)
    return info


def identify(path: Path, names: list[str], lon: float, lat: float) -> dict:
    """Bitta piksel qiymatlari: faqat 1×1 oyna o'qiladi (butun raster emas); ochiq handle keshdan."""
    from rasterio.warp import transform as warp_transform

    from .tile_cache import readers
    with readers().checkout(path) as reader:
        src = reader.dataset
        xs, ys = warp_transform("EPSG:4326", src.crs, [lon], [lat])
        row, col = src.index(xs[0], ys[0])
        inside = 0 <= row < src.height and 0 <= col < src.width
        vals = src.read(window=Window(col, row, 1, 1), out_dtype="float64")[:, 0, 0] if inside else None
        nd = src.nodata
        crs = src.crs.to_string()
    if vals is None:
        raise HTTPException(404, "Nuqta dataset chegarasidan tashqarida.")
    values: dict[str, float | None] = {}
    for i, v in enumerate(vals):
        name = names[i] if i < len(names) and names[i] else f"b{i + 1}"
        ok = math.isfinite(v) and not (nd is not None and not math.isnan(nd) and v == nd)
        values[name] = float(v) if ok else None
    return {"lon": lon, "lat": lat, "x": int(col), "y": int(row), "map_x": xs[0], "map_y": ys[0], "crs": crs,
            "values": values}


def pixel_indices(values: dict[str, float | None]) -> dict:
    """Pikseldagi kanallar bo'yicha mavjud spektral indekslar (engine.indices formulalari)."""
    from ..engine import indices as ix
    out = {}
    for key in ("ndvi", "ndwi", "ndbi", "mndwi", "savi", "evi", "nbr"):
        need = ix.INDICES.get(key, {}).get("bands") or []
        if not need or not all(values.get(b) is not None for b in need):
            continue
        arrs = {b: np.array([[values[b]]], dtype="float32") for b in need}
        try:
            v = float(ix.compute(key, arrs)[0, 0])
        except Exception:  # noqa: BLE001
            continue
        out[key] = v if math.isfinite(v) else None
    return out
