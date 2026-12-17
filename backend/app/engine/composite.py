"""RGB band combination va kontrast cho'zish (stretch).

Kanal kombinatsiyalari manbalari:
- Sentinel Hub custom scripts, "Sentinel-2 composites": https://custom-scripts.sentinel-hub.com/sentinel-2/composites/
- USGS "Common Landsat Band Combinations":
  https://www.usgs.gov/media/images/common-landsat-band-combinations
Kanal nomlari — dataset common nomlari (Landsat'da `nir` = OLI B5, `swir16` = B6, `swir22` = B7).
"""
from __future__ import annotations

import numpy as np

S2_PRESETS = {
    "natural": {"bands": ["red", "green", "blue"], "label": "4-3-2 Natural Color (tabiiy rang)"},
    "cir": {"bands": ["nir", "red", "green"], "label": "8-4-3 Color Infrared (o'simlik qizil)"},
    "swir": {"bands": ["swir22", "nir", "red"], "label": "12-8-4 SWIR composite"},
    "agriculture": {"bands": ["swir16", "nir", "blue"], "label": "11-8-2 Agriculture"},
    "geology": {"bands": ["swir22", "swir16", "blue"], "label": "12-11-2 Geology"},
    "urban": {"bands": ["swir22", "swir16", "red"], "label": "12-11-4 False color urban"},
}
LANDSAT_PRESETS = {
    "natural": {"bands": ["red", "green", "blue"], "label": "4-3-2 Natural Color"},
    "cir": {"bands": ["nir", "red", "green"], "label": "5-4-3 Color Infrared"},
    "swir": {"bands": ["swir22", "nir", "red"], "label": "7-5-4 SWIR composite"},
    "agriculture": {"bands": ["swir16", "nir", "blue"], "label": "6-5-2 Agriculture"},
    "geology": {"bands": ["swir22", "swir16", "blue"], "label": "7-6-2 Geology"},
    "urban": {"bands": ["swir22", "swir16", "red"], "label": "7-6-4 False color urban"},
}

# Har bir kombinatsiya nimani ko'rsatadi va nega (ta'lim uchun)
PRESET_INFO = {
    "natural": "Inson ko'zi ko'rganiga yaqin: qizil→R, yashil→G, ko'k→B. O'simlik yashil, suv to'q ko'k/qora, "
               "shahar kulrang. Atmosfera tumani (haze) ko'k kanalda kuchli bo'lgani uchun tasvir xira ko'rinishi mumkin.",
    "cir": "NIR→R kanaliga beriladi. Sog'lom o'simlik NIR'ni kuchli qaytargani (barg hujayra tuzilishi) uchun "
           "yorqin QIZIL ko'rinadi; shahar ko'k-kulrang, suv qora (NIR'ni yutadi). O'simlik holatini baholashning klassik usuli.",
    "swir": "SWIR2→R, NIR→G, qizil→B. O'simlik yashil, ochiq tuproq va shahar jigarrang/pushti, suv qora. "
            "SWIR tutun va yupqa tumandan yaxshiroq o'tadi — yong'in izlari (kuygan yer) to'q qizil-jigarrang.",
    "agriculture": "SWIR1→R, NIR→G, ko'k→B. Faol ekinlar yorqin yashil, shudgorlangan/ochiq yer to'q jigarrang-pushti. "
                   "Dalalar orasidagi farq tabiiy rangdan aniqroq ko'rinadi.",
    "geology": "SWIR2→R, SWIR1→G, ko'k→B. SWIR kanallar mineral va tog' jinslaridagi farqlarga (gidroksil, karbonat "
               "yutilishi ~2.2 µm) sezgir — geologik tuzilmalar, yoriqlar ajraladi.",
    "urban": "SWIR2→R, SWIR1→G, qizil→B. Qurilma materiallari SWIR'ni kuchli qaytaradi — shahar binafsha/oq-kulrang, "
             "o'simlik yashil, suv qora. Shahar chegarasini ajratishga qulay.",
}


def stretch(arr: np.ndarray, valid: np.ndarray, method: str = "percentile", p_low: float = 2, p_high: float = 98,
            vmin: float | None = None, vmax: float | None = None, keep_nan: bool = False) -> tuple[np.ndarray, dict]:
    """0..1 oralig'iga chiziqli cho'zadi. Qaytaradi: (cho'zilgan massiv, ishlatilgan chegaralar).

    method: percentile (p_low..p_high), minmax, stddev (o'rtacha ± 2σ), fixed (vmin..vmax).
    keep_nan=False (eski xatti-harakat): nodata 0 bo'ladi; keep_nan=True: nodata NaN bo'lib qoladi.
    """
    m = valid & np.isfinite(arr)
    v = arr[m]
    if v.size == 0:
        fill = np.nan if keep_nan else 0
        return np.full(arr.shape, fill, dtype="float32"), {"min": None, "max": None, "method": method}
    if method == "minmax":
        lo, hi = float(v.min()), float(v.max())
    elif method == "fixed":
        lo, hi = float(vmin if vmin is not None else 0.0), float(vmax if vmax is not None else 0.3)
    elif method == "stddev":
        mu, s = float(v.mean()), float(v.std())
        lo, hi = mu - 2 * s, mu + 2 * s
    else:
        lo, hi = (float(x) for x in np.percentile(v, [p_low, p_high]))
    with np.errstate(invalid="ignore"):
        out = np.clip((arr - lo) / (hi - lo if hi > lo else 1e-6), 0, 1).astype("float32")
    out[~m] = np.nan if keep_nan else 0
    return out, {"min": lo, "max": hi, "method": method}


def rgb(bands: dict[str, np.ndarray], order: list[str], valid: np.ndarray, **kw) -> tuple[np.ndarray, list[dict]]:
    chans, info = [], []
    for c in order:
        s, lim = stretch(bands[c], valid, **kw)
        chans.append(s)
        info.append({"band": c, **lim})
    return np.stack(chans, axis=0), info
