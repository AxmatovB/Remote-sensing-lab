"""Ma'muriy chegaralar API."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..boundaries import service

router = APIRouter(tags=["boundaries"])


def _bbox(v: str | None) -> list[float] | None:
    if not v:
        return None
    try:
        b = [float(x) for x in v.split(",")]
    except ValueError as e:
        raise HTTPException(422, "bbox formati: minLon,minLat,maxLon,maxLat") from e
    if len(b) != 4 or b[0] > b[2] or b[1] > b[3]:
        raise HTTPException(422, "bbox formati: minLon,minLat,maxLon,maxLat")
    return b


@router.get("/boundaries")
def list_boundaries(country: str | None = Query(None, max_length=3), level: int | None = Query(None, ge=0, le=5),
                    parent: str | None = None, bbox: str | None = None, limit: int = Query(500, ge=1, le=5000)):
    try:
        return service.list_boundaries(country, level, parent, _bbox(bbox), limit)
    except service.NotLoaded as e:
        raise HTTPException(503, str(e)) from e


@router.get("/boundaries/search")
def search(q: str = Query(..., min_length=1, max_length=100), country: str | None = Query(None, max_length=3),
           limit: int = Query(20, ge=1, le=100)):
    try:
        return service.search(q, country, limit)
    except service.NotLoaded as e:
        raise HTTPException(503, str(e)) from e


@router.get("/boundaries/{boundary_id}")
def get_boundary(boundary_id: str, simplify: float | None = Query(None, ge=0, le=1)):
    try:
        f = service.get(boundary_id, simplify)
    except service.NotLoaded as e:
        raise HTTPException(503, str(e)) from e
    if f is None:
        raise HTTPException(404, "Chegara topilmadi.")
    return f
