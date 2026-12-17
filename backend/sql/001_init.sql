-- Remote Sensing Lab: PostGIS sxemasi
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Foydalanuvchi tanlagan hudud (Area of Interest)
CREATE TABLE IF NOT EXISTS aoi (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    geom        geometry(Polygon, 4326) NOT NULL,
    area_km2    double precision GENERATED ALWAYS AS (ST_Area(geom::geography) / 1e6) STORED,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS aoi_geom_idx ON aoi USING gist (geom);

-- Real STAC sahnalari keshi
CREATE TABLE IF NOT EXISTS scene (
    id                text PRIMARY KEY,            -- STAC item id
    collection        text NOT NULL,               -- sentinel-2-l2a, landsat-c2-l2
    provider          text NOT NULL,               -- earth-search, s3-sentinel-cogs, planetary-computer
    platform          text,                        -- sentinel-2a, landsat-9 ...
    sensor            text,                        -- msi, oli, tirs
    datetime          timestamptz NOT NULL,
    cloud_cover       double precision,
    epsg              integer,
    processing_level  text,                        -- L2A, L2SP
    footprint         geometry(MultiPolygon, 4326),
    assets            jsonb NOT NULL,
    properties        jsonb NOT NULL,
    stac_self_href    text,
    fetched_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS scene_footprint_idx ON scene USING gist (footprint);
CREATE INDEX IF NOT EXISTS scene_dt_idx ON scene (collection, datetime);

-- Loyiha (QGIS .qgz kabi): xarita holati, qatlamlar, AOI
CREATE TABLE IF NOT EXISTS project (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    state       jsonb NOT NULL DEFAULT '{}'::jsonb,   -- {view, layers[], aoi, settings}
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- Dataset: har qanday raster yoki vektor (sahnadan kesilgan, natija, yuklangan fayl)
CREATE TABLE IF NOT EXISTS dataset (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid REFERENCES project(id) ON DELETE SET NULL,
    name         text NOT NULL,
    kind         text NOT NULL,                     -- raster | vector
    format       text NOT NULL,                     -- GTiff (COG) | GeoJSON
    path         text NOT NULL,                     -- storage ichidagi nisbiy yo'l
    crs          text,
    bands        jsonb NOT NULL DEFAULT '[]'::jsonb, -- [{name, common, description, unit, scale}]
    width        integer,
    height       integer,
    pixel_size   double precision,
    bounds       geometry(Polygon, 4326),
    stats        jsonb NOT NULL DEFAULT '{}'::jsonb,
    style        jsonb NOT NULL DEFAULT '{}'::jsonb,  -- {type: rgb|singleband|classes, bands, min, max, cmap, classes}
    provenance   jsonb NOT NULL DEFAULT '{}'::jsonb,  -- {real: bool, demo: bool, scene_ids, provider, tool_id, params, parent_ids}
    job_id       uuid,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS dataset_bounds_idx ON dataset USING gist (bounds);
CREATE INDEX IF NOT EXISTS dataset_project_idx ON dataset (project_id);

-- Qayta ishlash amaliyoti (job). Navbat shu jadvalning o'zida: worker'lar
-- SELECT ... FOR UPDATE SKIP LOCKED bilan 'queued' vazifani oladi.
CREATE TABLE IF NOT EXISTS job (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id        uuid REFERENCES project(id) ON DELETE SET NULL,
    tool_id           text NOT NULL,                -- masalan: indices.ndvi, raster.clip
    status            text NOT NULL DEFAULT 'queued', -- queued, running, done, failed, cancelled
    params            jsonb NOT NULL DEFAULT '{}'::jsonb,
    inputs            jsonb NOT NULL DEFAULT '{}'::jsonb, -- {param_name: dataset_id | scene_id}
    cache_key         text,                         -- sha256(tool_id, inputs, params, tool version)
    progress          real NOT NULL DEFAULT 0,      -- 0..100
    message           text,
    pipeline_run_id   uuid,
    pipeline_step     text,
    cancel_requested  boolean NOT NULL DEFAULT false,
    worker            text,
    created_at        timestamptz NOT NULL DEFAULT now(),
    started_at        timestamptz,
    finished_at       timestamptz,
    exec_ms           integer,
    error             text,
    log               jsonb NOT NULL DEFAULT '[]'::jsonb,
    result            jsonb NOT NULL DEFAULT '{}'::jsonb  -- {outputs: {name: dataset_id}, report: {...}}
);
CREATE INDEX IF NOT EXISTS job_status_idx ON job (status, created_at);
CREATE INDEX IF NOT EXISTS job_cache_idx ON job (cache_key) WHERE status = 'done';

-- Saqlangan ish oqimlari (pipeline)
CREATE TABLE IF NOT EXISTS pipeline (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id  uuid REFERENCES project(id) ON DELETE CASCADE,
    name        text NOT NULL,
    graph       jsonb NOT NULL,                     -- {nodes:[{id, tool_id, params, inputs}], edges:[...]}
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- Ma'muriy chegaralar (geoBoundaries / Natural Earth — real manbalar)
CREATE TABLE IF NOT EXISTS admin_boundary (
    id          text PRIMARY KEY,                   -- manba id (shapeID)
    country     text NOT NULL,                      -- ISO3
    level       integer NOT NULL,                   -- 0 davlat, 1 viloyat, 2 tuman/shahar
    name        text NOT NULL,
    parent_id   text,
    source      text NOT NULL,                      -- geoBoundaries gbOpen v6 ... + litsenziya
    geom        geometry(MultiPolygon, 4326) NOT NULL
);
CREATE INDEX IF NOT EXISTS admin_boundary_geom_idx ON admin_boundary USING gist (geom);
CREATE INDEX IF NOT EXISTS admin_boundary_lvl_idx ON admin_boundary (country, level);

-- Supervised classification uchun o'quv namunalari
CREATE TABLE IF NOT EXISTS training_sample (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    aoi_id      uuid REFERENCES aoi(id) ON DELETE CASCADE,
    class_code  integer NOT NULL,
    class_name  text NOT NULL,
    geom        geometry(Geometry, 4326) NOT NULL,
    source      text NOT NULL DEFAULT 'user',      -- user | reference:<name>
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS training_sample_geom_idx ON training_sample USING gist (geom);
