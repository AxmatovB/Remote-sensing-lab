"""Change Detection tool'lari: image differencing, indeks farqi (masalan ΔNDVI), yer qoplami o'tish matritsasi.

Ikkinchi ("keyingi") raster birinchisining gridiga keltiriladi: uzluksiz qiymatlar — bilinear,
sinflar va SCL/QA — nearest.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
from rasterio.enums import Resampling

from ..engine import change as CH
from ..engine import postprocess as P
from ..engine.cloudmask import landsat_qa_mask, s2_scl_mask
from ..engine.indices import INDICES, compute
from .base import Output, Param, Tool, ToolContext, ToolError, register
from .classification import read_classes, save_classes

CAT = "Change Detection"
DIFF_INDICES = ["ndvi", "ndwi", "mndwi", "ndbi", "nbr"]


def qa_kind(r) -> str | None:
    """'qa' kanali qaysi sensor maskasi: 's2' (SCL sinf kodlari) yoki 'landsat' (QA_PIXEL bitlari)."""
    if "qa" not in r.bands:
        return None
    prov = r.provenance or {}
    col = str(prov.get("collection") or prov.get("platform") or "").lower()
    if col.startswith("sentinel-2"):
        return "s2"
    if "landsat" in col:
        return "landsat"
    ids = " ".join(map(str, prov.get("scene_ids") or [])).upper() + " " + r.name.upper()
    if "S2A_" in ids or "S2B_" in ids or "S2C_" in ids:
        return "s2"
    if "LC08" in ids or "LC09" in ids:
        return "landsat"
    q = r.bands["qa"][np.isfinite(r.bands["qa"])]
    if q.size and q.max() <= 11 and np.all(q == np.round(q)):
        return "s2"   # SCL kodlari 0..11
    return None


def bad_mask(r, qa: np.ndarray) -> np.ndarray:
    k = qa_kind(r)
    q = np.nan_to_num(qa, nan=0)
    if k == "s2":
        return s2_scl_mask(q.astype(np.uint8)) | ~np.isfinite(qa)
    if k == "landsat":
        return landsat_qa_mask(q.astype(np.uint16)) | ~np.isfinite(qa)
    return np.zeros(qa.shape, bool)


def load_pair(ctx: ToolContext, bands: list[str], mask_clouds: bool) -> tuple:
    """(before, after) — after kerakli kanallari before gridiga keltiriladi. Qaytaradi:
    rb, ra, bands_before, bands_after(aligned), valid (umumiy)."""
    rb, ra = ctx.raster("before"), ctx.raster("after")
    for r in (rb, ra):
        miss = [b for b in bands if b not in r.bands]
        if miss:
            raise ToolError(f"'{r.name}' datasetida {', '.join(miss)} kanal(lar)i yo'q. Mavjud: {', '.join(r.band_names)}")
    aligned = not CH.same_grid(rb.grid, ra.grid)
    if aligned:
        ctx.log(f"'{ra.name}' '{rb.name}' gridiga keltirildi (bilinear; QA — nearest): {rb.grid.crs}, {rb.grid.res} m.", "warning")
    bb = {b: rb.bands[b] for b in bands}
    ba = {b: CH.align_array(ra.bands[b], ra.grid, rb.grid, Resampling.bilinear) for b in bands}
    valid = rb.valid.copy()
    valid &= CH.align_array(ra.valid.astype(np.uint8), ra.grid, rb.grid, Resampling.nearest).astype(bool) if aligned else ra.valid
    for b in bands:
        valid &= np.isfinite(bb[b]) & np.isfinite(ba[b])
    masked = 0
    if mask_clouds:
        for r, label in ((rb, "oldingi"), (ra, "keyingi")):
            if "qa" not in r.bands:
                continue
            k = qa_kind(r)
            if k is None:
                ctx.log(f"{label} rasterning 'qa' kanali turi aniqlanmadi — bulut maskasi qo'llanmadi.", "warning")
                continue
            qa = r.bands["qa"] if r is rb else CH.align_array(ra.bands["qa"], ra.grid, rb.grid, Resampling.nearest)
            bm = bad_mask(r, qa) & valid
            masked += int(bm.sum())
            valid &= ~bm
        if masked:
            ctx.log(f"Bulut/soya/nodata maskasi (SCL yoki QA_PIXEL): {masked} piksel chiqarildi.")
    for w in CH.compare_acquisitions(rb.provenance or {}, ra.provenance or {}, rb.name, ra.name):
        ctx.log(w, "warning")
    if not valid.any():
        raise ToolError("Ikki rasterning umumiy yaroqli piksellari yo'q (hududlar kesishmaydi yoki hammasi maskalangan).")
    return rb, ra, bb, ba, valid, masked


def save_change_outputs(ctx, rb, diff, valid, cls, info, label_prefix, names3, unit_note=""):
    m = max(abs(info["low"]), abs(info["high"]), float(np.nanpercentile(np.abs(diff[valid]), 98)))
    d = np.where(valid, diff, np.nan).astype(np.float32)
    ctx.save_raster("difference", {"delta": d}, rb.grid, label=f"Δ {label_prefix}",
                    style={"type": "singleband", "band": "delta", "min": -m, "max": m, "cmap": "change"},
                    band_meta=[{"name": "delta", "description": f"Δ {label_prefix} = keyin − oldin{unit_note}"}])
    colors = {k: v[1] for k, v in CH.CHANGE_CLASSES.items()}
    save_classes(ctx, "change", cls, rb.grid, names3, colors=colors, codes=[1, 2, 3],
                 label=f"O'zgarish xaritasi ({label_prefix})", description=info["method"])
    ctx.report("thresholds", {k: (round(v, 6) if isinstance(v, float) else v) for k, v in info.items()})
    table = CH.area_table(cls, rb.grid, names3)
    total = {"code": None, "class": "Jami (umumiy yaroqli hudud)", "pixels": int(sum(t["pixels"] for t in table)),
             "area_ha": round(sum(t["area_ha"] for t in table), 2), "area_km2": round(sum(t["area_km2"] for t in table), 4),
             "percent": 100.0}
    ctx.report("change_areas", table + [total])
    ctx.report("histogram", CH.histogram(diff, valid))
    v = diff[valid]
    ctx.report("difference_stats", {"mean": float(v.mean()), "std": float(v.std()), "min": float(v.min()),
                                    "max": float(v.max()), "median": float(np.median(v)), "pixels": int(v.size)})


def _threshold(ctx, diff, valid):
    p = ctx.params
    if p["method"] == "fixed":
        return CH.threshold_map(diff, valid, threshold=p["threshold"])
    return CH.threshold_map(diff, valid, k_std=p["k_std"])


COMMON_THR = [
    Param("method", "enum", "Chegara usuli", "std — μ ± kσ (statistik); fixed — |Δ| > T.",
          options=[{"value": "std", "label": "μ ± k·σ (statistik)"}, {"value": "fixed", "label": "Belgilangan chegara |Δ| > T"}]),
    Param("k_std", "number", "k (σ soni)", "Faqat statistik usulda.", default=2.0, min=0.1, max=5),
    Param("threshold", "number", "Chegara T", "Faqat belgilangan usulda (Δ birligida).", default=0.1, min=0.0, max=10),
    Param("mask_clouds", "bool", "Bulut maskasi (qa)", "Ikkala rasterda 'qa' bo'lsa: bulut, soya, nodata piksellar chiqariladi (SCL 0,1,3,8,9,10 / QA_PIXEL bitlari 0–4).", default=True, required=False),
]

EDU_DATES = ("Ikki sana orasidagi farq faqat yer yuzasidagi o'zgarishdan emas, balki: (1) radiometrik farqlardan — "
             "turli sensor/sun'iy yo'ldosh (masalan Sentinel-2B va 2C, yoki Landsat va Sentinel), kalibrovka, quyosh "
             "balandligi, atmosfera holati, L2A processing baseline; (2) fenologiyadan — o'simlik mavsumiy sikli: "
             "may va avgust tasvirlari orasidagi NDVI farqi o'zgarish emas; (3) geometrik siljishdan (co-registration, "
             "≤ 0.5 piksel bo'lishi kerak) ham kelib chiqadi. Shuning uchun bir xil mavsum (yaxshisi ±2–3 hafta), "
             "bir xil sensor va bir xil ishlov darajasidagi (L2A surface reflectance) tasvirlar tanlanadi va bulutlar "
             "maskalanadi.")
REFS_CHANGE = [
    "Singh A., 1989. Digital change detection techniques using remotely-sensed data. IJRS 10(6), 989–1003.",
    "Lu D., Mausel P., Brondízio E., Moran E., 2004. Change detection techniques. IJRS 25(12), 2365–2401.",
    "Coppin P., Jonckheere I., Nackaerts K., Muys B., Lambin E., 2004. Digital change detection methods in ecosystem monitoring: a review. IJRS 25(9), 1565–1596.",
]

# ---------------------------------------------------------------- image difference


def run_image_difference(ctx: ToolContext) -> None:
    p = ctx.params
    rb0, ra0 = ctx.raster("before"), ctx.raster("after")
    band = p.get("band") or next((b for b in rb0.band_names if b in ra0.bands and b != "qa"), None)
    if not band:
        raise ToolError("Ikki rasterda umumiy kanal topilmadi.")
    rb, ra, bb, ba, valid, _ = load_pair(ctx, [band], bool(p.get("mask_clouds", True)))
    diff = CH.difference(bb[band], ba[band])
    cls, info = _threshold(ctx, diff, valid)
    info["band"] = band
    names3 = {1: f"{band} kamaygan (decrease)", 2: "O'zgarmagan (no change)", 3: f"{band} oshgan (increase)"}
    save_change_outputs(ctx, rb, diff, valid, cls, info, band, names3)
    ctx.report("summary", {"band": band, "before": rb.name, "after": ra.name,
                           "before_mean": float(bb[band][valid].mean()), "after_mean": float(ba[band][valid].mean()),
                           "method": info["method"]})
    ctx.progress(100)


register(Tool(
    id="change.image_difference", category=CAT, name="Tasvir farqi (image differencing)",
    description="Ikki sanadagi bir xil kanalni piksel bo'yicha ayiradi va farqni kamaygan / o'zgarmagan / oshgan sinflarga ajratadi.",
    params=[
        Param("before", "raster", "Oldingi sana (before)", "Masalan 2020 yilgi raster."),
        Param("after", "raster", "Keyingi sana (after)", "Masalan 2025 yilgi raster; kanal nomlari bir xil bo'lishi kerak."),
        Param("band", "band", "Kanal", "Bo'sh qoldirilsa — birinchi umumiy kanal.", required=False),
        replace(COMMON_THR[0], default="std"),
        *COMMON_THR[1:],
    ],
    outputs=[Output("difference", "raster", "Farq rasteri Δ"), Output("change", "raster", "O'zgarish xaritasi (3 sinf)"),
             Output("report", "report", "Maydonlar va gistogramma")],
    run=run_image_difference, version="2",
    edu={
        "what": "Image differencing — eng oddiy o'zgarishni aniqlash usuli: ikki sanadagi bir xil kanal qiymatlari ayiriladi. Farq 0 atrofida — o'zgarmagan, katta musbat yoki manfiy — o'zgargan piksellar.",
        "why": "Tez, tushunarli va har qanday kanal yoki indeksga qo'llanadi; shahar kengayishi, suv sathi, o'simlik yo'qolishi kabi o'zgarishlarni dastlabki aniqlash uchun.",
        "inputs": "Bir xil kanal nomli ikki raster (keyingisi oldingisining gridiga keltiriladi), kanal, chegara usuli. " + EDU_DATES,
        "formula": "Δ = X_keyin − X_oldin. Statistik chegara: Δ < μ_Δ − kσ_Δ → kamaygan, Δ > μ_Δ + kσ_Δ → oshgan (k odatda 1–2). Belgilangan chegara: |Δ| > T.",
        "interpretation": "Δ rasterida qizil — kamayish, ko'k — oshish. Maydonlar jadvali o'zgargan hududlarni gektar va km² da beradi. μ ± kσ usuli butun hududning taqsimotiga nisbiy: o'zgarish kam bo'lsa ham eng chetdagi piksellarni 'o'zgargan' deb belgilaydi.",
        "limitations": "Δ mutlaq qiymatga bog'liq — yorqin va qorong'i yuzalarda bir xil o'zgarish turlicha ko'rinadi. O'zgarish turini (nimadan nimaga) aytmaydi. Chegara tanlash subyektiv. Radiometrik va fenologik farqlar 'soxta o'zgarish' beradi.",
        "references": REFS_CHANGE,
    }))

# ---------------------------------------------------------------- index difference


def run_index_difference(ctx: ToolContext) -> None:
    p = ctx.params
    idx = p["index"]
    need = INDICES[idx]["bands"]
    from .indices import require_reflectance
    require_reflectance(ctx, ctx.raster("before"), list(need))
    require_reflectance(ctx, ctx.raster("after"), list(need))
    rb, ra, bb, ba, valid, _ = load_pair(ctx, need, bool(p.get("mask_clouds", True)))
    ib, ia = compute(idx, bb), compute(idx, ba)
    valid &= np.isfinite(ib) & np.isfinite(ia)
    diff = CH.difference(ib, ia)
    cls, info = _threshold(ctx, diff, valid)
    info["index"] = idx
    up = idx.upper()
    names3 = {1: f"{up} kamaygan (decrease)", 2: "O'zgarmagan (no change)", 3: f"{up} oshgan (increase)"}
    save_change_outputs(ctx, rb, diff, valid, cls, info, up, names3)
    ctx.report("index_stats", {"index": INDICES[idx]["name"], "formula": INDICES[idx]["formula"],
                               "before_mean": float(ib[valid].mean()), "after_mean": float(ia[valid].mean()),
                               "before_median": float(np.median(ib[valid])), "after_median": float(np.median(ia[valid]))})
    ctx.report("summary", {"index": up, "before": rb.name, "after": ra.name, "method": info["method"],
                           "decrease_ha": CH.area_table(cls, rb.grid, {1: ""})[0]["area_ha"],
                           "increase_ha": CH.area_table(cls, rb.grid, {3: ""})[0]["area_ha"]})
    ctx.progress(100)


register(Tool(
    id="change.index_difference", category=CAT, name="Indeks o'zgarishi (ΔNDVI, ΔNDWI, dNBR ...)",
    description="Ikki sanada tanlangan spektral indeksni hisoblaydi, farqini (Δ) va kamaygan / o'zgarmagan / oshgan xaritasini maydonlari bilan beradi.",
    params=[
        Param("before", "raster", "Oldingi sana (before)", "Reflectance raster."),
        Param("after", "raster", "Keyingi sana (after)", "Reflectance raster (bir xil kanallar)."),
        Param("index", "enum", "Indeks", options=[{"value": k, "label": INDICES[k]["name"]} for k in DIFF_INDICES], default="ndvi"),
        replace(COMMON_THR[0], default="fixed"),
        *COMMON_THR[1:],
    ],
    outputs=[Output("difference", "raster", "Δ indeks"), Output("change", "raster", "O'zgarish xaritasi (3 sinf)"),
             Output("report", "report", "Maydonlar (ga, km²) va gistogramma")],
    run=run_index_difference, version="2",
    band_requirements=lambda prm: {k: list(INDICES[prm.get("index") or "ndvi"]["bands"]) for k in ("before", "after")},
    edu={
        "what": "Indeks farqi: har sana uchun indeks (NDVI, NDWI, MNDWI, NDBI, NBR) hisoblanadi va ayiriladi: ΔI = I_keyin − I_oldin. Normallashtirilgan indekslar yoritilganlik farqlariga xom kanallardan kamroq sezgir.",
        "why": "ΔNDVI — o'simlik yo'qolishi yoki paydo bo'lishi (shahar kengayishi, yangi bog'lar); ΔNDWI/ΔMNDWI — suv yuzasi o'zgarishi (Orol, suv omborlari); ΔNDBI — qurilish; dNBR = NBR_oldin − NBR_keyin — yong'in darajasi (bu yerda Δ = keyin − oldin, ya'ni dNBR'ning teskari ishorasi).",
        "inputs": "Ikki reflectance raster (indeks uchun kerakli kanallar bilan), indeks, chegara (standart: |Δ| > 0.1). " + EDU_DATES,
        "formula": "ΔI = I(t2) − I(t1); masalan NDVI = (NIR − RED)/(NIR + RED). Sinflar: ΔI < −T → kamaygan, |ΔI| ≤ T → o'zgarmagan, ΔI > T → oshgan (yoki μ ± kσ). Maydon = piksellar soni × piksel maydoni (10 m → 100 m² = 0.01 ga).",
        "interpretation": "ΔNDVI < −0.1 — o'simlik kamaygan (qurilish, kesish, qurg'oqchilik, yig'im-terim); > +0.1 — o'simlik oshgan. Gistogramma o'zgarishsiz piksellar 0 atrofida to'planganini va chegaralarni ko'rsatadi. Jami qator umumiy yaroqli maydonni beradi (sinflar yig'indisi).",
        "limitations": "Indeks chegaralari universal emas. Ekin maydonlarida yig'im-terim sanasi farqi katta 'o'zgarish' beradi. Turli sensorlar (S2 B08 va Landsat B5) NIR diapazonlari farqi indeksni siljitadi. Bulut maskasi SCL/QA sifatiga bog'liq.",
        "references": REFS_CHANGE + ["Key C.H., Benson N.C., 2006. Landscape Assessment (dNBR). USDA RMRS-GTR-164-CD.",
                                     "Rouse J.W. et al., 1974. Monitoring vegetation systems in the Great Plains with ERTS. NASA SP-351."],
    }))

# ---------------------------------------------------------------- land cover change


def run_landcover(ctx: ToolContext) -> None:
    p = ctx.params
    rb, cb, nb, _clb = read_classes(ctx, "before")
    ra, ca0, na, _cla = read_classes(ctx, "after")
    if not CH.same_grid(rb.grid, ra.grid):
        ctx.log(f"'{ra.name}' '{rb.name}' gridiga keltirildi (nearest).", "warning")
    ca = CH.align_array(ca0, ra.grid, rb.grid, Resampling.nearest)
    for w in CH.compare_acquisitions(rb.provenance or {}, ra.provenance or {}, rb.name, ra.name):
        ctx.log(w, "warning")
    names = dict(nb)
    for c, n in na.items():
        if c in names and names[c] != n and not names[c].startswith("Sinf "):
            ctx.log(f"Kod {c}: oldingi rasterda '{names[c]}', keyingisida '{n}' — kodlar bir xil ma'noda ekanini tekshiring.", "warning")
        names.setdefault(c, n)
    codes = sorted(set(int(x) for x in np.unique(cb) if x) | set(int(x) for x in np.unique(ca) if x))
    tm = CH.transition_matrix(cb, ca, codes, rb.grid, names)
    both = (cb > 0) & (ca > 0)
    mode = p.get("mode") or "from_to"
    if mode == "binary":
        out = np.zeros(cb.shape, np.uint8)
        out[both] = 1
        out[both & (cb != ca)] = 2
        save_classes(ctx, "change", out, rb.grid, {1: "O'zgarmagan (unchanged)", 2: "O'zgargan (changed)"},
                     colors={1: (217, 217, 217), 2: (202, 0, 32)}, codes=[1, 2], label="Yer qoplami o'zgarishi (binar)")
    else:
        base = 10 if max(codes) <= 9 else None
        pair = cb.astype(np.int32) * 256 + ca.astype(np.int32)
        present = sorted(int(x) for x in np.unique(pair[both]))
        out = np.zeros(cb.shape, np.uint8)
        tnames, tcolors, tcodes = {}, {}, []
        lut = {}
        for i, pr in enumerate(present):
            a, b = divmod(pr, 256)
            code = a * base + b if base else i + 1
            if code > 255:
                raise ToolError("O'tishlar soni juda ko'p (255 dan ortiq) — 'binary' rejimini tanlang.")
            lut[pr] = code
            tcodes.append(code)
            tnames[code] = names.get(a, str(a)) if a == b else f"{names.get(a, a)} → {names.get(b, b)}"
            tcolors[code] = (217, 217, 217) if a == b else P.landcover_color(b, names.get(b))
        for pr, code in lut.items():
            out[both & (pair == pr)] = code
        save_classes(ctx, "change", out, rb.grid, tnames, colors=tcolors, codes=tcodes,
                     label="Yer qoplami o'tishlari (from → to)",
                     description=("kod = oldingi×10 + keyingi" if base else "kod — o'tish tartib raqami (nomlarga qarang)") +
                                 "; o'zgarmagan piksellar kulrang")
    ctx.report("transition_matrix", tm)
    ctx.report("per_class", tm["per_class"])
    ctx.report("summary", {"total_ha": tm["total_ha"], "changed_ha": tm["changed_ha"], "unchanged_ha": tm["unchanged_ha"],
                           "changed_percent": tm["changed_percent"], "classes": len(codes), "mode": mode,
                           "excluded_pixels": int(((cb > 0) ^ (ca > 0)).sum())})
    ctx.progress(100)


register(Tool(
    id="change.landcover", category=CAT, name="Yer qoplami o'zgarishi (o'tish matritsasi)",
    description="Ikki sanadagi sinflar xaritasini taqqoslaydi: o'tish matritsasi (ga), har sinf bo'yicha o'sish/kamayish va o'zgarish xaritasi.",
    params=[
        Param("before", "raster", "Oldingi sinflar xaritasi", "Klassifikatsiya natijasi (masalan 2020)."),
        Param("after", "raster", "Keyingi sinflar xaritasi", "Xuddi shu sinf kodlari bilan (masalan 2025)."),
        Param("mode", "enum", "O'zgarish xaritasi", options=[{"value": "from_to", "label": "from → to (har o'tish alohida)"},
                                                            {"value": "binary", "label": "O'zgargan / o'zgarmagan"}], default="from_to"),
    ],
    outputs=[Output("change", "raster", "O'zgarish xaritasi"), Output("report", "report", "O'tish matritsasi, gain/loss")],
    run=run_landcover, version="2",
    edu={
        "what": "Post-classification comparison: ikki sana alohida klassifikatsiya qilinadi, so'ng har piksel uchun 'oldin → keyin' sinf juftligi sanaladi. Natija — o'tish (transition) matritsasi: qator — oldingi sinf, ustun — keyingi sinf, qiymat — maydon (ga).",
        "why": "Nima nimaga aylanganini aniq ko'rsatadi: masalan qancha qishloq xo'jaligi yeri shahar hududiga, qancha suv yuzasi ochiq tuproqqa aylangan. Shahar kengayishi va yer fondidan foydalanish tahlilining asosiy vositasi.",
        "inputs": "Bir xil sinf kodlari (bir xil legend) bilan ikki sinflar rasteri; keyingisi oldingisining gridiga nearest usulida keltiriladi. Faqat ikkala sanada ham sinflangan piksellar hisobga olinadi. " + EDU_DATES,
        "formula": "M_ij = |{p : c_1(p) = i, c_2(p) = j}| × piksel maydoni. Diagonal — o'zgarmagan (persistence). Gain_j = Σ_i M_ij − M_jj; Loss_i = Σ_j M_ij − M_ii; Net = Gain − Loss. from→to kod = oldingi × 10 + keyingi (masalan 53 = Agriculture → Urban Area).",
        "interpretation": "Diagonal tashqarisidagi katta qiymatlar asosiy o'zgarish yo'nalishlarini ko'rsatadi. Har sinf uchun gain/loss/net jadvali. Xaritada o'zgarmagan piksellar kulrang, o'zgarganlar yangi sinf rangida.",
        "limitations": "Ikki xaritaning xatolari ko'payadi: har biri 85% aniq bo'lsa, o'zgarish xaritasining aniqligi taxminan 0.85² ≈ 72% gacha tushishi mumkin — ko'p 'o'zgarish' aslida klassifikatsiya xatosi. Kodlar ikkala xaritada bir xil ma'noda bo'lishi shart (K-Means klaster raqamlari sanalar orasida mos kelmaydi!).",
        "references": REFS_CHANGE + ["Pontius R.G., Shusas E., McEachern M., 2004. Detecting important categorical land changes while accounting for persistence. Agriculture, Ecosystems & Environment 101, 251–268.",
                                     "Olofsson P. et al., 2014. Good practices for estimating area and assessing accuracy of land change. RSE 148, 42–57."],
    }))
