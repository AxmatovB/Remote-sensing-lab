"""Vazifa kirishlarini navbatga qo'yishdan OLDIN tekshirish va worker'da yuklash.

- raster: dataset id (yoki id'lar ro'yxati) -> dataset mavjudligi, turi va kerakli kanallar
  (`base.validate_band_requirements`) tekshiriladi;
- vector: dataset id yoki GeoJSON (FeatureCollection'ga keltiriladi);
- aoi: GeoJSON poligon (make_valid, maksimal maydon);
- scene: STAC sahna id (`catalog.service.get_scene`).
Pipeline ichida kirish `{"node": "...", "output": "..."}` havola bo'lishi mumkin — u oldingi qadam
tugagach dataset id bilan almashtiriladi.
"""
from __future__ import annotations

import json
from typing import Any

from ..config import get_settings
from ..tools import registry
from ..tools.base import RasterData, Tool, ToolError, cache_key, coerce_params, read_raster_file, \
    validate_band_requirements
from . import geo
from .. import security as _sec


def check_geojson(obj, what: str) -> None:
    try:
        _sec.check_geojson(obj, what)
    except _sec.InputTooLarge as e:
        raise ToolError(str(e)) from None


json_size = _sec.json_size
from .store import abs_path, band_names, get_dataset_row, is_uuid

INPUT_TYPES = ("raster", "vector", "scene", "aoi")


class ToolNotFound(ToolError):
    pass


def is_ref(v: Any) -> bool:
    return isinstance(v, dict) and "node" in v and "type" not in v


def has_refs(inputs: dict) -> bool:
    for v in inputs.values():
        if is_ref(v) or (isinstance(v, list) and any(is_ref(x) for x in v)):
            return True
    return False


def get_tool_or_raise(tool_id: str) -> Tool:
    tool = registry.get_tool(tool_id)
    if tool is None:
        raise ToolNotFound(f"'{tool_id}' nomli algoritm topilmadi (yoki uning moduli yuklanmagan).")
    return tool


def _raster_row(tool: Tool, label: str, did: Any) -> dict:
    if not is_uuid(did):
        raise ToolError(f"'{label}' kirishi uchun dataset id kerak, berilgani: {str(did)[:60]!r}")
    row = get_dataset_row(did)
    if row is None:
        raise ToolError(f"'{label}' uchun tanlangan dataset topilmadi (o'chirilgan bo'lishi mumkin): {did}")
    if row["kind"] != "raster":
        raise ToolError(f"'{label}' raster dataset bo'lishi kerak, lekin '{row['name']}' — {row['kind']}.")
    return row


