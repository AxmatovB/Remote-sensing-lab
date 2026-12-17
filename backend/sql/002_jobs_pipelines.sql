-- Remote Sensing Lab: backend kengaytmalari (idempotent; 001_init.sql dan keyin bajariladi)
-- Modul: Database & Backend.

-- Job navbati uchun qo'shimcha ustunlar.
-- status qiymatlari: waiting (pipeline'da oldingi qadamni kutmoqda), queued, running, done, failed, cancelled
ALTER TABLE job ADD COLUMN IF NOT EXISTS heavy boolean NOT NULL DEFAULT false;
ALTER TABLE job ADD COLUMN IF NOT EXISTS cancel_requested_at timestamptz;
ALTER TABLE job ADD COLUMN IF NOT EXISTS heartbeat_at timestamptz;      -- worker jarayoni oxirgi marta yozgan vaqt
ALTER TABLE job ADD COLUMN IF NOT EXISTS cached_from uuid;               -- pipeline ichida keshdan olingan natija manbasi
CREATE INDEX IF NOT EXISTS job_queue_idx ON job (created_at) WHERE status = 'queued';
CREATE INDEX IF NOT EXISTS job_run_idx ON job (pipeline_run_id) WHERE pipeline_run_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS job_project_idx ON job (project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS dataset_job_idx ON dataset (job_id);

-- Pipeline ishga tushirilishi: qaysi tugun qaysi job bilan bajarilyapti
CREATE TABLE IF NOT EXISTS pipeline_run (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    pipeline_id  uuid REFERENCES pipeline(id) ON DELETE SET NULL,
    project_id   uuid REFERENCES project(id) ON DELETE SET NULL,
    graph        jsonb NOT NULL,
    node_jobs    jsonb NOT NULL DEFAULT '{}'::jsonb,   -- {node_id: job_id}
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- Worker supervisor heartbeat (health endpoint va "o'lik" worker'larni aniqlash uchun)
CREATE TABLE IF NOT EXISTS worker_heartbeat (
    id          text PRIMARY KEY,                   -- supervisor id (host:pid:random)
    host        text NOT NULL,
    pid         integer NOT NULL,
    started_at  timestamptz NOT NULL DEFAULT now(),
    last_seen   timestamptz NOT NULL DEFAULT now(),
    info        jsonb NOT NULL DEFAULT '{}'::jsonb  -- {workers, heavy_workers, running: [...]}
);

-- Ma'muriy chegaralar: litsenziya, manba URL va soddalashtirilgan geometriya
ALTER TABLE admin_boundary ADD COLUMN IF NOT EXISTS license text;
ALTER TABLE admin_boundary ADD COLUMN IF NOT EXISTS source_url text;
ALTER TABLE admin_boundary ADD COLUMN IF NOT EXISTS name_en text;
ALTER TABLE admin_boundary ADD COLUMN IF NOT EXISTS loaded_at timestamptz NOT NULL DEFAULT now();
CREATE INDEX IF NOT EXISTS admin_boundary_name_idx ON admin_boundary (lower(name));
CREATE INDEX IF NOT EXISTS admin_boundary_parent_idx ON admin_boundary (parent_id);
