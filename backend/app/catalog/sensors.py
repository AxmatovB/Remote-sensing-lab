"""Sun'iy yo'ldoshlar va sensorlar ma'lumotnomasi.

Barcha qiymatlar rasmiy hujjatlardan olingan, har birida manba ko'rsatilgan:
- Sentinel-2 MSI: ESA SentiWiki, "S2 Mission" / "MSI Instrument" sahifalari
  (Sentinel-2A spektral javob funksiyasi asosidagi markaziy to'lqin uzunliklari, nm).
- Landsat 8/9 OLI/TIRS: USGS "Landsat 8" va "Landsat 9" sahifalari (diapazon, µm).
- Sentinel-1 C-SAR: ESA SentiWiki "S1 Mission".
- MODIS: NASA MODIS "Specifications" sahifasi.

`asset` — STAC item'dagi asset kaliti (Earth Search / Planetary Computer).
"""
from __future__ import annotations

SOURCES = {
    "sentinel-2": "https://sentiwiki.copernicus.eu/web/s2-mission",
    "sentinel-2-msi": "https://sentiwiki.copernicus.eu/web/s2-mission#S2Mission-MSIInstrument",
    "landsat-8": "https://www.usgs.gov/landsat-missions/landsat-8",
    "landsat-9": "https://www.usgs.gov/landsat-missions/landsat-9",
    "landsat-c2-l2": "https://www.usgs.gov/landsat-missions/landsat-collection-2-level-2-science-products",
    "sentinel-1": "https://sentiwiki.copernicus.eu/web/s1-mission",
    "modis": "https://modis.gsfc.nasa.gov/about/specifications.php",
    "s2-scl": "https://sentiwiki.copernicus.eu/web/s2-processing#S2Processing-ClassificationMaskGeneration",
    "landsat-qa": "https://www.usgs.gov/landsat-missions/landsat-collection-2-quality-assessment-bands",
}

# Sentinel-2A MSI. center_nm va bandwidth_nm — S2A SRF bo'yicha (ESA).
SENTINEL2_BANDS = [
    {"id": "B01", "name": "Coastal aerosol", "uz": "Qirg'oq aerozoli", "common": "coastal", "asset": "coastal", "center_nm": 442.7, "bandwidth_nm": 21, "res_m": 60},
    {"id": "B02", "name": "Blue", "uz": "Ko'k", "common": "blue", "asset": "blue", "center_nm": 492.7, "bandwidth_nm": 66, "res_m": 10},
    {"id": "B03", "name": "Green", "uz": "Yashil", "common": "green", "asset": "green", "center_nm": 559.8, "bandwidth_nm": 36, "res_m": 10},
    {"id": "B04", "name": "Red", "uz": "Qizil", "common": "red", "asset": "red", "center_nm": 664.6, "bandwidth_nm": 31, "res_m": 10},
    {"id": "B05", "name": "Red edge 1", "uz": "Qizil chegara 1", "common": "rededge", "asset": "rededge1", "center_nm": 704.1, "bandwidth_nm": 15, "res_m": 20},
    {"id": "B06", "name": "Red edge 2", "uz": "Qizil chegara 2", "common": "rededge", "asset": "rededge2", "center_nm": 740.5, "bandwidth_nm": 15, "res_m": 20},
    {"id": "B07", "name": "Red edge 3", "uz": "Qizil chegara 3", "common": "rededge", "asset": "rededge3", "center_nm": 782.8, "bandwidth_nm": 20, "res_m": 20},
    {"id": "B08", "name": "NIR", "uz": "Yaqin infraqizil", "common": "nir", "asset": "nir", "center_nm": 832.8, "bandwidth_nm": 106, "res_m": 10},
    {"id": "B8A", "name": "Narrow NIR", "uz": "Tor yaqin infraqizil", "common": "nir08", "asset": "nir08", "center_nm": 864.7, "bandwidth_nm": 21, "res_m": 20},
    {"id": "B09", "name": "Water vapour", "uz": "Suv bug'i", "common": "nir09", "asset": "nir09", "center_nm": 945.1, "bandwidth_nm": 20, "res_m": 60},
    {"id": "B10", "name": "SWIR – Cirrus", "uz": "SWIR – sirrus bulut", "common": "cirrus", "asset": None, "center_nm": 1373.5, "bandwidth_nm": 31, "res_m": 60, "note": "L2A mahsulotida yo'q (faqat L1C)"},
    {"id": "B11", "name": "SWIR 1", "uz": "Qisqa to'lqinli IQ 1", "common": "swir16", "asset": "swir16", "center_nm": 1613.7, "bandwidth_nm": 91, "res_m": 20},
    {"id": "B12", "name": "SWIR 2", "uz": "Qisqa to'lqinli IQ 2", "common": "swir22", "asset": "swir22", "center_nm": 2202.4, "bandwidth_nm": 175, "res_m": 20},
]

