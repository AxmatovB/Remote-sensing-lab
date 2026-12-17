"""Raster Analysis tool'lari (Processing Toolbox → "Raster Analysis").

id'lar (docs/API_CONTRACT.md §3): raster.clip, raster.merge, raster.mosaic, raster.reproject,
raster.resample, raster.calculator, raster.extract_bands, raster.composite, raster.statistics,
raster.cloudmask.

Hisoblash `app/engine/{rasterops,rastercalc,composite,cloudmask}.py` da; bu yerda faqat parametrlar,
tekshiruv, ta'limiy matn (edu) va natijani saqlash.
"""
from __future__ import annotations

import json
import re
from typing import Any

import numpy as np
from rasterio.transform import rowcol

from ..catalog.sensors import LANDSAT_QA_BITS, S2_SCL_CLASSES
from ..engine import cloudmask as cm
from ..engine import composite as comp
from ..engine import rastercalc, rasterops
from ..engine.grid import Grid, from_lonlat, to_lonlat
from ..engine.render import stats as array_stats
from .base import Output, Param, RasterData, Tool, ToolContext, ToolError, register

CAT = "Raster Analysis"
QA_NAMES = {"qa", "scl", "qa_pixel"}


# =============================================================== umumiy yordamchilar
# (tools/enhance.py va tools/indices.py ham shulardan foydalanadi)

def p_input(label: str = "Kirish rasteri", requires: list[str] | None = None, name: str = "input",
            required: bool = True, description: str = "") -> Param:
    return Param(name, "raster", label, description or "Qayta ishlanadigan raster dataset (kanallari nomlangan).",
                 required=required, requires_bands=requires)


def p_bands(description: str = "Bo'sh qoldirilsa — barcha kanallar ('qa' dan tashqari).") -> Param:
    return Param("bands", "bands", "Kanallar", description, default=None, required=False)


def meta_for(r: RasterData, band: str, /, **extra) -> dict:
    """Kirish kanali metadata nusxasi (+ o'zgartirishlar, masalan name=..., unit=...)."""
    for m in r.band_meta or []:
        if m.get("name") == band:
            d = dict(m)
            d.update(extra)
            return d
    d = {"name": band}
    d.update(extra)
    return d


def as_list(v: Any) -> list | None:
    """JSON/vergulli matn/ro'yxat → ro'yxat."""
    if v is None or v == "":
        return None
    if isinstance(v, (list, tuple)):
        return list(v)
    if isinstance(v, str):
        s = v.strip()
        try:
            j = json.loads(s)
            return j if isinstance(j, list) else [j]
        except json.JSONDecodeError:
            return [x.strip() for x in s.split(",") if x.strip()]
    return [v]


def int_list(v: Any, label: str) -> list[int] | None:
    lst = as_list(v)
    if lst is None:
        return None
    try:
        return [int(x) for x in lst]
    except (TypeError, ValueError) as e:
        raise ToolError(f"'{label}' butun sonlar ro'yxati bo'lishi kerak, masalan [3, 8, 9].") from e


def require_bands(ctx: ToolContext, label: str, needed: list[str], r: RasterData) -> None:
    """Ish vaqtida (parametrga bog'liq) kanal tekshiruvi — base.validate_band_requirements bilan bir xil uslub."""
    missing = [b for b in needed if b not in r.bands]
    if missing:
        raise ToolError(f"'{ctx.tool.name}' uchun '{label}' kirishida {', '.join(missing)} kanal(lar)i kerak, "
                        f"lekin tanlangan datasetda faqat: {', '.join(r.band_names) or '—'}.")


def selected_bands(ctx: ToolContext, r: RasterData, skip_qa: bool = True) -> list[str]:
    sel = as_list(ctx.params.get("bands"))
    if sel:
        sel = [str(b) for b in sel]
        require_bands(ctx, "Kanallar", sel, r)
        return sel
    names = [b for b in r.band_names if not (skip_qa and b.lower() in QA_NAMES)]
    if not names:
        raise ToolError("Datasetda qayta ishlanadigan kanal yo'q.")
    return names


def ops(fn, *a, **kw):
    """Engine xatolarini (OpsError, CalcError) foydalanuvchi xatosiga aylantiradi."""
    try:
        return fn(*a, **kw)
    except (rasterops.OpsError, rastercalc.CalcError) as e:
        raise ToolError(str(e)) from e


def step(ctx: ToolContext, i: int, n: int, msg: str | None = None, lo: float = 5, hi: float = 90) -> None:
    ctx.check_cancelled()
    ctx.progress(lo + (hi - lo) * i / max(1, n), msg)


def lonlat_to_pixel(grid: Grid, lon: float, lat: float) -> tuple[int, int]:
    x, y = from_lonlat(grid.crs, lon, lat)
    row, col = rowcol(grid.transform, x, y)
    if not (0 <= row < grid.height and 0 <= col < grid.width):
        raise ToolError(f"Nuqta ({lon:.5f}, {lat:.5f}) raster chegarasidan tashqarida.")
    return int(row), int(col)


def pixel_lonlat(grid: Grid, row: int, col: int) -> tuple[float, float]:
    x, y = grid.transform @ (col + 0.5, row + 0.5)
    return to_lonlat(grid.crs, x, y)


def median_pixel(arr: np.ndarray) -> tuple[int, int] | None:
    """Qiymati mediana(arr)ga eng yaqin bo'lgan piksel (row, col)."""
    m = np.isfinite(arr)
    if not m.any():
        return None
    med = float(np.median(arr[m]))
    d = np.where(m, np.abs(arr - med), np.inf)
    r, c = np.unravel_index(int(np.argmin(d)), arr.shape)
    return int(r), int(c)


def clean_stats(arr: np.ndarray, bins: int = 50, rng=None, percentiles=(2, 25, 50, 75, 98)) -> dict:
    m = np.isfinite(arr)
    st = array_stats(arr, m, bins=bins, rng=rng)
    if st.get("count"):
        v = arr[m]
        st["percentiles"] = {str(p): float(x) for p, x in zip(percentiles, np.percentile(v, list(percentiles)))}
    return st


def jsonable(v: Any) -> Any:
    """Hisobotni qat'iy JSON ga keltiradi: NaN/inf → None, numpy turlari → Python turlari."""
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    if isinstance(v, np.ndarray):
        return jsonable(v.tolist())
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        f = float(v)
        return f if np.isfinite(f) else None
    return v


def report(ctx: ToolContext, key: str, value: Any) -> None:
    ctx.report(key, jsonable(value))


def sanitize_name(s: str, default: str) -> str:
    s = re.sub(r"[^0-9a-zA-Z_]+", "_", str(s or "").strip()).strip("_").lower()
    if not s:
        s = default
    if s[0].isdigit():
        s = "b_" + s
    return s[:40]


def provenance_collection(r: RasterData) -> str:
    return str(r.provenance.get("collection") or "")


