"""Klassifikatsiya: K-Means, soddalashtirilgan ISODATA, Random Forest, SVM.

Manbalar:
- MacQueen J., 1967. Some methods for classification and analysis of multivariate observations. Proc. 5th Berkeley Symp.
- Arthur D., Vassilvitskii S., 2007. k-means++: the advantages of careful seeding. SODA.
- Ball G.H., Hall D.J., 1965. ISODATA, a novel method of data analysis and pattern classification. Stanford Research Institute.
- Tou J.T., Gonzalez R.C., 1974. Pattern Recognition Principles. Addison-Wesley (ISODATA qadamlari).
- Breiman L., 2001. Random Forests. Machine Learning 45.
- Cortes C., Vapnik V., 1995. Support-vector networks. Machine Learning 20.
- Belgiu M., Drăguţ L., 2016. Random forest in remote sensing: A review. ISPRS J. 114.
- Mountrakis G., Im J., Ogole C., 2011. Support vector machines in remote sensing: A review. ISPRS J. 66.
"""
from __future__ import annotations

import numpy as np
from rasterio.features import rasterize
from sklearn.cluster import KMeans, kmeans_plusplus
from sklearn.ensemble import RandomForestClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

from .accuracy import assess
from .grid import Grid, aoi_in_crs

# Aks ettiruvchi (reflective) kanallar — standart xususiyatlar to'plami. qa/scl/termal kiritilmaydi.
REFLECTIVE = ["coastal", "blue", "green", "red", "rededge1", "rededge2", "rededge3", "rededge", "nir",
              "nir08", "nir09", "swir16", "swir22"]
NON_FEATURE = {"qa", "scl", "qa_pixel", "qa_aerosol", "qa_radsat", "cloud", "lwir", "lwir11", "lwir12",
               "class", "aot", "wvp"}

CHUNK = 400_000


def default_feature_bands(band_names: list[str]) -> list[str]:
    refl = [b for b in band_names if b in REFLECTIVE]
    if refl:
        return refl
    return [b for b in band_names if b.lower() not in NON_FEATURE]


def feature_matrix(bands, names, valid) -> tuple[np.ndarray, np.ndarray]:
    X = np.stack([bands[n] for n in names], axis=-1).astype(np.float32)
    ok = valid & np.all(np.isfinite(X), axis=-1)
    return X, ok