# Landsat 8 OLI/TIRS va Landsat 9 OLI-2/TIRS-2 (kanal diapazonlari bir xil). min_um, max_um — USGS.
LANDSAT_BANDS = [
    {"id": "B1", "name": "Coastal/Aerosol", "uz": "Qirg'oq/aerozol", "common": "coastal", "asset": "coastal", "min_um": 0.433, "max_um": 0.453, "res_m": 30},
    {"id": "B2", "name": "Blue", "uz": "Ko'k", "common": "blue", "asset": "blue", "min_um": 0.450, "max_um": 0.515, "res_m": 30},
    {"id": "B3", "name": "Green", "uz": "Yashil", "common": "green", "asset": "green", "min_um": 0.525, "max_um": 0.600, "res_m": 30},
    {"id": "B4", "name": "Red", "uz": "Qizil", "common": "red", "asset": "red", "min_um": 0.630, "max_um": 0.680, "res_m": 30},
    {"id": "B5", "name": "NIR", "uz": "Yaqin infraqizil", "common": "nir", "asset": "nir08", "min_um": 0.845, "max_um": 0.885, "res_m": 30},
    {"id": "B6", "name": "SWIR 1", "uz": "Qisqa to'lqinli IQ 1", "common": "swir16", "asset": "swir16", "min_um": 1.560, "max_um": 1.660, "res_m": 30},
    {"id": "B7", "name": "SWIR 2", "uz": "Qisqa to'lqinli IQ 2", "common": "swir22", "asset": "swir22", "min_um": 2.100, "max_um": 2.300, "res_m": 30},
    {"id": "B8", "name": "Panchromatic", "uz": "Pankromatik", "common": "pan", "asset": None, "min_um": 0.500, "max_um": 0.680, "res_m": 15, "note": "L2 mahsulotida yo'q (faqat L1)"},
    {"id": "B9", "name": "Cirrus", "uz": "Sirrus bulut", "common": "cirrus", "asset": None, "min_um": 1.360, "max_um": 1.390, "res_m": 30, "note": "L2 mahsulotida yo'q (faqat L1)"},
    {"id": "B10", "name": "TIRS 1 (Thermal)", "uz": "Termal IQ 1", "common": "lwir11", "asset": "lwir11", "min_um": 10.60, "max_um": 11.19, "res_m": 100, "note": "L2SP'da 30 m ga qayta namunalangan yuza harorati (ST_B10)"},
    {"id": "B11", "name": "TIRS 2 (Thermal)", "uz": "Termal IQ 2", "common": "lwir12", "asset": None, "min_um": 11.50, "max_um": 12.51, "res_m": 100},
]

MODIS_LAND_BANDS = [
    {"id": "1", "uz": "Qizil", "min_nm": 620, "max_nm": 670, "res_m": 250},
    {"id": "2", "uz": "Yaqin infraqizil", "min_nm": 841, "max_nm": 876, "res_m": 250},
    {"id": "3", "uz": "Ko'k", "min_nm": 459, "max_nm": 479, "res_m": 500},
    {"id": "4", "uz": "Yashil", "min_nm": 545, "max_nm": 565, "res_m": 500},
    {"id": "5", "uz": "Yaqin infraqizil", "min_nm": 1230, "max_nm": 1250, "res_m": 500},
    {"id": "6", "uz": "SWIR", "min_nm": 1628, "max_nm": 1652, "res_m": 500},
    {"id": "7", "uz": "SWIR", "min_nm": 2105, "max_nm": 2155, "res_m": 500},
]

