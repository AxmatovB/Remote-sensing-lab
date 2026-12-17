"""Tasvirni yaxshilash (Image Enhancement). Har bir funksiya bitta 2D kanal ustida ishlaydi,
NaN (nodata) piksellarni NaN holicha qoldiradi va ularni hisobga qo'shmaydi.

Manbalar:
- Gonzalez R.C., Woods R.E. Digital Image Processing (4th ed., 2018): histogram equalization (3.3),
  gamma (3.2), spatial filters (3.5–3.6).
- Zuiderveld K., 1994. Contrast Limited Adaptive Histogram Equalization. Graphics Gems IV, 474–485.
- Tomasi C., Manduchi R., 1998. Bilateral filtering for gray and color images. ICCV.
- Chavez P.S. Jr., 1988. An improved dark-object subtraction technique for atmospheric scattering correction
  of multispectral data. Remote Sensing of Environment 24(3), 459–479.
- Richards J.A., 2013. Remote Sensing Digital Image Analysis (5th ed.), ch. 4 (radiometric enhancement).
"""
from __future__ import annotations

import cv2
import numpy as np
from scipy import ndimage

from .composite import stretch as _stretch


def _finite(a: np.ndarray) -> np.ndarray:
    return np.isfinite(a)


def linear_stretch(a: np.ndarray, method: str = "percentile", p_low: float = 2, p_high: float = 98,
                   k: float = 2.0) -> tuple[np.ndarray, dict]:
    """Chiziqli cho'zish → 0..1. method: minmax | percentile | stddev (o'rtacha ± k·σ)."""
    m = _finite(a)
    if method == "stddev":
        v = a[m]
        if v.size == 0:
            return np.full_like(a, np.nan, dtype="float32"), {"min": None, "max": None}
        mu, sd = float(v.mean()), float(v.std())
        out, lim = _stretch(a, m, method="fixed", vmin=mu - k * sd, vmax=mu + k * sd, keep_nan=True)
        lim.update({"method": "stddev", "mean": mu, "std": sd, "k": k})
        return out, lim
    return _stretch(a, m, method=method, p_low=p_low, p_high=p_high, keep_nan=True)


def histogram_equalize(a: np.ndarray) -> tuple[np.ndarray, dict]:
    """Global histogram equalization: har piksel o'zining empirik CDF qiymatiga almashtiriladi,
    out = F(x) = #(v ≤ x) / N  → 0..1, natija gistogrammasi taxminan tekis (uniform)."""
    m = _finite(a)
    out = np.full(a.shape, np.nan, dtype="float32")
    v = a[m]
    if v.size == 0:
        return out, {"n": 0}
    s = np.sort(v)
    out[m] = (np.searchsorted(s, v, side="right") / s.size).astype("float32")
    return out, {"n": int(s.size), "unique_values": int(np.unique(s).size)}


def clahe(a: np.ndarray, clip_limit: float = 2.0, tile: int = 8, p_low: float = 0.5,
          p_high: float = 99.5) -> tuple[np.ndarray, dict]:
    """CLAHE (OpenCV). Kanal avval percentile bo'yicha 0..65535 (16-bit) ga o'tkaziladi, NaN o'rniga
    median qo'yiladi (plitka gistogrammasini buzmasligi uchun), keyin natija 0..1 va NaN qaytariladi."""
    m = _finite(a)
    out = np.full(a.shape, np.nan, dtype="float32")
    v = a[m]
    if v.size == 0:
        return out, {}
    lo, hi = (float(x) for x in np.percentile(v, [p_low, p_high]))
    norm = np.clip((a - lo) / ((hi - lo) or 1e-6), 0, 1)
    norm[~m] = float(np.median(norm[m]))
    u16 = np.round(norm * 65535).astype(np.uint16)
    eq = cv2.createCLAHE(clipLimit=float(clip_limit), tileGridSize=(int(tile), int(tile))).apply(u16)
    out[m] = eq[m].astype("float32") / 65535.0
    return out, {"min": lo, "max": hi, "clip_limit": clip_limit, "tile_grid": [tile, tile]}