# =============================================================== raster.clip
def _run_clip(ctx: ToolContext) -> None:
    r = ctx.raster("input")
    mask = ctx.inputs.get("mask")
    src = "vector"
    if not isinstance(mask, dict):
        mask = ctx.params.get("aoi")
        src = "aoi"
    if isinstance(mask, str):
        try:
            mask = json.loads(mask)
        except json.JSONDecodeError as e:
            raise ToolError("AOI GeoJSON formatida emas.") from e
    if not isinstance(mask, dict):
        raise ToolError("Kesish uchun poligon kerak: 'Maska (vektor)' yoki 'AOI' ni tanlang.")
    geom = ops(rasterops.geometry_from_geojson, mask)
    ctx.progress(10, "Poligon raster proyeksiyasiga o'tkazilmoqda")
    bands, grid, inside, info = ops(rasterops.clip, r.bands, r.grid, geom, crop=bool(ctx.params.get("crop", True)),
                                    all_touched=bool(ctx.params.get("all_touched", False)))
    ctx.check_cancelled()
    ctx.progress(70, f"Kesildi: {grid.width}×{grid.height} piksel")
    ctx.save_raster("clipped", bands, grid, band_meta=[meta_for(r, n) for n in bands], label=f"{r.name} (clip)")
    report(ctx, "clip", {"mask_source": src, "crs": grid.crs, "width": grid.width, "height": grid.height,
                        "pixels_inside": info["inside_pixels"], "area_km2": info["area_km2"],
                        "valid_pixels": int(np.any(np.stack([np.isfinite(a) for a in bands.values()]), axis=0).sum()),
                        "cropped": bool(ctx.params.get("crop", True)), "all_touched": bool(ctx.params.get("all_touched", False)),
                        "window": info["window"]})
    ctx.progress(100, "Tayyor")


register(Tool(
    id="raster.clip", category=CAT, name="Poligon bo'yicha kesish (Clip raster by mask)",
    description="Rasterni poligon (AOI yoki vektor qatlam) bo'yicha kesadi; poligondan tashqaridagi piksellar NaN (nodata) bo'ladi.",
    params=[
        p_input(),
        Param("mask", "vector", "Maska (vektor)", "Poligon(lar) — GeoJSON FeatureCollection/Feature/Polygon, EPSG:4326. "
              "Bir nechta poligon birlashtiriladi.", required=False),
        Param("aoi", "aoi", "AOI", "Maska berilmasa — joriy AOI poligoni ishlatiladi.", required=False),
        Param("crop", "bool", "Chegaragacha qisqartirish (crop to extent)",
              "Yoqilgan bo'lsa natija poligonning tashqi to'rtburchagigacha kichraytiriladi.", default=True, required=False),
        Param("all_touched", "bool", "Chegaradagi barcha piksellar (all touched)",
              "O'chirilgan: faqat markazi poligon ichida bo'lgan piksellar. Yoqilgan: poligon chizig'i tekkan har bir piksel.",
              default=False, required=False, advanced=True),
    ],
    outputs=[Output("clipped", "raster", "Kesilgan raster"), Output("report", "report", "Hisobot")],
    run=_run_clip,
    edu={
        "what": "Clip — rasterdan faqat kerakli hudud (poligon) ichidagi piksellarni qoldirish.",
        "why": "Tahlil faqat o'rganilayotgan hududga tegishli bo'lishi kerak: statistikalar, sinflar maydoni va "
               "indeks o'rtachalari AOI tashqarisidagi piksellar bilan buzilmaydi; fayl hajmi ham kamayadi.",
        "inputs": "Raster (istalgan kanallar) va poligon — vektor qatlam yoki AOI (EPSG:4326). Poligon avtomatik "
                  "raster proyeksiyasiga (masalan UTM 42N, EPSG:32642) o'tkaziladi.",
        "formula": "piksel(i,j) = qiymat, agar piksel markazi poligon ichida bo'lsa; aks holda NaN. "
                   "'All touched' rejimida poligon chegarasi tekkan piksellar ham ichkari hisoblanadi.",
        "interpretation": "Natija xaritada faqat poligon shaklida ko'rinadi. Hisobotdagi maydon = ichkaridagi piksellar soni × piksel maydoni.",
        "limitations": "Piksel chegaralari poligon chizig'iga to'liq mos kelmaydi (10 m piksel — chegara ±5 m aniqlikda). "
                       "Kichik poligonlar uchun 'all touched' maydonni oshirib ko'rsatadi.",
        "references": ["GDAL gdalwarp -cutline: https://gdal.org/programs/gdalwarp.html",
                       "rasterio.features.geometry_mask: https://rasterio.readthedocs.io/en/stable/api/rasterio.features.html"],
    },
))


# =============================================================== raster.reproject
RESAMPLING_OPTIONS = [
    {"value": "nearest", "label": "Nearest neighbour (eng yaqin qo'shni)"},
    {"value": "bilinear", "label": "Bilinear (4 qo'shni, chiziqli)"},
    {"value": "cubic", "label": "Cubic (16 qo'shni, kubik)"},
    {"value": "average", "label": "Average (o'rtacha)"},
    {"value": "mode", "label": "Mode (eng ko'p uchraydigan qiymat)"},
]


def _warp_all(ctx: ToolContext, r: RasterData, dst: Grid, method: str) -> tuple[dict, list[str]]:
    out, forced = {}, []
    names = r.band_names
    for i, n in enumerate(names):
        step(ctx, i, len(names), f"{n} kanali qayta namunalanmoqda")
        mt = method
        if rasterops.is_categorical(n, meta_for(r, n)) and method not in ("nearest", "mode"):
            mt = "nearest"
            forced.append(n)
        out[n] = rasterops.warp_band(r.bands[n], r.grid, dst, mt)
    return out, forced


def _run_reproject(ctx: ToolContext) -> None:
    r = ctx.raster("input")
    dst_crs = ops(rasterops.parse_crs, ctx.params.get("target_crs") or "EPSG:4326")
    res = ctx.params.get("resolution")
    res = float(res) if res not in (None, "", 0) else None
    geo = rasterops.crs_is_geographic(dst_crs)
    if res is not None:
        if geo and res > 1:
            raise ToolError(f"{dst_crs} geografik (graduslarda) — piksel o'lchami ham graduslarda bo'lishi kerak "
                            "(masalan, 10 m ≈ 0.00009°). Bo'sh qoldirsangiz avtomatik hisoblanadi.")
        if not geo and res < 0.01:
            raise ToolError(f"{dst_crs} metrlarda — piksel o'lchami juda kichik ({res}). Masalan 10 yoki 30 kiriting.")
    method = ctx.params.get("resampling") or "bilinear"
    dst = rasterops.target_grid_reproject(r.grid, dst_crs, res, align=bool(ctx.params.get("align", True)))
    if dst.width * dst.height > 200_000_000:
        raise ToolError("Natija juda katta bo'lib ketadi (200 mln pikseldan ortiq). Piksel o'lchamini kattalashtiring.")
    ctx.log(f"{r.grid.crs} → {dst_crs}, {dst.width}×{dst.height}, piksel {dst.transform.a:.6g}")
    bands, forced = _warp_all(ctx, r, dst, method)
    ctx.save_raster("reprojected", bands, dst, band_meta=[meta_for(r, n) for n in bands], label=f"{r.name} ({dst_crs})")
    report(ctx, "reproject", {"source_crs": r.grid.crs, "target_crs": dst_crs, "source_pixel": r.grid.res,
                             "target_pixel": [dst.transform.a, -dst.transform.e], "width": dst.width, "height": dst.height,
                             "resampling": method, "nearest_forced_for": forced,
                             "units": "graduslar" if geo else "metrlar"})
    ctx.progress(100, "Tayyor")


