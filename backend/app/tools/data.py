"""Data kategoriyasi: real sun'iy yo'ldosh sahnasidan AOI bo'yicha ma'lumot olish.

Tool'lar:
- `data.acquire`     — sahna + AOI -> ko'p kanalli float32 reflectance GeoTIFF (faqat AOI oynasi o'qiladi).
- `data.cloud_stats` — AOI ichidagi bulut / soya / suv / o'simlik ulushi (SCL yoki QA_PIXEL), raster yozilmaydi.
- `data.spectrum`    — nuqtadagi spektral egri chiziq (barcha reflectance kanallari + SCL/QA sinfi).

Sahna kirishi worker tomonidan `catalog.service.get_scene` orqali normalizatsiya qilingan dict sifatida
beriladi (testlarda sahna id satri ham qabul qilinadi).
"""
from __future__ import annotations

import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from urllib.parse import urlsplit, urlunsplit

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from shapely.geometry import shape

from ..catalog import service
from ..catalog.base import as_geometry, coverage_pct, sensor_family
from ..catalog.keys import MissingKeyError
from ..catalog.sensors import HLS_FMASK_BITS, describe_band_for_platform
from ..config import get_settings
from ..engine import cloudmask
from ..engine.grid import Grid, aoi_area_km2, aoi_in_crs, grid_for_aoi, utm_crs_for
from ..engine.reader import read_asset
from .base import Output, Param, Tool, ToolContext, ToolError, register

RESAMPLING = {"bilinear": Resampling.bilinear, "nearest": Resampling.nearest, "cubic": Resampling.cubic}
HLS_DEFAULT_MASK_BITS = [1, 2, 3]       # bulut, bulut/soya yonida, bulut soyasi (HLS v2.0 Fmask)

# ------------------------------------------------------------------------------------------------
# Umumiy yordamchilar
# ------------------------------------------------------------------------------------------------


def _resolve_scene(ctx: ToolContext, name: str = "scene") -> dict:
    sc = ctx.inputs.get(name)
    if sc is None:
        sc = ctx.params.get(name)
    if isinstance(sc, str):
        sc_id = sc
        sc = None
    elif isinstance(sc, dict):
        sc_id = sc.get("id")
        if not sc.get("assets") or "band_assets" not in sc:
            sc = None                     # SceneSummary kelgan bo'lsa — to'liq yozuvni olamiz
    else:
        raise ToolError("Sahna tanlanmagan: avval katalogdan sahna qidirib tanlang.")
    if sc is None:
        try:
            sc = service.get_scene(sc_id)
        except KeyError as e:
            raise ToolError(f"Sahna topilmadi: {sc_id}") from e
        except service.ProviderError as e:
            raise ToolError(str(e)) from e
        except Exception as e:  # noqa: BLE001
            raise ToolError(f"Sahna ma'lumotini olib bo'lmadi ({type(e).__name__}): {e}") from e
    try:
        service.ensure_readable(sc)
    except MissingKeyError as e:
        raise ToolError(str(e)) from e
    except ValueError as e:
        raise ToolError(str(e)) from e
    return sc


def _resolve_aoi(ctx: ToolContext, sc: dict) -> dict:
    aoi = ctx.inputs.get("aoi") or ctx.params.get("aoi")
    if not aoi:
        raise ToolError("Hudud (AOI) tanlanmagan: xaritada poligon chizing yoki chegarani tanlang.")
    try:
        g = as_geometry(aoi)
    except ValueError as e:
        raise ToolError(f"AOI noto'g'ri: {e}") from e
    if shape(g).geom_type not in ("Polygon", "MultiPolygon"):
        raise ToolError("AOI poligon (Polygon / MultiPolygon) bo'lishi kerak.")
    s = get_settings()
    area = aoi_area_km2(g)
    hard = max(s.max_aoi_km2, s.large_aoi_km2)
    if area > hard:
        raise ToolError(f"AOI juda katta: {area:.0f} km² (ruxsat: {hard:.0f} km²). Hududni kichraytiring "
                        "yoki bo'laklarga bo'ling.")
    cov = coverage_pct(g, sc.get("geometry"))
    if sc.get("geometry") and cov <= 0:
        raise ToolError(f"Tanlangan sahna ({sc['id']}) AOI bilan kesishmaydi: boshqa sahna tanlang.")
    return g


