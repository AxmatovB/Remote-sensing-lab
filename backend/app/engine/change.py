"""O'zgarishlarni aniqlash (change detection): image differencing, indeks farqi, yer qoplami o'tish matritsasi.

Manbalar:
- Singh A., 1989. Digital change detection techniques using remotely-sensed data. IJRS 10(6).
- Lu D., Mausel P., Brondízio E., Moran E., 2004. Change detection techniques. IJRS 25(12).
- Coppin P. et al., 2004. Digital change detection methods in ecosystem monitoring: a review. IJRS 25(9).
- Pontius R.G., Shusas E., McEachern M., 2004. Detecting important categorical land changes while accounting
  for persistence. Agriculture, Ecosystems & Environment 101 (o'tish matritsasi, gain/loss).
"""
from __future__ import annotations

import re

import numpy as np
from rasterio.enums import Resampling
from rasterio.warp import reproject

from .grid import Grid
from .postprocess import cell_area_m2, weighted_count

CHANGE_CLASSES = {1: ("Kamaygan (decrease)", (202, 0, 32)), 2: ("O'zgarmagan (no change)", (217, 217, 217)),
                  3: ("Oshgan (increase)", (5, 113, 176))}


def same_grid(a: Grid, b: Grid) -> bool:
    from rasterio.crs import CRS
    return (CRS.from_user_input(a.crs) == CRS.from_user_input(b.crs) and a.width == b.width and a.height == b.height
            and all(abs(x - y) < 1e-6 for x, y in zip(tuple(a.transform)[:6], tuple(b.transform)[:6])))


def align_array(arr: np.ndarray, src: Grid, dst: Grid, resampling: Resampling) -> np.ndarray:
    """Bitta kanalni `dst` gridiga o'tkazadi. Kategorik (sinflar) uchun nearest, uzluksiz uchun bilinear.
    Nodata — NaN (float) yoki 0 (sinflar)."""
    if same_grid(src, dst):
        return arr
    if arr.dtype.kind == "f":
        out = np.full((dst.height, dst.width), np.nan, np.float32)
        reproject(arr.astype(np.float32), out, src_transform=src.transform, src_crs=src.crs, src_nodata=np.nan,
                  dst_transform=dst.transform, dst_crs=dst.crs, dst_nodata=np.nan, resampling=resampling)
    else:
        out = np.zeros((dst.height, dst.width), arr.dtype)
        reproject(arr, out, src_transform=src.transform, src_crs=src.crs, src_nodata=0,
                  dst_transform=dst.transform, dst_crs=dst.crs, dst_nodata=0, resampling=resampling)
    return out


def difference(before: np.ndarray, after: np.ndarray) -> np.ndarray:
    """Δ = keyin − oldin."""
    with np.errstate(invalid="ignore"):
        d = (after.astype(np.float32) - before.astype(np.float32))
    d[~np.isfinite(d)] = np.nan
    return d


def threshold_map(diff: np.ndarray, valid: np.ndarray, threshold: float | None = None, k_std: float = 2.0) -> tuple[np.ndarray, dict]:
    """Farq rasterini 3 sinfga ajratadi: 1 = kamaygan, 2 = o'zgarmagan, 3 = oshgan (0 = nodata).

    threshold berilmasa — statistik usul: Δ < μ − kσ yoki Δ > μ + kσ (Singh, 1989).
    threshold berilsa — Δ < −T yoki Δ > +T.
    """
    ok = valid & np.isfinite(diff)
    v = diff[ok]
    if v.size == 0:
        raise ValueError("Ikki rasterning umumiy yaroqli piksellari yo'q (qoplash yoki nodata muammosi).")
    mean, std = float(v.mean()), float(v.std())
    if threshold is None:
        lo, hi, method = mean - k_std * std, mean + k_std * std, f"μ ± {k_std}σ"
    else:
        t = abs(float(threshold))
        lo, hi, method = -t, t, f"|Δ| > {t}"
    cls = np.zeros(diff.shape, np.uint8)
    cls[ok] = 2
    cls[ok & (diff < lo)] = 1
    cls[ok & (diff > hi)] = 3
    return cls, {"low": lo, "high": hi, "method": method, "mean": mean, "std": std}