register(Tool(
    id="raster.reproject", category=CAT, name="Qayta proyeksiyalash (Reproject / Warp)",
    description="Rasterni boshqa koordinata tizimiga (CRS) o'tkazadi, masalan UTM 42N → WGS 84 (EPSG:4326).",
    params=[
        p_input(),
        Param("target_crs", "string", "Maqsad CRS", "EPSG kodi: masalan EPSG:4326 (WGS 84 graduslar), EPSG:32642 "
              "(UTM 42N, Toshkent), EPSG:3857 (Web Mercator).", default="EPSG:4326"),
        Param("resolution", "number", "Piksel o'lchami", "Maqsad CRS birligida (metr yoki gradus). Bo'sh — avtomatik "
              "(asl o'lchamga teng maydon).", default=None, required=False, min=0),
        Param("resampling", "enum", "Qayta namunalash usuli", "Uzluksiz qiymatlar (reflectance, indeks) uchun bilinear/cubic; "
              "sinf rasterlari uchun nearest yoki mode.", default="bilinear", options=RESAMPLING_OPTIONS),
        Param("align", "bool", "Gridni piksel o'lchamiga moslash (-tap)", "Chegaralar piksel o'lchamiga karrali bo'ladi — "
              "boshqa rasterlar bilan piksellar ustma-ust tushadi.", default=True, required=False, advanced=True),
    ],
    outputs=[Output("reprojected", "raster", "Qayta proyeksiyalangan raster"), Output("report", "report", "Hisobot")],
    run=_run_reproject,
    edu={
        "what": "Reprojection — har bir piksel koordinatasini bir xarita proyeksiyasidan boshqasiga o'tkazish va yangi "
                "gridni qayta namunalash (resampling).",
        "why": "Turli manbadagi ma'lumotlarni ustma-ust qo'yish uchun ular bitta CRS'da bo'lishi kerak. Masofa va maydon "
               "o'lchash uchun metrli proyeksiya (UTM) kerak; veb-xaritalar EPSG:3857 da ishlaydi.",
        "inputs": "Raster va maqsad CRS (EPSG kodi). Sentinel-2 va Landsat sahnalari UTM proyeksiyasida keladi "
                  "(Toshkent — UTM 42N, EPSG:32642).",
        "formula": "Har bir yangi piksel markazi (x′, y′) → teskari transformatsiya bilan asl rasterdagi (x, y) → "
                   "qiymat resampling usuli bilan olinadi: nearest — eng yaqin piksel; bilinear — 4 qo'shnining masofaga "
                   "ko'ra o'rtachasi; cubic — 16 qo'shni.",
        "interpretation": "Natija boshqa CRS'da, piksel soni va shakli o'zgaradi. EPSG:4326 da piksel graduslarda — "
                          "41° kenglikda 1° uzunlik ≈ 84 km, 1° kenglik ≈ 111 km, ya'ni piksellar kvadrat emas.",
        "limitations": "Har bir qayta namunalash ma'lumotni biroz o'zgartiradi (bilinear silliqlaydi). Ko'p marta "
                       "reproject qilmang. Sinf/QA kanallari avtomatik nearest bilan o'tkaziladi.",
        "references": ["GDAL gdalwarp: https://gdal.org/programs/gdalwarp.html", "EPSG registry: https://epsg.io",
                       "Snyder J.P., 1987. Map Projections — A Working Manual. USGS PP 1395."],
    },
))


# =============================================================== raster.resample
def _run_resample(ctx: ToolContext) -> None:
    r = ctx.raster("input")
    res = float(ctx.params["pixel_size"])
    if rasterops.crs_is_geographic(r.grid.crs) and res > 1:
        raise ToolError("Raster CRS geografik (graduslarda) — piksel o'lchamini ham graduslarda kiriting.")
    method = ctx.params.get("method") or "average"
    dst = rasterops.target_grid_resample(r.grid, res)
    if dst.width * dst.height > 200_000_000:
        raise ToolError("Natija juda katta (200 mln pikseldan ortiq). Piksel o'lchamini kattalashtiring.")
    factor = res / r.grid.res
    if factor < 1 and method in ("average", "mode"):
        ctx.log("Piksel kichraytirilmoqda (upsampling): average/mode bu holda nearest kabi ishlaydi.", "warning")
    bands, forced = _warp_all(ctx, r, dst, method)
    ctx.save_raster("resampled", bands, dst, band_meta=[meta_for(r, n) for n in bands], label=f"{r.name} ({res:g})")
    report(ctx, "resample", {"source_pixel": r.grid.res, "target_pixel": res, "factor": round(factor, 4),
                            "direction": "downsampling (kattalashtirish)" if factor > 1 else "upsampling (kichraytirish)",
                            "method": method, "nearest_forced_for": forced, "width": dst.width, "height": dst.height})
    ctx.progress(100, "Tayyor")


register(Tool(
    id="raster.resample", category=CAT, name="Piksel o'lchamini o'zgartirish (Resample)",
    description="Rasterni shu CRS'da yangi piksel o'lchamiga keltiradi (masalan 10 m → 20 m yoki 30 m).",
    params=[
        p_input(),
        Param("pixel_size", "number", "Yangi piksel o'lchami", "CRS birligida (UTM uchun metr). Masalan 20 yoki 30.",
              default=20, min=0.000001, max=100000),
        Param("method", "enum", "Usul", "Kattalashtirishda (10→20 m) average tavsiya etiladi; sinf rasterlari uchun nearest/mode.",
              default="average", options=RESAMPLING_OPTIONS),
    ],
    outputs=[Output("resampled", "raster", "Qayta namunalangan raster"), Output("report", "report", "Hisobot")],
    run=_run_resample,
    edu={
        "what": "Resampling — piksel o'lchamini o'zgartirish: bir nechta kichik pikseldan bitta katta piksel yasash "
                "(downsampling) yoki aksincha (upsampling).",
        "why": "Turli sensorlarni (Sentinel-2 10 m va Landsat 30 m) yoki bir sensorning turli kanallarini (S2 da B11 20 m) "
               "bitta gridga keltirish; hisoblashni tezlashtirish.",
        "inputs": "Raster va yangi piksel o'lchami (CRS birligida).",
        "formula": "average: yangi piksel = ichiga tushgan eski piksellar o'rtachasi (10→20 m da 2×2 blok o'rtachasi). "
                   "nearest: markazga eng yaqin eski piksel qiymati. mode: eng ko'p uchragan qiymat. "
                   "bilinear/cubic: qo'shni piksellardan interpolatsiya.",
        "interpretation": "Sinf rasterlari (yer qoplami, SCL) uchun NEAREST yoki MODE ishlating: o'rtacha yoki interpolatsiya "
                          "qilingan sinf kodi ma'nosiz (4 = o'simlik, 6 = suv — ularning o'rtachasi 5 'ochiq yer' emas!). "
                          "Reflectance va indekslar uchun average (kattalashtirishda) yoki bilinear (kichraytirishda).",
        "limitations": "Upsampling yangi detal qo'shmaydi — 20 m kanalni 10 m ga o'tkazish uni aniqroq qilmaydi. "
                       "Downsampling mayda obyektlarni (tor yo'l, kichik hovuz) yo'qotadi.",
        "references": ["GDAL resampling methods: https://gdal.org/programs/gdalwarp.html#cmdoption-gdalwarp-r",
                       "Richards J.A., 2013. Remote Sensing Digital Image Analysis, 5th ed., §2.18 (resampling)."],
    },
))


# =============================================================== raster.mosaic / raster.merge
MOSAIC_METHODS = [
    {"value": "first", "label": "First — birinchi raster ustun"},
    {"value": "last", "label": "Last — oxirgi raster ustun"},
    {"value": "mean", "label": "Mean — o'rtacha"},
    {"value": "min", "label": "Min — eng kichik"},
    {"value": "max", "label": "Max — eng katta"},
]