NICE_RES = (10, 15, 20, 25, 30, 40, 50, 60, 80, 100, 120, 150, 200, 250, 300, 400, 500, 600, 800, 1000, 1500, 2000,
            3000, 5000)


def fit_resolution(aoi: dict, crs: str, res: float, max_pixels: int) -> tuple[Grid, float, str | None]:
    """Grid kanal piksel chegarasiga sig'masa, piksel o'lchamini "chiroyli" qiymatgacha kattalashtiradi.

    Qaytaradi: (grid, yakuniy piksel o'lchami, izoh yoki None). Katta AOI shu tarzda xotirani portlatmasdan
    qayta ishlanadi; COG overview'lari read_asset ichida avtomatik tanlanadi."""
    grid = grid_for_aoi(aoi, crs, res)
    npx = grid.width * grid.height
    if npx <= max_pixels:
        return grid, res, None
    need = res * (npx / max_pixels) ** 0.5
    new = next((r for r in NICE_RES if r >= need and r > res), None) or float(np.ceil(need / 100.0) * 100)
    grid = grid_for_aoi(aoi, crs, new)
    while grid.width * grid.height > max_pixels:  # chegaradagi yaxlitlash holati
        new *= 1.25
        grid = grid_for_aoi(aoi, crs, new)
    note = (f"Hudud {res:g} m pikselda {npx:,} piksel bo'lardi (chegara {max_pixels:,}): piksel o'lchami "
            f"avtomatik {new:g} m ga kattalashtirildi (COG overview'laridan o'qiladi, qiymatlar o'rtachalanadi).")
    return grid, float(new), note


def _scene_crs(sc: dict, aoi: dict) -> str:
    if sc.get("crs"):
        return sc["crs"]
    c = shape(aoi).centroid
    return utm_crs_for(c.x, c.y)


def _clean_href(href: str) -> str:
    """Provenance'ga yozish uchun: SAS token / so'rov parametrlarini olib tashlaydi (maxfiy imzo saqlanmaydi)."""
    if href.startswith("/vsis3/"):
        return "s3://" + href[len("/vsis3/"):]
    u = urlsplit(href)
    return urlunsplit((u.scheme, u.netloc, u.path, "", ""))


def _read_band(sc: dict, name: str, grid: Grid, resampling: Resampling, env: dict) -> tuple[np.ndarray, dict]:
    """Bitta kanalni AOI gridiga o'qiydi (engine.reader.read_asset — HTTP range, faqat kerakli bloklar).

    `engine.reader.read_stack` bilan bir xil qoida: reflectance = DN × scale + offset, nodata -> valid=False.
    QA (SCL / QA_PIXEL / Fmask) har doim nearest bilan, uint16 sifatida o'qiladi.
    """
    key = sc["band_assets"][name]
    asset = sc["assets"][key]
    is_qa = name == "qa"
    href = service.asset_href(sc, key)
    with rasterio.Env(**env):
        qa_rs = Resampling.mode if abs(grid.transform.a) >= 2 * float(asset.get("res_m") or 0 or 1e9) else \
            Resampling.nearest
        arr, nodata, info = read_asset(href, grid, qa_rs if is_qa else resampling,
                                       dtype="uint16" if is_qa else "float32",
                                       block_rows=get_settings().read_block_px)
    nd = asset.get("nodata", nodata)
    if is_qa:
        valid = np.ones(arr.shape, bool) if nd is None else arr != nd
        scale, offset = None, None
    else:
        valid = np.ones(arr.shape, bool) if nd is None else arr != nd
        scale = float(asset.get("scale") or 1.0)
        offset = float(asset.get("offset") or 0.0)
        arr = (arr * scale + offset).astype("float32")
    info.update({"band": name, "asset": key, "href": _clean_href(info["href"]), "scale": scale, "offset": offset,
                 "offset_in_metadata": asset.get("offset_in_metadata"), "nodata": nd})
    return arr, {"valid": valid, **info}