SATELLITES = [
    {
        "key": "sentinel-2",
        "name": "Sentinel-2 (A/B/C)",
        "agency": "ESA / Copernicus",
        "launch": {"Sentinel-2A": "2015-06-23", "Sentinel-2B": "2017-03-07", "Sentinel-2C": "2024-09-05"},
        "sensor": "MSI (MultiSpectral Instrument) — passiv optik, push-broom skaner",
        "orbit": {"type": "Quyosh-sinxron (sun-synchronous)", "altitude_km": 786, "inclination_deg": 98.62,
                   "local_time": "10:30 (pasayuvchi tugun)"},
        "swath_km": 290,
        "temporal": "Bitta sun'iy yo'ldosh 10 kun, ikkitasi birga 5 kun (ekvatorda)",
        "radiometric_bits": 12,
        "spatial": "10 m (B2,B3,B4,B8), 20 m (B5–B7,B8A,B11,B12), 60 m (B1,B9,B10)",
        "bands": SENTINEL2_BANDS,
        "uses": ["Qishloq xo'jaligi va o'simlik monitoringi", "Yer qoplamini xaritalash", "Suv obyektlari", "Yong'in va ofatlar"],
        "source": SOURCES["sentinel-2"],
        "tle_name": "SENTINEL-2A",
    },
    {
        "key": "landsat-8",
        "name": "Landsat 8",
        "agency": "NASA / USGS",
        "launch": {"Landsat 8": "2013-02-11"},
        "sensor": "OLI (Operational Land Imager) + TIRS (Thermal Infrared Sensor), push-broom",
        "orbit": {"type": "Quyosh-sinxron", "altitude_km": 705, "inclination_deg": 98.2,
                   "local_time": "10:00 ± 15 daqiqa (pasayuvchi tugun)"},
        "swath_km": 185,
        "temporal": "16 kun (Landsat 9 bilan birga 8 kun)",
        "radiometric_bits": 12,
        "spatial": "30 m (OLI), 15 m (pankromatik), 100 m (TIRS)",
        "bands": LANDSAT_BANDS,
        "uses": ["Uzoq muddatli o'zgarishlar (1972 dan beri Landsat arxivi)", "Yer qoplami", "Yuza harorati", "Suv resurslari"],
        "source": SOURCES["landsat-8"],
        "tle_name": "LANDSAT 8",
    },
    {
        "key": "landsat-9",
        "name": "Landsat 9",
        "agency": "NASA / USGS",
        "launch": {"Landsat 9": "2021-09-27"},
        "sensor": "OLI-2 + TIRS-2 (kanallar Landsat 8 bilan bir xil)",
        "orbit": {"type": "Quyosh-sinxron", "altitude_km": 705, "inclination_deg": 98.2,
                   "local_time": "10:00 ± 15 daqiqa"},
        "swath_km": 185,
        "temporal": "16 kun; Landsat 8 dan 8 kun farq bilan uchadi",
        "radiometric_bits": 14,
        "spatial": "30 m (OLI-2), 15 m (pankromatik), 100 m (TIRS-2)",
        "bands": LANDSAT_BANDS,
        "uses": ["Landsat 8 bilan bir xil, yuqoriroq radiometrik aniqlik (14 bit)"],
        "source": SOURCES["landsat-9"],
        "tle_name": "LANDSAT 9",
    },
    {
        "key": "sentinel-1",
        "name": "Sentinel-1 (A/C)",
        "agency": "ESA / Copernicus",
        "launch": {"Sentinel-1A": "2014-04-03", "Sentinel-1B": "2016-04-25 (2021-12 dan ishlamaydi)", "Sentinel-1C": "2024-12-05"},
        "sensor": "C-SAR — faol radar (Synthetic Aperture Radar), 5.405 GHz (to'lqin uzunligi ≈ 5.55 sm)",
        "orbit": {"type": "Quyosh-sinxron (tong-shom)", "altitude_km": 693, "inclination_deg": 98.18,
                   "local_time": "18:00 (ko'tariluvchi tugun)"},
        "swath_km": 250,
        "temporal": "Bitta sun'iy yo'ldosh 12 kun",
        "radiometric_bits": None,
        "spatial": "IW rejimi: 5 m × 20 m",
        "bands": [{"id": "VV", "uz": "Vertikal yuborish / vertikal qabul"}, {"id": "VH", "uz": "Vertikal yuborish / gorizontal qabul"}],
        "uses": ["Bulut va tunda ham ishlaydi", "Suv toshqinlari", "Yer siljishi (InSAR)", "Muz va kemalar monitoringi"],
        "source": SOURCES["sentinel-1"],
        "tle_name": "SENTINEL-1A",
    },
    {
        "key": "modis",
        "name": "MODIS (Terra / Aqua)",
        "agency": "NASA",
        "launch": {"Terra": "1999-12-18", "Aqua": "2002-05-04"},
        "sensor": "MODIS — 36 spektral kanalli skanerlovchi spektroradiometr (whisk-broom)",
        "orbit": {"type": "Quyosh-sinxron", "altitude_km": 705, "inclination_deg": 98.2,
                   "local_time": "Terra 10:30 (pasayuvchi), Aqua 13:30 (ko'tariluvchi)"},
        "swath_km": 2330,
        "temporal": "1–2 kun",
        "radiometric_bits": 12,
        "spatial": "250 m (1–2), 500 m (3–7), 1000 m (8–36)",
        "bands": MODIS_LAND_BANDS,
        "uses": ["Global o'simlik indekslari", "Yong'inlar", "Qor qoplami", "Dengiz yuzasi harorati"],
        "source": SOURCES["modis"],
        "tle_name": "TERRA",
    },
]