def _collect_rasters(ctx: ToolContext) -> list[RasterData]:
    rs = [ctx.inputs.get(f"raster_{i}") for i in range(1, 5)]
    rs = [x for x in rs if isinstance(x, RasterData)]
    if len(rs) < 2:
        raise ToolError("Kamida ikkita raster tanlang (Raster 1 va Raster 2).")
    return rs


def _spatial_mosaic(ctx: ToolContext, rs: list[RasterData], method: str, resampling: str, out_name: str, label: str):
    names = ops(rasterops.common_bands, [r.band_names for r in rs], [r.name for r in rs])
    dst = ops(rasterops.union_grid, [r.grid for r in rs])
    ctx.log(f"Umumiy grid: {dst.crs}, {dst.width}×{dst.height}, piksel {dst.transform.a:g}")
    out, coverage = {}, None
    for i, n in enumerate(names):
        step(ctx, i, len(names), f"{n} kanali birlashtirilmoqda")
        cat = rasterops.is_categorical(n, meta_for(rs[0], n))
        mt = "nearest" if cat else resampling
        arrs = [rasterops.warp_band(r.bands[n], r.grid, dst, mt) for r in rs]
        if coverage is None:
            coverage = [np.isfinite(a) for a in arrs]
        bm = method
        if cat and method in ("mean",):
            bm = "first"
        out[n] = rasterops.mosaic_band(arrs, bm)
    cnt = np.sum(coverage, axis=0)
    ctx.save_raster(out_name, out, dst, band_meta=[meta_for(rs[0], n) for n in names], label=label)
    return dst, {"inputs": [{"name": r.name, "crs": r.grid.crs, "pixel": r.grid.res,
                             "valid_pixels_on_grid": int(c.sum())} for r, c in zip(rs, coverage)],
                 "overlap_pixels": int((cnt >= 2).sum()), "covered_pixels": int((cnt >= 1).sum()),
                 "grid": {"crs": dst.crs, "width": dst.width, "height": dst.height, "pixel": dst.transform.a},
                 "method": method, "resampling": resampling, "bands": names}


def _run_mosaic(ctx: ToolContext) -> None:
    rs = _collect_rasters(ctx)
    method = ctx.params.get("method") or "first"
    _, rep = _spatial_mosaic(ctx, rs, method, ctx.params.get("resampling") or "nearest", "mosaic", "Mozaika")
    report(ctx, "mosaic", rep)
    ctx.progress(100, "Tayyor")


def _run_merge(ctx: ToolContext) -> None:
    rs = _collect_rasters(ctx)
    mode = ctx.params.get("mode") or "spatial"
    resampling = ctx.params.get("resampling") or "nearest"
    if mode == "spatial":
        _, rep = _spatial_mosaic(ctx, rs, "first", resampling, "merged", "Birlashtirilgan (merge)")
        rep["mode"] = "spatial"
        report(ctx, "merge", rep)
        ctx.progress(100, "Tayyor")
        return
    # stack: barcha kanallar birinchi raster gridida, bitta datasetga
    dst = rs[0].grid
    new_names = rasterops.stack_names([r.band_names for r in rs])
    total = sum(len(x) for x in new_names)
    out, meta, k, renamed = {}, [], 0, {}
    for r, names in zip(rs, new_names):
        for old, new in zip(r.band_names, names):
            step(ctx, k, total, f"{r.name}: {old} → {new}")
            k += 1
            same = r.grid == dst
            mt = "nearest" if (same or rasterops.is_categorical(old, meta_for(r, old))) else resampling
            out[new] = r.bands[old].astype("float32", copy=True) if same else rasterops.warp_band(r.bands[old], r.grid, dst, mt)
            meta.append(meta_for(r, old, name=new, source=r.name, source_band=old))
            if new != old:
                renamed[f"{r.name}:{old}"] = new
    ctx.save_raster("merged", out, dst, band_meta=meta, label="Kanallar to'plami (layer stack)")
    report(ctx, "merge", {"mode": "stack", "bands": list(out), "renamed": renamed,
                         "grid": {"crs": dst.crs, "width": dst.width, "height": dst.height, "pixel": dst.res}})
    ctx.progress(100, "Tayyor")


def _raster_slots(n_required: int = 2) -> list[Param]:
    return [Param(f"raster_{i}", "raster", f"Raster {i}",
                  "Birinchi raster CRS va piksel o'lchamini belgilaydi." if i == 1 else "Ixtiyoriy." if i > n_required else "",
                  required=i <= n_required) for i in range(1, 5)]


_RESAMPLING_ADV = Param("resampling", "enum", "Qayta namunalash", "Kirishlar turli CRS/gridda bo'lsa ishlatiladi. "
                        "Grid bir xil bo'lsa nearest qiymatlarni aynan saqlaydi.", default="nearest",
                        options=RESAMPLING_OPTIONS[:3], required=False, advanced=True)

register(Tool(
    id="raster.mosaic", category=CAT, name="Mozaika (Mosaic)",
    description="2–4 ta qo'shni yoki ustma-ust tushgan rasterni bitta qamrovli rasterga birlashtiradi.",
    params=_raster_slots() + [
        Param("method", "enum", "Ustma-ust joyda qiymat", "Bir nechta raster qoplagan pikselda qaysi qiymat olinadi.",
              default="first", options=MOSAIC_METHODS),
        _RESAMPLING_ADV,
    ],
    outputs=[Output("mosaic", "raster", "Mozaika"), Output("report", "report", "Hisobot")],
    run=_run_mosaic,
    edu={
        "what": "Mosaicking — bir nechta tasvirni (masalan, qo'shni Sentinel-2 tile'lari yoki ikki sana) bitta "
                "uzluksiz rasterga yig'ish.",
        "why": "AOI bitta sahnaga sig'masa (Toshkent viloyati 2 ta MGRS tile'da) yoki bulutli joylarni boshqa sanadagi "
               "toza piksellar bilan to'ldirish uchun.",
        "inputs": "2–4 raster, kanal nomlari bir xil bo'lishi shart. Barchasi birinchi raster CRS va piksel o'lchamiga "
                  "keltiriladi; natija hammasini qamrab oladi.",
        "formula": "Ustma-ust pikselda: first/last — birinchi/oxirgi rasterning NaN bo'lmagan qiymati; mean — NaN bo'lmagan "
                   "qiymatlar o'rtachasi; min/max — eng kichik/katta. Hech biri qoplamagan joy — NaN.",
        "interpretation": "Hisobotda har bir kirish qoplagan piksellar va ustma-ust (overlap) piksellar soni bor. "
                          "Turli sanalar mozaikasida chegara 'chok' (seam) ko'rinishi mumkin — fenologiya va yorug'lik farqi.",
        "limitations": "Turli sanadagi tasvirlarda radiometrik farq bor (quyosh balandligi, atmosfera). Max NDVI kabi "
                       "kompozitlar bulutsiz piksel tanlash uchun foydali, lekin aralash sanali natija beradi. "
                       "QA kanali uchun mean ishlatilmaydi (first olinadi).",
        "references": ["GDAL gdal_merge / gdalbuildvrt: https://gdal.org/programs/gdalbuildvrt.html",
                       "Holben B.N., 1986. Characteristics of maximum-value composite images from temporal AVHRR data. IJRS 7(11)."],
    },
))