def _read_parallel(ctx: ToolContext, sc: dict, names: list[str], grid: Grid, resampling: Resampling,
                   env: dict, p0: float, p1: float, workers: int = 4) -> tuple[dict, dict]:
    """Kanallarni parallel o'qiydi; har bir kanal tugaganda progress, orada bekor qilish tekshiruvi."""
    out, infos = {}, {}
    ex = ThreadPoolExecutor(min(workers, max(1, len(names))))
    try:
        futs = {ex.submit(_read_band, sc, n, grid, resampling, env): n for n in names}
        pending = set(futs)
        done_n = 0
        while pending:
            done, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
            ctx.check_cancelled()
            for f in done:
                n = futs[f]
                try:
                    arr, info = f.result()
                except (MissingKeyError, service.ProviderError) as e:
                    raise ToolError(str(e)) from e
                except ValueError as e:
                    raise ToolError(str(e)) from e
                except rasterio.errors.RasterioIOError as e:
                    raise ToolError(f"'{n}' kanalini o'qib bo'lmadi (tarmoq yoki fayl xatosi): {e}") from e
                out[n], infos[n] = arr, info
                done_n += 1
                ctx.progress(p0 + (p1 - p0) * done_n / len(names),
                             f"{n} kanali o'qildi ({info['read_s']} s, manba {info['src_res_m']:g} m)")
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    return out, infos


def _qa_mask(collection: str, qa: np.ndarray) -> np.ndarray:
    fam = sensor_family(collection)
    if fam.startswith("hls"):
        return cloudmask.landsat_qa_mask(qa, HLS_DEFAULT_MASK_BITS)
    return cloudmask.mask_for(collection, qa)


def _qa_summary(collection: str, qa: np.ndarray, valid: np.ndarray) -> dict:
    """AOI ichidagi sinflar/bitlar ulushi va asosiy ko'rsatkichlar (%)."""
    fam = sensor_family(collection)
    v = valid & (qa != 0) if fam == "sentinel-2" else valid & ((qa & 1) == 0) if fam == "landsat" else valid
    n = int(v.sum())
    if n == 0:
        return {"pixels": 0, "note": "AOI ichida yaroqli QA pikseli yo'q."}
    q = qa[v].astype(np.uint16)

    def pct(m):
        return round(100.0 * float(np.count_nonzero(m)) / n, 2)

    if fam == "sentinel-2":
        hist = {k: float(x) for k, x in cloudmask.class_histogram(collection, qa.astype("float32"), v).items()}
        return {"source": "SCL (Scene Classification Layer)", "pixels": n, "classes_pct": hist,
                "cloud_pct": pct(np.isin(q, [8, 9, 10])), "cloud_shadow_pct": pct(q == 3),
                "water_pct": pct(q == 6), "vegetation_pct": pct(q == 4), "not_vegetated_pct": pct(q == 5),
                "snow_pct": pct(q == 11), "dark_pct": pct(q == 2), "unclassified_pct": pct(q == 7),
                "clear_pct": pct(np.isin(q, [4, 5, 6, 11]))}
    if fam == "landsat":
        bit = lambda b: ((q >> b) & 1) == 1  # noqa: E731
        hist = {k: float(x) for k, x in cloudmask.class_histogram(collection, qa.astype("float32"), v).items()}
        return {"source": "QA_PIXEL (Landsat C2)", "pixels": n, "flags_pct": hist,
                "cloud_pct": pct(bit(3) | bit(1) | bit(2)), "cloud_shadow_pct": pct(bit(4)),
                "water_pct": pct(bit(7)), "snow_pct": pct(bit(5)), "clear_pct": pct(bit(6)),
                "vegetation_pct": None,
                "note": "Landsat QA_PIXEL'da o'simlik sinfi yo'q — o'simlik ulushini NDVI bilan baholang."}
    bit = lambda b: ((q >> b) & 1) == 1  # noqa: E731
    return {"source": "Fmask (HLS v2.0)", "pixels": n,
            "flags_pct": {name: pct(bit(b)) for b, name in HLS_FMASK_BITS.items()},
            "cloud_pct": pct(bit(1)), "cloud_shadow_pct": pct(bit(3)), "water_pct": pct(bit(5)),
            "snow_pct": pct(bit(4)), "vegetation_pct": None}


