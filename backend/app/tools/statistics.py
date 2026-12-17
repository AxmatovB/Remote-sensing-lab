"""Statistics tool'lari: zonal statistika, gistogramma, sinflar maydoni."""
from __future__ import annotations

import numpy as np

from ..engine import postprocess as P
from ..engine import zonal as Z
from ..engine.vectorops import add_area, check_lonlat, fc, features_of
from .base import Output, Param, Tool, ToolContext, ToolError, register
from .classification import read_classes

CAT = "Statistics"


def _is_classes(r) -> bool:
    return any(bm.get("classes") for bm in (r.band_meta or []))


def run_zonal(ctx: ToolContext) -> None:
    r = ctx.raster("raster")
    try:
        feats = features_of(ctx.vector("zones"))
        check_lonlat(feats)
    except ValueError as e:
        raise ToolError(str(e)) from e
    if not feats:
        raise ToolError("Zonalar vektori bo'sh.")
    mode = ctx.params.get("mode") or "auto"
    if mode == "auto":
        mode = "classes" if _is_classes(r) else "continuous"
    id_field = (ctx.params.get("id_field") or "").strip()
    labels = [str(f["properties"].get(id_field, i + 1)) if id_field else str(f["properties"].get("name", i + 1))
              for i, f in enumerate(feats)]
    out_feats, table = [], []
    if mode == "classes":
        _, cls, names, _ = read_classes(ctx)
        codes = sorted(names)
        rows = Z.zonal_class_area(cls, feats, r.grid, codes)
        for f, row, lab in zip(feats, rows, labels):
            t = {"zone": row["zone"], "label": lab, "pixels": row["count"], "total_ha": row["total_ha"]}
            props = dict(f["properties"])
            for c in codes:
                d = row["classes"].get(c, {"area_ha": 0.0, "percent": 0.0}) if row.get("classes") else {"area_ha": 0.0, "percent": 0.0}
                t[f"{names[c]} (ga)"] = d["area_ha"]
                t[f"{names[c]} (%)"] = d["percent"]
                props[f"ha_{c}"] = d["area_ha"]
                props[f"pct_{c}"] = d["percent"]
            props["zone_pixels"] = row["count"]
            table.append(t)
            out_feats.append({"type": "Feature", "geometry": f["geometry"], "properties": props})
        ctx.report("class_legend", [{"code": c, "class": names[c], "property_ha": f"ha_{c}", "property_pct": f"pct_{c}"} for c in codes])
    else:
        band = ctx.params.get("band") or r.band_names[0]
        arr = r[band]
        rows = Z.zonal_stats(arr, r.valid, feats, r.grid)
        for f, row, lab in zip(feats, rows, labels):
            t = {"zone": row["zone"], "label": lab, **{k: (round(v, 6) if isinstance(v, float) else v)
                                                       for k, v in row.items() if k != "zone"}}
            table.append(t)
            props = dict(f["properties"])
            for k in ("count", "mean", "min", "max", "std", "median"):
                v = row[k]
                props[f"{band}_{k}"] = round(v, 6) if isinstance(v, float) else v
            out_feats.append({"type": "Feature", "geometry": f["geometry"], "properties": props})
        ctx.report("band", band)
    empty = sum(1 for t in table if not t.get("pixels", t.get("count")))
    if empty:
        ctx.log(f"{empty} ta zona raster bilan kesishmaydi yoki yaroqli piksel yo'q.", "warning")
    ctx.save_vector("zones", fc(add_area(out_feats, prefix="zone_")), label=f"Zonal statistika ({mode})")
    ctx.report("mode", mode)
    ctx.report("zonal", table)
    ctx.progress(100)