register(Tool(
    id="raster.merge", category=CAT, name="Birlashtirish (Merge / Layer stack)",
    description="Rasterlarni birlashtiradi: 'spatial' — hududlar bo'yicha (gdal_merge kabi), 'stack' — barcha kanallarni bitta "
                "datasetga (layer stacking, masalan reflectance + NDVI klassifikatsiya uchun).",
    params=_raster_slots() + [
        Param("mode", "enum", "Rejim", "spatial: kanal nomlari bir xil, natija hammasini qamraydi (ustma-ust joyda Raster 1 ustun). "
              "stack: kanallar ketma-ket qo'shiladi, takror nomlarga _2, _3 qo'shiladi.", default="spatial",
              options=[{"value": "spatial", "label": "Spatial (hududlar bo'yicha)"},
                       {"value": "stack", "label": "Stack (kanallarni yig'ish)"}]),
        _RESAMPLING_ADV,
    ],
    outputs=[Output("merged", "raster", "Birlashtirilgan raster"), Output("report", "report", "Hisobot")],
    run=_run_merge,
    edu={
        "what": "Merge — bir nechta rasterni bitta faylga yig'ish. Ikki xil ma'noda: hududlar bo'yicha (mozaika) yoki "
                "kanallar bo'yicha (layer stack).",
        "why": "Spatial: qo'shni tasvirlarni birlashtirish. Stack: klassifikatsiya uchun turli manbadagi qatlamlarni "
               "(reflectance, NDVI, NDBI, DEM) bitta ko'p kanalli rasterga keltirish.",
        "inputs": "2–4 raster. Spatial rejimda kanal nomlari bir xil bo'lishi kerak. Stack rejimida natija Raster 1 gridida.",
        "formula": "Spatial: ustma-ust joyda Raster 1 (keyin 2, 3, 4) qiymati olinadi. Stack: natija kanallari = "
                   "R1 kanallari + R2 kanallari + … (gridga keltirilgan).",
        "interpretation": "Stack natijasida masalan [blue, green, red, nir, ndvi] — klassifikator har pikselda 5 ta belgi ko'radi.",
        "limitations": "Stack'da kirishlar boshqa gridda bo'lsa qayta namunalanadi. Turli birlikdagi qatlamlar (reflectance 0..1 "
                       "va balandlik metrda) masofaga asoslangan klassifikatorlar uchun normallashtirishni talab qiladi.",
        "references": ["GDAL gdal_merge: https://gdal.org/programs/gdal_merge.html (-separate = stack)"],
    },
))


# =============================================================== raster.calculator
def _run_calculator(ctx: ToolContext) -> None:
    r = ctx.raster("input")
    expr = str(ctx.params.get("expression") or "")
    tree, used = ops(rastercalc.parse, expr, r.band_names)
    out_name = sanitize_name(ctx.params.get("output_name"), "calc")
    ctx.progress(20, f"Ifoda tekshirildi. Kanallar: {', '.join(sorted(used)) or '—'}")
    ctx.check_cancelled()
    def _chunk(f: float) -> None:
        ctx.check_cancelled()
        ctx.progress(20 + 50 * f)
    res = ops(rastercalc.evaluate, expr, {k: r.bands[k] for k in used}, (r.grid.height, r.grid.width), on_chunk=_chunk)
    res[~r.valid] = np.nan
    ctx.progress(70, "Hisoblandi")
    st = clean_stats(res)
    finite = res[np.isfinite(res)]
    binary = finite.size > 0 and np.all(np.isin(finite, [0.0, 1.0]))
    style = ({"type": "singleband", "band": out_name, "min": 0, "max": 1, "cmap": "gray"} if binary else
             {"type": "singleband", "band": out_name, "min": st.get("p2", 0), "max": st.get("p98", 1), "cmap": "viridis"})
    ctx.save_raster("result", {out_name: res}, r.grid, band_meta=[{"name": out_name, "description": expr}], style=style,
                    label=out_name)
    sample = None
    mp = median_pixel(res)
    if mp:
        rr, cc = mp
        vals = {k: float(r.bands[k][rr, cc]) for k in sorted(used)}
        lon, lat = pixel_lonlat(r.grid, rr, cc)
        sample = {"row": rr, "col": cc, "lon": lon, "lat": lat, "inputs": vals, "value": float(res[rr, cc]),
                  "summary": ", ".join(f"{k} = {v:.4f}" for k, v in vals.items()) + f" → {expr} = {float(res[rr, cc]):.4f}"}
    report(ctx, "calculator", {"expression": expr, "bands_used": sorted(used), "output_band": out_name,
                              "binary": bool(binary), "nan_pixels_in_valid_area": int((~np.isfinite(res) & r.valid).sum()),
                              "stats": st, "sample_pixel": sample})
    ctx.progress(100, "Tayyor")


register(Tool(
    id="raster.calculator", category=CAT, name="Raster kalkulyator (Raster Calculator)",
    description="Kanal nomlari ustida matematik ifoda hisoblaydi: masalan (nir - red) / (nir + red) yoki where(nir > 0.3, 1, 0).",
    params=[
        p_input(),
        Param("expression", "expression", "Ifoda", "Kanal nomlari (blue, red, nir, swir16 ...), sonlar, + - * / **, "
              "taqqoslash (> >= < <= == !=), mantiq (& | ~) va funksiyalar: where, sqrt, log, log10, exp, abs, minimum, "
              "maximum, clip, isnan. 0 ga bo'lish → NaN.", default="(nir - red) / (nir + red)"),
        Param("output_name", "string", "Natija kanali nomi", "Lotin harflari, raqam va _ (masalan ndvi_custom).",
              default="calc", required=False),
    ],
    outputs=[Output("result", "raster", "Natija"), Output("report", "report", "Hisobot")],
    run=_run_calculator,
    edu={
        "what": "Raster calculator — har bir piksel uchun bir xil formulani kanallar qiymatlari ustida hisoblash (map algebra).",
        "why": "Har qanday indeks, chegaraviy klassifikatsiya (threshold), maska yoki kanallar nisbatini o'zingiz yozishingiz mumkin.",
        "inputs": "Bitta raster va ifoda. Ifodada kanal nomlari o'zgaruvchi sifatida ishlatiladi.",
        "formula": "Misollar: NDVI = (nir - red) / (nir + red);  suv maskasi = where((green - nir) / (green + nir) > 0, 1, 0);  "
                   "yorqinlik = (red + green + blue) / 3;  ikki shart = (ndvi > 0.3) & (swir16 < 0.25).",
        "interpretation": "Taqqoslash natijasi 1 (rost) yoki 0 (yolg'on). Hisobotda medianaga yaqin piksel misolida "
                          "kanal qiymatlari va natija ko'rsatiladi.",
        "limitations": "Xavfsizlik uchun faqat ro'yxatdagi amallar va funksiyalar mumkin (Python kodi bajarilmaydi). "
                       "NaN bilan taqqoslash 0 beradi. Kanal nomlari Python identifikatori bo'lishi kerak.",
        "references": ["Tomlin C.D., 1990. Geographic Information Systems and Cartographic Modeling (Map Algebra). Prentice Hall.",
                       "QGIS Raster Calculator: https://docs.qgis.org/latest/en/docs/user_manual/working_with_raster/raster_analysis.html"],
    },
))