def _p2p98(a: np.ndarray) -> tuple[float, float]:
    v = a[np.isfinite(a)]
    if v.size == 0:
        return 0.0, 1.0
    lo, hi = np.percentile(v, [2, 98])
    return float(lo), float(hi if hi > lo else lo + 1e-6)


# ------------------------------------------------------------------------------------------------
# data.acquire
# ------------------------------------------------------------------------------------------------


def run_acquire(ctx: ToolContext) -> None:
    t_all = time.perf_counter()
    sc = _resolve_scene(ctx)
    aoi = _resolve_aoi(ctx, sc)
    coll = sc["collection"]
    fam = sensor_family(coll)
    available = service.readable_bands(sc)
    bands = ctx.params.get("bands") or service.default_bands(sc)
    if isinstance(bands, str):
        bands = [b.strip() for b in bands.split(",") if b.strip()]
    bands = list(dict.fromkeys(bands))
    if "qa" in bands:
        # QA alohida (include_qa) o'qiladi; kanallar ro'yxatida kelsa, uni QA qo'shish deb tushunamiz
        bands = [b for b in bands if b != "qa"]
        ctx.params["include_qa"] = True
    bad = [b for b in bands if b not in available]
    if bad:
        raise ToolError(f"{', '.join(bad)} kanal(lar)i bu sahnada yo'q. Mavjud kanallar: {', '.join(available)}")
    if not bands:
        raise ToolError("Hech bo'lmaganda bitta kanal tanlang.")
    native = {b: float(sc["assets"][sc["band_assets"][b]].get("res_m") or sc.get("pixel_size_m") or 30) for b in bands}
    res = ctx.params.get("resolution")
    res = float(res) if res not in (None, "", "auto") else min(native.values())
    if fam == "landsat" and res < 30:
        raise ToolError("Landsat C2 L2 kanallari 30 m: undan mayda piksel o'lchami ma'nosiz (yangi ma'lumot qo'shmaydi). "
                        "30 yoki 60 m tanlang.")
    resampling_name = ctx.params.get("resampling") or "bilinear"
    resampling = RESAMPLING[resampling_name]
    crs = _scene_crs(sc, aoi)
    s = get_settings()
    requested_res = res
    grid, res, coarsen_note = fit_resolution(aoi, crs, res, s.max_pixels)
    npx = grid.width * grid.height
    if coarsen_note:
        ctx.progress(2, coarsen_note)
    if npx == 0:
        raise ToolError("AOI juda kichik: bitta piksel ham hosil bo'lmadi.")
    ctx.progress(3, f"Sahna {sc['id']} ({sc.get('provider_label') or sc['provider']}), grid {grid.width}×{grid.height}, "
                    f"{res:g} m, {crs}")
    try:
        env = service.gdal_env_for(sc)
    except MissingKeyError as e:
        raise ToolError(str(e)) from e

    has_qa = "qa" in sc["band_assets"]
    to_read = bands + (["qa"] if has_qa else [])
    arrays, infos = _read_parallel(ctx, sc, to_read, grid, resampling, env, 5, 88)

    aoi_mask = ~geometry_mask([aoi_in_crs(aoi, grid.crs)], out_shape=(grid.height, grid.width),
                              transform=grid.transform, all_touched=True)
    valid = aoi_mask.copy()
    for b in bands:
        valid &= infos[b]["valid"]
    qa = arrays.get("qa")
    masked_px = 0
    cloud = None
    if qa is not None:
        cloud = _qa_summary(coll, qa, valid & aoi_mask)
    valid_data = valid.copy()
    if ctx.params.get("cloud_mask"):
        if qa is None:
            raise ToolError("Bu sahnada QA (SCL / QA_PIXEL) kanali yo'q — bulut maskasini qo'llab bo'lmaydi.")
        m = _qa_mask(coll, qa) & valid
        masked_px = int(m.sum())
        valid &= ~m
    out: dict[str, np.ndarray] = {}
    for b in bands:
        a = arrays[b]
        a[~valid] = np.nan
        out[b] = a
    if qa is not None and ctx.params.get("include_qa", True):
        # QA bulut maskasidan OLDINGI yaroqli maydonda saqlanadi — nima maskalangani xaritada ko'rinsin
        q = qa.astype("float32")
        q[~valid_data] = np.nan
        out["qa"] = q
    ctx.check_cancelled()
    n_aoi = int(aoi_mask.sum())
    n_valid = int(valid.sum())
    if n_valid == 0:
        raise ToolError("AOI ichida yaroqli piksel qolmadi (hammasi nodata yoki bulut). Boshqa sahna tanlang "
                        "yoki bulut maskasini o'chiring.")
    band_meta = [describe_band_for_platform(coll, b, sc.get("platform")) for b in out]
    style = None
    if {"red", "green", "blue"} <= set(out):
        lo, hi = zip(*(_p2p98(out[c]) for c in ("red", "green", "blue")))
        style = {"type": "rgb", "bands": ["red", "green", "blue"], "min": list(lo), "max": list(hi),
                 "preset": "natural_color", "stretch": "p2-p98"}
    reads = [{k: v for k, v in infos[b].items() if k != "valid"} for b in to_read]
    dt = (sc.get("datetime") or "")[:10]
    prov = {
        "real": True, "demo": False, "scene_ids": [sc["id"]], "provider": sc["provider"],
        "provider_label": sc.get("provider_label"), "collection": coll, "datetime": sc.get("datetime"),
        "platform": sc.get("platform"), "processing_level": sc.get("processing_level"),
        "processing_baseline": sc.get("processing_baseline"), "stac_self_href": sc.get("self_href"),
        "boa_offset_applied_in_cog": sc["properties"].get("earthsearch:boa_offset_applied"),
        "assets_read": [{"band": r["band"], "asset": r["asset"], "href": r["href"], "scale": r["scale"],
                         "offset": r["offset"], "offset_in_metadata": r.get("offset_in_metadata"),
                         "src_res_m": r["src_res_m"], "resampling": r["resampling"],
                         "overview_factor": r.get("overview_factor"), "read_res_m": r.get("read_res_m")}
                        for r in reads],
        "requested_res_m": requested_res, "output_res_m": res, "resolution_note": coarsen_note,
        "formula": "reflectance = DN × scale + offset (har bir asset uchun yuqoridagi qiymatlar)",
        "cloud_mask_applied": bool(ctx.params.get("cloud_mask")),
        "aoi": aoi,
    }
    label = f"{sc.get('platform') or fam} {dt} — reflectance ({res:g} m)"
    rec = ctx.save_raster("reflectance", out, grid, band_meta=band_meta, style=style, provenance=prov, label=label)
    ctx.progress(97, "GeoTIFF saqlandi")
    ctx.report("acquisition", {
        "scene": service.summary(sc),
        "dataset_id": rec["id"],
        "grid": grid.to_dict(),
        "bands": [{"name": m["name"], "description": m.get("description"), "unit": m.get("unit"),
                   "native_res_m": native.get(m["name"])} for m in band_meta],
        "resampling": resampling_name,
        "resolution_note": coarsen_note,
        "pixels_aoi": n_aoi, "pixels_valid": n_valid,
        "valid_pct": round(100 * n_valid / max(n_aoi, 1), 2),
        "aoi_area_km2": round(aoi_area_km2(aoi), 3),
        "aoi_coverage_pct": coverage_pct(aoi, sc.get("geometry")),
        "scene_cloud_cover_pct": sc.get("cloud_cover"),
        "aoi_cloud": cloud,
        "cloud_mask": {"applied": bool(ctx.params.get("cloud_mask")), "masked_pixels": masked_px,
                       "masked_pct": round(100 * masked_px / max(n_aoi, 1), 2),
                       "rule": ("SCL sinflari 0,1,3,8,9,10" if fam == "sentinel-2" else
                                "QA_PIXEL bitlari 0–4 (fill, dilated cloud, cirrus, cloud, shadow)" if fam == "landsat"
                                else "Fmask bitlari 1–3")},
        "reads": reads,
        "read_total_s": round(sum(r["read_s"] for r in reads), 2),
        "elapsed_s": round(time.perf_counter() - t_all, 2),
    })
    ctx.progress(100, "Tayyor")