# Indekslar uchun kerakli kanallar (common name bo'yicha)
SENSOR_ASSETS = {
    "sentinel-2-l2a": {
        "coastal": "coastal", "blue": "blue", "green": "green", "red": "red",
        "rededge1": "rededge1", "rededge2": "rededge2", "rededge3": "rededge3",
        "nir": "nir", "nir08": "nir08", "nir09": "nir09", "swir16": "swir16", "swir22": "swir22",
        "qa": "scl",
    },
    "landsat-c2-l2": {
        "coastal": "coastal", "blue": "blue", "green": "green", "red": "red",
        "nir": "nir08", "swir16": "swir16", "swir22": "swir22", "lwir11": "lwir11",
        "qa": "qa_pixel",
    },
}

# Har bir sensor uchun asl kanal nomi -> common name (UI'da "B8" deb tanlash uchun)
BAND_ID_TO_COMMON = {
    "sentinel-2-l2a": {b["id"]: b["asset"] for b in SENTINEL2_BANDS if b["asset"]},
    "landsat-c2-l2": {b["id"]: b["common"] if b["common"] != "nir" else "nir" for b in LANDSAT_BANDS if b["asset"]},
}

# Sentinel-2 Scene Classification Layer (SCL) sinflari
S2_SCL_CLASSES = {
    0: "No data", 1: "Saturated or defective", 2: "Dark area pixels / topographic shadow",
    3: "Cloud shadows", 4: "Vegetation", 5: "Not vegetated", 6: "Water", 7: "Unclassified",
    8: "Cloud medium probability", 9: "Cloud high probability", 10: "Thin cirrus", 11: "Snow / ice",
}

# Landsat C2 QA_PIXEL bitlari
LANDSAT_QA_BITS = {0: "Fill", 1: "Dilated cloud", 2: "Cirrus", 3: "Cloud", 4: "Cloud shadow", 5: "Snow", 6: "Clear", 7: "Water"}


