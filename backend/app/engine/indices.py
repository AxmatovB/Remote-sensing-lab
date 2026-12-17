"""Spektral indekslar. Formulalar asl ilmiy maqolalardan.

Tekshiruv (Raster Processing, 2026-12):
- NDVI  (NIR−RED)/(NIR+RED) — Rouse et al. 1974 ✔
- NDWI  (GREEN−NIR)/(GREEN+NIR) — McFeeters 1996 ✔ (Gao 1996 NDWI = (NIR−SWIR)/(NIR+SWIR) boshqa indeks!)
- MNDWI (GREEN−SWIR1)/(GREEN+SWIR1), SWIR1 = TM5 1.55–1.75 µm ≈ S2 B11 — Xu 2006 ✔
- NDBI  (SWIR1−NIR)/(SWIR1+NIR), TM5 va TM4 — Zha et al. 2003 ✔
- SAVI  (1+L)(NIR−RED)/(NIR+RED+L), L=0.5 — Huete 1988 ✔. Reflectance 0..1 bo'lganda qiymat [-1, 1]
        oralig'ida (ilgari [-1.5, 1.5] yozilgan edi — tuzatildi).
- EVI   G(NIR−RED)/(NIR+C1·RED−C2·BLUE+L), G=2.5, C1=6, C2=7.5, L=1 — Huete et al. 2002 ✔.
        Chegaralanmagan: maxraj 0 ga yaqin bo'lsa ±1 dan chiqadi.
- NBR   (NIR−SWIR2)/(NIR+SWIR2), TM4 va TM7 — Key & Benson 2006 ✔
Kirishlar — sirt reflectance (0..1), DN emas.
"""
from __future__ import annotations

import numpy as np