ACQUIRE_EDU = {
    "what": ("Tanlangan real sun'iy yo'ldosh sahnasidan faqat sizning hududingiz (AOI) kesib olinadi va har bir "
             "kanal raqamli son (DN — Digital Number) dan yuza reflectance'iga (Surface Reflectance, 0…1) "
             "o'tkaziladi. Natija — ko'p kanalli float32 GeoTIFF, keyingi barcha tahlillar (indekslar, "
             "klassifikatsiya, o'zgarishlar) uchun kirish."),
    "why": ("Butun Sentinel-2 sahnasi 110×110 km va har bir kanal yuzlab MB. Cloud-Optimized GeoTIFF (COG) "
            "ichki bloklarga bo'lingan, shuning uchun HTTP Range so'rovlari bilan faqat AOI tushgan bloklar "
            "o'qiladi — bir necha soniya va bir necha MB."),
    "inputs": "Sahna (katalogdan) va AOI poligoni. Kanallar, piksel o'lchami, resampling usuli, bulut maskasi.",
    "formula": ("reflectance = DN × scale + offset. Sentinel-2 L2A: scale 0.0001; processing baseline ≥ 04.00 "
                "da offset −0.1 (BOA_ADD_OFFSET = −1000 DN). Earth Search COG'larida bu offset allaqachon olib "
                "tashlangan (earthsearch:boa_offset_applied = true), shuning uchun offset 0 qo'llanadi. "
                "Landsat C2 L2 SR: DN × 0.0000275 − 0.2; ST (lwir11): DN × 0.00341802 + 149.0 = Kelvin."),
    "interpretation": ("Reflectance — sirt qaytargan quyosh nurining ulushi. Sog'lom o'simlik: qizilda past "
                       "(~0.03–0.08, xlorofill yutadi), NIR'da yuqori (~0.3–0.5). Suv: NIR va SWIR'da ~0. "
                       "Beton/tuproq: barcha kanallarda o'rtacha (0.1–0.3). 20 m kanallar (red edge, B8A, SWIR) "
                       "10 m gridga bilinear usulda qayta namunalanadi (resampling) — bu yangi detal "
                       "qo'shmaydi, faqat gridlarni moslashtiradi. QA kanali (SCL yoki QA_PIXEL) nearest "
                       "usulida o'qiladi, chunki u sinf kodi/bit maydoni — o'rtachalash ma'nosiz."),
    "limitations": ("Sahna bulutliligi (eo:cloud_cover) butun 110 km katak uchun — AOI ichidagi haqiqiy bulut "
                    "ulushi hisobotda SCL/QA bo'yicha alohida ko'rsatiladi. SCL bulut maskasi ideal emas: "
                    "yupqa bulut va bulut chetlari, yorqin binolar ba'zan noto'g'ri sinflanadi. Reflectance "
                    "manfiy yoki 1 dan katta bo'lishi mumkin (atmosfera tuzatish xatoligi). Turli processing "
                    "baseline'dagi sahnalarni solishtirishda offset farqini hisobga olish shart."),
    "references": [
        "ESA Sentinel-2 L2A: https://sentiwiki.copernicus.eu/web/s2-processing",
        "Element 84 Earth Search: https://github.com/Element84/earth-search",
        "USGS Landsat C2 L2: https://www.usgs.gov/landsat-missions/landsat-collection-2-level-2-science-products",
        "Cloud-Optimized GeoTIFF: https://www.cogeo.org/",
    ],
}

