"""Post-processing va sinflar rasteri bilan ishlash: majority filter, sieve, vektorlashtirish,
maydon hisoblash, sinflar palitrasi.

Sinflar rasteri kelishuvi (shu modul tool'lari uchun):
- uint8 (kod 1..255), 0 = nodata;
- kanal nomi "class"; band_meta[0]["classes"] = [{"value", "label", "color"}] — sinf nomlari shu yerda
  saqlanadi, shuning uchun keyingi tool'lar (majority, sieve, vektorlashtirish, change.landcover,
  stats.zonal) nomlarni yo'qotmaydi.
"""
from __future__ import annotations

import colorsys

import numpy as np
from pyproj import CRS, Geod
from rasterio.features import shapes, sieve
from rasterio.warp import transform_geom
from scipy import ndimage
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

from .grid import Grid
from .render import LANDCOVER_COLORS

CLASS_BAND = "class"

# ---------------------------------------------------------------- piksel maydoni

_GEOD = Geod(ellps="WGS84")


def cell_area_m2(grid: Grid) -> float | np.ndarray:
    """Bitta piksel maydoni (m²).

    Proyeksiyalangan CRS (masalan UTM) — skalyar: |a·e| × (birlik → metr)². UTM'da bu tekislikdagi
    maydon; haqiqiy (ellipsoid) maydondan farqi k² ≈ 0.9992…1.0008 (≤0.1%).
    Geografik CRS (EPSG:4326) — har qator uchun geodezik maydon, (H,1) massiv.
    """
    crs = CRS.from_user_input(grid.crs)
    if crs.is_geographic:
        t = grid.transform
        dx = abs(t.a)
        out = np.empty((grid.height, 1), np.float64)
        for r in range(grid.height):
            lat_top = t.f + t.e * r
            lat_bot = lat_top + t.e
            lons = [t.c, t.c + dx, t.c + dx, t.c]
            lats = [lat_top, lat_top, lat_bot, lat_bot]
            out[r, 0] = abs(_GEOD.polygon_area_perimeter(lons, lats)[0])
        return out
    f = 1.0
    try:
        f = crs.axis_info[0].unit_conversion_factor or 1.0
    except (IndexError, AttributeError):
        pass
    return abs(grid.transform.a * grid.transform.e) * f * f


def weighted_count(mask: np.ndarray, area: float | np.ndarray) -> float:
    """mask ichidagi piksellar maydoni (m²)."""
    if np.isscalar(area):
        return float(mask.sum()) * float(area)
    return float((mask.sum(axis=1, keepdims=True) * area).sum())


# ---------------------------------------------------------------- palitra va uslub

_KEYWORDS = [
    (1, ("water", "suv", "ko'l", "daryo", "lake", "river")),
    (5, ("agri", "qishloq", "crop", "ekin", "dala", "farm")),
    (2, ("veget", "o'simlik", "forest", "o'rmon", "tree", "daraxt", "grass", "o't", "yashil")),
    (3, ("urban", "shahar", "built", "qurilma", "bino", "city")),
    (4, ("bare", "tuproq", "soil", "qum", "sand", "cho'l", "rock")),
]


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % tuple(int(c) for c in rgb)


def qualitative_color(i: int) -> tuple[int, int, int]:
    """Bir-biridan ajraladigan ranglar (oltin burchak bo'yicha tus)."""
    h = (i * 0.618033988749895) % 1.0
    r, g, b = colorsys.hsv_to_rgb(h, 0.65, 0.9)
    return int(r * 255), int(g * 255), int(b * 255)


def landcover_color(code: int, name: str | None) -> tuple[int, int, int]:
    """Standart 5 sinf (Water, Vegetation, Urban Area, Bare Soil, Agriculture) uchun render.LANDCOVER_COLORS
    palitrasi — avval nom bo'yicha, keyin kod bo'yicha; boshqalar uchun sifatli palitra."""
    n = (name or "").lower()
    for std, keys in _KEYWORDS:
        if any(k in n for k in keys):
            return LANDCOVER_COLORS[std][1]
    if not name and code in LANDCOVER_COLORS:
        return LANDCOVER_COLORS[code][1]
    return qualitative_color(code)


def classes_style(classes: list[dict]) -> dict:
    return {"type": "classes", "classes": classes}


