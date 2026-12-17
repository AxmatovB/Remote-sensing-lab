"""Cloud Optimized GeoTIFF (COG) yozish va tekshirish.

Barcha natija va yuklangan rasterlar GDAL `COG` drayveri bilan yoziladi:
- ichki tile'lar 256×256 (BLOCKSIZE), DEFLATE + PREDICTOR (float uchun 3, butun son uchun 2);
- ichki overview'lar (OVERVIEWS=AUTO: eng kichik daraja bitta blokdan kichik bo'lguncha);
  overview resampling: float — AVERAGE, butun son / sinflar — NEAREST (sinf kodlari o'rtachalanmaydi!);
- ko'p kanalli rasterlar INTERLEAVE=BAND (tile server 12 kanaldan 3 tasini o'qiganda faqat o'sha kanallar
  bloklari ochiladi);
- IFD'lar fayl boshida (COG layout) — HTTP range so'rovlari bilan ham samarali o'qiladi.
Manba: GDAL COG driver hujjati https://gdal.org/drivers/raster/cog.html ;
COG spetsifikatsiyasi https://github.com/cogeotiff/cog-spec

`cog_info(path)` — rio-cogeo `validate` ga o'xshash tekshiruv (tashqi paket talab qilinmaydi).
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import numpy as np
import rasterio
from rasterio.shutil import copy as rio_copy

from .grid import Grid

BLOCKSIZE = 256


def _resampling(dtype: str, colormap: bool = False) -> str:
    return "NEAREST" if colormap or np.dtype(dtype).kind in "iub" else "AVERAGE"


def cog_options(dtype: str, count: int, *, colormap: bool = False, resampling: str | None = None) -> dict:
    opts = {"COMPRESS": "DEFLATE", "PREDICTOR": "YES", "BLOCKSIZE": BLOCKSIZE, "OVERVIEWS": "AUTO",
            "RESAMPLING": resampling or _resampling(dtype, colormap), "BIGTIFF": "IF_SAFER",
            "NUM_THREADS": "ALL_CPUS"}
    if count > 1:
        opts["INTERLEAVE"] = "BAND"
    if colormap:
        opts.pop("PREDICTOR")          # paletali rasterda predictor foyda bermaydi
    return opts


def translate_to_cog(src: Path | str, dst: Path | str, *, resampling: str | None = None) -> Path:
    """Mavjud GeoTIFF'ni COG'ga o'giradi (`dst` atomik almashtiriladi)."""
    dst = Path(dst)
    tmp = dst.with_name(f".{dst.name}.{uuid.uuid4().hex[:8]}.cog.tmp")
    # Manba faqat GTiff drayveri bilan ochiladi: .tif nomli VRT/boshqa format (lokal fayllarga havola qilishi
    # mumkin) bu yerda rad etiladi.
    with rasterio.open(src, driver="GTiff") as ds:
        dtype, count = ds.dtypes[0], ds.count
        try:
            ds.colormap(1)
            cmap = True
        except ValueError:
            cmap = False
        try:
            rio_copy(ds, str(tmp), driver="COG", **cog_options(dtype, count, colormap=cmap, resampling=resampling))
            os.replace(tmp, dst)
        finally:
            if tmp.exists():
                tmp.unlink()
    return dst


def write_cog(path: Path, data: np.ndarray, grid: Grid, *, nodata=None, dtype=None, descriptions=None,
              colormap: dict | None = None, tags: dict | None = None) -> Path:
    """(n,H,W) yoki (H,W) massivni COG sifatida yozadi.

    Avval vaqtinchalik siqilmagan tiled GTiff (shu papkada) yoziladi, keyin GDAL COG drayveri bilan nusxa
    olinadi (COG drayveri faqat CreateCopy'ni qo'llaydi). Vaqtinchalik fayl har doim o'chiriladi.
    """
    path = Path(path)
    data = data if data.ndim == 3 else data[None]
    dtype = dtype or data.dtype
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.src.tmp")
    profile = {"driver": "GTiff", "height": grid.height, "width": grid.width, "count": data.shape[0],
               "dtype": dtype, "crs": grid.crs, "transform": grid.transform, "nodata": nodata,
               "tiled": True, "blockxsize": BLOCKSIZE, "blockysize": BLOCKSIZE, "compress": "none",
               "BIGTIFF": "IF_SAFER", "interleave": "band"}
    try:
        with rasterio.open(tmp, "w", **profile) as dst:
            dst.write(data.astype(dtype, copy=False))
            if descriptions:
                for i, d in enumerate(descriptions, 1):
                    dst.set_band_description(i, d)
            if colormap and data.shape[0] == 1:
                dst.write_colormap(1, colormap)
            if tags:
                dst.update_tags(**{k: str(v) for k, v in tags.items()})
        opts = cog_options(str(np.dtype(dtype)), data.shape[0], colormap=bool(colormap and data.shape[0] == 1))
        rio_copy(str(tmp), str(path), driver="COG", **opts)
    finally:
        tmp.unlink(missing_ok=True)
        Path(str(tmp) + ".aux.xml").unlink(missing_ok=True)
    return path


def cog_info(path: Path | str) -> dict:
    """COG tekshiruvi (rio-cogeo `validate` mantiqiga yaqin): layout, tile'lar, blok o'lchami, overview'lar,
    siqish. `valid=False` bo'lsa `errors` sababini aytadi; `warnings` — tavsiyalar."""
    errors, warnings = [], []
    with rasterio.open(path) as ds:
        ims = ds.tags(ns="IMAGE_STRUCTURE")
        bx, by = ds.block_shapes[0][1], ds.block_shapes[0][0]
        tiled = ds.profile.get("tiled", False) or (bx < ds.width and by < ds.height and bx == by)
        ovr = ds.overviews(1)
        info = {"driver": ds.driver, "layout": ims.get("LAYOUT"), "compression": ims.get("COMPRESSION"),
                "interleave": ims.get("INTERLEAVE"), "overview_resampling": ims.get("OVERVIEW_RESAMPLING"),
                "blocksize": [bx, by], "tiled": bool(tiled), "overviews": ovr, "width": ds.width,
                "height": ds.height, "count": ds.count, "dtype": ds.dtypes[0]}
    if info["driver"] != "GTiff":
        errors.append(f"GeoTIFF emas ({info['driver']}).")
    if info["layout"] != "COG":
        errors.append("IFD'lar COG tartibida emas (LAYOUT=COG yo'q).")
    big = max(info["width"], info["height"]) > BLOCKSIZE
    if big and not info["tiled"]:
        errors.append("Ichki tile'lar yo'q (striped).")
    if info["tiled"] and (bx != by or bx not in (256, 512)):
        errors.append(f"Blok o'lchami {bx}×{by}; 256 yoki 512 kutilgan.")
    if big and not ovr:
        errors.append("Overview'lar yo'q.")
    if not info["compression"]:
        warnings.append("Siqilmagan.")
    info.update(valid=not errors, errors=errors, warnings=warnings)
    return info