def _assign(X: np.ndarray, centers: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Eng yaqin markaz (Evklid) va masofa kvadrati, bo'laklab (xotira tejash)."""
    lab = np.empty(X.shape[0], np.int32)
    d2 = np.empty(X.shape[0], np.float64)
    c = centers.astype(np.float64)
    cc = (c ** 2).sum(1)
    for s in range(0, X.shape[0], CHUNK):
        x = X[s:s + CHUNK].astype(np.float64)
        d = (x ** 2).sum(1)[:, None] - 2 * x @ c.T + cc[None]
        i = d.argmin(1)
        lab[s:s + CHUNK] = i
        d2[s:s + CHUNK] = np.maximum(d[np.arange(len(i)), i], 0)
    return lab, d2


def _brightness_order(centers: np.ndarray) -> np.ndarray:
    """Klasterlarni o'rtacha yorqinlik bo'yicha tartiblash (qorong'i -> yorug') — natija barqaror va
    talqin qilish oson bo'lishi uchun (odatda suv 1-klaster bo'ladi)."""
    return np.argsort(centers.mean(1), kind="stable")


def spectral_hint(center: dict[str, float]) -> str:
    """Klaster markazi spektri bo'yicha TAXMINIY talqin (faqat yo'l-yo'riq, sinf nomi emas).

    NDVI (Rouse 1974) va MNDWI/NDWI (Xu 2006; McFeeters 1996) oddiy chegaralari bilan.
    """
    g, r, n, s = (center.get(k) for k in ("green", "red", "nir", "swir16"))
    if g is None or r is None or n is None:
        return ""
    ndvi = (n - r) / (n + r) if (n + r) else 0
    wi = ((g - s) / (g + s)) if s is not None and (g + s) else ((g - n) / (g + n) if (g + n) else 0)
    if wi > 0.1 and n < 0.15:
        return f"suvga o'xshash (NDVI {ndvi:.2f})"
    if ndvi > 0.5:
        return f"zich o'simlikka o'xshash (NDVI {ndvi:.2f})"
    if ndvi > 0.25:
        return f"siyrak/o'rtacha o'simlik (NDVI {ndvi:.2f})"
    if n + r < 0.12:
        return f"qorong'i yuza: soya, suv yoki asfalt (NDVI {ndvi:.2f})"
    return f"o'simliksiz: tuproq yoki qurilma (NDVI {ndvi:.2f})"


def _sample(flat: np.ndarray, sample: int, rng: np.random.Generator) -> np.ndarray:
    if flat.shape[0] <= sample:
        return flat
    return flat[rng.choice(flat.shape[0], size=sample, replace=False)]


def _scaler(S: np.ndarray, standardize: bool):
    if not standardize:
        return np.zeros(S.shape[1]), np.ones(S.shape[1])
    mu, sd = S.mean(0), S.std(0)
    sd[sd == 0] = 1
    return mu, sd


def _finish(X, ok, centers_z, mu, sd, names, valid_shape) -> dict:
    """Markazlarni tartiblaydi, butun tasvirni belgilaydi, inersiyani hisoblaydi."""
    order = _brightness_order(centers_z * sd + mu)
    centers_z = centers_z[order]
    flat = (X[ok] - mu) / sd
    lab, d2 = _assign(flat.astype(np.float32), centers_z)
    labels = np.zeros(valid_shape, np.uint8)
    labels[ok] = (lab + 1).astype(np.uint8)
    # Markazlar asl birliklarda = har bir klaster piksellarining haqiqiy o'rtacha spektri
    k = centers_z.shape[0]
    cnt = np.bincount(lab, minlength=k).astype(np.float64)
    raw = X[ok].astype(np.float64)
    sums = np.stack([np.bincount(lab, weights=raw[:, j], minlength=k) for j in range(raw.shape[1])], 1)
    sq = np.stack([np.bincount(lab, weights=raw[:, j] ** 2, minlength=k) for j in range(raw.shape[1])], 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        means = sums / cnt[:, None]
        stds = np.sqrt(np.maximum(sq / cnt[:, None] - means ** 2, 0))
    clusters = []
    for i in range(k):
        c = {n: round(float(means[i, j]), 5) for j, n in enumerate(names)}
        clusters.append({"cluster": i + 1, "pixels": int(cnt[i]), "mean": c,
                         "std": {n: round(float(stds[i, j]), 5) for j, n in enumerate(names)},
                         "hint": spectral_hint(c)})
    return {"labels": labels, "clusters": clusters, "centers": [[c["mean"][n] for n in names] for c in clusters],
            "inertia": float(d2.sum()), "inertia_per_pixel": float(d2.mean()) if d2.size else 0.0}


def kmeans(bands, names, valid, n_clusters=5, max_iter=300, sample=60000, seed=42, standardize=False,
           n_init=4) -> dict:
    """K-Means (Lloyd algoritmi, k-means++ boshlang'ich markazlar).

    Maqsad funksiyasi: J = Σ_k Σ_{x∈C_k} ||x − μ_k||² (klaster ichidagi kvadratik og'ishlar yig'indisi — inertia).
    Model `sample` ta tasodifiy pikselda o'qitiladi, so'ng barcha piksellar eng yaqin markazga biriktiriladi.
    """
    X, ok = feature_matrix(bands, names, valid)
    n_valid = int(ok.sum())
    if n_valid < n_clusters * 10:
        raise ValueError("Klasterlash uchun yaroqli piksellar juda kam.")
    rng = np.random.default_rng(seed)
    S = _sample(X[ok], sample, rng)
    mu, sd = _scaler(S, standardize)
    km = KMeans(n_clusters=n_clusters, max_iter=max_iter, n_init=n_init, random_state=seed).fit((S - mu) / sd)
    out = _finish(X, ok, km.cluster_centers_, mu, sd, names, valid.shape)
    out.update({"iterations": int(km.n_iter_), "fit_pixels": int(S.shape[0]), "valid_pixels": n_valid,
                "sample_inertia": float(km.inertia_), "standardized": bool(standardize)})
    return out


def isodata(bands, names, valid, k_init=6, k_min=2, k_max=12, min_size_pct=1.0, split_std=0.05,
            merge_dist=0.05, max_iter=12, sample=40000, seed=42, standardize=False, tol=1e-4) -> dict:
    """Soddalashtirilgan ISODATA (Ball & Hall, 1965; qadamlar Tou & Gonzalez, 1974 bo'yicha qisqartirilgan).

    Har iteratsiya:
      1) piksellar eng yaqin markazga biriktiriladi, markazlar qayta hisoblanadi;
      2) hajmi `min_size_pct` % dan kichik klasterlar o'chiriladi (piksellari boshqalarga o'tadi);
      3) toq iteratsiyalarda (yoki k ≤ k_max/2 bo'lsa): biror kanaldagi standart og'ishi `split_std`
         dan katta klaster shu kanal bo'yicha μ ± 0.5σ ga ikkiga bo'linadi (k < k_max bo'lsa);
      4) juft iteratsiyalarda: markazlari orasidagi masofa `merge_dist` dan kichik juftliklar
         vaznli o'rtacha bilan birlashtiriladi (k > k_min bo'lsa).
    O'zgarish bo'lmasa va markazlar `tol` dan kam siljisa — to'xtaydi.
    Klassik ISODATA'dagi barcha shartlar (o'rtacha masofa mezonlari, bir iteratsiyada bir nechta
    birlashtirish chegarasi L) kiritilmagan — ta'limiy, soddalashtirilgan versiya.
    `split_std` va `merge_dist` — xususiyat birliklarida (reflectance yoki standartlashtirilgan z).
    """
    if not (1 <= k_min <= k_init <= k_max):
        raise ValueError("Shart: 1 ≤ k_min ≤ k_init ≤ k_max.")
    X, ok = feature_matrix(bands, names, valid)
    if int(ok.sum()) < k_max * 10:
        raise ValueError("Klasterlash uchun yaroqli piksellar juda kam.")
    rng = np.random.default_rng(seed)
    S0 = _sample(X[ok], sample, rng).astype(np.float64)
    mu, sd = _scaler(S0, standardize)
    S = (S0 - mu) / sd
    n = S.shape[0]
    min_size = max(1, int(np.ceil(n * min_size_pct / 100)))
    C, _ = kmeans_plusplus(S, k_init, random_state=seed)
    history = []
    for it in range(1, max_iter + 1):
        k_before = len(C)
        C_prev = C.copy()
        lab, d2 = _assign(S, C)
        sizes = np.bincount(lab, minlength=len(C))
        # 2) kichik klasterlarni o'chirish (kamida k_min qoladi — eng kattalari)
        keep = sizes >= min_size
        if keep.sum() < k_min:
            keep = np.zeros(len(C), bool)
            keep[np.argsort(-sizes)[:k_min]] = True
        removed = int((~keep).sum())
        C = C[keep]
        lab, d2 = _assign(S, C)
        k = len(C)
        sizes = np.bincount(lab, minlength=k)
        C = np.stack([S[lab == j].mean(0) if sizes[j] else C[j] for j in range(k)])
        split = merged = 0
        if it % 2 == 1 or k <= k_max // 2:
            # 3) bo'lish
            newC = []
            for j in range(k):
                mem = S[lab == j]
                if len(mem) < 2:
                    newC.append(C[j])
                    continue
                s = mem.std(0)
                b = int(s.argmax())
                if s[b] > split_std and len(mem) >= 2 * min_size and len(C) + split < k_max:
                    a1, a2 = C[j].copy(), C[j].copy()
                    a1[b] += 0.5 * s[b]
                    a2[b] -= 0.5 * s[b]
                    newC += [a1, a2]
                    split += 1
                else:
                    newC.append(C[j])
            C = np.stack(newC)
        else:
            # 4) birlashtirish
            D = np.sqrt(((C[:, None, :] - C[None]) ** 2).sum(-1))
            iu = np.triu_indices(k, 1)
            pairs = sorted((D[i, j], i, j) for i, j in zip(*iu) if D[i, j] < merge_dist)
            used, newC = set(), []
            for _, i, j in pairs:
                if i in used or j in used or k - merged <= k_min:
                    continue
                w = sizes[i] + sizes[j]
                newC.append((C[i] * sizes[i] + C[j] * sizes[j]) / max(w, 1))
                used |= {i, j}
                merged += 1
            newC += [C[j] for j in range(k) if j not in used]
            C = np.stack(newC)
        shift = float(np.abs(C - C_prev).max()) if C.shape == C_prev.shape else float("inf")
        history.append({"iteration": it, "clusters_before": k_before, "removed_small": removed, "split": split,
                        "merged": merged, "clusters_after": len(C),
                        "mean_distance": round(float(np.sqrt(d2).mean()), 5),
                        "max_center_shift": None if not np.isfinite(shift) else round(shift, 6)})
        if removed == 0 and split == 0 and merged == 0 and shift < tol:
            break
    # Yakuniy: markazlarni yana bir marta yangilash
    lab, _ = _assign(S, C)
    k = len(C)
    C = np.stack([S[lab == j].mean(0) for j in range(k) if (lab == j).any()])
    out = _finish(X, ok, C, mu, sd, names, valid.shape)
    out.update({"history": history, "fit_pixels": int(n), "standardized": bool(standardize),
                "min_cluster_pixels_in_sample": min_size})
    return out


# ---------------------------------------------------------------- supervised

def _geom_type(geom: dict) -> str:
    return geom.get("type", "")


def rasterize_samples(samples: list[dict], grid: Grid) -> tuple[np.ndarray, np.ndarray]:
    """samples: [{geometry (EPSG:4326), class_code}] -> (H,W) sinf kodlari va (H,W) namuna id (1..N).

    Poligonlar: piksel markazi ichida bo'lsa (all_touched=False) — chegaradagi aralash piksellar kamroq.
    Nuqta/chiziqlar va pikseldan kichik poligonlar: all_touched=True.
    """
    shape_ = (grid.height, grid.width)
    poly = [(aoi_in_crs(s["geometry"], grid.crs), i + 1) for i, s in enumerate(samples)
            if _geom_type(s["geometry"]) in ("Polygon", "MultiPolygon")]
    other = [(aoi_in_crs(s["geometry"], grid.crs), i + 1) for i, s in enumerate(samples)
             if _geom_type(s["geometry"]) not in ("Polygon", "MultiPolygon")]
    sid = np.zeros(shape_, np.int32)
    if poly:
        sid = rasterize(poly, out_shape=shape_, transform=grid.transform, fill=0, all_touched=False, dtype="int32")
        got = set(np.unique(sid).tolist())
        tiny = [p for p in poly if p[1] not in got]
        if tiny:
            t = rasterize(tiny, out_shape=shape_, transform=grid.transform, fill=0, all_touched=True, dtype="int32")
            sid = np.where(sid == 0, t, sid)
    if other:
        t = rasterize(other, out_shape=shape_, transform=grid.transform, fill=0, all_touched=True, dtype="int32")
        sid = np.where(sid == 0, t, sid)
    codes = np.zeros(len(samples) + 1, np.int32)
    codes[1:] = [int(s["class_code"]) for s in samples]
    return codes[sid], sid


def _cap_per_class(idx: np.ndarray, y: np.ndarray, cap: int, rng) -> np.ndarray:
    out = []
    for c in np.unique(y[idx]):
        ii = idx[y[idx] == c]
        out.append(rng.choice(ii, cap, replace=False) if ii.size > cap else ii)
    return np.sort(np.concatenate(out)) if out else idx


# ---------------------------------------------------------------- reference training data (ESA WorldCover)

WORLDCOVER_URL = ("https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
                  "ESA_WorldCover_10m_2021_v200_{tile}_Map.tif")
WORLDCOVER_SOURCE = "ESA WorldCover 2021 v200"
WORLDCOVER_CITATION = ("Zanaga D., Van De Kerchove R., Daems D. et al., 2022. ESA WorldCover 10 m 2021 v200. "
                       "Zenodo, doi:10.5281/zenodo.7254221. Litsenziya: CC BY 4.0.")
WORLDCOVER_CLASSES = {10: "Tree cover", 20: "Shrubland", 30: "Grassland", 40: "Cropland", 50: "Built-up",
                      60: "Bare / sparse vegetation", 70: "Snow and ice", 80: "Permanent water bodies",
                      90: "Herbaceous wetland", 95: "Mangroves", 100: "Moss and lichen"}
# Maqsadli 5 sinf (kodlar render.LANDCOVER_COLORS tartibida)
TARGET_CLASSES = {1: "Suv (Water)", 2: "O'simlik (Vegetation)", 3: "Shahar hududi (Urban Area)",
                  4: "Ochiq tuproq (Bare Soil)", 5: "Qishloq xo'jaligi (Agriculture)"}
WORLDCOVER_TO_TARGET = {80: 1, 10: 2, 20: 2, 30: 2, 50: 3, 60: 4, 40: 5}   # 70, 90, 95, 100 — tashlanadi


def worldcover_tiles(lon0: float, lat0: float, lon1: float, lat1: float) -> list[str]:
    """3°×3° WorldCover tile nomlari (janubi-g'arbiy burchak bo'yicha, masalan N39E069)."""
    import math
    out = []
    for la in range(int(math.floor(lat0 / 3) * 3), int(math.floor((lat1 - 1e-9) / 3) * 3) + 1, 3):
        for lo in range(int(math.floor(lon0 / 3) * 3), int(math.floor((lon1 - 1e-9) / 3) * 3) + 1, 3):
            out.append(f"{'N' if la >= 0 else 'S'}{abs(la):02d}{'E' if lo >= 0 else 'W'}{abs(lo):03d}")
    return out


def read_worldcover(grid: Grid, url_template: str | None = None) -> tuple[np.ndarray, list[str]]:
    """WorldCover xaritasini raster gridiga (nearest) o'qiydi. HTTP range so'rovlari — faqat kerakli bloklar."""
    import os

    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT
    from rasterio.warp import transform_bounds

    from .reader import GDAL_ENV
    tmpl = url_template or os.environ.get("RSLAB_WORLDCOVER_URL", WORLDCOVER_URL)
    lon0, lat0, lon1, lat1 = transform_bounds(grid.crs, "EPSG:4326", *grid.bounds)
    out = np.zeros((grid.height, grid.width), np.uint8)
    urls = []
    for t in worldcover_tiles(lon0, lat0, lon1, lat1):
        url = tmpl.format(tile=t)
        urls.append(url)
        with rasterio.Env(**GDAL_ENV):
            with rasterio.open(url) as src:
                with WarpedVRT(src, crs=grid.crs, transform=grid.transform, width=grid.width, height=grid.height,
                               resampling=Resampling.nearest, nodata=0) as vrt:
                    a = vrt.read(1)
        out = np.where(out == 0, a, out)
    return out, urls


def stratified_reference_points(wc: np.ndarray, valid: np.ndarray, grid: Grid, n_per_class: int = 200,
                                homogeneous: bool = True, seed: int = 42) -> tuple[dict, list[dict]]:
    """WorldCover sinflaridan har maqsadli sinf uchun `n_per_class` ta tasodifiy nuqta (piksel markazi).

    homogeneous=True: faqat 3×3 qo'shnichiligi bir xil WorldCover sinfidagi piksellar — chegara va
    aralash piksellar hamda ikki mahsulot orasidagi geolokatsiya siljishi ta'siri kamayadi.
    """
    from scipy import ndimage

    from pyproj import Transformer
    lut = np.zeros(256, np.uint8)
    for k, v in WORLDCOVER_TO_TARGET.items():
        lut[k] = v
    target = lut[wc]
    ok = valid & (target > 0)
    if homogeneous:
        ok &= ndimage.minimum_filter(wc, 3, mode="nearest") == ndimage.maximum_filter(wc, 3, mode="nearest")
    rng = np.random.default_rng(seed)
    tf = Transformer.from_crs(grid.crs, "EPSG:4326", always_xy=True)
    t = grid.transform
    feats, summary = [], []
    for code, name in TARGET_CLASSES.items():
        idx = np.flatnonzero(ok & (target == code))
        k = min(n_per_class, idx.size)
        summary.append({"code": code, "class": name, "available_pixels": int(idx.size), "sampled": int(k),
                        "worldcover_codes": [w for w, c in WORLDCOVER_TO_TARGET.items() if c == code]})
        if k == 0:
            continue
        pick = np.sort(rng.choice(idx, k, replace=False))
        rows, cols = np.divmod(pick, grid.width)
        xs = t.c + (cols + 0.5) * t.a + (rows + 0.5) * t.b
        ys = t.f + (cols + 0.5) * t.d + (rows + 0.5) * t.e
        lons, lats = tf.transform(xs, ys)
        for lo, la, r, c in zip(lons, lats, rows, cols):
            w = int(wc[r, c])
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(float(lo), 7), round(float(la), 7)]},
                          "properties": {"class_code": code, "class_name": name, "worldcover_code": w,
                                         "worldcover_class": WORLDCOVER_CLASSES.get(w, str(w)), "source": WORLDCOVER_SOURCE}})
    return {"type": "FeatureCollection", "features": feats}, summary


