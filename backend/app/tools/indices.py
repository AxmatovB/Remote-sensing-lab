"""Spectral Indices tool'lari: indices.ndvi, ndwi, mndwi, ndbi, savi, evi, nbr, custom.

Formulalar va talqin `app/engine/indices.py` dagi INDICES dan (manbalari bilan). Har bir natija:
- bitta kanalli dataset (kanal nomi = indeks id), style singleband (min/max = nazariy diapazon, cmap);
- hisobot: statistika + gistogramma, INDICES talqin oraliqlari bo'yicha AOI ulushi (%, km²),
  va pixel trace — tanlangan (lon/lat) yoki medianaga eng yaqin pikselda bosqichma-bosqich hisob.
"""
from __future__ import annotations

import numpy as np

from ..engine import indices as ix
from ..engine import rastercalc
from .base import Output, Param, RasterData, Tool, ToolContext, ToolError, register
from .raster import (clean_stats, lonlat_to_pixel, median_pixel, ops, p_input, pixel_lonlat, report, require_bands,
                     sanitize_name)

CAT = "Spectral Indices"

S2_BAND = {"nir": "B08", "red": "B04", "green": "B03", "blue": "B02", "swir16": "B11", "swir22": "B12"}
LS_BAND = {"nir": "B5", "red": "B4", "green": "B3", "blue": "B2", "swir16": "B6", "swir22": "B7"}


def _point_params() -> list[Param]:
    return [
        Param("lon", "number", "Nuqta: uzunlik (lon)", "Pixel trace uchun nuqta (EPSG:4326). Bo'sh — medianaga eng yaqin piksel.",
              default=None, required=False, min=-180, max=180, advanced=True),
        Param("lat", "number", "Nuqta: kenglik (lat)", "", default=None, required=False, min=-90, max=90, advanced=True),
    ]


def _trace_pixel(ctx: ToolContext, r: RasterData, result: np.ndarray) -> tuple[int, int, str]:
    lon, lat = ctx.params.get("lon"), ctx.params.get("lat")
    if lon is not None and lat is not None:
        row, col = lonlat_to_pixel(r.grid, float(lon), float(lat))
        if not np.isfinite(result[row, col]):
            raise ToolError(f"Tanlangan nuqtada ({float(lon):.5f}, {float(lat):.5f}) ma'lumot yo'q (NaN) — boshqa nuqta tanlang.")
        return row, col, "user_point"
    mp = median_pixel(result)
    if mp is None:
        raise ToolError("Natijada birorta ham haqiqiy piksel yo'q (hammasi NaN).")
    return mp[0], mp[1], "median_pixel"


def _report(ctx: ToolContext, r: RasterData, key: str, arr: np.ndarray, rng: list, ranges: list | None,
            trace: dict, extra: dict | None = None) -> None:
    lo, hi = rng
    st = clean_stats(arr, bins=50, rng=(lo, hi))
    v = arr[np.isfinite(arr)]
    st["histogram_range"] = [lo, hi]
    st["outside_histogram"] = int(((v < lo) | (v > hi)).sum())
    rep = {"index": key, "stats": st, "trace": trace, "pixel_area_m2": r.grid.pixel_area_m2,
           "valid_area_km2": round(v.size * r.grid.pixel_area_m2 / 1e6, 4)}
    if ranges:
        rep["class_shares"] = ix.class_shares(arr, ranges, r.grid.pixel_area_m2)
    rep.update(extra or {})
    report(ctx, key, rep)


def _band_labels(r: RasterData) -> dict:
    return LS_BAND if str(r.provenance.get("collection") or "").startswith("landsat") else S2_BAND


def require_reflectance(ctx: ToolContext, r: RasterData, bands: list[str]) -> None:
    """Spektral indeks fizik (sirt) reflectance talab qiladi. Kontrast/kompozit natijasi kabi faqat ko'rish uchun
    cho'zilgan (display) kanallarda indeks qiymati ma'nosiz bo'ladi — shuning uchun bunday kirish rad etiladi."""
    units = {str(m.get("name")): str(m.get("unit") or "") for m in (r.band_meta or [])}
    bad = [b for b in bands if "display" in units.get(b, "").lower()]
    if bad:
        raise ToolError(
            f"'{ctx.tool.name}' fizik reflectance kanallarini talab qiladi, lekin {', '.join(bad)} kanal(lar)i faqat "
            f"ko'rish uchun cho'zilgan (kompozit yoki tasvirni yaxshilash natijasi, birlik: {units[bad[0]]}). "
            "Indeksni yaxshilashdan oldingi reflectance rasterida (masalan, 'Sahnadan ma'lumot olish' yoki "
            "'Bulut maskasi' natijasida) hisoblang.")