# =============================================================== raster.extract_bands
def _run_extract(ctx: ToolContext) -> None:
    r = ctx.raster("input")
    sel = [str(b) for b in (as_list(ctx.params.get("bands")) or [])]
    if not sel:
        raise ToolError("Kamida bitta kanal tanlang.")
    if len(set(sel)) != len(sel):
        raise ToolError("Kanallar takrorlanmasligi kerak.")
    require_bands(ctx, "Kanallar", sel, r)
    out = {n: r.bands[n].astype("float32", copy=True) for n in sel}
    ctx.save_raster("extracted", out, r.grid, band_meta=[meta_for(r, n) for n in sel], label=f"{r.name} [{', '.join(sel)}]")
    report(ctx, "extract", {"bands": sel, "dropped": [b for b in r.band_names if b not in sel]})
    ctx.progress(100, "Tayyor")


register(Tool(
    id="raster.extract_bands", category=CAT, name="Kanallarni ajratish (Extract bands)",
    description="Rasterdan tanlangan kanallarni (tartib bilan) yangi datasetga ajratadi.",
    params=[p_input(), Param("bands", "bands", "Kanallar", "Qoldiriladigan kanallar, tanlangan tartibda.")],
    outputs=[Output("extracted", "raster", "Ajratilgan kanallar"), Output("report", "report", "Hisobot")],
    run=_run_extract,
    edu={
        "what": "Band subset — ko'p kanalli rasterdan faqat kerakli kanallarni olish.",
        "why": "Fayl hajmini kamaytirish, mozaika uchun kanallarni bir xillashtirish, klassifikatsiyaga faqat foydali "
               "kanallarni berish (masalan, 60 m li coastal kanalini olib tashlash).",
        "inputs": "Raster va kanallar ro'yxati.",
        "formula": "Natija = [kanal_1, kanal_2, …] — qiymatlar o'zgarmaydi.",
        "interpretation": "Kanal nomlari va metadata (to'lqin uzunligi va h.k.) saqlanadi.",
        "limitations": "Yo'q kanal tanlansa xato beriladi.",
        "references": ["GDAL gdal_translate -b: https://gdal.org/programs/gdal_translate.html"],
    },
))


# =============================================================== raster.composite
PRESET_OPTIONS = [{"value": k, "label": v["label"]} for k, v in comp.S2_PRESETS.items()] + \
                 [{"value": "custom", "label": "Custom — o'zim tanlayman"}]
STRETCH_OPTIONS = [
    {"value": "percentile", "label": "Percentile (p_low..p_high)"},
    {"value": "minmax", "label": "Min–max"},
    {"value": "stddev", "label": "O'rtacha ± 2σ (standard deviation)"},
    {"value": "fixed", "label": "Belgilangan oraliq (vmin..vmax)"},
]


def _run_composite(ctx: ToolContext) -> None:
    r = ctx.raster("input")
    preset = ctx.params.get("preset") or "natural"
    is_landsat = provenance_collection(r).startswith("landsat")
    presets = comp.LANDSAT_PRESETS if is_landsat else comp.S2_PRESETS
    if preset == "custom":
        order = [ctx.params.get("red_band"), ctx.params.get("green_band"), ctx.params.get("blue_band")]
        if not all(order):
            raise ToolError("Custom kompozit uchun R, G va B kanallarini tanlang.")
        order = [str(x) for x in order]
        label = f"{order[0]}-{order[1]}-{order[2]} (custom)"
    else:
        order = list(presets[preset]["bands"])
        label = presets[preset]["label"]
    require_bands(ctx, "Kirish rasteri", order, r)
    method = ctx.params.get("stretch") or "percentile"
    kw = dict(method=method, p_low=float(ctx.params.get("p_low", 2) or 0), p_high=float(ctx.params.get("p_high", 98) or 100),
              vmin=ctx.params.get("vmin"), vmax=ctx.params.get("vmax"), keep_nan=True)
    if method == "percentile" and kw["p_low"] >= kw["p_high"]:
        raise ToolError("p_low p_high dan kichik bo'lishi kerak.")
    out_names = rasterops.stack_names([order])[0]
    chans, lims = {}, []
    for i, (src, dst, ch) in enumerate(zip(order, out_names, "RGB")):
        step(ctx, i, 3, f"{ch} ← {src}")
        s, lim = comp.stretch(r.bands[src], r.valid, **kw)
        s[~r.valid] = np.nan
        chans[dst] = s
        lims.append({"channel": ch, "band": src, **lim})
    eight = bool(ctx.params.get("visual_8bit", False))
    meta = [meta_for(r, src, name=dst, channel=ch, unit="0..255 (8-bit display)" if eight else "0..1 (stretched, display)")
            for src, dst, ch in zip(order, out_names, "RGB")]
    if eight:
        u8 = {}
        for n, a in chans.items():
            b = np.zeros(a.shape, np.uint8)
            m = np.isfinite(a)
            b[m] = (1 + np.round(a[m] * 254)).astype(np.uint8)
            u8[n] = b
        style = {"type": "rgb", "bands": out_names, "min": [1, 1, 1], "max": [255, 255, 255]}
        ctx.save_raster("composite", u8, r.grid, band_meta=meta, style=style, nodata=0, dtype="uint8", label=label)
    else:
        style = {"type": "rgb", "bands": out_names, "min": [0, 0, 0], "max": [1, 1, 1]}
        ctx.save_raster("composite", chans, r.grid, band_meta=meta, style=style, label=label)
    report(ctx, "composite", {"preset": preset, "label": label, "rgb_bands": order, "stretch": lims,
                             "explanation": comp.PRESET_INFO.get(preset, "Custom kombinatsiya."),
                             "sensor_labels": "Landsat" if is_landsat else "Sentinel-2", "output_8bit": eight})
    ctx.progress(100, "Tayyor")


register(Tool(
    id="raster.composite", category=CAT, name="RGB kompozit (Band combination)",
    description="Uchta kanalni qizil, yashil va ko'k ekranga berib rang kompozit yasaydi (tabiiy rang, CIR, SWIR, qishloq "
                "xo'jaligi, geologiya, shahar yoki o'zingiz tanlagan).",
    params=[
        p_input(description="Ko'p kanalli raster. Kerakli kanallar tanlangan kombinatsiyaga bog'liq (masalan CIR: nir, red, green)."),
        Param("preset", "enum", "Kombinatsiya", "Sentinel-2 / Landsat uchun standart kombinatsiyalar.", default="natural",
              options=PRESET_OPTIONS),
        Param("red_band", "band", "R (qizil ekran) kanali", "Faqat custom uchun.", required=False),
        Param("green_band", "band", "G (yashil ekran) kanali", "Faqat custom uchun.", required=False),
        Param("blue_band", "band", "B (ko'k ekran) kanali", "Faqat custom uchun.", required=False),
        Param("stretch", "enum", "Kontrast cho'zish", "Reflectance odatda 0..0.3 atrofida — cho'zmasa tasvir qorong'i.",
              default="percentile", options=STRETCH_OPTIONS),
        Param("p_low", "number", "Pastki percentile", "", default=2, min=0, max=50, required=False, advanced=True),
        Param("p_high", "number", "Yuqori percentile", "", default=98, min=50, max=100, required=False, advanced=True),
        Param("vmin", "number", "vmin (fixed)", "Reflectance, masalan 0.", default=0.0, required=False, advanced=True),
        Param("vmax", "number", "vmax (fixed)", "Reflectance, masalan 0.3.", default=0.3, required=False, advanced=True),
        Param("visual_8bit", "bool", "8-bit vizual (0–255)", "Natijani 8-bitli (PNG/JPEG kabi) saqlash; 0 = nodata.",
              default=False, required=False, advanced=True),
    ],
    outputs=[Output("composite", "raster", "RGB kompozit"), Output("report", "report", "Hisobot")],
    run=_run_composite,
    edu={
        "what": "Band combination — uchta spektral kanalni ekranning R, G, B ranglariga berish. Ko'zga ko'rinmaydigan "
                "kanallar (NIR, SWIR) berilsa 'soxta rang' (false color) tasvir hosil bo'ladi.",
        "why": "Har bir kombinatsiya boshqa xususiyatni ajratadi. CIR'da o'simlik QIZIL, chunki NIR kanali qizil ekranga "
               "berilgan va sog'lom barg NIR'ni ~40–50% qaytaradi (qizil nurni esa ~5%).",
        "inputs": "Ko'p kanalli raster (Sentinel-2 yoki Landsat reflectance) va kombinatsiya.",
        "formula": "Har kanal alohida 0..1 ga cho'ziladi: s = clip((x − lo) / (hi − lo), 0, 1); lo/hi — percentile (2–98%), "
                   "min–max, o'rtacha ± 2σ yoki belgilangan.",
        "interpretation": " • ".join(f"{k}: {v}" for k, v in comp.PRESET_INFO.items()),
        "limitations": "Natija vizual — qiymatlari cho'zilgan (0..1), fizik reflectance emas; indeks va klassifikatsiya uchun "
                       "asl rasterni ishlating. Percentile cho'zish har sahnada boshqacha — ikki sanani taqqoslashda 'fixed' "
                       "oraliqdan foydalaning.",
        "references": ["Sentinel Hub, Sentinel-2 composites: https://custom-scripts.sentinel-hub.com/sentinel-2/composites/",
                       "USGS, Common Landsat Band Combinations: https://www.usgs.gov/media/images/common-landsat-band-combinations",
                       "Jensen J.R., 2015. Introductory Digital Image Processing, 4th ed., ch. 5."],
    },
))