register(Tool(
    id="data.acquire",
    category="Data",
    name="Sahnadan ma'lumot olish (Acquire)",
    description=("Real Sentinel-2 / Landsat sahnasidan AOI oynasini o'qib, DN ni reflectance'ga o'tkazadi va "
                 "ko'p kanalli GeoTIFF yaratadi. Bulut maskasi va AOI ichidagi bulut statistikasi bilan."),
    params=[
        Param("scene", "scene", "Sahna", "Katalogdan tanlangan real sahna (STAC item)."),
        # AOI majburiy: u `inputs.aoi` yoki `params.aoi` orqali berilishi mumkin; yo'q bo'lsa vazifa navbatga
        # qo'yilmasdan (jobs.inputs.prepare / pipeline validate) o'zbekcha xato bilan rad etiladi.
        Param("aoi", "aoi", "Hudud (AOI)", "Kesib olinadigan hudud poligoni (EPSG:4326). Majburiy: xaritada "
              "poligon chizing yoki ma'muriy chegarani tanlang.", required=True),
        Param("bands", "bands", "Kanallar",
              "O'qiladigan kanallar. Bo'sh qoldirilsa — sensorning barcha reflectance kanallari "
              "(Sentinel-2: 11 ta, Landsat: 7 ta).", required=False),
        Param("resolution", "enum", "Piksel o'lchami (m)",
              "Bo'sh: tanlangan kanallarning eng mayda asl o'lchami (Sentinel-2: 10 m, Landsat: 30 m).",
              default=None, required=False,
              options=[{"value": 10, "label": "10 m"}, {"value": 20, "label": "20 m"},
                       {"value": 30, "label": "30 m"}, {"value": 60, "label": "60 m"}]),
        Param("resampling", "enum", "Qayta namunalash (Resampling)",
              "Boshqa o'lchamdagi kanallarni umumiy gridga keltirish usuli. QA har doim nearest.",
              default="bilinear", required=False, advanced=True,
              options=[{"value": "bilinear", "label": "Bilinear"}, {"value": "nearest", "label": "Nearest neighbour"},
                       {"value": "cubic", "label": "Cubic"}]),
        Param("cloud_mask", "bool", "Bulut maskasi (Cloud Masking)",
              "Bulut, bulut soyasi, sirrus va nodata piksellarini NaN qilish (SCL / QA_PIXEL bo'yicha).",
              default=False, required=False),
        Param("include_qa", "bool", "QA kanalini qo'shish",
              "SCL (Sentinel-2) yoki QA_PIXEL (Landsat) ni 'qa' kanali sifatida saqlash.",
              default=True, required=False),
    ],
    outputs=[Output("reflectance", "raster", "Reflectance (AOI)"), Output("acquisition", "report", "Hisobot")],
    run=run_acquire,
    edu=ACQUIRE_EDU,
    version="2",
))