def _make_index_run(key: str):
    info = ix.INDICES[key]

    def run(ctx: ToolContext) -> None:
        r = ctx.raster("input")
        need = info["bands"]
        require_reflectance(ctx, r, list(need))
        L = float(ctx.params.get("L", 0.5) if ctx.params.get("L") is not None else 0.5)
        ctx.progress(10, f"{key.upper()} hisoblanmoqda: {info['formula']}")
        ctx.check_cancelled()
        res = ix.compute(key, {b: r.bands[b] for b in need}, L=L)
        res[~r.valid] = np.nan
        ctx.progress(60, "Statistika va talqin")
        row, col, how = _trace_pixel(ctx, r, res)
        vals = {b: float(r.bands[b][row, col]) for b in need}
        tr = ix.pixel_trace(key, vals, L=L)
        lon, lat = pixel_lonlat(r.grid, row, col)
        labels = _band_labels(r)
        tr.update({"row": row, "col": col, "lon": lon, "lat": lat, "selected_by": how,
                   "raster_value": float(res[row, col]), "bands": {b: labels.get(b, b) for b in need},
                   "formula": info["formula"]})
        lo, hi = info["range"]
        name = info["name"].split(" — ")[0]
        ctx.save_raster(key, {key: res}, r.grid,
                        band_meta=[{"name": key, "description": info["name"], "unit": "indeks (o'lchovsiz)",
                                    "formula": info["formula"]}],
                        style={"type": "singleband", "band": key, "min": lo, "max": hi, "cmap": info["cmap"]},
                        label=name + (f" (L={L:g})" if key == "savi" else ""))
        extra = {"formula": info["formula"], "reference": info["reference"]}
        if key == "savi":
            extra["L"] = L
        if key == "evi":
            v = res[np.isfinite(res)]
            extra["evi_out_of_range_note"] = (
                f"{int(((v < -1) | (v > 1)).sum())} piksel [-1, 1] dan tashqarida — EVI chegaralanmagan; maxraj "
                "(NIR + 6·RED − 7.5·BLUE + 1) kichik bo'lgan juda yorqin yuzalarda (tomlar, bulut) shunday bo'ladi.")
        _report(ctx, r, key, res, info["range"], info["interpretation"], tr, extra)
        ctx.progress(100, "Tayyor")
    return run


def _edu(key: str) -> dict:
    i = ix.INDICES[key]
    interp = "; ".join(f"{a} … {b}: {t}" for a, b, t in i["interpretation"])
    return {
        "what": i["name"],
        "why": i["how"] + (" Qo'llanilishi: " + ", ".join(i.get("uses", [])) + "." if i.get("uses") else ""),
        "inputs": "Kanallar (sirt reflectance, 0..1): " + "; ".join(f"{k} — {v}" for k, v in i["variables"].items()),
        "formula": i["formula"],
        "variables": i["variables"],
        "interpretation": interp,
        "interpretation_ranges": i["interpretation"],
        "limitations": i["limitations"],
        "references": [i["reference"]],
        "range": i["range"],
    }


SHORT = {
    "ndvi": "NDVI — o'simlik indeksi",
    "ndwi": "NDWI — suv indeksi (McFeeters)",
    "mndwi": "MNDWI — modifikatsiyalangan suv indeksi",
    "ndbi": "NDBI — qurilma (shahar) indeksi",
    "savi": "SAVI — tuproqqa moslangan o'simlik indeksi",
    "evi": "EVI — kuchaytirilgan o'simlik indeksi",
    "nbr": "NBR — kuyish indeksi (Normalized Burn Ratio)",
}

for _key in ("ndvi", "ndwi", "mndwi", "ndbi", "savi", "evi", "nbr"):
    _info = ix.INDICES[_key]
    _params = [p_input(requires=list(_info["bands"]),
                       description=f"Kerakli kanallar: {', '.join(_info['bands'])} (sirt reflectance).")]
    if _key == "savi":
        _params.append(Param("L", "number", "L (tuproq koeffitsienti)", "0 — zich o'simlik (SAVI = NDVI), 0.5 — standart, "
                             "1 — juda siyrak o'simlik.", default=0.5, min=0, max=1))
    _params += _point_params()
    register(Tool(
        id=f"indices.{_key}", category=CAT, name=SHORT[_key],
        description=f"{_info['formula']}. {_info['how']}",
        params=_params,
        outputs=[Output(_key, "raster", _info["name"].split(" — ")[0]), Output("report", "report", "Hisobot")],
        run=_make_index_run(_key),
        edu=_edu(_key),
    ))


