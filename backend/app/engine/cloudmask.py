"""Bulut maskasi: Sentinel-2 SCL va Landsat C2 QA_PIXEL.

Manbalar:
- Sentinel-2 L2A Scene Classification (Sen2Cor), SCL sinflari 0–11:
  https://sentiwiki.copernicus.eu/web/s2-processing#S2Processing-ClassificationMaskGeneration
- Landsat Collection 2 QA_PIXEL bitlari (bit 0 Fill, 1 Dilated Cloud, 2 Cirrus, 3 Cloud, 4 Cloud Shadow,
  5 Snow, 6 Clear, 7 Water): https://www.usgs.gov/landsat-missions/landsat-collection-2-quality-assessment-bands
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage

S2_DEFAULT_MASK = [0, 1, 3, 8, 9, 10]          # no data, defective, cloud shadow, cloud med/high, cirrus
LANDSAT_DEFAULT_BITS = [0, 1, 2, 3, 4]          # fill, dilated cloud, cirrus, cloud, shadow


def s2_scl_mask(scl: np.ndarray, classes: list[int] | None = None) -> np.ndarray:
    """True = yaroqsiz (maskalanadi)."""
    return np.isin(scl, classes if classes is not None else S2_DEFAULT_MASK)


def landsat_qa_mask(qa: np.ndarray, bits: list[int] | None = None) -> np.ndarray:
    m = np.zeros(qa.shape, bool)
    q = np.nan_to_num(qa, nan=0).astype(np.uint16)
    for b in (bits if bits is not None else LANDSAT_DEFAULT_BITS):
        m |= ((q >> b) & 1) == 1
    return m


def mask_for(collection: str, qa: np.ndarray, spec: list[int] | None = None) -> np.ndarray:
    if collection.startswith("sentinel-2"):
        return s2_scl_mask(qa, spec)
    return landsat_qa_mask(qa, spec)


def detect_qa_kind(qa: np.ndarray, provenance: dict | None = None) -> str:
    """'sentinel-2' (SCL sinf kodlari 0..11) yoki 'landsat' (QA_PIXEL bit maydoni)."""
    col = str((provenance or {}).get("collection") or "")
    if col.startswith("sentinel-2"):
        return "sentinel-2"
    if col.startswith("landsat"):
        return "landsat"
    v = qa[np.isfinite(qa)]
    if v.size and float(v.max()) <= 11 and np.all(v == np.round(v)):
        return "sentinel-2"
    return "landsat"


def dilate(mask: np.ndarray, pixels: int) -> np.ndarray:
    """Maskani `pixels` piksel kengaytirish (bulut chetidagi yarim-shaffof qismlar uchun bufer)."""
    if pixels <= 0:
        return mask
    st = ndimage.generate_binary_structure(2, 1)
    return ndimage.binary_dilation(mask, structure=st, iterations=int(pixels))


def class_histogram(collection: str, qa: np.ndarray, valid: np.ndarray) -> dict:
    from ..catalog.sensors import LANDSAT_QA_BITS, S2_SCL_CLASSES
    valid = valid & np.isfinite(qa)
    n = int(valid.sum()) or 1
    if collection.startswith("sentinel-2"):
        vals, cnt = np.unique(qa[valid], return_counts=True)
        return {S2_SCL_CLASSES.get(int(v), str(v)): round(100 * c / n, 2) for v, c in zip(vals, cnt)}
    out = {}
    q = qa[valid].astype(np.uint16)
    for b, name in LANDSAT_QA_BITS.items():
        out[name] = round(100 * float((((q >> b) & 1) == 1).sum()) / n, 2)
    return out


def class_table(kind: str, qa: np.ndarray, valid: np.ndarray, masked_spec: list[int]) -> list[dict]:
    """Hisobot jadvali: har bir SCL sinfi / QA biti uchun piksel soni, foizi va maskalanganmi."""
    from ..catalog.sensors import LANDSAT_QA_BITS, S2_SCL_CLASSES
    valid = valid & np.isfinite(qa)
    n = int(valid.sum()) or 1
    rows = []
    if kind == "sentinel-2":
        vals, cnt = np.unique(qa[valid].astype(int), return_counts=True)
        counts = dict(zip(vals.tolist(), cnt.tolist()))
        for code, name in S2_SCL_CLASSES.items():
            c = int(counts.get(code, 0))
            rows.append({"code": code, "name": name, "pixels": c, "percent": round(100 * c / n, 3),
                         "masked": code in masked_spec})
    else:
        q = qa[valid].astype(np.uint16)
        for b, name in LANDSAT_QA_BITS.items():
            c = int((((q >> b) & 1) == 1).sum())
            rows.append({"bit": b, "name": name, "pixels": c, "percent": round(100 * c / n, 3),
                         "masked": b in masked_spec})
    return rows