def prepare(tool_id: str, inputs: dict | None, params: dict | None, *, allow_refs: bool = False) -> dict:
    """Kirishlarni tekshiradi. Natija: {tool, inputs, params, cache_key|None, heavy, unresolved}.

    `unresolved=True` bo'lsa (pipeline havolalari bor) cache_key hisoblanmaydi va kanal tekshiruvi
    havola qilingan kirishlar uchun keyinga qoldiriladi.
    """
    tool = get_tool_or_raise(tool_id)
    inputs = dict(inputs or {})
    params = dict(params or {})
    # parametrlar hajmi (kirish geometriyalari bundan mustasno — ular vertex soni bilan cheklanadi)
    input_names = {p.name for p in tool.params if p.type in INPUT_TYPES}
    plain = {k: v for k, v in params.items() if k not in input_names}
    lim_kb = get_settings().max_job_params_kb
    if json_size(plain) > lim_kb * 1024:
        raise ToolError(f"Parametrlar juda katta (maksimal {lim_kb} KB). Katta geometriyani vektor dataset "
                        "sifatida yuklab, uning id'sini bering.")
    max_km2 = None  # geo.processing_limits(): katta AOI avtomatik kattalashtirilgan pikselda
    stored: dict[str, Any] = {}
    unresolved = False
    raster_bands: dict[str, list[str]] = {}

    for p in tool.params:
        if p.type not in INPUT_TYPES:
            continue
        v = inputs.get(p.name, params.get(p.name))
        if v is None or v == "" or v == []:
            if p.type == "aoi" and p.default is not None:
                v = p.default
            elif p.required:
                what = {"raster": "raster dataset", "vector": "vektor (GeoJSON yoki dataset)",
                        "scene": "sun'iy yo'ldosh sahnasi", "aoi": "hudud (AOI)"}[p.type]
                raise ToolError(f"'{p.label}' kirishi majburiy: {what} tanlang.")
            else:
                params.pop(p.name, None)
                continue
        if is_ref(v) or (isinstance(v, list) and any(is_ref(x) for x in v)):
            if not allow_refs:
                raise ToolError(f"'{p.label}': pipeline havolasi faqat pipeline ichida ishlatiladi.")
            unresolved = True
            stored[p.name] = v
            if p.type == "aoi":
                params.pop(p.name, None)
            continue
        if p.type == "raster":
            ids = v if isinstance(v, list) else [v]
            names_all = []
            for did in ids:
                row = _raster_row(tool, p.label, did)
                names = band_names(row)
                validate_band_requirements(tool, p, names, params)
                names_all.append(names)
            raster_bands[p.name] = names_all[0] if names_all else []
            stored[p.name] = v
        elif p.type == "vector":
            if isinstance(v, str):
                if not is_uuid(v):
                    raise ToolError(f"'{p.label}' uchun vektor dataset id yoki GeoJSON kerak.")
                row = get_dataset_row(v)
                if row is None:
                    raise ToolError(f"'{p.label}' uchun tanlangan vektor dataset topilmadi: {v}")
                if row["kind"] != "vector":
                    raise ToolError(f"'{p.label}' vektor dataset bo'lishi kerak, lekin '{row['name']}' — raster.")
                stored[p.name] = v
            elif isinstance(v, dict):
                check_geojson(v, f"'{p.label}'")
                stored[p.name] = geo.to_feature_collection(v)
            else:
                raise ToolError(f"'{p.label}' uchun vektor dataset id yoki GeoJSON kerak.")
        elif p.type == "aoi":
            if isinstance(v, (dict, list)):
                check_geojson(v, f"'{p.label}'")
            g = geo.aoi_for_processing(v, p.label, max_km2)
            stored[p.name] = g
            params[p.name] = g
        elif p.type == "scene":
            if not isinstance(v, str) or not v.strip():
                raise ToolError(f"'{p.label}' uchun sahna id (STAC item id) kerak.")
            from ..catalog import service
            try:
                service.get_scene(v)
            except KeyError as e:
                raise ToolError(f"Sahna topilmadi: {v}. Avval katalogdan qidirib tanlang.") from e
            except Exception as e:  # noqa: BLE001
                raise ToolError(f"Sahna ma'lumotini olib bo'lmadi ({type(e).__name__}): {e}") from e
            stored[p.name] = v

    coerced = coerce_params(tool, params)
    # aoi turidagi parametr coerce_params'da oddiy qiymat sifatida qoladi; havola bo'lsa olib tashlanadi
    for p in tool.params:
        if p.type == "aoi" and is_ref(stored.get(p.name)):
            coerced.pop(p.name, None)

    # band/bands parametrlari: bitta raster kirish bo'lsa, tanlangan kanallar unda bormi?
    if len(raster_bands) == 1:
        names = next(iter(raster_bands.values()))
        for p in tool.params:
            val = coerced.get(p.name)
            if p.type == "band" and isinstance(val, str) and val and val not in names:
                raise ToolError(f"'{p.label}': '{val}' kanali datasetda yo'q. Mavjud: {', '.join(names)}")
            if p.type == "bands" and isinstance(val, list):
                bad = [b for b in val if b not in names]
                if bad:
                    raise ToolError(f"'{p.label}': {', '.join(map(str, bad))} kanal(lar)i datasetda yo'q. "
                                    f"Mavjud: {', '.join(names)}")

    key = None if unresolved else cache_key(tool, stored, coerced)
    return {"tool": tool, "inputs": stored, "params": coerced, "cache_key": key,
            "heavy": bool(tool.heavy), "unresolved": unresolved}


def load_inputs(tool: Tool, inputs: dict, params: dict) -> dict[str, Any]:
    """Worker jarayonida: saqlangan kirishlarni real obyektlarga aylantiradi (RasterData, GeoJSON, sahna)."""
    out: dict[str, Any] = {}
    for p in tool.params:
        if p.type not in INPUT_TYPES or p.name not in inputs:
            continue
        v = inputs[p.name]
        if is_ref(v) or (isinstance(v, list) and any(is_ref(x) for x in v)):
            raise ToolError(f"'{p.label}' kirishi hali tayyor emas (oldingi qadam natijasi yo'q).")
        if p.type == "raster":
            ids = v if isinstance(v, list) else [v]
            rasters = []
            for did in ids:
                row = _raster_row(tool, p.label, did)
                path = abs_path(row["path"])
                if not path.exists():
                    raise ToolError(f"'{row['name']}' datasetining fayli topilmadi (storage tozalangan bo'lishi mumkin).")
                rd = read_raster_file(path, dataset_id=row["id"], band_meta=row["bands"] or None,
                                      provenance=row["provenance"] or {}, name=row["name"])
                validate_band_requirements(tool, p, rd.band_names, params)
                rasters.append(rd)
            out[p.name] = rasters if isinstance(v, list) else rasters[0]
        elif p.type == "vector":
            if isinstance(v, str):
                row = get_dataset_row(v)
                if row is None:
                    raise ToolError(f"'{p.label}' vektor dataseti topilmadi: {v}")
                fc = json.loads(abs_path(row["path"]).read_text(encoding="utf-8"))
                if isinstance(fc, dict):
                    fc.setdefault("provenance", row["provenance"] or {})
                    # uslub (masalan o'quv to'plami sinf ranglari) — RF/SVM natijasi shu ranglarni oladi
                    fc.setdefault("style", row["style"] or {})
                out[p.name] = fc
            else:
                out[p.name] = v
        elif p.type == "aoi":
            out[p.name] = v
        elif p.type == "scene":
            from ..catalog import service
            try:
                out[p.name] = service.get_scene(v)
            except KeyError as e:
                raise ToolError(f"Sahna topilmadi: {v}") from e
    return out


def parent_dataset_ids(inputs: dict) -> list[str]:
    ids = []
    for v in inputs.values():
        for x in (v if isinstance(v, list) else [v]):
            if is_uuid(x):
                ids.append(x)
    return ids


__all__ = ["prepare", "load_inputs", "is_ref", "has_refs", "ToolNotFound", "RasterData"]