def area_table(classes: np.ndarray, grid_or_area, names: dict[int, str]) -> list[dict]:
    area = cell_area_m2(grid_or_area) if isinstance(grid_or_area, Grid) else grid_or_area
    total = weighted_count(classes > 0, area)
    out = []
    for code, name in names.items():
        m = classes == code
        a = weighted_count(m, area)
        out.append({"code": int(code), "class": name, "pixels": int(m.sum()), "area_ha": round(a / 1e4, 2),
                    "area_km2": round(a / 1e6, 4), "percent": round(100 * a / total, 2) if total else 0.0})
    return out


def histogram(diff: np.ndarray, valid: np.ndarray, bins: int = 60) -> dict:
    v = diff[valid & np.isfinite(diff)]
    if v.size == 0:
        return {"counts": [], "edges": []}
    lo, hi = np.percentile(v, [0.5, 99.5])
    m = max(abs(lo), abs(hi)) or 1e-6
    counts, edges = np.histogram(v, bins=bins, range=(-m, m))
    return {"counts": counts.tolist(), "edges": [round(float(e), 6) for e in edges],
            "note": "Diapazon: ±max(|p0.5|, |p99.5|) — chetdagi 1% qiymatlar gistogrammadan tashqarida."}


def transition_matrix(before_cls: np.ndarray, after_cls: np.ndarray, codes: list[int], grid_or_area,
                      names: dict[int, str] | None = None) -> dict:
    """Yer qoplami o'tish matritsasi (gektar): qator = oldin (from), ustun = keyin (to).

    Faqat ikkala sanada ham sinfga ega (≠0) piksellar hisobga olinadi. Har sinf uchun:
    gain = ustun yig'indisi − diagonal, loss = qator yig'indisi − diagonal, net = gain − loss,
    persistence = diagonal (Pontius et al., 2004).
    """
    names = names or {}
    area = cell_area_m2(grid_or_area) if isinstance(grid_or_area, Grid) else grid_or_area
    k = len(codes)
    lut = np.full(256, -1, np.int64)
    lut[np.asarray(codes)] = np.arange(k)
    a, b = lut[before_cls.astype(np.int64)], lut[after_cls.astype(np.int64)]
    ok = (a >= 0) & (b >= 0)
    if np.isscalar(area):
        cnt = np.bincount(a[ok] * k + b[ok], minlength=k * k).reshape(k, k).astype(np.float64)
        m = cnt * float(area)
    else:
        w = np.broadcast_to(area, before_cls.shape)[ok]
        cnt = np.bincount(a[ok] * k + b[ok], minlength=k * k).reshape(k, k).astype(np.float64)
        m = np.bincount(a[ok] * k + b[ok], weights=w, minlength=k * k).reshape(k, k)
    m_ha = m / 1e4
    diag = np.diag(m_ha)
    rows, cols = m_ha.sum(1), m_ha.sum(0)
    per_class = []
    for i, c in enumerate(codes):
        per_class.append({"code": int(c), "class": names.get(c, str(c)), "before_ha": round(float(rows[i]), 2),
                          "after_ha": round(float(cols[i]), 2), "persistence_ha": round(float(diag[i]), 2),
                          "gain_ha": round(float(cols[i] - diag[i]), 2), "loss_ha": round(float(rows[i] - diag[i]), 2),
                          "net_ha": round(float(cols[i] - rows[i]), 2)})
    total = float(m_ha.sum())
    changed = total - float(diag.sum())
    return {"codes": [int(c) for c in codes], "names": [names.get(c, str(c)) for c in codes],
            "matrix_ha": m_ha.round(2).tolist(), "matrix_pixels": cnt.astype(np.int64).tolist(),
            "matrix_note": "Qator — oldingi sana sinfi (from), ustun — keyingi sana sinfi (to); qiymatlar gektarda",
            "row_totals_ha": rows.round(2).tolist(), "col_totals_ha": cols.round(2).tolist(),
            "total_ha": round(total, 2), "changed_ha": round(changed, 2), "unchanged_ha": round(float(diag.sum()), 2),
            "changed_percent": round(100 * changed / total, 2) if total else 0.0, "per_class": per_class}