def band_meta(collection: str, common: str) -> dict | None:
    """Kanal ma'lumotnomasi (id, nom, to'lqin uzunligi). `common` — dataset'dagi kanal nomi (red, nir ...)."""
    fam = _family(collection)
    if fam == "landsat":
        table = LANDSAT_BANDS
        asset = SENSOR_ASSETS["landsat-c2-l2"].get(common, common)
        for b in table:
            if b.get("asset") == asset:
                return b
        return None
    if fam == "hls-landsat":
        return next((b for b in HLS_L30_BANDS if b["name"] == common), None)
    asset = SENSOR_ASSETS["sentinel-2-l2a"].get(common, common)
    for b in SENTINEL2_BANDS:
        if b.get("asset") == asset:
            return b
    return None


# ---------------------------------------------------------------------------------------------
# Kanal xaritalari: dataset kanal nomi (blue, red, nir, ..., qa) -> STAC asset kaliti
# ---------------------------------------------------------------------------------------------

# Landsat markaziy to'lqin uzunligi = USGS diapazonining o'rtasi (nm)
for _b in LANDSAT_BANDS:
    _b["center_nm"] = round((_b["min_um"] + _b["max_um"]) / 2 * 1000, 1)

# Sentinel-2 kanal id -> dataset nomi (Earth Search asset nomlari bilan bir xil)
S2_ID_TO_NAME = {b["id"]: b["asset"] for b in SENTINEL2_BANDS if b["asset"]}

# Har bir sensor uchun standart (default) reflectance kanallari — data.acquire shularni o'qiydi.
# B09 (suv bug'i) va B10 (sirrus) yer yuzasi reflectance'i sifatida tahlilda kam ishlatiladi -> standartda yo'q.
DEFAULT_BANDS = {
    "sentinel-2": ["coastal", "blue", "green", "red", "rededge1", "rededge2", "rededge3", "nir", "nir08",
                   "swir16", "swir22"],
    "landsat": ["coastal", "blue", "green", "red", "nir", "swir16", "swir22"],
    "hls-sentinel": ["coastal", "blue", "green", "red", "rededge1", "rededge2", "rededge3", "nir", "nir08",
                     "swir16", "swir22"],
    "hls-landsat": ["coastal", "blue", "green", "red", "nir", "swir16", "swir22"],
}
# Reflectance bo'lmagan, lekin o'qish mumkin bo'lgan kanallar va birligi
EXTRA_BANDS = {
    "sentinel-2": {"nir09": "reflectance"},
    "landsat": {"lwir11": "kelvin"},
    "hls-sentinel": {"nir09": "reflectance"},
    "hls-landsat": {"lwir11": "celsius", "lwir12": "celsius"},
}

# NASA HLS v2.0 (HLSS30 / HLSL30) asset nomlari. Manba: HLS v2.0 User Guide, LP DAAC
# https://lpdaac.usgs.gov/documents/1698/HLS_User_Guide_V2.pdf
HLS_S30_ASSETS = {"coastal": "B01", "blue": "B02", "green": "B03", "red": "B04", "rededge1": "B05",
                  "rededge2": "B06", "rededge3": "B07", "nir": "B08", "nir08": "B8A", "nir09": "B09",
                  "swir16": "B11", "swir22": "B12", "qa": "Fmask"}
HLS_L30_ASSETS = {"coastal": "B01", "blue": "B02", "green": "B03", "red": "B04", "nir": "B05",
                  "swir16": "B06", "swir22": "B07", "lwir11": "B10", "lwir12": "B11", "qa": "Fmask"}
HLS_L30_BANDS = [
    {"id": "B01", "name": "coastal", "center_nm": 443.0}, {"id": "B02", "name": "blue", "center_nm": 482.5},
    {"id": "B03", "name": "green", "center_nm": 562.5}, {"id": "B04", "name": "red", "center_nm": 655.0},
    {"id": "B05", "name": "nir", "center_nm": 865.0}, {"id": "B06", "name": "swir16", "center_nm": 1610.0},
    {"id": "B07", "name": "swir22", "center_nm": 2200.0},
]
# HLS Fmask bitlari (User Guide v2.0, 6.4-jadval)
HLS_FMASK_BITS = {0: "Cirrus (reserved)", 1: "Cloud", 2: "Adjacent to cloud/shadow", 3: "Cloud shadow",
                  4: "Snow / ice", 5: "Water"}