# ------------------------------------------------------------------------------------------------
# data.cloud_stats
# ------------------------------------------------------------------------------------------------


def run_cloud_stats(ctx: ToolContext) -> None:
    sc = _resolve_scene(ctx)
    aoi = _resolve_aoi(ctx, sc)
    if "qa" not in sc["band_assets"]:
        raise ToolError("Bu sahnada QA kanali (SCL / QA_PIXEL) yo'q.")
    key = sc["band_assets"]["qa"]
    res = float(sc["assets"][key].get("res_m") or 20)
    grid, res, _note = fit_resolution(aoi, _scene_crs(sc, aoi), res, get_settings().max_pixels)
    env = service.gdal_env_for(sc)
    arrays, infos = _read_parallel(ctx, sc, ["qa"], grid, Resampling.nearest, env, 10, 90)
    aoi_mask = ~geometry_mask([aoi_in_crs(aoi, grid.crs)], out_shape=(grid.height, grid.width),
                              transform=grid.transform, all_touched=True)
    summ = _qa_summary(sc["collection"], arrays["qa"], aoi_mask & infos["qa"]["valid"])
    ctx.report("cloud_stats", {
        "scene_id": sc["id"], "collection": sc["collection"], "scene_cloud_cover_pct": sc.get("cloud_cover"),
        "aoi_coverage_pct": coverage_pct(aoi, sc.get("geometry")), "qa_res_m": res,
        "grid": grid.to_dict(), "read_s": infos["qa"]["read_s"], **summ,
        "provenance": {"real": True, "demo": False, "scene_ids": [sc["id"]], "provider": sc["provider"],
                       "asset": infos["qa"]["href"]},
    })
    ctx.progress(100, "Tayyor")


