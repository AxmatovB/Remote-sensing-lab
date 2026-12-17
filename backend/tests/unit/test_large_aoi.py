"""Katta AOI: piksel o'lchamini avtomatik kattalashtirish, COG overview tanlash va bo'laklab o'qish.

Sintetik COG faqat o'qish mexanizmini tekshirish uchun (bu sun'iy yo'ldosh ma'lumoti EMAS)."""
from __future__ import annotations

import numpy as np
import pytest
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin

from app.engine.grid import grid_for_aoi
from app.engine.reader import pick_overview, read_asset
from app.jobs import geo
from app.tools.data import fit_resolution


def _box(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def test_pick_overview():
    assert pick_overview([2, 4, 8, 16], 10, 100) == 2      # 80 m
    assert pick_overview([2, 4, 8, 16], 10, 15) is None    # hech biri 15 m dan mayda emas (20 m > 15)
    assert pick_overview([2, 4], 10, 1000) == 1


def test_fit_resolution_coarsens_large_aoi():
    aoi = _box(64.0, 39.0, 67.0, 41.0)  # ~ 250x220 km
    grid, res, note = fit_resolution(aoi, "EPSG:32642", 10, 25_000_000)
    assert res > 10 and grid.width * grid.height <= 25_000_000 and note and "10 m" in note
    small = _box(69.2, 41.28, 69.3, 41.35)
    g2, r2, n2 = fit_resolution(small, "EPSG:32642", 10, 25_000_000)
    assert r2 == 10 and n2 is None


def test_describe_large_aoi_processable_at_coarser_res():
    info = geo.describe(_box(64.0, 39.0, 67.0, 41.0), 2500, 500_000)
    assert info["processable"] and not info["full_resolution"] and "kattalashtirilgan" in info["message"]
    huge = geo.describe(_box(40.0, 30.0, 80.0, 55.0), 2500, 500_000)
    assert not huge["processable"]
    with pytest.raises(Exception):
        geo.aoi_for_processing(_box(40.0, 30.0, 80.0, 55.0), "AOI")
    assert geo.aoi_for_processing(_box(64.0, 39.0, 67.0, 41.0), "AOI")["type"] == "Polygon"


def test_read_asset_uses_overview_and_blocks(tmp_path):
    p = tmp_path / "syn.tif"
    data = (np.arange(1024 * 1024, dtype="float32").reshape(1024, 1024) % 997)
    tr = from_origin(500000, 4600000, 10, 10)
    with rasterio.open(p, "w", driver="GTiff", width=1024, height=1024, count=1, dtype="float32",
                       crs="EPSG:32642", transform=tr, tiled=True, blockxsize=256, blockysize=256) as dst:
        dst.write(data, 1)
        dst.build_overviews([2, 4, 8], Resampling.average)
    from rasterio.warp import transform_bounds
    b = transform_bounds("EPSG:32642", "EPSG:4326", 500000, 4600000 - 10240, 500000 + 10240, 4600000)
    aoi = _box(*b)
    grid = grid_for_aoi(aoi, "EPSG:32642", 80)
    calls = []
    arr, nd, info = read_asset(str(p), grid, Resampling.bilinear, block_rows=16, check=lambda: calls.append(1))
    assert info["overview_factor"] == 8 and info["resampling"] == "average" and info["read_res_m"] == 80
    assert arr.shape == (grid.height, grid.width) and len(calls) >= 2
    full, _, info2 = read_asset(str(p), grid_for_aoi(aoi, "EPSG:32642", 10), Resampling.bilinear)
    assert info2["overview_factor"] is None
    # o'rtacha qiymat overview orqali ham saqlanadi (nodata yo'q joylarda)
    assert abs(np.nanmean(arr[arr > 0]) - np.nanmean(full[full > 0])) < 25