def make_classes(codes: list[int], names: dict[int, str], colors: dict[int, tuple] | None = None,
                 palette: str = "landcover") -> list[dict]:
    out = []
    for c in codes:
        if colors and c in colors:
            rgb = colors[c]
        elif palette == "landcover":
            rgb = landcover_color(c, names.get(c))
        else:
            rgb = qualitative_color(c)
        out.append({"value": int(c), "label": names.get(c, f"Sinf {c}"), "color": _hex(rgb)})
    return out


def colormap_from_classes(classes: list[dict]) -> dict:
    cm = {0: (0, 0, 0, 0)}
    for c in classes:
        h = c["color"].lstrip("#")
        cm[int(c["value"])] = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)
    return cm


def classes_from_raster(raster) -> tuple[np.ndarray, dict[int, str], list[dict]]:
    """RasterData (sinflar rasteri) -> (uint8 massiv 0=nodata, {kod: nom}, classes ro'yxati).

    Kanal tanlash: "class" bo'lsa o'sha, aks holda birinchi kanal. Qiymatlar butun son bo'lishi shart.
    """
    name = CLASS_BAND if CLASS_BAND in raster.bands else raster.band_names[0]
    a = raster.bands[name]
    fin = np.isfinite(a)
    if fin.any():
        v = a[fin]
        if np.any(np.abs(v - np.round(v)) > 1e-6) or v.min() < 0 or v.max() > 255:
            raise ValueError(f"'{raster.name}' sinflar rasteri emas: '{name}' kanalida butun 0..255 qiymatlar "
                             f"bo'lishi kerak (masalan K-Means yoki Random Forest natijasi).")
    cls = np.where(fin, np.round(np.nan_to_num(a)), 0).astype(np.uint8)
    cls[~raster.valid] = 0
    meta_classes = []
    for bm in raster.band_meta or []:
        if bm.get("name") == name and bm.get("classes"):
            meta_classes = bm["classes"]
            break
    names = {int(c["value"]): str(c.get("label", c["value"])) for c in meta_classes}
    present = sorted(int(c) for c in np.unique(cls) if c != 0)
    for c in present:
        names.setdefault(c, f"Sinf {c}")
    colors = {}
    for c in meta_classes:
        h = str(c.get("color", "")).lstrip("#")
        if len(h) == 6:
            colors[int(c["value"])] = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    classes = make_classes(sorted(set(present) | set(names)), names, colors)
    return cls, names, classes


# ---------------------------------------------------------------- filtrlar

def majority_filter(cls: np.ndarray, size: int = 3) -> np.ndarray:
    """Majority (mode) filtr: har bir piksel o'rniga size×size oynadagi eng ko'p uchragan sinf.

    0 (nodata) ovozga qo'shilmaydi va nodata piksellar o'zgarmaydi. Teng ovoz bo'lsa piksel o'z sinfini
    saqlaydi (markaziy pikselga kichik ustunlik beriladi).
    """
    if size % 2 == 0 or size < 3:
        raise ValueError("Oyna o'lchami toq va ≥3 bo'lishi kerak.")
    codes = [int(c) for c in np.unique(cls) if c != 0]
    if not codes:
        return cls.copy()
    fp = np.ones((size, size), np.float32)
    counts = np.empty((len(codes),) + cls.shape, np.float32)
    for i, c in enumerate(codes):
        m = (cls == c).astype(np.float32)
        counts[i] = ndimage.convolve(m, fp, mode="constant", cval=0.0) + 0.5 * m
    out = np.asarray(codes, dtype=cls.dtype)[counts.argmax(0)]
    out[cls == 0] = 0
    return out


def sieve_filter(cls: np.ndarray, min_pixels: int = 8, connectivity: int = 8) -> np.ndarray:
    """`min_pixels` dan kichik bog'langan bo'laklarni eng katta qo'shnisiga qo'shadi (GDAL sieve).

    0 (nodata) maska orqali chiqarib tashlanadi: nodata o'zgarmaydi va unga hech narsa qo'shilmaydi.
    """
    if connectivity not in (4, 8):
        raise ValueError("connectivity 4 yoki 8 bo'lishi kerak.")
    out = sieve(cls.astype("uint8"), size=int(min_pixels), connectivity=connectivity, mask=cls > 0)
    out[cls == 0] = 0
    return out


def component_sizes(cls: np.ndarray, connectivity: int = 8) -> np.ndarray:
    """Har bir sinfning bog'langan bo'laklari o'lchamlari (piksel)."""
    st = ndimage.generate_binary_structure(2, 2 if connectivity == 8 else 1)
    sizes = []
    for c in np.unique(cls):
        if c == 0:
            continue
        lab, n = ndimage.label(cls == c, structure=st)
        if n:
            sizes.append(np.bincount(lab.ravel())[1:])
    return np.concatenate(sizes) if sizes else np.zeros(0, int)