register(Tool(
    id="stats.zonal", category=CAT, name="Zonal statistika",
    description="Har bir zona (poligon) ichidagi piksellar statistikasi (count, mean, min, max, std, median) yoki sinflar xaritasi uchun har zonadagi sinflar maydoni.",
    params=[
        Param("raster", "raster", "Raster", "Uzluksiz (NDVI, reflectance) yoki sinflar rasteri."),
        Param("band", "band", "Kanal", "Uzluksiz rejimda; bo'sh — birinchi kanal.", required=False),
        Param("zones", "vector", "Zonalar", "Poligonlar (masalan tumanlar, dalalar) EPSG:4326 da."),
        Param("mode", "enum", "Rejim", options=[{"value": "auto", "label": "Avtomatik"}, {"value": "continuous", "label": "Uzluksiz statistika"},
                                              {"value": "classes", "label": "Sinflar maydoni"}], default="auto"),
        Param("id_field", "string", "Zona nomi atributi", "Jadvaldagi zona nomi uchun (masalan name).", default="", required=False, advanced=True),
    ],
    outputs=[Output("zones", "vector", "Statistikali zonalar"), Output("report", "report", "Zonalar jadvali")],
    run=run_zonal, version="1",
    edu={
        "what": "Zonal statistika — raster qiymatlarini vektor zonalar bo'yicha umumlashtirish. Piksel zonaga tegishli, agar uning markazi poligon ichida bo'lsa. Uzluksiz raster uchun: count, mean, min, max, std, median; sinflar rasteri uchun: har zonadagi har sinf maydoni (ga) va ulushi (%).",
        "why": "Masalan har tuman bo'yicha o'rtacha NDVI, har dala bo'yicha ekin holati, har mahalla bo'yicha yashil maydon ulushi — rasterni boshqaruv birliklariga bog'lash.",
        "inputs": "Raster, zonalar (poligon) va kanal. Nodata piksellar (bulut maskasi va h.k.) hisobga olinmaydi va alohida sanaladi.",
        "formula": "Zona Z uchun: mean = (1/n) Σ_{p∈Z} x_p; std = √((1/n) Σ (x_p − mean)²) (populyatsiya); median — tartiblangan qiymatlar o'rtasi. Sinf maydoni = n_c × piksel maydoni.",
        "interpretation": "count kichik bo'lsa (masalan < 30) statistika ishonchsiz. nodata_pixels — zonadagi yaroqsiz piksellar. Natija vektor sifatida ham saqlanadi — xaritada zonalarni o'rtacha qiymat bo'yicha bo'yash mumkin.",
        "limitations": "Piksel markazi qoidasi tufayli kichik yoki ingichka poligonlarda piksellar kam (10 m pikselda 1 ga = 100 piksel). Chegaradagi aralash piksellar to'liq bir zonaga yoki chetga tushadi. Ustma-ust zonalar mustaqil hisoblanadi.",
        "references": ["Tomlin C.D., 1990. Geographic Information Systems and Cartographic Modeling. Prentice Hall (zonal operations).",
                       "rasterio.features.geometry_mask — https://rasterio.readthedocs.io/"],
    }))


def run_histogram(ctx: ToolContext) -> None:
    r = ctx.raster("raster")
    band = ctx.params.get("band") or r.band_names[0]
    a = r[band]
    v = a[r.valid & np.isfinite(a)].astype(np.float64)
    if v.size == 0:
        raise ToolError(f"'{band}' kanalida yaroqli qiymat yo'q.")
    bins = int(ctx.params["bins"])
    lo = ctx.params.get("min")
    hi = ctx.params.get("max")
    lo = float(v.min()) if lo is None or lo == "" else float(lo)
    hi = float(v.max()) if hi is None or hi == "" else float(hi)
    if hi <= lo:
        raise ToolError("max min'dan katta bo'lishi kerak.")
    counts, edges = np.histogram(v, bins=bins, range=(lo, hi))
    outside = int(v.size - counts.sum())
    pct = np.percentile(v, [1, 2, 5, 25, 50, 75, 95, 98, 99])
    ctx.report("histogram", {"band": band, "counts": counts.tolist(), "edges": [float(e) for e in edges],
                             "bin_width": (hi - lo) / bins, "outside_range": outside})
    ctx.report("statistics", {"count": int(v.size), "nodata_pixels": int(a.size - v.size), "min": float(v.min()),
                              "max": float(v.max()), "mean": float(v.mean()), "std": float(v.std()),
                              "percentiles": {f"p{q}": float(x) for q, x in zip([1, 2, 5, 25, 50, 75, 95, 98, 99], pct)}})
    ctx.progress(100)