def _family(collection: str) -> str:
    from .base import sensor_family
    return sensor_family(collection)


def _res_of(key: str, a: dict) -> float:
    if a.get("res_m"):
        return float(a["res_m"])
    import re as _re
    m = _re.search(r"_(\d+)m$", key)
    return float(m[1]) if m else 1e9


def band_assets_for(collection: str, assets: dict) -> dict[str, str]:
    """Sahna asset'laridan {dataset kanal nomi: asset kaliti} xaritasini quradi.

    Earth Search / Planetary Computer uchun statik jadval; boshqa provayderlar (CDSE, HLS) uchun
    asset'dagi eo:bands nomi (B04, B8A, SCL ...) bo'yicha, bir nechta o'lcham bo'lsa eng mayda piksel tanlanadi.
    """
    fam = _family(collection)
    out: dict[str, str] = {}
    if fam == "landsat":
        table = SENSOR_ASSETS["landsat-c2-l2"]
    elif fam == "hls-sentinel":
        table = HLS_S30_ASSETS
    elif fam == "hls-landsat":
        table = HLS_L30_ASSETS
    elif fam == "sentinel-2":
        table = SENSOR_ASSETS["sentinel-2-l2a"]
    else:
        return out
    for name, key in table.items():
        if key in assets:
            out[name] = key
    if fam == "sentinel-2" and len(out) < 4:
        # CDSE va boshqalar: asset kalitlari B04_10m, SCL_20m kabi bo'lishi mumkin
        best: dict[str, tuple[float, str]] = {}
        for k, a in assets.items():
            names = [b.get("name") for b in a.get("eo:bands", []) if b.get("name")]
            base = names[0] if len(names) == 1 else k.split("_")[0].upper()
            if base in S2_ID_TO_NAME:
                nm = S2_ID_TO_NAME[base]
            elif base == "SCL":
                nm = "qa"
            else:
                continue
            r = _res_of(k, a)
            if nm not in best or r < best[nm][0]:
                best[nm] = (r, k)
        for nm, (_, k) in best.items():
            out.setdefault(nm, k)
    return out


def describe_band(collection: str, name: str) -> dict:
    """Dataset kanali uchun band_meta yozuvi: {name, common, description, center_nm, unit}."""
    fam = _family(collection)
    unit = EXTRA_BANDS.get(fam, {}).get(name, "reflectance")
    if name == "qa":
        desc = {"sentinel-2": "SCL — Scene Classification Layer (sinf kodlari)",
                "landsat": "QA_PIXEL — sifat bitlari (bit maydoni)",
                "hls-sentinel": "Fmask — sifat bitlari", "hls-landsat": "Fmask — sifat bitlari"}.get(fam, "QA")
        return {"name": "qa", "common": "qa", "description": desc, "unit": "class"}
    b = band_meta(collection, name)
    if fam.startswith("hls"):
        bid = (HLS_S30_ASSETS if fam == "hls-sentinel" else HLS_L30_ASSETS).get(name)
        if fam == "hls-sentinel":
            b = band_meta("sentinel-2-l2a", name)
        cn = b.get("center_nm") if b else None
        label = b.get("name") if (b and fam == "hls-sentinel") else name
        return {"name": name, "common": name, "description": f"{bid} {label}" + (f" {cn:g} nm" if cn else ""),
                "center_nm": cn, "unit": unit}
    if not b:
        return {"name": name, "common": name, "description": name, "unit": unit}
    cn = b.get("center_nm")
    return {"name": name, "common": name, "description": f"{b['id']} {b['name']}" + (f" {cn:g} nm" if cn else ""),
            "center_nm": cn, "unit": unit, "band_id": b["id"]}


