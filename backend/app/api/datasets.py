"""Datasetlar: ro'yxat, tile/preview/identify, eksport, yuklash (upload)."""
from __future__ import annotations

import json
import logging
import math
import uuid
from pathlib import Path

import numpy as np
import rasterio
from fastapi import APIRouter, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from rasterio.warp import transform_bounds

from ..config import get_settings
from ..db import jdump, json_safe, q
from ..engine import cog, render
from ..jobs import geo
from ..jobs.store import DATASET_COLS, abs_path, dataset_out, get_dataset_row, insert_dataset, is_uuid, storage_dir
from ..schemas import DatasetPatch
from ..tools.base import ToolError
from . import render_tiles as rt
from . import tile_cache as tc
from .. import security as sec
from .common import not_found, optional_uuid, page, safe_filename

# Nom bo'yicha qidiruv (ILIKE, parametr bilan bog'langan; %, _ va \ belgilari literal sifatida)
NAME_ILIKE = "name ILIKE :q ESCAPE '\\'"


def name_pattern(text: str | None) -> str | None:
    """Foydalanuvchi qidiruv matnini ILIKE naqshiga aylantiradi: 'ndvi_1%' -> '%ndvi\\_1\\%%'."""
    if text is None:
        return None
    t = text.strip()[:200]
    if not t:
        return None
    t = t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{t}%"


log = logging.getLogger(__name__)
router = APIRouter(tags=["datasets"])

RASTER_EXT = {".tif", ".tiff", ".gtiff", ".cog"}
VECTOR_EXT = {".geojson", ".json", ".kml"}


def _row(dataset_id: str) -> dict:
    row = get_dataset_row(dataset_id)
    if row is None:
        raise not_found("Dataset")
    return row


def _file(row: dict) -> Path:
    try:
        p = abs_path(row["path"])
    except PermissionError as e:
        raise HTTPException(403, "Ruxsat etilmagan fayl yo'li.") from e
    if not p.exists():
        raise HTTPException(410, f"'{row['name']}' datasetining fayli storage'da topilmadi.")
    return p


def _raster(row: dict) -> Path:
    if row["kind"] != "raster":
        raise HTTPException(422, "Bu amal faqat raster dataset uchun. Vektor uchun /geojson ishlating.")
    return _file(row)


def _names(row: dict) -> list[str]:
    return [b.get("name") for b in row.get("bands") or []]


# ------------------------------------------------------------------ CRUD
@router.get("/datasets")
def list_datasets(project_id: str | None = None, kind: str | None = None, job_id: str | None = None,
                  limit: int = 50, offset: int = 0, q_: str | None = Query(None, alias="q", max_length=200)):
    """`q` — nom bo'yicha qidiruv (katta-kichik harf farqsiz, qism satr)."""
    lim, off = page(limit, offset)
    where, params = [], {"l": lim, "o": off}
    pat = name_pattern(q_)
    if pat:
        where.append(NAME_ILIKE)
        params["q"] = pat
    if project_id:
        where.append("project_id = CAST(:p AS uuid)")
        params["p"] = optional_uuid(project_id, "Loyiha")
    if kind:
        if kind not in ("raster", "vector"):
            raise HTTPException(422, "kind 'raster' yoki 'vector' bo'lishi kerak.")
        where.append("kind = :k")
        params["k"] = kind
    if job_id:
        where.append("job_id = CAST(:j AS uuid)")
        params["j"] = optional_uuid(job_id, "Vazifa")
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = q(f"SELECT count(*) FROM dataset {w}", **params).scalar()
    rows = q(f"SELECT {DATASET_COLS} FROM dataset {w} ORDER BY created_at DESC LIMIT :l OFFSET :o", **params).mappings()
    return {"items": [dataset_out(r) for r in rows], "total": total, "limit": lim, "offset": off}


@router.get("/datasets/{dataset_id}")
def get_dataset(dataset_id: str):
    return dataset_out(_row(dataset_id))