register(Tool(
    id="stats.histogram", category=CAT, name="Gistogramma",
    description="Kanal qiymatlarining taqsimoti (gistogramma), asosiy statistika va persentillar.",
    params=[
        Param("raster", "raster", "Raster"),
        Param("band", "band", "Kanal", "Bo'sh — birinchi kanal.", required=False),
        Param("bins", "integer", "Ustunlar soni (bins)", default=64, min=2, max=1024),
        Param("min", "number", "Diapazon boshi", "Bo'sh — minimal qiymat.", required=False, advanced=True),
        Param("max", "number", "Diapazon oxiri", "Bo'sh — maksimal qiymat.", required=False, advanced=True),
    ],
    outputs=[Output("report", "report", "Gistogramma va statistika")],
    run=run_histogram, version="1",
    edu={
        "what": "Gistogramma — qiymatlar diapazoni teng oraliqlarga (bins) bo'linib, har oraliqqa tushgan piksellar soni.",
        "why": "Kontrast cho'zish (stretch) chegaralarini tanlash, threshold klassifikatsiya uchun chegaralarni topish (masalan suv va quruqlik orasidagi 'vodiy'), ma'lumot sifatini (to'yinish, nodata) tekshirish.",
        "inputs": "Raster, kanal, bins soni, ixtiyoriy diapazon.",
        "formula": "Oraliq kengligi w = (max − min)/bins; i-ustun: min + i·w ≤ x < min + (i+1)·w (oxirgisi yopiq). Persentil p_q — qiymatlarning q% idan katta bo'lmagan qiymat.",
        "interpretation": "Ikki cho'qqili (bimodal) gistogramma ikki asosiy sinfni bildiradi — orasidagi minimum yaxshi chegara (Otsu usuli g'oyasi). p2–p98 — odatiy stretch diapazoni.",
        "limitations": "Bins soni ko'rinishga ta'sir qiladi; fazoviy joylashuv haqida ma'lumot bermaydi.",
        "references": ["Otsu N., 1979. A threshold selection method from gray-level histograms. IEEE Trans. SMC 9(1), 62–66.",
                       "Richards J.A., 2013. Remote Sensing Digital Image Analysis, 5th ed. Springer."],
    }))


def run_class_area(ctx: ToolContext) -> None:
    r, cls, names, classes = read_classes(ctx)
    table = P.class_areas(cls, r.grid, names)
    tot_px = int((cls > 0).sum())
    a = P.cell_area_m2(r.grid)
    total_m2 = P.weighted_count(cls > 0, a)
    ctx.report("class_areas", table + [{"code": None, "class": "Jami", "pixels": tot_px, "area_ha": round(total_m2 / 1e4, 2),
                                        "area_km2": round(total_m2 / 1e6, 4), "percent": 100.0}])
    ctx.report("pixel", {"crs": r.grid.crs, "pixel_size": r.grid.res,
                         "pixel_area_m2": float(a) if np.isscalar(a) else "kenglikka bog'liq (geografik CRS)"})
    ctx.progress(100)


register(Tool(
    id="stats.class_area", category=CAT, name="Sinflar maydoni",
    description="Sinflar rasterining har bir sinfi egallagan maydon: piksel, gektar, km² va foiz.",
    params=[Param("raster", "raster", "Sinflar rasteri", "Klassifikatsiya natijasi.")],
    outputs=[Output("report", "report", "Maydonlar jadvali")],
    run=run_class_area, version="1",
    edu={
        "what": "Har sinf piksellari soni piksel maydoniga ko'paytiriladi (pixel counting).",
        "why": "Yer qoplami statistikasi: masalan Toshkent hududida o'simlik, qurilma, suv ulushi.",
        "inputs": "Sinflar rasteri (0 = nodata hisobga olinmaydi).",
        "formula": "A_c = n_c × a_pix; UTM 10 m pikselda a_pix = 100 m² = 0.01 ga. Ulush = A_c / Σ A × 100%. Geografik CRS'da a_pix har qator kengligi bo'yicha geodezik hisoblanadi.",
        "interpretation": "Jami qator — klassifikatsiyalangan umumiy maydon.",
        "limitations": "Pixel counting klassifikatsiya xatolarini to'g'ridan-to'g'ri maydonga o'tkazadi (masalan UA past sinf maydoni ortiqcha). Ilmiy jihatdan to'g'ri maydon bahosi uchun xatolik matritsasi asosidagi tuzatish kerak (Olofsson et al., 2014).",
        "references": ["Olofsson P. et al., 2014. Good practices for estimating area and assessing accuracy of land change. RSE 148, 42–57."],
    }))
