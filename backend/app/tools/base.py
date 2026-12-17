"""Processing Toolbox kontrakti (barcha modullar uchun umumiy interfeys).

Har bir algoritm — `Tool`. U `app/tools/<kategoriya>.py` faylida e'lon qilinadi va
`register()` orqali ro'yxatga olinadi. Algoritm funksiyasi faqat `ToolContext` orqali
kirish/chiqish qiladi: ma'lumotni o'qiydi, log/progress yozadi, natijani saqlaydi.
Shu tufayli bir xil kod API'da, worker jarayonida, pipeline'da va testda ishlaydi.

Qoidalar:
- Kirish rasterlari — `dataset` (GeoTIFF, har kanalning nomi bor: blue, green, red, nir, swir16 ...).
- Algoritm kerakli kanallarni `Param.requires_bands` da e'lon qiladi; ular bo'lmasa vazifa
  ishga tushmasdan tushunarli xato bilan rad etiladi (`validate_inputs`).
- Natija har doim real fayl: `ctx.save_raster(...)` yoki `ctx.save_vector(...)`.
- Hisobot (statistika, jadvallar, accuracy) `ctx.report(...)` orqali.
- Uzoq sikllarda `ctx.progress()` va `ctx.check_cancelled()` chaqiriladi.
"""
from __future__ import annotations

import hashlib
import math
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np
import rasterio
from rasterio.warp import transform_bounds

from ..engine.grid import Grid
from ..engine.render import stats as array_stats
from ..engine.cog import write_cog


class ToolError(Exception):
    """Foydalanuvchiga ko'rsatiladigan tushunarli xato (o'zbekcha)."""


class Cancelled(Exception):
    pass


@dataclass
class Param:
    name: str
    type: str                     # raster | vector | scene | aoi | number | integer | string | enum | bool | bands | band | expression | json
    label: str
    description: str = ""
    default: Any = None
    required: bool = True
    options: list[Any] | None = None          # enum uchun: [{"value":..., "label":...}] yoki oddiy ro'yxat
    min: float | None = None
    max: float | None = None
    advanced: bool = False                    # UI'da "Qo'shimcha sozlamalar" ichida
    requires_bands: list[str] | None = None   # raster kirish uchun kerakli kanallar (common nomlar)


@dataclass
class Output:
    name: str
    kind: str                     # raster | vector | report
    label: str = ""


@dataclass
class Tool:
    id: str                       # "indices.ndvi"
    category: str                 # Raster Analysis | Image Enhancement | Spectral Indices | Classification |
                                  # Change Detection | Vector Analysis | Geometry | Conversion | Statistics | Data
    name: str
    description: str
    params: list[Param]
    outputs: list[Output]
    run: Callable[["ToolContext"], None]
    edu: dict = field(default_factory=dict)   # {what, why, inputs, formula, interpretation, limitations, references}
    version: str = "1"
    heavy: bool = False           # og'ir (klassifikatsiya va h.k.) — worker'da kamroq parallel
    # Parametrga bog'liq kanal talablari: params -> {raster_param_nomi: [kanallar]} (masalan indeks tanlovi)
    band_requirements: Callable[[dict], dict[str, list[str]]] | None = None

    def spec(self) -> dict:
        fn = self.band_requirements
        self.band_requirements = None
        try:
            d = asdict(self)
        finally:
            self.band_requirements = fn
        d.pop("run")
        d.pop("band_requirements", None)
        return d


REGISTRY: dict[str, Tool] = {}


def register(tool: Tool) -> Tool:
    if tool.id in REGISTRY:
        raise ValueError(f"Tool id takrorlandi: {tool.id}")
    REGISTRY[tool.id] = tool
    return tool


@dataclass
class RasterData:
    """Xotiraga o'qilgan raster dataset."""
    dataset_id: str
    grid: Grid
    bands: dict[str, np.ndarray]      # kanal nomi -> float32 massiv (nodata = NaN)
    band_meta: list[dict]             # dataset.bands
    valid: np.ndarray                 # True = ma'lumot bor
    provenance: dict
    name: str = ""

    def __getitem__(self, k: str) -> np.ndarray:
        if k not in self.bands:
            raise ToolError(f"'{self.name}' datasetida '{k}' kanali yo'q. Mavjud kanallar: {', '.join(self.bands)}")
        return self.bands[k]

    @property
    def band_names(self) -> list[str]:
        return list(self.bands)