def gamma_correct(a: np.ndarray, gamma: float = 1.0, p_low: float = 2, p_high: float = 98) -> tuple[np.ndarray, dict]:
    """out = norm^(1/γ). γ > 1 qorong'i joylarni yorituradi, γ < 1 qoraytiradi. norm — percentile stretch (0..1)."""
    norm, lim = linear_stretch(a, "percentile", p_low, p_high)
    with np.errstate(invalid="ignore"):
        out = np.power(norm, 1.0 / float(gamma)).astype("float32")
    lim.update({"gamma": gamma})
    return out, lim


def _fill_nearest(a: np.ndarray, m: np.ndarray) -> np.ndarray:
    """NaN piksellarni eng yaqin haqiqiy piksel qiymati bilan to'ldiradi (filtr chetlari buzilmasligi uchun)."""
    if m.all():
        return a.astype("float32", copy=True)
    idx = ndimage.distance_transform_edt(~m, return_distances=False, return_indices=True)
    return a[tuple(idx)].astype("float32")


def gaussian(a: np.ndarray, sigma: float = 1.0) -> np.ndarray:
    """Normallangan konvolyutsiya: G*(a·w) / G*w — NaN piksellar o'rtachaga qo'shilmaydi."""
    m = _finite(a)
    w = m.astype("float64")
    num = ndimage.gaussian_filter(np.where(m, a, 0).astype("float64"), sigma, mode="nearest")
    den = ndimage.gaussian_filter(w, sigma, mode="nearest")
    with np.errstate(invalid="ignore", divide="ignore"):
        out = (num / den).astype("float32")
    out[~m] = np.nan
    return out


def median(a: np.ndarray, size: int = 3) -> np.ndarray:
    m = _finite(a)
    out = ndimage.median_filter(_fill_nearest(a, m), size=int(size), mode="nearest").astype("float32")
    out[~m] = np.nan
    return out


def bilateral(a: np.ndarray, d: int = 5, sigma_color: float = 0.05, sigma_space: float = 3.0) -> np.ndarray:
    """Chekkani saqlovchi silliqlash: qo'shni piksel og'irligi masofa (sigma_space, piksel) va
    qiymat farqi (sigma_color, kanal birligida — reflectance uchun ~0.02–0.1) bo'yicha kamayadi."""
    m = _finite(a)
    out = cv2.bilateralFilter(_fill_nearest(a, m), d=int(d), sigmaColor=float(sigma_color),
                              sigmaSpace=float(sigma_space)).astype("float32")
    out[~m] = np.nan
    return out


def dark_object_subtraction(a: np.ndarray, method: str = "percentile", percentile: float = 0.01,
                            min_count: int = 50) -> tuple[np.ndarray, dict]:
    """DOS (Chavez 1988 g'oyasi): eng qorong'i obyekt (chuqur toza suv, qalin soya) haqiqiy reflectance'i ≈ 0
    deb faraz qilinadi; undagi qiymat atmosfera yo'l nurlanishi (path radiance) hisoblanib, butun kanaldan
    ayiriladi. method:
      - percentile: dark = P(percentile) — bitta "shovqin" pikseliga sezgir emas;
      - min_count: kamida `min_count` ta piksel undan past yoki teng bo'lgan eng kichik qiymat
        (Chavez tavsiyasi ruhida: yakka nuqsonli piksel emas, yetarlicha katta qorong'i obyekt);
      - minimum: eng kichik qiymat (shovqinga eng sezgir).
    Manfiy natija 0 ga tenglanadi."""
    m = _finite(a)
    v = a[m]
    if v.size == 0:
        return a.astype("float32", copy=True), {"dark": None}
    if method == "min_count":
        s = np.sort(v)
        k = min(int(min_count), s.size) - 1
        dark = float(s[max(k, 0)])
    elif method == "minimum":
        dark = float(v.min())
    else:
        dark = float(np.percentile(v, percentile))
    out = (a - dark).astype("float32")
    with np.errstate(invalid="ignore"):
        clipped = int(((out < 0) & m).sum())
        out[out < 0] = 0
    out[~m] = np.nan
    return out, {"dark": dark, "method": method, "clipped_to_zero": clipped}