# =============================================================== raster.statistics
def _run_statistics(ctx: ToolContext) -> None:
    r = ctx.raster("input")
    sel = as_list(ctx.params.get("bands")) or r.band_names
    sel = [str(b) for b in sel]
    require_bands(ctx, "Kanallar", sel, r)
    bins = int(ctx.params.get("bins") or 50)
    pct = [float(x) for x in (as_list(ctx.params.get("percentiles")) or [2, 25, 50, 75, 98])]
    if any(p < 0 or p > 100 for p in pct):
        raise ToolError("Percentile qiymatlari 0..100 oralig'ida bo'lishi kerak.")
    out = {}
    for i, n in enumerate(sel):
        step(ctx, i, len(sel), f"{n} statistikasi")
        a = r.bands[n]
        m = np.isfinite(a) & r.valid
        v = a[m]
        if rasterops.is_categorical(n, meta_for(r, n)):
            vals, cnt = np.unique(v, return_counts=True)
            names = S2_SCL_CLASSES if v.size and v.max() <= 11 else {}
            out[n] = {"count": int(v.size), "categorical": True,
                      "classes": [{"value": float(x), "name": names.get(int(x), ""), "pixels": int(c),
                                   "percent": round(100 * c / v.size, 3)} for x, c in zip(vals, cnt)]}
            continue
        if v.size == 0:
            out[n] = {"count": 0}
            continue
        hist, edges = np.histogram(v, bins=bins)
        out[n] = {"count": int(v.size), "nodata": int((~np.isfinite(a)).sum()), "min": float(v.min()), "max": float(v.max()),
                  "mean": float(v.mean()), "std": float(v.std()), "median": float(np.median(v)),
                  "percentiles": {f"{p:g}": float(x) for p, x in zip(pct, np.percentile(v, pct))},
                  "histogram": {"counts": hist.tolist(), "edges": edges.tolist()}}
    cont = [n for n in sel if not rasterops.is_categorical(n, meta_for(r, n)) and out[n].get("count")]
    corr = None
    if 2 <= len(cont) <= 16:
        m = r.valid.copy()
        for n in cont:
            m &= np.isfinite(r.bands[n])
        idx = np.flatnonzero(m)
        if idx.size > 2:
            if idx.size > 200_000:
                idx = np.random.default_rng(0).choice(idx, 200_000, replace=False)
            X = np.stack([r.bands[n].ravel()[idx] for n in cont]).astype("float64")
            corr = {"bands": cont, "matrix": np.round(np.corrcoef(X), 4).tolist(), "sample_pixels": int(idx.size)}
    report(ctx, "statistics", {"bands": out, "correlation": corr, "pixel_area_m2": r.grid.pixel_area_m2,
                              "crs": r.grid.crs, "width": r.grid.width, "height": r.grid.height})
    ctx.progress(100, "Tayyor")


register(Tool(
    id="raster.statistics", category=CAT, name="Raster statistikasi (Band statistics)",
    description="Har bir kanal uchun piksellar soni, min, max, o'rtacha, standart chetlanish, percentile'lar, gistogramma "
                "va kanallar o'rtasidagi korrelyatsiya.",
    params=[p_input(), p_bands("Bo'sh — barcha kanallar."),
            Param("bins", "integer", "Gistogramma ustunlari", "", default=50, min=5, max=256, required=False, advanced=True),
            Param("percentiles", "json", "Percentile'lar", "Masalan [2, 25, 50, 75, 98].", default=[2, 25, 50, 75, 98],
                  required=False, advanced=True)],
    outputs=[Output("report", "report", "Statistika")],
    run=_run_statistics,
    edu={
        "what": "Tavsifiy statistika — kanal qiymatlarining taqsimotini raqamlar va gistogramma bilan ifodalash.",
        "why": "Kontrast cho'zish chegaralarini tanlash, ma'lumot sifatini tekshirish (to'yingan piksellar, nodata), "
               "kanallar korrelyatsiyasini ko'rish (ko'rinadigan kanallar odatda kuchli korrelyatsiyada, NIR esa boshqacha).",
        "inputs": "Raster va (ixtiyoriy) kanallar.",
        "formula": "o'rtacha μ = Σx/N;  σ = √(Σ(x−μ)²/N);  p-percentile — qiymatlarning p% i undan kichik;  "
                   "korrelyatsiya r = cov(X,Y)/(σx·σy) (200 000 tagacha tasodifiy piksel bo'yicha).",
        "interpretation": "Sentinel-2 L2A reflectance odatda 0..0.5; 1 dan katta qiymatlar — to'yingan yoki juda yorqin "
                          "yuzalar. QA kanali uchun sinflar ulushi ko'rsatiladi.",
        "limitations": "NaN (nodata) piksellar hisobga olinmaydi. Statistika AOI chegarasiga bog'liq.",
        "references": ["Richards J.A., 2013. Remote Sensing Digital Image Analysis, 5th ed., ch. 4."],
    },
))


# =============================================================== raster.cloudmask
SCL_OPTIONS = [{"value": k, "label": f"{k} — {v}"} for k, v in S2_SCL_CLASSES.items()]
QA_BIT_OPTIONS = [{"value": k, "label": f"bit {k} — {v}"} for k, v in LANDSAT_QA_BITS.items()]