@router.patch("/datasets/{dataset_id}")
def patch_dataset(dataset_id: str, body: DatasetPatch):
    row = _row(dataset_id)
    if body.style is not None:
        t = body.style.get("type")
        if t not in rt.STYLE_TYPES:
            raise HTTPException(422, f"Uslub turi quyidagilardan biri bo'lishi kerak: {', '.join(rt.STYLE_TYPES)}")
        if row["kind"] == "raster":
            rt.resolve_style({**row, "style": body.style})      # tekshiruv (noto'g'ri kanal -> 422)
    q("""UPDATE dataset SET name = COALESCE(:n, name), style = COALESCE(CAST(:s AS jsonb), style) WHERE id = :id""",
      n=body.name, s=jdump(body.style) if body.style is not None else None, id=dataset_id)
    return dataset_out(_row(dataset_id))


@router.delete("/datasets/{dataset_id}", status_code=204)
def delete_dataset(dataset_id: str):
    row = _row(dataset_id)
    q("DELETE FROM dataset WHERE id = :id", id=dataset_id)
    remove_dataset_files(dataset_id, row["path"])
    return Response(status_code=204)


def remove_dataset_files(dataset_id: str, rel: str | None) -> bool:
    """Dataset faylini (faqat storage ichida), bo'sh qolgan papkasini va preview keshini o'chiradi.

    DB yozuvi allaqachon o'chirilgan bo'lishi kerak. Storage'dan tashqaridagi yo'l (path traversal) — tegilmaydi.
    Fayl o'chirilgan bo'lsa True.
    """
    removed = False
    if rel:
        try:
            p = abs_path(rel)
            if p.is_file():
                p.unlink()
                removed = True
            base = storage_dir()
            if p.parent != base and p.parent.is_relative_to(base) and p.parent.is_dir() \
                    and not any(p.parent.iterdir()):
                p.parent.rmdir()
        except (OSError, PermissionError) as e:
            log.warning("Dataset faylini o'chirib bo'lmadi: %s", e)
    if is_uuid(dataset_id):
        for f in (storage_dir() / "previews").glob(f"{dataset_id}_*"):
            f.unlink(missing_ok=True)
        try:
            tc.forget_dataset(dataset_id, abs_path(rel) if rel else None)
        except PermissionError:
            tc.forget_dataset(dataset_id, None)
    return removed


# ------------------------------------------------------------------ xarita
# HTTP kesh siyosati (docs/API_CONTRACT.md "Kesh sarlavhalari"):
# - so'rovda uslub TO'LIQ berilgan (bands + min + max [+ cmap]) — javob faqat fayl mazmuni va URL'ga bog'liq,
#   dataset fayllari yaratilgandan keyin o'zgarmaydi -> brauzer 1 kun qayta so'ramaydi;
# - aks holda uslub DB'dagi dataset.style'dan olinadi (PATCH bilan o'zgarishi mumkin) -> har safar ETag bilan
#   tekshiriladi (`no-cache`), o'zgarmagan bo'lsa 304 (tile qayta chizilmaydi).
CACHE_EXPLICIT = "private, max-age=86400"
CACHE_REVALIDATE = "private, no-cache"


def _style_explicit(bands: str | None, vmin: str | None, vmax: str | None, cmap: str | None) -> bool:
    if not bands or vmin in (None, "") or vmax in (None, ""):
        return False
    n = len([b for b in bands.split(",") if b.strip()])
    return n == 3 or (n == 1 and bool(cmap))


def _cache_headers(etag: str, explicit: bool) -> dict:
    return {"ETag": etag, "Cache-Control": CACHE_EXPLICIT if explicit else CACHE_REVALIDATE}