# ---------------------------------------------------------------------------------------------
# Sentinel-2 platformalari bo'yicha markaziy to'lqin uzunliklari (nm)
# ---------------------------------------------------------------------------------------------
# Manba: ESA, "Sentinel-2 Spectral Response Functions (S2-SRF)", COPE-GSEG-EOPG-TN-15-0007 va
# Sentinel-2 MSI texnik qo'llanmasidagi "Radiometric resolution" jadvali (S2A va S2B ustunlari):
# https://sentiwiki.copernicus.eu/web/s2-mission  (MSI Instrument -> spectral bands)
# S2A qiymatlari — yuqoridagi SENTINEL2_BANDS bilan bir xil (o'zgartirilmagan).
# S2B qiymatlari — ESA jadvalining S2B ustuni.
# S2C: ESA S2C SRF hujjatini bu yerda ishonchli tekshirib bo'lmadi, shuning uchun S2C uchun S2A qiymatlari
#      ishlatiladi (srf_platform = "S2A" deb belgilanadi). Farq bir necha nm — indekslarga ta'sir qilmaydi,
#      faqat spektral grafikdagi nuqta o'rni uchun ahamiyatli.
S2_CENTER_NM_BY_PLATFORM: dict[str, dict[str, float]] = {
    "S2A": {b["id"]: b["center_nm"] for b in SENTINEL2_BANDS},
    "S2B": {"B01": 442.2, "B02": 492.1, "B03": 559.0, "B04": 664.9, "B05": 703.8, "B06": 739.1, "B07": 779.7,
            "B08": 832.9, "B8A": 864.0, "B09": 943.2, "B10": 1376.9, "B11": 1610.4, "B12": 2185.7},
}
# Platforma -> qaysi SRF jadvali ishlatiladi (S2C uchun hozircha S2A, yuqoridagi izohga qarang)
S2_SRF_TABLE_FOR_PLATFORM = {"S2A": "S2A", "S2B": "S2B", "S2C": "S2A"}


def s2_platform_code(platform: str | None) -> str | None:
    """'sentinel-2b' / 'Sentinel-2B' / 'S2B' -> 'S2B'. Noma'lum yoki aralash bo'lsa None."""
    if not platform:
        return None
    p = str(platform).strip().lower().replace("_", "-")
    for code in ("a", "b", "c", "d"):
        if p in (f"sentinel-2{code}", f"s2{code}", f"sentinel2{code}"):
            return f"S2{code.upper()}"
    return None


def s2_center_nm(band_id: str, platform: str | None) -> tuple[float | None, str]:
    """Sentinel-2 kanali (B01..B12) uchun platformaga mos markaziy to'lqin uzunligi va ishlatilgan SRF jadvali.

    Platforma noma'lum bo'lsa — S2A qiymati ("S2A").
    """
    code = s2_platform_code(platform)
    table = S2_SRF_TABLE_FOR_PLATFORM.get(code or "", "S2A")
    return S2_CENTER_NM_BY_PLATFORM[table].get(band_id), table


def describe_band_for_platform(collection: str, name: str, platform: str | None) -> dict:
    """`describe_band` + Sentinel-2 platformasiga (S2A/S2B/S2C) mos markaziy to'lqin uzunligi.

    Faqat Sentinel-2 (Earth Search / CDSE) uchun o'zgaradi; boshqa sensorlarda `describe_band` natijasi.
    """
    d = describe_band(collection, name)
    if _family(collection) != "sentinel-2" or not d.get("band_id"):
        return d
    code = s2_platform_code(platform)
    cn, table = s2_center_nm(d["band_id"], platform)
    if cn is None:
        return d
    b = band_meta(collection, name) or {}
    d = dict(d, center_nm=cn, srf_platform=table,
             description=f"{d['band_id']} {b.get('name', name)} {cn:g} nm")
    if code and code != table:
        d["srf_note"] = (f"{code} uchun rasmiy SRF markazlari bu ilovada hali kiritilmagan — "
                         f"{table} qiymatlari ishlatildi.")
    return d