def _run_cloudmask(ctx: ToolContext) -> None:
    r = ctx.raster("input")
    qa = r.bands["qa"]
    sensor = ctx.params.get("sensor") or "auto"
    kind = cm.detect_qa_kind(qa, r.provenance) if sensor == "auto" else sensor
    if kind == "sentinel-2":
        spec = int_list(ctx.params.get("scl_classes"), "SCL sinflari")
        spec = cm.S2_DEFAULT_MASK if spec is None else spec
        bad = [c for c in spec if c not in S2_SCL_CLASSES]
        if bad:
            raise ToolError(f"Noma'lum SCL sinf(lar)i: {bad}. Mumkin: 0–11.")
        v = qa[np.isfinite(qa)]
        if v.size and float(v.max()) > 11:
            raise ToolError("'qa' kanali SCL sinflariga o'xshamaydi (qiymatlar 11 dan katta). Sensor sifatida Landsat tanlang.")
        mask = cm.s2_scl_mask(qa, spec)
    else:
        spec = int_list(ctx.params.get("landsat_bits"), "QA bitlari")
        spec = cm.LANDSAT_DEFAULT_BITS if spec is None else spec
        bad = [b for b in spec if b not in LANDSAT_QA_BITS]
        if bad:
            raise ToolError(f"Noma'lum QA_PIXEL bit(lar)i: {bad}. Mumkin: 0–7.")
        mask = cm.landsat_qa_mask(qa, spec)
    qvalid = r.valid & np.isfinite(qa)
    mask &= qvalid
    base_count = int(mask.sum())
    buf = int(ctx.params.get("buffer_pixels") or 0)
    if buf:
        mask = cm.dilate(mask, buf) & qvalid
    n_valid = int(qvalid.sum())
    n_mask = int(mask.sum())
    out = {}
    names = r.band_names
    for i, n in enumerate(names):
        step(ctx, i, len(names), f"{n} maskalanmoqda")
        a = r.bands[n].astype("float32", copy=True)
        if n.lower() not in QA_NAMES:
            a[mask] = np.nan
        out[n] = a
    ctx.save_raster("masked", out, r.grid, band_meta=[meta_for(r, n) for n in names], label=f"{r.name} (cloud-masked)")
    if ctx.params.get("output_mask", True):
        mk = np.full(qa.shape, 255, np.uint8)
        mk[qvalid] = 0
        mk[mask] = 1
        ctx.save_raster("mask", {"cloudmask": mk}, r.grid, dtype="uint8", nodata=255,
                        band_meta=[{"name": "cloudmask", "description": "1 = maskalangan, 0 = toza"}],
                        style={"type": "classes", "band": "cloudmask", "classes": [
                            {"value": 0, "label": "Toza (clear)", "color": "#1a9850"},
                            {"value": 1, "label": "Maskalangan (bulut/soya)", "color": "#d73027"}]},
                        label="Bulut maskasi")
    report(ctx, "cloudmask", {
        "sensor": kind, "masked_codes" if kind == "sentinel-2" else "masked_bits": spec,
        "valid_pixels": n_valid, "masked_pixels": n_mask, "masked_before_buffer": base_count,
        "masked_percent": round(100.0 * n_mask / n_valid, 4) if n_valid else 0.0,
        "clear_percent": round(100.0 * (n_valid - n_mask) / n_valid, 4) if n_valid else 0.0,
        "buffer_pixels": buf, "classes": cm.class_table(kind, qa, qvalid, spec),
        "note": "'qa' kanali o'zgarmay qoldirildi (keyingi tahlil uchun); qolgan kanallarda maskalangan piksellar NaN.",
    })
    ctx.progress(100, "Tayyor")


register(Tool(
    id="raster.cloudmask", category=CAT, name="Bulut maskasi (Cloud Masking)",
    description="Sentinel-2 SCL sinflari yoki Landsat QA_PIXEL bitlari bo'yicha bulut, soya va nuqsonli piksellarni NaN qiladi.",
    params=[
        p_input(requires=["qa"], description="'qa' kanali bo'lgan raster (Sentinel-2: SCL, Landsat: QA_PIXEL)."),
        Param("sensor", "enum", "Sensor", "auto — provenance yoki qa qiymatlaridan aniqlanadi.", default="auto",
              options=[{"value": "auto", "label": "Avtomatik"}, {"value": "sentinel-2", "label": "Sentinel-2 (SCL)"},
                       {"value": "landsat", "label": "Landsat C2 (QA_PIXEL)"}]),
        Param("scl_classes", "json", "Maskalanadigan SCL sinflari", "Sentinel-2 uchun. Standart: 0 nodata, 1 nuqsonli, "
              "3 bulut soyasi, 8–9 bulut, 10 sirrus.", default=list(cm.S2_DEFAULT_MASK), options=SCL_OPTIONS, required=False),
        Param("landsat_bits", "json", "Maskalanadigan QA bitlari", "Landsat uchun. Standart: 0 fill, 1 dilated cloud, "
              "2 cirrus, 3 cloud, 4 shadow.", default=list(cm.LANDSAT_DEFAULT_BITS), options=QA_BIT_OPTIONS, required=False),
        Param("buffer_pixels", "integer", "Bufer (piksel)", "Maskani necha piksel kengaytirish (bulut chetlari uchun).",
              default=0, min=0, max=50, required=False, advanced=True),
        Param("output_mask", "bool", "Maskani alohida qatlam qilish", "", default=True, required=False, advanced=True),
    ],
    outputs=[Output("masked", "raster", "Maskalangan raster"), Output("mask", "raster", "Maska (0/1)"),
             Output("report", "report", "Hisobot")],
    run=_run_cloudmask,
    edu={
        "what": "Cloud masking — bulut, bulut soyasi va nuqsonli piksellarni tahlildan chiqarish (NaN qilish).",
        "why": "Bulut juda yorqin, soya juda qorong'i — ular indekslar, klassifikatsiya va o'zgarishlar tahlilini buzadi "
               "(bulut NDVI ≈ 0, 'o'simlik yo'qolgan' deb noto'g'ri xulosa).",
        "inputs": "'qa' kanali bor raster. Sentinel-2 L2A: SCL (Scene Classification Layer, Sen2Cor) — har piksel bitta sinf "
                  "kodi. Landsat C2: QA_PIXEL — har bit alohida bayroq.",
        "formula": "S2: maska = SCL ∈ {tanlangan sinflar}. SCL sinflari: " +
                   "; ".join(f"{k} {v}" for k, v in S2_SCL_CLASSES.items()) +
                   ". Landsat: maska = ((QA_PIXEL >> bit) & 1) == 1 tanlangan bitlarning birortasi uchun. Bitlar: " +
                   "; ".join(f"{k} {v}" for k, v in LANDSAT_QA_BITS.items()) + ".",
        "interpretation": "Hisobotda maskalangan piksellar foizi va har bir sinf/bit ulushi. Masalan 2025-08-31 Toshkent "
                          "sahnasida bulut deyarli yo'q (≈0%).",
        "limitations": "SCL avtomatik algoritm natijasi — yupqa bulut va uning soyasini o'tkazib yuborishi, yorqin tom va "
                       "qumni bulut deb belgilashi mumkin. Bufer chet qismlarni qamrashga yordam beradi. Sirrus (10) yupqa "
                       "bo'lsa ma'lumot ishlatilishi mumkin — tanlov foydalanuvchida.",
        "references": ["ESA SentiWiki, S2 L2A Scene Classification: https://sentiwiki.copernicus.eu/web/s2-processing",
                       "USGS, Landsat C2 QA bands: https://www.usgs.gov/landsat-missions/landsat-collection-2-quality-assessment-bands",
                       "Main-Knorn M. et al., 2017. Sen2Cor for Sentinel-2. Proc. SPIE 10427."],
    },
))
