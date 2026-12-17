"""API kirish/chiqish sxemalari (Pydantic). Turlar frontend/src/lib/types.ts bilan mos."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore")


# --- AOI ---
class AoiDescribeIn(_Base):
    geometry: dict[str, Any] = Field(..., description="GeoJSON Polygon/MultiPolygon yoki Feature (EPSG:4326)")


class AoiInfo(_Base):
    area_km2: float
    perimeter_km: float
    bbox: list[float]
    centroid: list[float]
    utm_crs: str
    valid: bool = True
    fixed: bool = False
    processable: bool = True
    full_resolution: bool = True
    max_aoi_km2: float
    large_aoi_km2: float | None = None
    message: str | None = None
    geometry: dict[str, Any] | None = None


# --- Catalog ---
class CatalogSearchIn(_Base):
    collection: str = "sentinel-2-l2a"
    aoi: dict[str, Any]
    start: str
    end: str
    max_cloud: float = Field(30, ge=0, le=100)
    limit: int = Field(30, ge=1, le=200)


# --- Jobs ---
class JobCreate(_Base):
    tool_id: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)
    project_id: str | None = None


JobStatus = Literal["waiting", "queued", "running", "done", "failed", "cancelled"]


class JobOut(_Base):
    id: str
    tool_id: str
    status: str
    progress: float
    message: str | None = None
    params: dict[str, Any]
    inputs: dict[str, Any]
    cached: bool = False
    heavy: bool = False
    project_id: str | None = None
    pipeline_run_id: str | None = None
    pipeline_step: str | None = None
    cancel_requested: bool = False
    worker: str | None = None
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    exec_ms: int | None = None
    error: str | None = None
    log: list[dict[str, Any]] = Field(default_factory=list)
    result: dict[str, Any] = Field(default_factory=dict)


class Page(_Base):
    items: list[Any]
    total: int
    limit: int
    offset: int


# --- Datasets ---
class DatasetPatch(_Base):
    name: str | None = Field(None, min_length=1, max_length=200)
    style: dict[str, Any] | None = None


# --- Projects ---
class ProjectIn(_Base):
    name: str = Field(..., min_length=1, max_length=200)
    state: dict[str, Any] = Field(default_factory=dict)


class ProjectUpdate(_Base):
    name: str | None = Field(None, min_length=1, max_length=200)
    state: dict[str, Any] | None = None


# --- Pipelines ---
class PipelineNode(_Base):
    model_config = ConfigDict(extra="allow")
    id: str = Field(..., min_length=1, max_length=100)
    tool_id: str
    params: dict[str, Any] = Field(default_factory=dict)
    inputs: dict[str, Any] = Field(default_factory=dict)


class PipelineGraph(_Base):
    model_config = ConfigDict(extra="allow")       # edges, layout va h.k. UI ma'lumotlari saqlanadi
    nodes: list[PipelineNode] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)


class PipelineIn(_Base):
    name: str = Field(..., min_length=1, max_length=200)
    graph: PipelineGraph
    project_id: str | None = None


class PipelineUpdate(_Base):
    name: str | None = Field(None, min_length=1, max_length=200)
    graph: PipelineGraph | None = None


class PipelineRunIn(_Base):
    graph: PipelineGraph
    project_id: str | None = None
    name: str | None = None


class PipelineRunOptions(_Base):
    project_id: str | None = None