def supervised(bands, names, valid, samples: list[dict], grid: Grid, algorithm="rf", test_size=0.3,
               class_names: dict[int, str] | None = None, seed=42, validation: list[dict] | None = None,
               rf_trees=200, rf_max_depth=None, svm_c=10.0, svm_gamma="scale", max_train_per_class=None,
               progress=None) -> dict:
    """Random Forest yoki SVM bilan nazoratli klassifikatsiya va aniqlikni baholash.

    Train/test bo'linishi: imkon bo'lsa POLIGON (namuna) bo'yicha — bitta poligonning piksellari yo
    to'liq train'da, yo to'liq test'da. Qo'shni piksellar fazoviy avtokorrelyatsiya tufayli bir-biriga
    juda o'xshash, pikselli tasodifiy bo'linish aniqlikni sun'iy oshiradi (Karasiak et al., 2022,
    Machine Learning 111). Sinfda bitta poligon bo'lsa — shu sinf uchun pikselli bo'linish (hisobotda belgilanadi).
    `validation` berilsa — u mustaqil ground truth sifatida ishlatiladi, barcha training piksellar o'qitishga ketadi.
    """
    class_names = dict(class_names or {})
    progress = progress or (lambda p, m=None: None)
    X, ok = feature_matrix(bands, names, valid)
    cls, sid = rasterize_samples(samples, grid)
    m = ok & (cls > 0)
    y, g, Xs = cls[m], sid[m], X[m]
    codes = sorted(int(c) for c in np.unique(y))
    if len(codes) < 2:
        raise ValueError("Kamida ikki xil sinf uchun o'quv namunasi raster ichida bo'lishi kerak "
                         "(namunalar raster chegarasidan tashqarida yoki nodata ustida bo'lishi mumkin).")
    rng = np.random.default_rng(seed)
    per_class = []
    test_mask = np.zeros(y.shape, bool)
    if validation:
        split = "validation"
    else:
        split = "polygon"
        for c in codes:
            ids = np.unique(g[y == c])
            row = {"code": c, "class": class_names.get(c, str(c)), "samples": int(ids.size)}
            if ids.size >= 2:
                n_test = min(ids.size - 1, max(1, int(round(ids.size * test_size))))
                test_ids = rng.choice(ids, n_test, replace=False)
                test_mask |= (y == c) & np.isin(g, test_ids)
                row["split"] = "polygon"
            else:
                idx = np.where(y == c)[0]
                if idx.size < 2:
                    raise ValueError(f"'{class_names.get(c, c)}' sinfida faqat {idx.size} piksel bor — kamida 2 kerak.")
                n_test = min(idx.size - 1, max(1, int(round(idx.size * test_size))))
                test_mask[rng.choice(idx, n_test, replace=False)] = True
                row["split"] = "pixel"
                split = "mixed"
            per_class.append(row)
    if algorithm == "svm":
        cap = max_train_per_class or 1500
        model = make_pipeline(StandardScaler(), SVC(C=svm_c, gamma=svm_gamma, kernel="rbf", random_state=seed))
    else:
        cap = max_train_per_class or 20000
        model = RandomForestClassifier(n_estimators=rf_trees, max_depth=rf_max_depth, n_jobs=-1, random_state=seed,
                                       oob_score=True, class_weight=None)
    tr_all = np.where(~test_mask)[0]
    tr = _cap_per_class(tr_all, y, cap, rng)
    for row in per_class:
        row["train_pixels"] = int((y[tr] == row["code"]).sum())
        row["test_pixels"] = int((y[test_mask] == row["code"]).sum())
    if len(np.unique(y[tr])) < 2:
        raise ValueError("O'qitish to'plamida kamida ikki sinf bo'lishi kerak.")
    progress(30, f"Model o'qitilmoqda: {tr.size} piksel, {len(names)} xususiyat")
    model.fit(Xs[tr], y[tr])
    progress(55, "Butun tasvir klassifikatsiya qilinmoqda")
    labels = np.zeros(valid.shape, np.uint8)
    flat_idx = np.flatnonzero(ok)
    Xf = X.reshape(-1, X.shape[-1])
    step = 200_000 if algorithm == "svm" else 500_000
    out = labels.reshape(-1)
    for s in range(0, flat_idx.size, step):
        chunk = flat_idx[s:s + step]
        out[chunk] = model.predict(Xf[chunk])
        progress(55 + 35 * min(1.0, (s + step) / max(flat_idx.size, 1)))
    if validation:
        vcls, _ = rasterize_samples(validation, grid)
        vm = ok & (vcls > 0)
        y_true, y_pred = vcls[vm], labels[vm]
        if y_true.size == 0:
            raise ValueError("Validation namunalari raster ichida yaroqli piksellarga tushmadi.")
        eval_codes = sorted(set(codes) | {int(c) for c in np.unique(y_true)})
        for c in codes:
            per_class.append({"code": c, "class": class_names.get(c, str(c)), "train_pixels": int((y[tr] == c).sum()),
                              "validation_pixels": int((y_true == c).sum())})
    else:
        y_true, y_pred = y[test_mask], model.predict(Xs[test_mask])
        eval_codes = codes
    acc = assess(y_true, y_pred, eval_codes, class_names)
    acc["split"] = split
    acc["split_note"] = {
        "polygon": "Namuna (poligon yoki nuqta) bo'yicha: bitta namunaning piksellari faqat train'da yoki faqat test'da.",
        "mixed": "Ko'p sinflarda namuna bo'yicha; bitta namunali sinflarda pikselli bo'linish (aniqlik ortiqcha baholanishi mumkin).",
        "validation": "Mustaqil validation to'plami; barcha o'quv piksellar o'qitishga ishlatildi.",
    }[split]
    acc["train_pixels"], acc["test_pixels"] = int(tr.size), int(y_true.size)
    acc["train_pixels_available"] = int(tr_all.size)
    res = {"labels": labels, "accuracy": acc, "training": per_class, "codes": codes}
    if algorithm == "rf":
        imp = sorted(zip(names, map(float, model.feature_importances_)), key=lambda t: -t[1])
        res["feature_importance"] = [{"band": b, "importance": round(v, 5)} for b, v in imp]
        res["oob_score"] = float(model.oob_score_)
    else:
        res["support_vectors"] = int(model[-1].support_vectors_.shape[0])
    return res