INDICES: dict[str, dict] = {
    "ndvi": {
        "name": "NDVI — Normalized Difference Vegetation Index",
        "formula": "NDVI = (NIR − RED) / (NIR + RED)",
        "bands": ["nir", "red"],
        "range": [-1, 1],
        "reference": "Rouse J.W. et al., 1974. Monitoring vegetation systems in the Great Plains with ERTS. NASA SP-351.",
        "variables": {"NIR": "Yaqin infraqizil reflectance (S2: B08, Landsat: B5)", "RED": "Qizil reflectance (S2: B04, Landsat: B4)"},
        "how": "Yashil barg xlorofili qizil nurni yutadi, barg hujayra tuzilishi esa NIR'ni kuchli qaytaradi. Shuning uchun o'simlikda NIR ≫ RED va NDVI yuqori bo'ladi.",
        "interpretation": [[-1, 0, "Suv, qor, bulut"], [0, 0.2, "Ochiq tuproq, qum, tosh, shahar"], [0.2, 0.5, "Siyrak o'simlik, butalar, o'tloq"], [0.5, 1, "Zich, sog'lom o'simlik"]],
        "limitations": "Zich o'simlikda to'yinadi (≈0.8+ dan keyin farq sezilmaydi); siyrak qoplamda tuproq rangi ta'sir qiladi; atmosfera tuzatilmagan ma'lumotda qiymatlar siljiydi.",
        "uses": ["Ekin holati monitoringi", "Qurg'oqchilik", "Yashil maydonlar xaritasi"],
        "cmap": "ndvi",
    },
    "ndwi": {
        "name": "NDWI — Normalized Difference Water Index (McFeeters)",
        "formula": "NDWI = (GREEN − NIR) / (GREEN + NIR)",
        "bands": ["green", "nir"],
        "range": [-1, 1],
        "reference": "McFeeters S.K., 1996. The use of the NDWI in the delineation of open water features. IJRS 17(7).",
        "variables": {"GREEN": "Yashil reflectance (S2: B03, Landsat: B3)", "NIR": "Yaqin infraqizil (S2: B08, Landsat: B5)"},
        "how": "Suv yashil nurni nisbatan qaytaradi, NIR'ni deyarli to'liq yutadi. Natijada suvda NDWI > 0.",
        "interpretation": [[-1, 0, "Quruqlik, o'simlik"], [0, 0.3, "Nam yuzalar, sayoz suv, aralash piksel"], [0.3, 1, "Ochiq suv"]],
        "limitations": "Shahar qurilmalari ham ijobiy qiymat berishi mumkin — shahar hududida MNDWI ishonchliroq.",
        "uses": ["Ochiq suv chegaralari", "Suv omborlari monitoringi"],
        "cmap": "water",
    },
    "mndwi": {
        "name": "MNDWI — Modified NDWI (Xu)",
        "formula": "MNDWI = (GREEN − SWIR1) / (GREEN + SWIR1)",
        "bands": ["green", "swir16"],
        "range": [-1, 1],
        "reference": "Xu H., 2006. Modification of NDWI to enhance open water features. IJRS 27(14).",
        "variables": {"GREEN": "Yashil (S2: B03, Landsat: B3)", "SWIR1": "Qisqa to'lqinli IQ 1 (S2: B11, Landsat: B6)"},
        "how": "SWIR'ni suv NIR'dan ham kuchliroq yutadi, beton esa SWIR'ni yaxshi qaytaradi — shahar va suv yaxshiroq ajraladi.",
        "interpretation": [[-1, 0, "Quruqlik, qurilma"], [0, 1, "Suv"]],
        "limitations": "Sentinel-2 da SWIR1 20 m — natija 20 m dan aniq bo'lmaydi; tog' soyalari ham ijobiy chiqishi mumkin.",
        "uses": ["Shahar ichidagi suv", "Qirg'oq chizig'i"],
        "cmap": "water",
    },
    "ndbi": {
        "name": "NDBI — Normalized Difference Built-up Index",
        "formula": "NDBI = (SWIR1 − NIR) / (SWIR1 + NIR)",
        "bands": ["swir16", "nir"],
        "range": [-1, 1],
        "reference": "Zha Y., Gao J., Ni S., 2003. Use of NDBI in automatically mapping urban areas from TM imagery. IJRS 24(3).",
        "variables": {"SWIR1": "S2: B11, Landsat: B6", "NIR": "S2: B08, Landsat: B5"},
        "how": "Qurilma materiallari SWIR'ni NIR'dan ko'proq qaytaradi, o'simlikda esa aksincha.",
        "interpretation": [[-1, 0, "O'simlik, suv"], [0, 0.2, "Ochiq tuproq yoki qurilma (aralash)"], [0.2, 1, "Zich qurilma"]],
        "limitations": "Quruq ochiq tuproq va qum ham ijobiy qiymat beradi — cho'l hududlarida shahar bilan aralashadi.",
        "uses": ["Shahar kengayishi", "Urbanizatsiya tahlili"],
        "cmap": "diverging",
    },
    "savi": {
        "name": "SAVI — Soil Adjusted Vegetation Index",
        "formula": "SAVI = (1 + L) · (NIR − RED) / (NIR + RED + L),  L = 0.5",
        "bands": ["nir", "red"],
        "range": [-1, 1],
        "params": {"L": 0.5},
        "reference": "Huete A.R., 1988. A soil-adjusted vegetation index (SAVI). Remote Sensing of Environment 25(3).",
        "variables": {"NIR": "S2: B08, Landsat: B5", "RED": "S2: B04, Landsat: B4", "L": "Tuproq tuzatish koeffitsienti (0 — zich o'simlik, 1 — juda siyrak; odatda 0.5)"},
        "how": "Siyrak o'simlikda tuproq yorqinligi NDVI'ni buzadi; L qo'shilishi bu ta'sirni kamaytiradi. Qurg'oqchil hududlar (Qizilqum) uchun foydali.",
        "interpretation": [[-1, 0.1, "O'simliksiz"], [0.1, 0.3, "Siyrak"], [0.3, 1, "O'rtacha va zich"]],
        "limitations": "L ni hudud uchun to'g'ri tanlash kerak; zich o'simlikda NDVI dan afzalligi yo'q.",
        "uses": ["Cho'l va yarim cho'l o'simligi", "Yaylovlar"],
        "cmap": "ndvi",
    },
    "evi": {
        "name": "EVI — Enhanced Vegetation Index",
        "formula": "EVI = 2.5 · (NIR − RED) / (NIR + 6·RED − 7.5·BLUE + 1)",
        "bands": ["nir", "red", "blue"],
        # "range" — rang shkalasi va talqin uchun KO'RSATISH diapazoni (display range), nazariy chegara emas.
        "range": [-1, 1],
        "display_range": [-1, 1],
        "theoretical_range": None,     # chegaralanmagan (maxraj 0 ga yaqinlashishi mumkin)
        "range_note": ("[-1, 1] — faqat ko'rsatish (rang shkalasi) diapazoni. EVI nazariy jihatdan chegaralanmagan: "
                       "maxraj NIR + 6·RED − 7.5·BLUE + 1 nolga yaqin bo'lsa qiymat ±1 dan chiqadi; bunday "
                       "piksellar rang shkalasida chetki rang bilan ko'rsatiladi va 'diapazondan tashqari' deb "
                       "sanaladi. Sog'lom o'simlik uchun odatiy qiymatlar taxminan 0.2–0.8 (USGS Landsat EVI tavsifi)."),
        "reference": "Huete A. et al., 2002. Overview of the radiometric and biophysical performance of the MODIS vegetation indices. RSE 83.",
        "variables": {"NIR": "S2: B08, Landsat: B5", "RED": "S2: B04", "BLUE": "S2: B02 — aerozol ta'sirini tuzatadi", "G=2.5, C1=6, C2=7.5, L=1": "MODIS algoritmi koeffitsientlari"},
        "how": "Ko'k kanal atmosfera aerozolini, L esa fon (tuproq) ta'sirini kamaytiradi; zich o'simlikda NDVI kabi tez to'yinmaydi.",
        "interpretation": [[-1, 0.1, "O'simliksiz"], [0.1, 0.4, "Siyrak/o'rtacha"], [0.4, 1, "Zich"]],
        "limitations": "Faqat atmosferasi tuzatilgan reflectance'da to'g'ri ishlaydi. EVI matematik jihatdan [-1, 1] bilan chegaralanmagan: maxraj (NIR + 6·RED − 7.5·BLUE + 1) 0 ga yaqinlashsa (bulut, qor, juda yorqin tom, ko'k kanali kuchli piksellar) qiymat ±1 dan chiqib ketadi — bunday piksellar shubhali deb qaraladi.",
        "uses": ["Tropik o'rmonlar, zich ekinlar"],
        "cmap": "ndvi",
    },
    "nbr": {
        "name": "NBR — Normalized Burn Ratio",
        "formula": "NBR = (NIR − SWIR2) / (NIR + SWIR2)",
        "bands": ["nir", "swir22"],
        "range": [-1, 1],
        "reference": "Key C.H., Benson N.C., 2006. Landscape Assessment: Ground measure of severity (CBI) and remote sensing of severity (NBR). USDA RMRS-GTR-164-CD.",
        "variables": {"NIR": "S2: B08 (yoki B8A), Landsat: B5", "SWIR2": "S2: B12, Landsat: B7"},
        "how": "Yonib ketgan hududda NIR keskin pasayadi, SWIR2 oshadi. Yong'indan oldingi va keyingi NBR farqi (dNBR) kuyish darajasini beradi.",
        "interpretation": [[-1, 0, "Kuygan yoki ochiq yer"], [0, 0.3, "Siyrak o'simlik"], [0.3, 1, "Sog'lom o'simlik"]],
        "limitations": "dNBR uchun bir xil mavsumdagi ikki sahna kerak; SWIR2 Sentinel-2 da 20 m.",
        "uses": ["Yong'in oqibatlari", "dNBR kuyish darajasi"],
        "cmap": "diverging",
    },
}