# ---------------------------------------------------------------- sanalar/sensor taqqoslash

_DATE_RE = re.compile(r"(?<!\d)(19|20)(\d{2})(\d{2})(\d{2})(?!\d)")


def raster_dates(provenance: dict, name: str = "") -> list[str]:
    """Provenance (datetime, scene_ids) yoki nomdan YYYY-MM-DD sanalarni ajratib oladi."""
    out = set()
    for k in ("datetime", "date", "acquired"):
        v = provenance.get(k)
        if isinstance(v, str) and len(v) >= 10:
            out.add(v[:10])
    for s in list(provenance.get("scene_ids") or []) + [name]:
        for m in _DATE_RE.finditer(str(s)):
            y, mo, d = m.group(1) + m.group(2), m.group(3), m.group(4)
            if 1 <= int(mo) <= 12 and 1 <= int(d) <= 31:
                out.add(f"{y}-{mo}-{d}")
    return sorted(out)


def _platform(provenance: dict, name: str = "") -> set[str]:
    out = set()
    if provenance.get("platform"):
        out.add(str(provenance["platform"]).lower())
    for s in list(provenance.get("scene_ids") or []) + [name]:
        m = re.match(r"^(S2[ABC]|LC0[89]|LE07|LT0[45])", str(s).upper())
        if m:
            out.add({"S2A": "sentinel-2a", "S2B": "sentinel-2b", "S2C": "sentinel-2c", "LC08": "landsat-8",
                     "LC09": "landsat-9", "LE07": "landsat-7", "LT05": "landsat-5", "LT04": "landsat-4"}[m.group(1)])
    if not out and provenance.get("collection"):
        out.add(str(provenance["collection"]).lower())
    return out


def compare_acquisitions(p1: dict, p2: dict, n1: str = "", n2: str = "") -> list[str]:
    """Sanalar/sensorlar farqi haqida ogohlantirishlar ro'yxati (o'zbekcha)."""
    from datetime import date
    warns = []
    d1, d2 = raster_dates(p1, n1), raster_dates(p2, n2)
    if d1 and d2:
        a, b = date.fromisoformat(d1[0]), date.fromisoformat(d2[0])
        doy = abs(a.timetuple().tm_yday - b.timetuple().tm_yday)
        doy = min(doy, 365 - doy)
        if doy > 45:
            warns.append(f"Sanalar turli mavsumga to'g'ri keladi ({d1[0]} va {d2[0]}, ~{doy} kun farq): "
                         f"fenologiya (o'simlik sikli) farqi o'zgarish sifatida ko'rinishi mumkin.")
        elif a == b:
            warns.append("Ikkala raster bir xil sanaga tegishli ko'rinadi — o'zgarish kutilmaydi.")
    else:
        warns.append("Rasterlar sanasi aniqlanmadi — bir xil mavsumdagi tasvirlar ekanini o'zingiz tekshiring.")
    s1, s2 = _platform(p1, n1), _platform(p2, n2)
    def fam(s: set[str]) -> set[str]:
        return {"sentinel-2" if x.startswith("sentinel-2") else "landsat" if x.startswith("landsat") else x
                for x in s}
    if s1 and s2 and s1 != s2:
        if fam(s1) != fam(s2):
            warns.append(f"Turli sensorlar ({', '.join(sorted(s1))} va {', '.join(sorted(s2))}): spektral javob "
                         f"funksiyalari va radiometrik kalibrovka farqi o'zgarish bo'lib ko'rinishi mumkin.")
        else:
            warns.append(f"Bir xil oiladagi turli sun'iy yo'ldoshlar ({', '.join(sorted(s1))} va "
                         f"{', '.join(sorted(s2))}): kichik radiometrik farqlar bo'lishi mumkin.")
    return warns
