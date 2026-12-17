"""Katalog va sahnalar. Katalog mantiqi `app.catalog.service` da — bu yerda faqat HTTP qatlam."""
from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, HTTPException, Query

from ..config import get_settings
from ..db import json_safe
from ..jobs import geo
from ..schemas import CatalogSearchIn
from ..tools.base import ToolError

log = logging.getLogger(__name__)
router = APIRouter(tags=["catalog"])

_DEFAULT_COLLECTIONS = [
    {"id": "sentinel-2-l2a", "title": "Sentinel-2 L2A (Surface Reflectance)",
     "provider": "Element 84 Earth Search STAC / AWS sentinel-cogs", "requires_key": False},
    {"id": "landsat-c2-l2", "title": "Landsat 8/9 Collection 2 Level-2",
     "provider": "Microsoft Planetary Computer STAC", "requires_key": False},
]


@router.get("/catalog/collections")
def collections():
    from ..catalog import service
    fn = getattr(service, "collections", None)
    if callable(fn):
        try:
            return json_safe(fn())
        except Exception:  # noqa: BLE001
            log.exception("catalog.service.collections() xato berdi, standart ro'yxat qaytarildi")
    s = get_settings()
    out = [dict(c, available=True) for c in _DEFAULT_COLLECTIONS]
    out.append({"id": "sentinel-1-grd", "title": "Sentinel-1 GRD (CDSE)", "provider": "Copernicus Data Space Ecosystem",
                "requires_key": True, "available": False,
                "note": "RSLAB_CDSE_CLIENT_ID/SECRET .env ga qo'shilsa va integratsiya yoqilsa ishlaydi"
                        + (" (kalit topildi)" if s.cdse_client_id else "")})
    out.append({"id": "modis", "title": "MODIS (NASA Earthdata)", "provider": "NASA Earthdata",
                "requires_key": True, "available": False,
                "note": "RSLAB_EARTHDATA_TOKEN .env ga qo'shilsa ishlaydi" + (" (token topildi)" if s.earthdata_token else "")})
    return out


@router.post("/catalog/search")
def search(body: CatalogSearchIn):
    from ..catalog import service
    try:
        geom = geo.aoi_for_processing(body.aoi, "AOI", get_settings().max_aoi_km2 * 40)
    except ToolError as e:
        raise HTTPException(422, str(e)) from e
    if body.start > body.end:
        raise HTTPException(422, "Boshlanish sanasi tugash sanasidan keyin bo'lishi mumkin emas.")
    try:
        return json_safe(service.search(body.collection, geom, body.start, body.end, body.max_cloud, body.limit))
    except _provider_error() as e:
        log.warning("Katalog qidiruvi: %s", e)
        raise HTTPException(502, _provider_msg(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except (httpx.HTTPError, OSError, TimeoutError) as e:
        log.warning("Katalog qidiruvi tarmoq xatosi: %s", e)
        raise HTTPException(502, f"'{body.collection}' kolleksiyasi manbasiga ulanib bo'lmadi "
                                 f"({type(e).__name__}). {RETRY_HINT}") from e


RETRY_HINT = "Internet ulanishini tekshiring yoki keyinroq urinib ko'ring."


def _provider_error():
    from ..catalog.service import ProviderError
    return ProviderError


def _provider_msg(e: Exception) -> str:
    """ProviderError xabari manba nomini aytadi: "Microsoft Planetary Computer (Landsat C2 L2) bilan
    bog'lanib bo'lmadi: ProxyError: ..." + maslahat."""
    return f"{e} {RETRY_HINT}"


def _scene_or_404(scene_id: str) -> dict:
    from ..catalog import service
    try:
        return service.get_scene(scene_id)
    except KeyError as e:
        raise HTTPException(404, f"Sahna topilmadi: {scene_id}") from e
    except _provider_error() as e:
        raise HTTPException(502, _provider_msg(e)) from e
    except (httpx.HTTPError, OSError, TimeoutError) as e:
        raise HTTPException(502, f"Sahna ma'lumotini manbadan olib bo'lmadi ({type(e).__name__}).") from e


@router.get("/scenes/{scene_id}")
def scene(scene_id: str):
    from ..catalog import service
    sc = _scene_or_404(scene_id)
    return json_safe({"scene": service.summary(sc), "metadata": service.metadata(sc)})


@router.get("/scenes/{scene_id}/spectrum")
def spectrum(scene_id: str, lon: float = Query(..., ge=-180, le=180), lat: float = Query(..., ge=-90, le=90)):
    from ..catalog import service
    fn = getattr(service, "spectrum", None)
    if not callable(fn):
        raise HTTPException(501, "Spektral egri chiziq funksiyasi (catalog.service.spectrum) hali mavjud emas.")
    _scene_or_404(scene_id)
    try:
        return json_safe(fn(scene_id, lon, lat))
    except KeyError as e:
        raise HTTPException(404, f"Sahna topilmadi: {scene_id}") from e
    except ToolError as e:
        raise HTTPException(422, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except _provider_error() as e:
        raise HTTPException(502, _provider_msg(e)) from e
    except (httpx.HTTPError, OSError, TimeoutError) as e:
        raise HTTPException(502, f"Sahna fayllarini o'qib bo'lmadi ({type(e).__name__}).") from e