register(Tool(
    id="data.cloud_stats",
    category="Data",
    name="AOI bulut statistikasi",
    description="AOI ichidagi bulut, soya, suv, o'simlik va boshqa sinflar ulushi (SCL / QA_PIXEL) — tez, raster yozilmaydi.",
    params=[
        Param("scene", "scene", "Sahna", "Katalogdan tanlangan real sahna."),
        Param("aoi", "aoi", "Hudud (AOI)", "Statistika hisoblanadigan hudud. Majburiy.", required=True),
    ],
    outputs=[Output("cloud_stats", "report", "Bulut statistikasi")],
    run=run_cloud_stats,
    edu={
        "what": "Sahnaning sifat qatlami (Sentinel-2 SCL yoki Landsat QA_PIXEL) faqat AOI ichida o'qilib, sinflar ulushi hisoblanadi.",
        "why": ("Katalogdagi bulutlilik butun 110 km katak uchun. Sizning shahringiz ustida osmon ochiq, "
                "katakning boshqa chetida bulut bo'lishi mumkin — yoki aksincha."),
        "formula": "ulush (%) = sinf piksellari soni / AOI ichidagi yaroqli piksellar soni × 100",
        "interpretation": "Bulut + soya ulushi 5–10% dan kam sahnalar odatda tahlil uchun qulay.",
        "limitations": ("SCL — avtomatik algoritm natijasi: yorqin tom va qum ba'zan bulut, yupqa bulut esa "
                        "ochiq yer deb sinflanadi. Landsat QA_PIXEL'da o'simlik sinfi yo'q."),
        "references": ["https://sentiwiki.copernicus.eu/web/s2-processing",
                       "https://www.usgs.gov/landsat-missions/landsat-collection-2-quality-assessment-bands"],
    },
))


# ------------------------------------------------------------------------------------------------
# data.spectrum
# ------------------------------------------------------------------------------------------------


def run_spectrum(ctx: ToolContext) -> None:
    sc = _resolve_scene(ctx)
    lon, lat = ctx.params.get("lon"), ctx.params.get("lat")
    if lon is None or lat is None:
        raise ToolError("Nuqta koordinatalari (lon, lat) kerak.")
    ctx.progress(10, "Kanallar nuqtada o'qilmoqda")
    try:
        sp = service.spectrum(sc["id"], float(lon), float(lat))
    except ValueError as e:
        raise ToolError(str(e)) from e
    ctx.report("spectrum", sp)
    ctx.progress(100, "Tayyor")


register(Tool(
    id="data.spectrum",
    category="Data",
    name="Spektral imzo (Spectral Signature)",
    description="Tanlangan nuqtada sahnaning barcha reflectance kanallari qiymati — spektral egri chiziq va SCL/QA sinfi.",
    params=[
        Param("scene", "scene", "Sahna", "Katalogdan tanlangan real sahna."),
        Param("lon", "number", "Uzunlik (lon)", "Nuqta uzunligi, EPSG:4326", min=-180, max=180),
        Param("lat", "number", "Kenglik (lat)", "Nuqta kengligi, EPSG:4326", min=-90, max=90),
    ],
    outputs=[Output("spectrum", "report", "Spektr")],
    run=run_spectrum,
    edu={
        "what": "Bitta piksel uchun to'lqin uzunligi (nm) — reflectance grafigi: materialning 'barmoq izi'.",
        "why": "Turli sirtlar yorug'likni turlicha qaytaradi; shu farq indekslar va klassifikatsiyaning asosi.",
        "formula": "har bir kanal: reflectance = DN × scale + offset (asl piksel, nearest)",
        "interpretation": ("O'simlik: yashilda kichik cho'qqi, qizilda chuqurlik, 700–750 nm da keskin o'sish "
                           "('red edge'), NIR'da yuqori plato. Suv: ko'k/yashilda past, NIR va SWIR'da ~0. "
                           "Beton/tuproq: to'lqin uzunligi bilan sekin o'sadi."),
        "limitations": ("20 m va 60 m kanallar kattaroq maydonni o'rtachalaydi — kichik obyektlar (ko'cha "
                        "daraxtlari) uchun aralash (mixed) piksel. Bulutli piksel spektri sirtni ko'rsatmaydi — "
                        "SCL/QA sinfiga qarang."),
        "references": ["https://sentiwiki.copernicus.eu/web/s2-mission"],
    },
))
