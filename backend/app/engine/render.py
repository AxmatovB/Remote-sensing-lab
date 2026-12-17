"""Natijalarni saqlash: GeoTIFF (asl CRS) va xarita uchun PNG (EPSG:3857)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.warp import calculate_default_transform, reproject, transform_bounds

from .grid import Grid

# Rang shkalalari: (qiymat 0..1, (r,g,b))
CMAPS = {
    "ndvi": [(0.0, (165, 0, 38)), (0.25, (244, 109, 67)), (0.45, (254, 224, 139)), (0.6, (217, 239, 139)),
             (0.75, (102, 189, 99)), (1.0, (0, 104, 55))],
    "water": [(0.0, (140, 81, 10)), (0.45, (246, 232, 195)), (0.55, (199, 234, 229)), (0.75, (53, 151, 143)),
              (1.0, (1, 70, 140))],
    "diverging": [(0.0, (49, 54, 149)), (0.25, (116, 173, 209)), (0.5, (255, 255, 191)), (0.75, (244, 109, 67)),
                  (1.0, (165, 0, 38))],
    "change": [(0.0, (202, 0, 32)), (0.5, (247, 247, 247)), (1.0, (5, 113, 176))],
    "gray": [(0.0, (0, 0, 0)), (1.0, (255, 255, 255))],
    "viridis": [(0.0, (68, 1, 84)), (0.25, (59, 82, 139)), (0.5, (33, 145, 140)), (0.75, (94, 201, 98)),
                (1.0, (253, 231, 37))],
}

LANDCOVER_COLORS = {
    1: ("Suv (Water)", (33, 102, 172)),
    2: ("O'simlik (Vegetation)", (26, 152, 80)),
    3: ("Shahar (Urban)", (215, 48, 39)),
    4: ("Ochiq tuproq (Bare soil)", (223, 194, 125)),
    5: ("Qishloq xo'jaligi (Agriculture)", (166, 217, 106)),
}


def apply_cmap(norm: np.ndarray, name: str) -> np.ndarray:
    stops = CMAPS[name]
    xs = np.array([s[0] for s in stops])
    out = np.zeros(norm.shape + (3,), np.uint8)
    for i in range(3):
        out[..., i] = np.interp(np.nan_to_num(norm), xs, [s[1][i] for s in stops]).astype(np.uint8)
    return out


def write_geotiff(path: Path, data: np.ndarray, grid: Grid, nodata=None, dtype=None, descriptions=None,
                  colormap: dict | None = None, tags: dict | None = None) -> Path:
    data = data if data.ndim == 3 else data[None]
    dtype = dtype or data.dtype
    profile = {"driver": "GTiff", "height": grid.height, "width": grid.width, "count": data.shape[0],
               "dtype": dtype, "crs": grid.crs, "transform": grid.transform, "compress": "deflate",
               "tiled": grid.width >= 256 and grid.height >= 256, "nodata": nodata}
    if profile["tiled"]:
        profile.update(blockxsize=256, blockysize=256)
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data.astype(dtype))
        if descriptions:
            for i, d in enumerate(descriptions, 1):
                dst.set_band_description(i, d)
        if colormap and data.shape[0] == 1:
            dst.write_colormap(1, colormap)
        if tags:
            dst.update_tags(**{k: str(v) for k, v in tags.items()})
    return path


def to_web_png(path: Path, rgba: np.ndarray, grid: Grid, max_size: int = 2048) -> dict:
    """RGBA (4,H,W uint8) ni EPSG:3857 ga o'tkazib PNG qiladi; MapLibre image source uchun burchaklarni beradi."""
    dst_crs = "EPSG:3857"
    left, bottom, right, top = grid.bounds
    tr, w, h = calculate_default_transform(grid.crs, dst_crs, grid.width, grid.height, left, bottom, right, top)
    scale = max(1.0, max(w, h) / max_size)
    if scale > 1:
        w, h = int(w / scale), int(h / scale)
        tr = tr * tr.scale(scale, scale)
    out = np.zeros((4, h, w), np.uint8)
    for i in range(4):
        reproject(rgba[i], out[i], src_transform=grid.transform, src_crs=grid.crs, dst_transform=tr,
                  dst_crs=dst_crs, resampling=Resampling.nearest, src_nodata=None)
    Image.fromarray(np.moveaxis(out, 0, -1), "RGBA").save(path, optimize=True)
    x0, y1 = tr.c, tr.f
    x1, y0 = x0 + tr.a * w, y1 + tr.e * h
    lon0, lat0, lon1, lat1 = transform_bounds(dst_crs, "EPSG:4326", x0, y0, x1, y1)
    return {"coordinates": [[lon0, lat1], [lon1, lat1], [lon1, lat0], [lon0, lat0]],
            "bounds_lonlat": [lon0, lat0, lon1, lat1], "width": w, "height": h}


def rgba_from_rgb(rgb01: np.ndarray, valid: np.ndarray) -> np.ndarray:
    rgb8 = (np.clip(rgb01, 0, 1) * 255).astype(np.uint8)
    a = (valid * 255).astype(np.uint8)[None]
    return np.concatenate([rgb8, a], axis=0)


def rgba_from_scalar(arr: np.ndarray, valid: np.ndarray, vmin: float, vmax: float, cmap: str) -> np.ndarray:
    norm = np.clip((arr - vmin) / ((vmax - vmin) or 1), 0, 1)
    rgb = apply_cmap(norm, cmap)
    a = ((valid & np.isfinite(arr)) * 255).astype(np.uint8)
    return np.concatenate([np.moveaxis(rgb, -1, 0), a[None]], axis=0)


def rgba_from_classes(cls: np.ndarray, colors: dict[int, tuple[str, tuple[int, int, int]]]) -> np.ndarray:
    out = np.zeros((4,) + cls.shape, np.uint8)
    for code, (_, c) in colors.items():
        m = cls == code
        for i in range(3):
            out[i][m] = c[i]
        out[3][m] = 255
    return out


def stats(arr: np.ndarray, valid: np.ndarray, bins: int = 50, rng=None) -> dict:
    v = arr[valid & np.isfinite(arr)]
    if v.size == 0:
        return {"count": 0}
    try:
        hist, edges = np.histogram(v, bins=bins, range=rng)
    except ValueError:   # deyarli doimiy qiymatlar (float32 diapazoni bins'ga yetmaydi)
        c = float(np.median(v))
        hist, edges = np.histogram(v.astype("float64"), bins=bins, range=(c - 0.5, c + 0.5))
    return {"count": int(v.size), "min": float(v.min()), "max": float(v.max()), "mean": float(v.mean()),
            "std": float(v.std()), "p2": float(np.percentile(v, 2)), "p98": float(np.percentile(v, 98)),
            "median": float(np.median(v)), "histogram": {"counts": hist.tolist(), "edges": edges.tolist()}}
