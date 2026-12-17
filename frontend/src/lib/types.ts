// Umumiy turlar — backend API kontrakti (docs/API_CONTRACT.md) bilan mos.
import type { Feature, FeatureCollection, Geometry, Polygon, MultiPolygon } from "geojson";

export type AoiGeometry = Polygon | MultiPolygon;

export interface Aoi {
  id: string;                    // lokal id
  name: string;
  geometry: AoiGeometry;         // EPSG:4326
  source: "draw-polygon" | "draw-rectangle" | "draw-circle" | "draw-freehand" | "coordinates" | "import" | "boundary";
  boundaryId?: string;           // admin_boundary.id bo'lsa
  info?: AoiInfo;
}

export interface AoiInfo {
  area_km2: number;              // geodezik
  perimeter_km: number;
  bbox: [number, number, number, number];
  centroid: [number, number];
  utm_crs: string;               // tavsiya etilgan proyeksiya, masalan EPSG:32642
}

export interface SceneSummary {
  id: string;
  collection: "sentinel-2-l2a" | "landsat-c2-l2" | string;
  provider: string;
  platform: string | null;
  sensor: string | null;
  datetime: string;
  cloud_cover: number | null;
  epsg: number | null;
  crs: string | null;
  pixel_size_m: number | null;
  processing_level: string | null;
  bbox: number[];
  geometry: Geometry;
  bands: string[];
  thumbnail: string | null;
  aoi_coverage_pct: number | null;
  self_href: string | null;
}

export interface BandMeta { name: string; common?: string; description?: string; unit?: string; center_nm?: number }

export interface LayerStyle {
  type: "rgb" | "singleband" | "classes" | "vector";
  bands?: string[]; band?: string;
  min?: number | number[]; max?: number | number[];
  cmap?: string;
  classes?: { value: number; label: string; color: string }[];
  fill?: string; stroke?: string;
}

export interface Dataset {
  id: string;
  name: string;
  kind: "raster" | "vector";
  format: string;
  crs: string | null;
  bands: BandMeta[];
  width?: number; height?: number; pixel_size?: number;
  bounds_lonlat: [number, number, number, number] | null;
  stats: Record<string, unknown>;
  style: LayerStyle;
  provenance: { real: boolean; demo: boolean; scene_ids?: string[]; provider?: string; tool_id?: string; params?: Record<string, unknown>; parent_ids?: string[] };
  job_id?: string | null;
  created_at?: string;
}

export type JobStatus = "waiting" | "queued" | "running" | "done" | "failed" | "cancelled";
export interface Job {
  id: string;
  tool_id: string;
  status: JobStatus;
  progress: number;
  message: string | null;
  params: Record<string, unknown>;
  inputs: Record<string, unknown>;
  cached?: boolean;
  cached_from?: string | null;
  deduplicated?: boolean;
  heavy?: boolean;
  cancel_requested?: boolean;
  pipeline_run_id?: string | null;
  pipeline_step?: string | null;
  created_at: string; started_at: string | null; finished_at: string | null;
  exec_ms: number | null;
  error: string | null;
  log: { t: number; level: string; msg: string }[];
  result: { outputs?: Record<string, string>; report?: Record<string, unknown> };
}

export interface ToolParam {
  name: string; type: string; label: string; description: string;
  default: unknown; required: boolean; options: unknown[] | null;
  min: number | null; max: number | null; advanced: boolean; requires_bands: string[] | null;
}
export interface ToolSpec {
  id: string; category: string; name: string; description: string;
  params: ToolParam[]; outputs: { name: string; kind: string; label: string }[];
  edu: { what?: string; why?: string; inputs?: string; formula?: string; interpretation?: string; limitations?: string; references?: string[] };
  version: string; heavy: boolean;
}

// Xaritadagi qatlam (Layers panel)
export interface MapLayer {
  id: string;                    // lokal id
  name: string;
  kind: "raster" | "vector" | "scene-footprints" | "aoi" | "boundary";
  datasetId?: string;            // backend dataset bo'lsa
  geojson?: FeatureCollection | Feature;   // lokal vektor (import qilingan KML/GeoJSON va h.k.)
  visible: boolean;
  opacity: number;               // 0..1
  style?: LayerStyle;
  bounds?: [number, number, number, number] | null;
  meta?: Record<string, unknown>;
}

export type MapMode = "2d" | "globe";
export type MapTool = "pan" | "identify" | "measure-distance" | "measure-area" | "draw-polygon" | "draw-rectangle" | "draw-circle" | "draw-freehand";
