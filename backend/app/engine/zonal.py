"""Zonal statistika: har bir zona (poligon) ichidagi piksellar statistikasi yoki sinflar maydoni.

Piksel zonaga tegishli — agar uning MARKAZI poligon ichida bo'lsa (rasterio.features.geometry_mask,
all_touched=False; GDAL rasterlash qoidasi). Nuqta/chiziq zonalar va pikseldan kichik poligonlar uchun
all_touched=True. Zonalar ustma-ust tushsa, har bir zona alohida hisoblanadi (piksel ikkalasiga ham kiradi).
"""
from __future__ import annotations

import numpy as np
from rasterio.features import geometry_mask
from rasterio.windows import Window, from_bounds
from rasterio.windows import transform as win_transform
from shapely.geometry import shape

from .grid import Grid, aoi_in_crs
from .postprocess import cell_area_m2


def zone_mask(geom4326: dict, grid: Grid) -> tuple[tuple[slice, slice], np.ndarray] | None:
    """Zona uchun (qator/ustun kesimlari, True = zona ichida) — faqat zona chegarasi oynasida (tez)."""
    g = aoi_in_crs(geom4326, grid.crs)
    minx, miny, maxx, maxy = shape(g).bounds
    w = from_bounds(minx, miny, maxx, maxy, transform=grid.transform)
    r0 = max(0, int(np.floor(w.row_off)) - 1)
    c0 = max(0, int(np.floor(w.col_off)) - 1)
    r1 = min(grid.height, int(np.ceil(w.row_off + w.height)) + 1)
    c1 = min(grid.width, int(np.ceil(w.col_off + w.width)) + 1)
    if r1 <= r0 or c1 <= c0:
        return None
    win = Window(c0, r0, c1 - c0, r1 - r0)
    tr = win_transform(win, grid.transform)
    poly = g["type"] in ("Polygon", "MultiPolygon")
    m = geometry_mask([g], out_shape=(r1 - r0, c1 - c0), transform=tr, invert=True, all_touched=not poly)
    if poly and not m.any():
        m = geometry_mask([g], out_shape=(r1 - r0, c1 - c0), transform=tr, invert=True, all_touched=True)
    return (slice(r0, r1), slice(c0, c1)), m


def zonal_stats(arr: np.ndarray, valid: np.ndarray, features: list[dict], grid: Grid) -> list[dict]:
    """Har bir zona: count, mean, min, max, std (populyatsiya, ddof=0), median, sum."""
    out = []
    for i, f in enumerate(features):
        row = {"zone": i + 1}
        zm = zone_mask(f["geometry"], grid)
        if zm is None:
            row.update({"count": 0, "mean": None, "min": None, "max": None, "std": None, "median": None,
                        "sum": None, "nodata_pixels": 0})
            out.append(row)
            continue
        sl, m = zm
        a, v = arr[sl], valid[sl] & np.isfinite(arr[sl])
        x = a[m & v].astype(np.float64)
        row["count"] = int(x.size)
        row["nodata_pixels"] = int((m & ~v).sum())
        if x.size:
            row.update({"mean": float(x.mean()), "min": float(x.min()), "max": float(x.max()),
                        "std": float(x.std()), "median": float(np.median(x)), "sum": float(x.sum())})
        else:
            row.update({"mean": None, "min": None, "max": None, "std": None, "median": None, "sum": None})
        out.append(row)
    return out


def zonal_class_area(cls: np.ndarray, features: list[dict], grid: Grid, codes: list[int]) -> list[dict]:
    """Har bir zona uchun har sinf maydoni (ga) va ulushi (%)."""
    area = cell_area_m2(grid)
    out = []
    for i, f in enumerate(features):
        row = {"zone": i + 1, "classes": {}}
        zm = zone_mask(f["geometry"], grid)
        if zm is None:
            row.update({"count": 0, "total_ha": 0.0})
            out.append(row)
            continue
        sl, m = zm
        c = cls[sl]
        a = area if np.isscalar(area) else np.broadcast_to(area[sl[0]], c.shape)
        tot = 0.0
        for code in codes:
            mm = m & (c == code)
            ha = float(mm.sum() * a if np.isscalar(a) else a[mm].sum()) / 1e4
            row["classes"][int(code)] = {"pixels": int(mm.sum()), "area_ha": round(ha, 4)}
            tot += ha
        for code in codes:
            d = row["classes"][int(code)]
            d["percent"] = round(100 * d["area_ha"] / tot, 2) if tot else 0.0
        row["count"] = int((m & (c > 0)).sum())
        row["total_ha"] = round(tot, 4)
        out.append(row)
    return out