# =============================================================== indices.custom
def _run_custom(ctx: ToolContext) -> None:
    r = ctx.raster("input")
    mode = ctx.params.get("mode") or "nd"
    out = sanitize_name(ctx.params.get("output_name"), "index")
    if mode == "nd":
        a, b = ctx.params.get("band_a"), ctx.params.get("band_b")
        if not a or not b:
            raise ToolError("Normallangan farq uchun A va B kanallarini tanlang.")
        a, b = str(a), str(b)
        if a == b:
            raise ToolError("A va B kanallari har xil bo'lishi kerak (aks holda natija 0).")
        require_bands(ctx, "Kirish rasteri", [a, b], r)
        res = ix.normalized_difference(r.bands[a], r.bands[b])
        formula = f"({a} − {b}) / ({a} + {b})"
        used = [a, b]
        rng = [-1, 1]
    else:
        expr = str(ctx.params.get("expression") or "")
        _, used_set = ops(rastercalc.parse, expr, r.band_names)
        used = sorted(used_set)
        res = ops(rastercalc.evaluate, expr, {k: r.bands[k] for k in used}, (r.grid.height, r.grid.width))
        formula = expr
        rng = None
    res[~r.valid] = np.nan
    row, col, how = _trace_pixel(ctx, r, res)
    if mode == "nd":
        tr = ix.nd_trace(used[0], used[1], float(r.bands[used[0]][row, col]), float(r.bands[used[1]][row, col]))
    else:
        vals = {k: float(r.bands[k][row, col]) for k in used}
        val = rastercalc.evaluate_scalar(formula, vals)
        tr = {"index": out, "inputs": vals, "value": val,
              "steps": [", ".join(f"{k} = {v:.4f}" for k, v in vals.items()), f"{formula} = {val:.4f}" if val is not None else "NaN"],
              "summary": ", ".join(f"{k.upper()} = {v:.4f}" for k, v in vals.items()) +
                         (f" → {formula} = {val:.4f}" if val is not None else " → NaN")}
    lon, lat = pixel_lonlat(r.grid, row, col)
    tr.update({"row": row, "col": col, "lon": lon, "lat": lat, "selected_by": how, "raster_value": float(res[row, col]),
               "formula": formula})
    if rng is None:
        v = res[np.isfinite(res)]
        rng = [float(np.percentile(v, 2)), float(np.percentile(v, 98))] if v.size else [0.0, 1.0]
        if rng[0] == rng[1]:
            rng = [rng[0] - 0.5, rng[1] + 0.5]
    cmap = ctx.params.get("cmap") or "viridis"
    ctx.save_raster("index", {out: res}, r.grid,
                    band_meta=[{"name": out, "description": formula, "unit": "indeks"}],
                    style={"type": "singleband", "band": out, "min": rng[0], "max": rng[1], "cmap": cmap}, label=out)
    _report(ctx, r, out, res, rng, None, tr, {"formula": formula, "mode": mode, "bands_used": used})
    ctx.progress(100, "Tayyor")


register(Tool(
    id="indices.custom", category=CAT, name="O'z indeksingiz (Custom index)",
    description="Istalgan ikki kanalning normallangan farqi (A − B)/(A + B) yoki raster kalkulyator formulasi bilan o'z indeksingiz.",
    params=[
        p_input(),
        Param("mode", "enum", "Turi", "", default="nd",
              options=[{"value": "nd", "label": "Normallangan farq (A − B)/(A + B)"},
                       {"value": "formula", "label": "Formula (raster kalkulyator)"}]),
        Param("band_a", "band", "A kanali", "Masalan nir.", required=False),
        Param("band_b", "band", "B kanali", "Masalan rededge1 (NDRE uchun).", required=False),
        Param("expression", "expression", "Formula", "Faqat 'formula' turi uchun. Masalan: 2.5 * (nir - red) / (nir + 2.4 * red + 1)",
              default=None, required=False),
        Param("output_name", "string", "Indeks nomi", "Masalan ndre.", default="index", required=False),
        Param("cmap", "enum", "Rang shkalasi", "", default="viridis", required=False, advanced=True,
              options=["viridis", "ndvi", "water", "diverging", "gray"]),
    ] + _point_params(),
    outputs=[Output("index", "raster", "Indeks"), Output("report", "report", "Hisobot")],
    run=_run_custom,
    edu={
        "what": "Custom index — ikki kanal normallangan farqi yoki ixtiyoriy formula bilan yangi spektral indeks yasash.",
        "why": "Adabiyotda yuzlab indeks bor (NDRE, GNDVI, NDMI, NDSI ...). Ularning ko'pi normallangan farq: "
               "obyekt kuchli qaytaradigan va kuchli yutadigan ikki kanal tanlanadi.",
        "inputs": "Raster; A va B kanallar yoki formula.",
        "formula": "ND = (A − B)/(A + B), natija −1..1. Misollar: NDRE = (nir − rededge1)/(nir + rededge1) "
                   "(Gitelson & Merzlyak 1994); NDMI = (nir − swir16)/(nir + swir16) (Gao 1996, NDWI-Gao); "
                   "GNDVI = (nir − green)/(nir + green) (Gitelson et al. 1996).",
        "interpretation": "Musbat qiymat — A kanali B dan kuchliroq qaytarilgan. Hisobotda medianaga yaqin piksel misolida hisob.",
        "limitations": "Formula rejimida natija diapazoni oldindan noma'lum — rang shkalasi P2–P98 bo'yicha. "
                       "0 ga bo'lish NaN beradi.",
        "references": ["Index DataBase: https://www.indexdatabase.de",
                       "Gao B.-C., 1996. NDWI — A normalized difference water index for remote sensing of vegetation liquid "
                       "water from space. Remote Sensing of Environment 58(3).",
                       "Gitelson A., Merzlyak M.N., 1994. Spectral reflectance changes associated with autumn senescence of "
                       "Aesculus hippocastanum and Acer platanoides leaves. J. Plant Physiology 143."],
    },
))
