"""COG fayllaridan AOI oynasini o'qish.

Butun sahna (110×110 km, ~240 MB har kanal) yuklanmaydi: GDAL HTTP range so'rovlari bilan
faqat AOI tushgan bloklar o'qiladi. Har bir kanal umumiy gridga keltiriladi va
metadata'dagi koeffitsientlar bilan DN -> reflectance qilinadi:

    reflectance = DN * scale + offset

Sentinel-2 L2A (processing baseline ≥ 04.00): scale = 0.0001, offset = -0.1
Landsat C2 L2 SR:                              scale = 0.0000275, offset = -0.2
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window

from .grid import Grid, aoi_in_crs

GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.TIF,.tiff",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    "GDAL_HTTP_MULTIPLEX": "YES",
    "GDAL_HTTP_MAX_RETRY": "3",
    "GDAL_HTTP_RETRY_DELAY": "1",
    "VSI_CACHE": "TRUE",
    "VSI_CACHE_SIZE": str(256 * 1024 * 1024),
}
for _k in ("CURL_CA_BUNDLE", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
    if os.environ.get(_k):
        GDAL_ENV.setdefault("GDAL_CURL_CA_BUNDLE", os.environ[_k])
        break


@dataclass
class BandStack:
    grid: Grid
    bands: dict[str, np.ndarray]          # common name -> float32 (reflectance yoki asl qiymat)
    valid: np.ndarray                     # True = AOI ichida va nodata emas
    aoi_mask: np.ndarray                  # True = AOI ichida
    meta: dict = field(default_factory=dict)

    def __getitem__(self, k: str) -> np.ndarray:
        return self.bands[k]


def pick_overview(factors: list[int], src_res: float, target_res: float) -> int | None:
    """Maqsad piksel o'lchamidan MAYDAROQ (yoki teng) bo'lgan eng qo'pol overview indeksi (rasterio overview_level).

    Masalan 10 m kanal, overview'lar [2, 4, 8, 16], maqsad 100 m -> 8× (80 m) -> indeks 2. Kattaroq overview
    tanlanmaydi: aks holda ma'lumot maqsaddan ham qo'pol bo'lib qoladi."""
    best = None
    for i, f in enumerate(factors):
        if src_res * f <= target_res * 1.0001:
            best = i
    return best


def read_asset(href: str, grid: Grid, resampling: Resampling = Resampling.bilinear,
               dtype="float32", block_rows: int | None = None,
               check=None) -> tuple[np.ndarray, float | None, dict]:
    """Kanalni `grid` ga o'qiydi.

    - Maqsad piksel manba pikselidan ≥2 marta katta bo'lsa, COG overview'idan o'qiladi (to'liq aniqlikdagi
      bloklar yuklanmaydi) va uzluksiz qiymatlar `average` bilan kichraytiriladi (bilinear aliasing bermaydi).
    - Natija `block_rows` qatordan bo'laklarda o'qiladi: GDAL xotirasi cheklanadi, `check()` har bo'lakdan keyin
      chaqiriladi (bekor qilish uchun).
    """
    t0 = time.perf_counter()
    target_res = abs(grid.transform.a)
    ovr_used = None
    with rasterio.Env(**GDAL_ENV):
        with rasterio.open(href) as src0:
            nodata = src0.nodata
            src_res = src0.res[0]
            factors = src0.overviews(1) if target_res >= 2 * src_res else []
        lvl = pick_overview(factors, src_res, target_res) if factors else None
        if target_res >= 2 * src_res and resampling in (Resampling.bilinear, Resampling.cubic):
            resampling = Resampling.average
        open_kw = {"overview_level": lvl} if lvl is not None else {}
        with rasterio.open(href, **open_kw) as src:
            if lvl is not None:
                ovr_used = int(factors[lvl])
            with WarpedVRT(src, crs=grid.crs, transform=grid.transform, width=grid.width,
                           height=grid.height, resampling=resampling, nodata=nodata) as vrt:
                rows = int(block_rows or grid.height)
                if rows >= grid.height:
                    arr = vrt.read(1, out_dtype=dtype)
                else:
                    arr = np.empty((grid.height, grid.width), dtype=dtype)
                    for r0 in range(0, grid.height, rows):
                        h = min(rows, grid.height - r0)
                        arr[r0:r0 + h] = vrt.read(1, window=Window(0, r0, grid.width, h), out_dtype=dtype)
                        if check:
                            check()
    return arr, nodata, {"href": href, "src_res_m": src_res, "read_s": round(time.perf_counter() - t0, 2),
                         "resampling": resampling.name, "overview_factor": ovr_used,
                         "read_res_m": src_res * (ovr_used or 1)}


def read_stack(scene: dict, commons: list[str], grid: Grid, aoi_geojson: dict,
               href_fn, asset_map: dict[str, str], reflectance: bool = True) -> BandStack:
    """`commons` — kerakli kanallar (blue, red, nir, ... yoki 'qa')."""
    aoi_mask = ~geometry_mask([aoi_in_crs(aoi_geojson, grid.crs)], out_shape=(grid.height, grid.width),
                              transform=grid.transform, all_touched=True)
    valid = aoi_mask.copy()
    bands, reads = {}, []
    for c in commons:
        key = asset_map.get(c, c)
        asset = scene["assets"][key]
        is_qa = c == "qa" or key in ("scl", "qa_pixel")
        arr, nodata, info = read_asset(href_fn(scene, key), grid,
                                       Resampling.nearest if is_qa else Resampling.bilinear,
                                       dtype="uint16" if is_qa else "float32")
        if not is_qa:
            nd = asset.get("nodata", nodata)
            if nd is not None:
                valid &= arr != nd
            if reflectance:
                arr = arr * float(asset.get("scale") or 1.0) + float(asset.get("offset") or 0.0)
            arr = arr.astype("float32")
        info.update({"band": c, "asset": key, "scale": asset.get("scale"), "offset": asset.get("offset")})
        reads.append(info)
        bands[c] = arr
    for c, arr in bands.items():
        if arr.dtype.kind == "f":
            arr[~valid] = np.nan
    return BandStack(grid=grid, bands=bands, valid=valid, aoi_mask=aoi_mask,
                     meta={"scene_id": scene["id"], "reads": reads})