def _nd(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        out = (a - b) / (a + b)
    out[~np.isfinite(out)] = np.nan
    return out


def compute(name: str, b: dict[str, np.ndarray], L: float = 0.5) -> np.ndarray:
    name = name.lower()
    if name == "ndvi":
        r = _nd(b["nir"], b["red"])
    elif name == "ndwi":
        r = _nd(b["green"], b["nir"])
    elif name == "mndwi":
        r = _nd(b["green"], b["swir16"])
    elif name == "ndbi":
        r = _nd(b["swir16"], b["nir"])
    elif name == "nbr":
        r = _nd(b["nir"], b["swir22"])
    elif name == "savi":
        with np.errstate(divide="ignore", invalid="ignore"):
            r = (1 + L) * (b["nir"] - b["red"]) / (b["nir"] + b["red"] + L)
    elif name == "evi":
        with np.errstate(divide="ignore", invalid="ignore"):
            r = 2.5 * (b["nir"] - b["red"]) / (b["nir"] + 6 * b["red"] - 7.5 * b["blue"] + 1)
    else:
        raise ValueError(f"Noma'lum indeks: {name}")
    r = r.astype("float32")
    r[~np.isfinite(r)] = np.nan
    return r


def pixel_trace(name: str, values: dict[str, float], L: float = 0.5) -> dict:
    """Bitta piksel uchun hisoblashni bosqichma-bosqich ko'rsatadi (ta'lim uchun)."""
    v = {k: float(x) for k, x in values.items()}
    steps = []
    if name in ("ndvi", "ndwi", "mndwi", "ndbi", "nbr"):
        a, b = {"ndvi": ("nir", "red"), "ndwi": ("green", "nir"), "mndwi": ("green", "swir16"),
                "ndbi": ("swir16", "nir"), "nbr": ("nir", "swir22")}[name]
        num, den = v[a] - v[b], v[a] + v[b]
        steps = [f"{a.upper()} = {v[a]:.4f},  {b.upper()} = {v[b]:.4f}",
                 f"Surat: {v[a]:.4f} − {v[b]:.4f} = {num:.4f}",
                 f"Maxraj: {v[a]:.4f} + {v[b]:.4f} = {den:.4f}",
                 f"Natija: {num:.4f} / {den:.4f} = {num / den:.4f}" if den else "Maxraj 0 — natija aniqlanmagan"]
        res = num / den if den else None
    elif name == "savi":
        num, den = (1 + L) * (v["nir"] - v["red"]), v["nir"] + v["red"] + L
        res = num / den if den else None
        steps = [f"NIR = {v['nir']:.4f}, RED = {v['red']:.4f}, L = {L}",
                 f"Surat: (1 + {L}) × ({v['nir']:.4f} − {v['red']:.4f}) = {num:.4f}",
                 f"Maxraj: {v['nir']:.4f} + {v['red']:.4f} + {L} = {den:.4f}",
                 f"Natija: {num:.4f} / {den:.4f} = {res:.4f}" if res is not None else "Maxraj 0 — natija aniqlanmagan"]
    elif name == "evi":
        num = 2.5 * (v["nir"] - v["red"])
        den = v["nir"] + 6 * v["red"] - 7.5 * v["blue"] + 1
        res = num / den if den else None
        steps = [f"NIR = {v['nir']:.4f}, RED = {v['red']:.4f}, BLUE = {v['blue']:.4f}",
                 f"Surat: 2.5 × ({v['nir']:.4f} − {v['red']:.4f}) = {num:.4f}",
                 f"Maxraj: {v['nir']:.4f} + 6×{v['red']:.4f} − 7.5×{v['blue']:.4f} + 1 = {den:.4f}",
                 f"Natija: {res:.4f}" if res is not None else "Maxraj 0"]
    else:
        raise ValueError(name)
    return {"index": name, "inputs": v, "steps": steps, "value": res, "summary": trace_summary(name, v, res, L)}


def trace_summary(name: str, v: dict[str, float], res: float | None, L: float = 0.5) -> str:
    """Bir qatorli tushuntirish: "NIR = 0.3412, RED = 0.0521 → (0.3412−0.0521)/(0.3412+0.0521) = 0.7350"."""
    f = lambda k: f"{v[k]:.4f}"
    r = f"{res:.4f}" if res is not None else "aniqlanmagan (maxraj 0)"
    pairs = {"ndvi": ("nir", "red"), "ndwi": ("green", "nir"), "mndwi": ("green", "swir16"),
             "ndbi": ("swir16", "nir"), "nbr": ("nir", "swir22")}
    if name in pairs:
        a, b = pairs[name]
        return f"{a.upper()} = {f(a)}, {b.upper()} = {f(b)} → ({f(a)}−{f(b)})/({f(a)}+{f(b)}) = {r}"
    if name == "savi":
        return (f"NIR = {f('nir')}, RED = {f('red')}, L = {L} → (1+{L})·({f('nir')}−{f('red')})/"
                f"({f('nir')}+{f('red')}+{L}) = {r}")
    if name == "evi":
        return (f"NIR = {f('nir')}, RED = {f('red')}, BLUE = {f('blue')} → 2.5·({f('nir')}−{f('red')})/"
                f"({f('nir')}+6·{f('red')}−7.5·{f('blue')}+1) = {r}")
    return f"= {r}"


def nd_trace(a_name: str, b_name: str, va: float, vb: float) -> dict:
    """Ixtiyoriy ikki kanal normallangan farqi uchun trace (indices.custom)."""
    num, den = va - vb, va + vb
    res = num / den if den else None
    A, B = a_name.upper(), b_name.upper()
    steps = [f"{A} = {va:.4f},  {B} = {vb:.4f}", f"Surat: {va:.4f} − {vb:.4f} = {num:.4f}",
             f"Maxraj: {va:.4f} + {vb:.4f} = {den:.4f}",
             f"Natija: {num:.4f} / {den:.4f} = {res:.4f}" if res is not None else "Maxraj 0 — natija aniqlanmagan"]
    r = f"{res:.4f}" if res is not None else "aniqlanmagan"
    return {"index": f"nd({a_name},{b_name})", "inputs": {a_name: va, b_name: vb}, "steps": steps, "value": res,
            "summary": f"{A} = {va:.4f}, {B} = {vb:.4f} → ({va:.4f}−{vb:.4f})/({va:.4f}+{vb:.4f}) = {r}"}


def normalized_difference(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return _nd(a.astype("float32"), b.astype("float32")).astype("float32")


def class_shares(arr: np.ndarray, ranges: list, pixel_area_m2: float) -> dict:
    """INDICES interpretation oraliqlari bo'yicha AOI ulushi. Oraliq [a, b), oxirgisi [a, b].
    Nazariy diapazondan tashqaridagi qiymatlar (masalan, EVI > 1) eng yaqin chekka oraliqqa qo'shiladi
    va alohida `outside_range` da sanaladi."""
    v = arr[np.isfinite(arr)]
    n = int(v.size)
    rows = []
    lo_all, hi_all = ranges[0][0], ranges[-1][1]
    for i, (a, b, label) in enumerate(ranges):
        if i == 0:
            m = v < b
        elif i == len(ranges) - 1:
            m = v >= a
        else:
            m = (v >= a) & (v < b)
        c = int(m.sum())
        rows.append({"from": a, "to": b, "label": label, "pixels": c,
                     "percent": round(100.0 * c / n, 2) if n else 0.0,
                     "area_km2": round(c * pixel_area_m2 / 1e6, 4)})
    outside = int(((v < lo_all) | (v > hi_all)).sum())
    return {"total_pixels": n, "classes": rows, "outside_range": {"pixels": outside,
            "percent": round(100.0 * outside / n, 3) if n else 0.0, "range": [lo_all, hi_all]}}