@router.get("/datasets/{dataset_id}/tiles/{z}/{x}/{y}.png")
def tile(request: Request, dataset_id: str, z: int, x: int, y: int, bands: str | None = None,
         min: str | None = None, max: str | None = None, cmap: str | None = None,  # noqa: A002
         tilesize: int = Query(256, ge=64, le=512)):
    """XYZ tile. ETag = dataset id + uslub xeshi + fayl imzosi (mtime, hajm) + tile; If-None-Match -> 304.
    Chizilgan tile'lar jarayon ichidagi LRU keshda (RSLAB_TILE_CACHE_MB), ochiq fayllar — ReaderCache'da."""
    if z < 0 or z > 24 or x < 0 or y < 0 or x >= 2 ** z or y >= 2 ** z:
        raise HTTPException(422, "Tile koordinatalari noto'g'ri.")
    row = _row(dataset_id)
    path = _raster(row)
    style = rt.resolve_style(row, bands, min, max, cmap)
    skey = rt.style_key(style)
    sig = tc.file_sig(path)
    etag = tc.etag_for(dataset_id, skey, sig[0], sig[1], z, x, y, tilesize)
    headers = _cache_headers(etag, _style_explicit(bands, min, max, cmap))
    if tc.if_none_match(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    cache = tc.tiles()
    key = (dataset_id, skey, sig, z, x, y, tilesize)
    png = cache.get(key)
    if png is tc.BytesLRU.MISS:
        png = rt.render_tile(path, _names(row), style, z, x, y, tilesize)
        cache.put(key, png)
    if png is None:
        return Response(status_code=204, headers=headers)
    return Response(png, media_type="image/png", headers=headers)


def _preview_paths(dataset_id: str, style: dict, size: int) -> tuple[Path, Path]:
    key = rt.style_key({"s": style, "n": size})
    png = storage_dir() / "previews" / f"{dataset_id}_{key}.png"
    return png, png.with_suffix(".json")


def _ensure_preview(row: dict, style: dict, size: int) -> tuple[Path, dict]:
    png, meta = _preview_paths(row["id"], style, size)
    if png.exists() and meta.exists():
        return png, json.loads(meta.read_text(encoding="utf-8"))
    info = rt.render_preview(_raster(row), _names(row), style, png, max_size=size)
    return png, info


@router.get("/datasets/{dataset_id}/preview")
def preview(dataset_id: str, request: Request, bands: str | None = None, min: str | None = None,  # noqa: A002
            max: str | None = None, cmap: str | None = None, size: int = Query(2048, ge=128, le=4096)):  # noqa: A002
    row = _row(dataset_id)
    style = rt.resolve_style(row, bands, min, max, cmap)
    _, info = _ensure_preview(row, style, size)
    qs = request.url.query
    url = f"{request.url.path}.png" + (f"?{qs}" if qs else "")
    return {"url": url, "coordinates": info["coordinates"], "bounds_lonlat": info["bounds_lonlat"],
            "width": info["width"], "height": info["height"], "style": style}


@router.get("/datasets/{dataset_id}/preview.png")
def preview_png(request: Request, dataset_id: str, bands: str | None = None, min: str | None = None,  # noqa: A002
                max: str | None = None, cmap: str | None = None, size: int = Query(2048, ge=128, le=4096)):  # noqa: A002
    row = _row(dataset_id)
    path = _raster(row)
    style = rt.resolve_style(row, bands, min, max, cmap)
    sig = tc.file_sig(path)
    etag = tc.etag_for(dataset_id, rt.style_key(style), sig[0], sig[1], "preview", size)
    headers = _cache_headers(etag, _style_explicit(bands, min, max, cmap))
    if tc.if_none_match(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    png, _ = _ensure_preview(row, style, size)
    return FileResponse(png, media_type="image/png", headers=headers)


@router.get("/datasets/{dataset_id}/identify")
def identify(dataset_id: str, lon: float = Query(..., ge=-180, le=180), lat: float = Query(..., ge=-90, le=90)):
    row = _row(dataset_id)
    if row["kind"] == "vector":
        return _identify_vector(row, lon, lat)
    out = rt.identify(_raster(row), _names(row), lon, lat)
    ind = rt.pixel_indices(out["values"])
    if ind:
        out["indices"] = ind
    st = row.get("style") or {}
    if st.get("type") == "classes" and st.get("classes"):
        b = st.get("band") or _names(row)[0]
        v = out["values"].get(b)
        if v is not None:
            lab = next((c.get("label") for c in st["classes"] if float(c.get("value")) == v), None)
            out["class"] = {"value": v, "label": lab}
    out["units"] = {b.get("name"): b.get("unit") for b in row.get("bands") or [] if b.get("unit")}
    return json_safe(out)


def _identify_vector(row: dict, lon: float, lat: float) -> dict:
    from shapely.geometry import Point, shape
    fc = json.loads(_file(row).read_text(encoding="utf-8"))
    pt = Point(lon, lat)
    hits = []
    for i, f in enumerate(fc.get("features") or []):
        try:
            if f.get("geometry") and shape(f["geometry"]).buffer(1e-6).contains(pt):
                hits.append({"index": i, "properties": f.get("properties") or {}})
        except Exception:  # noqa: BLE001
            continue
        if len(hits) >= 20:
            break
    return json_safe({"lon": lon, "lat": lat, "crs": "EPSG:4326", "features": hits, "values": {}})


@router.get("/datasets/{dataset_id}/geojson")
def geojson(dataset_id: str):
    row = _row(dataset_id)
    if row["kind"] != "vector":
        raise HTTPException(422, "Bu raster dataset; GeoJSON faqat vektor datasetlar uchun.")
    return FileResponse(_file(row), media_type="application/geo+json")


@router.get("/datasets/{dataset_id}/download")
def download(dataset_id: str, format: str = Query("tif", pattern="^(tif|png|geojson)$")):  # noqa: A002
    row = _row(dataset_id)
    base = safe_filename(row["name"], "dataset")
    if format == "geojson":
        if row["kind"] != "vector":
            raise HTTPException(422, "GeoJSON eksport faqat vektor datasetlar uchun.")
        return FileResponse(_file(row), media_type="application/geo+json", filename=f"{base}.geojson")
    if format == "tif":
        if row["kind"] != "raster":
            raise HTTPException(422, "GeoTIFF eksport faqat raster datasetlar uchun.")
        return FileResponse(_raster(row), media_type="image/tiff", filename=f"{base}.tif")
    style = rt.resolve_style(row)
    png, _ = _ensure_preview(row, style, 4096)
    return FileResponse(png, media_type="image/png", filename=f"{base}_EPSG3857.png")


# ------------------------------------------------------------------ upload
@router.post("/datasets/upload")
def upload(request: Request, file: UploadFile = File(...), name: str | None = Form(None),
           project_id: str | None = Form(None), band_names: str | None = Form(None)):
    s = get_settings()
    limit = s.max_upload_mb * 1024 * 1024
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > limit + 1024 * 1024:
        raise HTTPException(413, f"Fayl juda katta: maksimal {s.max_upload_mb} MB.")
    pid = optional_uuid(project_id, "Loyiha")
    if pid and not q("SELECT 1 FROM project WHERE id = :id", id=pid).first():
        raise HTTPException(422, "Ko'rsatilgan loyiha topilmadi.")
    fname = safe_filename(file.filename or "upload")
    ext = Path(fname).suffix.lower()
    if ext not in RASTER_EXT | VECTOR_EXT:
        raise HTTPException(415, "Qo'llab-quvvatlanadigan formatlar: GeoTIFF/COG (.tif, .tiff), GeoJSON (.geojson, .json), KML (.kml).")
    did = str(uuid.uuid4())
    updir = storage_dir() / "uploads"
    updir.mkdir(parents=True, exist_ok=True)
    tmp = updir / f".{did}{ext}.part"
    size = 0
    try:
        with tmp.open("wb") as out:
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"Fayl juda katta: maksimal {s.max_upload_mb} MB.")
                out.write(chunk)
        if size == 0:
            raise HTTPException(422, "Fayl bo'sh.")
        prov = {"real": False, "demo": False, "source": "upload", "filename": fname, "size_bytes": size}
        if ext in RASTER_EXT:
            rec = _ingest_raster(tmp, updir / f"{did}.tif", did, band_names, prov)
        else:
            rec = _ingest_vector(tmp, updir / f"{did}.geojson", did, ext, prov)
        rec["name"] = (name or Path(fname).stem)[:200]
        insert_dataset(json_safe(rec), job_id=None, project_id=pid)
    except HTTPException:
        for p in updir.glob(f"{did}.*"):
            p.unlink(missing_ok=True)
        raise
    finally:
        tmp.unlink(missing_ok=True)
        Path(str(tmp) + ".aux.xml").unlink(missing_ok=True)
    return dataset_out(_row(did))


ALLOWED_DTYPES = {"uint8", "int8", "uint16", "int16", "uint32", "int32", "float32", "float64"}


def _ingest_raster(tmp: Path, dst: Path, did: str, band_names: str | None, prov: dict) -> dict:
    s = get_settings()
    try:
        # faqat GTiff drayveri: .tif nomli VRT (lokal fayllarga havola) yoki boshqa format rad etiladi
        with rasterio.open(tmp, driver="GTiff") as src:
            if src.crs is None:
                raise HTTPException(422, "GeoTIFF'da koordinatalar tizimi (CRS) yo'q. Georeferenslangan fayl yuklang.")
            if src.width * src.height > s.max_pixels:
                raise HTTPException(422, f"Raster juda katta: {src.width}×{src.height} piksel "
                                         f"(maksimal {s.max_pixels:,} piksel). Kichikroq hudud kesib yuklang.")
            if src.count > 64:
                raise HTTPException(422, f"Kanal soni juda ko'p ({src.count}); maksimal 64.")
            # dekompressiya "bombasi": kichik siqilgan fayl ichida ulkan raster (xotiraga o'qilganda)
            if src.width * src.height * src.count > s.max_raster_values:
                raise HTTPException(422, f"Raster juda katta: {src.width}×{src.height}×{src.count} = "
                                         f"{src.width * src.height * src.count:,} qiymat (maksimal "
                                         f"{s.max_raster_values:,}). Kamroq kanal yoki kichikroq hudud yuklang.")
            if any(d not in ALLOWED_DTYPES for d in src.dtypes):
                raise HTTPException(422, f"Qo'llab-quvvatlanmaydigan ma'lumot turi: {', '.join(sorted(set(src.dtypes)))}. "
                                         f"Ruxsat: {', '.join(sorted(ALLOWED_DTYPES))}.")
            descs = list(src.descriptions)
            count = src.count
    except rasterio.errors.RasterioIOError as e:
        raise HTTPException(422, f"Fayl GeoTIFF sifatida o'qilmadi: {e}") from e
    if band_names:
        names = [safe_filename(n.strip(), "b").lower() for n in band_names.split(",")]
        if len(names) != count:
            raise HTTPException(422, f"band_names soni ({len(names)}) kanallar soniga ({count}) teng emas.")
    else:
        names = [(d or f"b{i + 1}").strip() for i, d in enumerate(descs)]
    if len(set(names)) != len(names):
        raise HTTPException(422, f"Kanal nomlari takrorlanmasligi kerak: {', '.join(names)}")
    # Cloud Optimized GeoTIFF: ichki 256×256 tile'lar, DEFLATE, overview'lar, INTERLEAVE=BAND (engine/cog.py)
    try:
        with rasterio.open(tmp, "r+", driver="GTiff") as src:
            for i, n in enumerate(names, 1):
                src.set_band_description(i, n)
        cog.translate_to_cog(tmp, dst)
    except (rasterio.errors.RasterioError, OSError) as e:
        dst.unlink(missing_ok=True)
        raise HTTPException(422, f"GeoTIFF'ni qayta yozib bo'lmadi ({type(e).__name__}): {e}") from e
    # statistika (katta rasterda kichraytirilgan nusxadan)
    stats = {}
    with rasterio.open(dst) as ds:
        scale = max(1.0, max(ds.width, ds.height) / 2048)
        h, w = max(1, int(ds.height / scale)), max(1, int(ds.width / scale))
        arr = ds.read(out_shape=(ds.count, h, w), masked=True, out_dtype="float32")
        for i, n in enumerate(names):
            a = np.ma.filled(arr[i], np.nan)
            stats[n] = render.stats(a, np.isfinite(a))
        crs = ds.crs.to_string()
        lon0, lat0, lon1, lat1 = transform_bounds(ds.crs, "EPSG:4326", *ds.bounds)
        res = abs(ds.transform.a)
        width, height = ds.width, ds.height
        has_cmap = True
        try:
            ds.colormap(1)
        except ValueError:
            has_cmap = False
    from ..tools.base import _default_style  # umumiy standart uslub (base.py bilan bir xil)
    style = {"type": "classes", "band": names[0], "classes": []} if has_cmap and len(names) == 1 else \
        _default_style(names, stats)
    bands = [{"name": n} for n in names]
    if not all(math.isfinite(v) for v in (lon0, lat0, lon1, lat1)):
        raise HTTPException(422, "Raster chegaralarini EPSG:4326 ga o'tkazib bo'lmadi.")
    return {"id": did, "kind": "raster", "format": "GTiff", "path": str(dst), "crs": crs, "bands": bands,
            "width": width, "height": height, "pixel_size": res, "bounds_lonlat": [lon0, lat0, lon1, lat1],
            "stats": stats, "style": style, "provenance": prov}


def _ingest_vector(tmp: Path, dst: Path, did: str, ext: str, prov: dict) -> dict:
    import geopandas as gpd
    s = get_settings()
    size = tmp.stat().st_size
    if size > s.max_vector_mb * 1024 * 1024:
        raise HTTPException(413, f"Vektor fayl juda katta: maksimal {s.max_vector_mb} MB.")
    try:
        if ext == ".kml":
            # GDAL'dan oldin: DOCTYPE/ENTITY yo'q, ildiz <kml>, nuqtalar soni chegarada (XXE / VRT himoyasi)
            sec.kml_prescan(tmp, s.max_vector_vertices)
            gdf = gpd.read_file(tmp, engine="pyogrio")
        else:
            raw = json.loads(tmp.read_text(encoding="utf-8"))
            sec.check_geojson(raw)
            if isinstance(raw, dict) and raw.get("crs") and "4326" not in json.dumps(raw["crs"]) \
                    and "CRS84" not in json.dumps(raw["crs"]):
                gdf = gpd.read_file(tmp, engine="pyogrio")
            else:
                fc = geo.to_feature_collection(raw)
                gdf = None
    except ToolError as e:
        raise HTTPException(422, str(e)) from e
    except sec.InputTooLarge as e:
        raise HTTPException(422, str(e)) from e
    except RecursionError as e:
        raise HTTPException(422, "Fayl o'qilmadi: JSON juda chuqur ichma-ich tuzilgan.") from e
    except (ValueError, UnicodeDecodeError) as e:
        raise HTTPException(422, f"Fayl o'qilmadi: {e}") from e
    except Exception as e:  # noqa: BLE001 — pyogrio/GDAL xatolari
        raise HTTPException(422, f"Vektor fayl o'qilmadi ({type(e).__name__}): {e}") from e
    if gdf is not None:
        gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
        if gdf.crs is not None and gdf.crs.to_epsg() != 4326:
            gdf = gdf.to_crs(4326)
        try:
            fc = geo.to_feature_collection(json.loads(gdf.to_json(drop_id=True)))
        except ToolError as e:
            raise HTTPException(422, str(e)) from e
    n = len(fc["features"])
    if n > 200_000:
        raise HTTPException(422, f"Obyektlar juda ko'p ({n}); maksimal 200 000.")
    dst.write_text(json.dumps(fc), encoding="utf-8")
    from shapely.geometry import shape
    from shapely.ops import unary_union
    b = unary_union([shape(f["geometry"]) for f in fc["features"]]).bounds
    types = sorted({f["geometry"]["type"] for f in fc["features"]})
    return {"id": did, "kind": "vector", "format": "GeoJSON", "path": str(dst), "crs": "EPSG:4326", "bands": [],
            "bounds_lonlat": list(b), "stats": {"features": n, "geometry_types": types},
            "style": {"type": "vector", "fill": "#3b82f6", "stroke": "#1d4ed8"}, "provenance": prov}
