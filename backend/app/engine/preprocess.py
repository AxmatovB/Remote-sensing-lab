"""Pre-processing operatsiyalari (real raster ustida, oldin/keyin ko'rinishi bilan)."""
from __future__ import annotations

import cv2
import numpy as np
from scipy import ndimage


def dark_object_subtraction(band: np.ndarray, valid: np.ndarray, percentile: float = 0.01) -> tuple[np.ndarray, float]:
    """DOS1 (Chavez, 1988): eng qorong'i piksellar (suv, soya) qiymati atmosfera yo'l nurlanishi (path radiance)
    deb faraz qilinib ayiriladi. Soddalashtirilgan usul — L2A/L2SP mahsulotlari allaqachon Sen2Cor/LaSRC bilan
    to'liq tuzatilgan; bu yerda faqat tamoyilni ko'rsatish uchun."""
    v = band[valid & np.isfinite(band)]
    dark = float(np.percentile(v, percentile)) if v.size else 0.0
    out = band - dark
    out[out < 0] = 0
    return out.astype("float32"), dark


def noise_filter(band: np.ndarray, method: str = "median", size: int = 3, sigma: float = 1.0) -> np.ndarray:
    nan = ~np.isfinite(band)
    a = np.where(nan, np.nanmedian(band), band).astype("float32")
    if method == "median":
        out = ndimage.median_filter(a, size=size)
    elif method == "gaussian":
        out = ndimage.gaussian_filter(a, sigma)
    elif method == "bilateral":
        out = cv2.bilateralFilter(a, d=size, sigmaColor=0.05, sigmaSpace=sigma * 3)
    elif method == "mean":
        out = ndimage.uniform_filter(a, size=size)
    else:
        raise ValueError(method)
    out[nan] = np.nan
    return out.astype("float32")


def quantize(band: np.ndarray, valid: np.ndarray, bits: int, vmin: float = 0.0, vmax: float = 0.5) -> np.ndarray:
    """Radiometrik aniqlikni ko'rsatish: qiymatlarni 2^bits darajaga kvantlash."""
    levels = 2 ** bits
    norm = np.clip((band - vmin) / (vmax - vmin), 0, 1)
    q = np.floor(norm * (levels - 1) + 0.5) / (levels - 1)
    q[~valid] = np.nan
    return (q * (vmax - vmin) + vmin).astype("float32")


def register_ecc(ref: np.ndarray, mov: np.ndarray, iterations: int = 200) -> tuple[np.ndarray, list[list[float]], float]:
    """Image registration: OpenCV ECC (Enhanced Correlation Coefficient), translation modeli.
    Qaytaradi: tekislangan rasm, warp matritsasi, korrelyatsiya koeffitsienti."""
    a = np.nan_to_num(ref).astype("float32")
    b = np.nan_to_num(mov).astype("float32")
    warp = np.eye(2, 3, dtype=np.float32)
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, iterations, 1e-6)
    cc, warp = cv2.findTransformECC(a, b, warp, cv2.MOTION_TRANSLATION, crit, None, 5)
    out = cv2.warpAffine(b, warp, (a.shape[1], a.shape[0]), flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP,
                         borderValue=np.nan)
    return out, warp.tolist(), float(cc)
