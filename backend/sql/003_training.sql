-- Remote Sensing Lab: foydalanuvchi chizadigan o'quv namunalari (supervised classification uchun).
-- Idempotent; 001_init.sql va 002_jobs_pipelines.sql dan keyin bajariladi. Egasi: M4 Training Samples.
--
-- training_set — nomlangan namunalar to'plami va uning sinflar ro'yxati
--   classes: [{"code": 1..255, "name": "Suv", "color": "#2b6cb0"}, ...]
--   export_dataset_id / exported_at — oxirgi eksport qilingan vektor dataset (o'zgarmagan to'plam
--   qayta eksport qilinsa yangi dataset yaratilmaydi, job keshi ham shu tufayli ishlaydi).
CREATE TABLE IF NOT EXISTS training_set (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id         uuid REFERENCES project(id) ON DELETE SET NULL,
    name               text NOT NULL,
    classes            jsonb NOT NULL DEFAULT '[]'::jsonb,
    export_dataset_id  uuid,
    exported_at        timestamptz,
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS training_set_project_idx ON training_set (project_id, created_at DESC);

-- Mavjud training_sample jadvali (001_init.sql) saqlanadi; namuna endi to'plamga bog'lanadi.
ALTER TABLE training_sample ADD COLUMN IF NOT EXISTS set_id uuid REFERENCES training_set(id) ON DELETE CASCADE;
CREATE INDEX IF NOT EXISTS training_sample_set_idx ON training_sample (set_id, class_code);