def read_raster_file(path: Path, dataset_id: str = "", band_meta: list[dict] | None = None,
                     provenance: dict | None = None, name: str = "") -> RasterData:
    with rasterio.open(path) as src:
        arr = src.read(out_dtype="float32")
        nd = src.nodata
        names = [d or f"b{i + 1}" for i, d in enumerate(src.descriptions)]
        grid = Grid(crs=src.crs.to_string(), transform=src.transform, width=src.width, height=src.height)
    valid = np.ones(arr.shape[1:], bool)
    if nd is not None and not np.isnan(nd):
        for b in arr:
            valid &= b != nd
        arr[:, ~valid] = np.nan
    valid &= np.all(np.isfinite(arr), axis=0) if arr.shape[0] <= 3 else np.any(np.isfinite(arr), axis=0)
    meta = band_meta or [{"name": n} for n in names]
    return RasterData(dataset_id, grid, {n: arr[i] for i, n in enumerate(names)}, meta, valid,
                      provenance or {}, name or path.stem)


def cache_key(tool: Tool, inputs: dict, params: dict) -> str:
    raw = json.dumps({"tool": tool.id, "v": tool.version, "inputs": inputs, "params": params},
                     sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _as_integer(v: Any, label: str) -> int:
    """Butun son parametri: 3, 3.0, "3", "3.0" qabul qilinadi; 3.7 yoki "3.7" jim kesilmaydi — xato.

    bool (True/False) butun son sifatida qabul qilinmaydi (Python'da bool int'ning voris klassi bo'lsa ham).
    """
    if isinstance(v, bool):
        raise ToolError(f"'{label}' butun son bo'lishi kerak, berilgani: {v}")
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        s = v.strip()
        try:
            return int(s)
        except ValueError:
            pass
        try:
            v = float(s)
        except ValueError as e:
            raise ToolError(f"'{label}' butun son bo'lishi kerak, berilgani: {v!r}") from e
    try:
        f = float(v)
    except (TypeError, ValueError) as e:
        raise ToolError(f"'{label}' butun son bo'lishi kerak, berilgani: {v!r}") from e
    if not math.isfinite(f) or not f.is_integer():
        raise ToolError(f"'{label}' butun son bo'lishi kerak (kasr qism bo'lmasligi lozim), berilgani: {v}. "
                        f"Masalan: {math.floor(f) if math.isfinite(f) else 3}.")
    return int(f)


def coerce_params(tool: Tool, params: dict) -> dict:
    """Parametrlarni tekshiradi va standart qiymatlarni qo'yadi. Raster/vektor kirishlar bu yerda emas."""
    out = {}
    for p in tool.params:
        if p.type in ("raster", "vector", "scene"):
            continue
        if p.type == "aoi" and p.name not in params:
            # AOI kirishlar (inputs) orqali ham kelishi mumkin; majburiyligini tool o'zi tekshiradi
            continue
        v = params.get(p.name, p.default)
        if v is None:
            if p.required and p.default is None and p.type not in ("bool",):
                raise ToolError(f"'{p.label}' parametri majburiy.")
            out[p.name] = v
            continue
        try:
            if p.type == "number":
                if isinstance(v, bool):
                    raise ValueError(v)
                v = float(v)
                if not math.isfinite(v):
                    raise ToolError(f"'{p.label}' chekli son bo'lishi kerak, berilgani: {v}")
            elif p.type == "integer":
                v = _as_integer(v, p.label)
            elif p.type == "bool":
                if isinstance(v, str):
                    low = v.strip().lower()
                    if low in ("true", "1", "yes", "ha"):
                        v = True
                    elif low in ("false", "0", "no", "yo'q", ""):
                        v = False
                    else:
                        raise ValueError(v)
                else:
                    v = bool(v)
        except (TypeError, ValueError) as e:
            raise ToolError(f"'{p.label}' noto'g'ri qiymat: {v}") from e
        if p.type in ("number", "integer"):
            if p.min is not None and v < p.min:
                raise ToolError(f"'{p.label}' kamida {p.min} bo'lishi kerak.")
            if p.max is not None and v > p.max:
                raise ToolError(f"'{p.label}' ko'pi bilan {p.max} bo'lishi kerak.")
        if p.type == "enum" and p.options:
            allowed = [o["value"] if isinstance(o, dict) else o for o in p.options]
            if v not in allowed:
                # UI matn sifatida yuborgan bo'lsa ("5" va 5) — asl turdagi qiymatga moslaymiz
                match = [a for a in allowed if str(a) == str(v)]
                if match:
                    v = match[0]
            if v not in allowed:
                raise ToolError(f"'{p.label}' quyidagilardan biri bo'lishi kerak: {allowed}")
        out[p.name] = v
    return out


def required_bands(tool: Tool, param: Param, params: dict | None = None) -> list[str]:
    """Param.requires_bands + tool.band_requirements(params) dan kelgan talablar."""
    req = list(param.requires_bands or [])
    if tool.band_requirements is not None and params is not None:
        try:
            extra = tool.band_requirements(params) or {}
        except Exception:  # noqa: BLE001 — noto'g'ri parametr coerce_params'da ushlanadi
            extra = {}
        req += [b for b in extra.get(param.name, []) if b not in req]
    return req


def validate_band_requirements(tool: Tool, param: Param, band_names: list[str],
                               params: dict | None = None) -> None:
    missing = [b for b in required_bands(tool, param, params) if b not in band_names]
    if missing:
        raise ToolError(
            f"'{tool.name}' uchun '{param.label}' kirishida {', '.join(missing)} kanal(lar)i kerak, "
            f"lekin tanlangan datasetda faqat: {', '.join(band_names) or '—'}. "
            f"Masalan, NDVI uchun NIR va RED kanallari bo'lgan sun'iy yo'ldosh tasviri kerak.")


class ToolContext:
    """Algoritm uchun muhit. Bu bazaviy (fayl tizimidagi) versiya testlar va mahalliy ishlatish uchun;
    backend (`app.jobs`) DB bilan ishlaydigan voris klassni beradi va xuddi shu metodlarni bajaradi."""

    def __init__(self, tool: Tool, params: dict, inputs: dict[str, Any], workdir: Path,
                 job_id: str | None = None):
        self.tool = tool
        self.params = params                      # coerce_params natijasi
        self.inputs = inputs                      # {param_name: RasterData | dict(GeoJSON) | scene dict}
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.job_id = job_id or str(uuid.uuid4())
        self.logs: list[dict] = []
        self.outputs: dict[str, dict] = {}        # name -> dataset yozuvi (id, path, ...)
        self.reports: dict[str, Any] = {}
        self._t0 = time.perf_counter()
        self.pct = 0.0

    # --- kirish ---
    def raster(self, name: str) -> RasterData:
        r = self.inputs.get(name)
        if not isinstance(r, RasterData):
            raise ToolError(f"'{name}' raster kirishi berilmagan.")
        return r

    def vector(self, name: str) -> dict:
        v = self.inputs.get(name)
        if not isinstance(v, dict):
            raise ToolError(f"'{name}' vektor kirishi berilmagan.")
        return v

    def scene(self, name: str) -> dict:
        return self.inputs[name]

    # --- holat ---
    def log(self, msg: str, level: str = "info") -> None:
        self.logs.append({"t": round(time.perf_counter() - self._t0, 3), "level": level, "msg": msg})

    def progress(self, pct: float, msg: str | None = None) -> None:
        self.pct = max(0.0, min(100.0, float(pct)))
        if msg:
            self.log(msg)

    def check_cancelled(self) -> None:
        """Voris klass DB'dagi cancel_requested ni tekshiradi."""
        return None

    def report(self, key: str, value: Any) -> None:
        self.reports[key] = value

    # --- chiqish ---
    def _new_id(self) -> str:
        return str(uuid.uuid4())

    def save_raster(self, name: str, bands: dict[str, np.ndarray] | np.ndarray, grid: Grid, *,
                    band_meta: list[dict] | None = None, style: dict | None = None, nodata: float | None = None,
                    dtype: str = "float32", provenance: dict | None = None, label: str | None = None,
                    colormap: dict | None = None) -> dict:
        """Natija rasterini Cloud Optimized GeoTIFF (COG) sifatida saqlaydi va dataset yozuvini qaytaradi.

        bands: {kanal_nomi: 2D massiv} yoki bitta 2D massiv (nomi = `name`).
        style: {"type": "singleband", "min":..., "max":..., "cmap": "ndvi"} |
               {"type": "rgb", "bands": [r,g,b], "min": [...], "max": [...]} |
               {"type": "classes", "classes": [{"value":1,"label":"Suv","color":"#2166ac"}]}
        """
        if isinstance(bands, np.ndarray):
            bands = {name: bands}
        names = list(bands)
        stack = np.stack([bands[n] for n in names]).astype(dtype)
        if nodata is None and np.dtype(dtype).kind == "f":
            nodata = float("nan")
        did = self._new_id()
        path = self.workdir / f"{name}_{did[:8]}.tif"
        # COG: ichki 256×256 tile'lar, DEFLATE, overview'lar (sinflar uchun NEAREST), INTERLEAVE=BAND
        write_cog(path, stack, grid, nodata=nodata, dtype=dtype, descriptions=names, colormap=colormap)
        st = {}
        for n in names:
            a = bands[n].astype("float32")
            st[n] = array_stats(a, np.isfinite(a) if nodata is None or np.isnan(nodata) else a != nodata)
        lon0, lat0, lon1, lat1 = transform_bounds(grid.crs, "EPSG:4326", *grid.bounds)
        meta = band_meta or [{"name": n} for n in names]
        prov = {"real": True, "demo": False, "tool_id": self.tool.id, "params": self.params,
                "parent_ids": [r.dataset_id for r in self.inputs.values() if isinstance(r, RasterData)]}
        for r in self.inputs.values():
            if isinstance(r, RasterData):
                prov["real"] = prov["real"] and r.provenance.get("real", False)
                prov["demo"] = prov["demo"] or r.provenance.get("demo", False)
                prov.setdefault("scene_ids", [])
                prov["scene_ids"] = sorted(set(prov["scene_ids"]) | set(r.provenance.get("scene_ids", [])))
        prov.update(provenance or {})
        rec = {"id": did, "name": label or name, "output": name, "kind": "raster", "format": "GTiff",
               "path": str(path), "crs": grid.crs, "bands": meta, "width": grid.width, "height": grid.height,
               "pixel_size": grid.res, "bounds_lonlat": [lon0, lat0, lon1, lat1], "stats": st,
               "style": style or _default_style(names, st), "provenance": prov}
        self.outputs[name] = rec
        return rec

    def save_vector(self, name: str, fc: dict, *, style: dict | None = None, label: str | None = None,
                    provenance: dict | None = None) -> dict:
        did = self._new_id()
        path = self.workdir / f"{name}_{did[:8]}.geojson"
        path.write_text(json.dumps(fc), encoding="utf-8")
        from shapely.geometry import shape
        geoms = [shape(f["geometry"]) for f in fc.get("features", []) if f.get("geometry")]
        if geoms:
            import shapely
            b = tuple(float(x) for x in shapely.total_bounds(geoms))
        else:
            b = None
        prov = {"real": True, "demo": False, "tool_id": self.tool.id, "params": self.params,
                "parent_ids": [r.dataset_id for r in self.inputs.values() if isinstance(r, RasterData)]}
        has_parent = False
        for r in self.inputs.values():
            rp = r.provenance if isinstance(r, RasterData) else (r.get("provenance") if isinstance(r, dict) else None)
            if isinstance(rp, dict):
                has_parent = True
                prov["real"] = prov["real"] and bool(rp.get("real", False))
                prov["demo"] = prov["demo"] or bool(rp.get("demo", False))
                prov["scene_ids"] = sorted(set(prov.get("scene_ids", [])) | set(rp.get("scene_ids", [])))
        if not has_parent and not (provenance or {}).get("real"):
            # Faqat foydalanuvchi chizgan/yuklagan geometriyadan hosil bo'lgan: sun'iy yo'ldosh ma'lumoti emas
            prov["real"] = False
        prov.update(provenance or {})
        rec = {"id": did, "name": label or name, "output": name, "kind": "vector", "format": "GeoJSON",
               "path": str(path), "crs": "EPSG:4326", "bands": [], "bounds_lonlat": list(b) if b else None,
               "stats": {"features": len(fc.get("features", []))}, "style": style or {"type": "vector"},
               "provenance": prov}
        self.outputs[name] = rec
        return rec

    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self._t0) * 1000)