def smooth(arr: np.ndarray, sigma: float = 1.0) -> np.ndarray:
    nan = ~np.isfinite(arr)
    a = np.where(nan, 0, arr)
    w = ndimage.gaussian_filter((~nan).astype("float32"), sigma)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = ndimage.gaussian_filter(a, sigma) / w
    out[nan] = np.nan
    return out.astype("float32")


# ---------------------------------------------------------------- vektorlashtirish


def _union_coverage(geoms: list):
    """Polygonize natijasi — ustma-ust tushmaydigan qoplama (coverage); coverage_union unary_union'dan
    ko'p marta tez. Xato bo'lsa oddiy unary_union."""
    import shapely
    try:
        return shapely.coverage_union_all(geoms)
    except Exception:  # noqa: BLE001
        return unary_union(geoms)

def vectorize(cls: np.ndarray, grid: Grid, names: dict[int, str], min_area_m2: float = 0,
              simplify_m: float | None = None, connectivity: int = 8, dissolve: bool = False,
              max_features: int | None = None) -> dict:
    """Sinflar rasteri -> poligonlar (EPSG:4326 FeatureCollection).

    Maydon (area_m2/area_ha) — soddalashtirishdan OLDINGI poligon maydoni, ya'ni aynan piksellar
    yig'indisi (grid CRS'da; UTM uchun tekislikdagi maydon). Soddalashtirish faqat geometriyaga ta'sir qiladi.
    `connectivity=8` da diagonal qo'shni piksellar bitta poligon bo'ladi.
    """
    if CRS.from_user_input(grid.crs).is_geographic:
        raise ValueError("Vektorlashtirish uchun raster proyeksiyalangan (metrli) CRS'da bo'lishi kerak.")
    unit = cell_area_m2(grid) / abs(grid.transform.a * grid.transform.e)
    polys: list[tuple] = []
    for geom, val in shapes(cls.astype("uint8"), mask=cls > 0, transform=grid.transform, connectivity=connectivity):
        g = shape(geom)
        area = g.area * unit
        if area < min_area_m2:
            continue
        polys.append((int(val), g, area))
        if max_features and not dissolve and len(polys) > max_features:
            raise ValueError(f"Poligonlar soni {max_features} dan oshib ketdi. Avval majority filter yoki sieve "
                             f"qo'llang, yoki minimal maydonni oshiring.")
    feats = []
    if dissolve:
        by: dict[int, list] = {}
        for val, g, area in polys:
            by.setdefault(val, []).append((g, area))
        items = [(val, _union_coverage([g for g, _ in lst]), sum(a for _, a in lst), len(lst)) for val, lst in sorted(by.items())]
    else:
        items = [(val, g, area, 1) for val, g, area in polys]
    for val, g, area, nparts in items:
        if simplify_m:
            g = g.simplify(simplify_m, preserve_topology=True)
        props = {"class_code": val, "class_name": names.get(val, str(val)),
                 "area_m2": round(area, 1), "area_ha": round(area / 1e4, 4)}
        if dissolve:
            props["parts"] = nparts
        feats.append({"type": "Feature", "geometry": transform_geom(grid.crs, "EPSG:4326", mapping(g)),
                      "properties": props})
    return {"type": "FeatureCollection", "features": feats}


# ---------------------------------------------------------------- maydon jadvali

def class_areas(cls: np.ndarray, grid_or_area, names: dict[int, str], codes: list[int] | None = None) -> list[dict]:
    """Har bir sinf maydoni: piksel, ga, km², %. `grid_or_area` — Grid yoki piksel maydoni (m²)."""
    area = cell_area_m2(grid_or_area) if isinstance(grid_or_area, Grid) else grid_or_area
    valid = cls > 0
    total = weighted_count(valid, area) or 1.0
    codes = codes if codes is not None else sorted(int(x) for x in np.unique(cls) if x != 0)
    out = []
    for c in codes:
        m = cls == c
        a = weighted_count(m, area)
        out.append({"code": int(c), "class": names.get(int(c), f"Sinf {c}"), "pixels": int(m.sum()),
                    "area_ha": round(a / 1e4, 2), "area_km2": round(a / 1e6, 4), "percent": round(100 * a / total, 2)})
    return out