def _build_overviews(path: Path) -> None:
    """Eski (M1–M4) yordamchi: endi save_raster COG yozadi (engine/cog.py). Orqaga moslik uchun qoldirildi."""
    with rasterio.open(path, "r+") as ds:
        f = [2 ** i for i in range(1, 8) if max(ds.width, ds.height) / 2 ** i >= 256]
        if f:
            nearest = ds.dtypes[0].startswith(("uint", "int"))
            ds.build_overviews(f, rasterio.enums.Resampling.nearest if nearest else rasterio.enums.Resampling.average)


def _default_style(names: list[str], st: dict) -> dict:
    if len(names) >= 3 and {"red", "green", "blue"} <= set(names):
        b = ["red", "green", "blue"]
        return {"type": "rgb", "bands": b, "min": [st[x].get("p2", 0) for x in b], "max": [st[x].get("p98", 1) for x in b]}
    n = names[0]
    return {"type": "singleband", "band": n, "min": st[n].get("p2", 0), "max": st[n].get("p98", 1), "cmap": "gray"}


def run_tool_local(tool: Tool, inputs: dict[str, Any], params: dict, workdir: Path) -> ToolContext:
    """Testlar uchun: DB'siz ishga tushirish."""
    p = coerce_params(tool, params)
    for prm in tool.params:
        if prm.type == "raster" and prm.name in inputs:
            validate_band_requirements(tool, prm, inputs[prm.name].band_names, p)
    ctx = ToolContext(tool, p, inputs, workdir)
    tool.run(ctx)
    return ctx
