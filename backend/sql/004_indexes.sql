-- Eslatma: bu faylda foiz belgisi ishlatmang (psycopg uni parametr deb o'qiydi).
-- Remote Sensing Lab: ro'yxat so'rovlari uchun indekslar (M5). Idempotent; init_db() har ishga tushishda bajaradi.
-- Tekshiruv: 60 000 job + 60 000 dataset qatorida EXPLAIN ANALYZE (docs/API_CONTRACT.md, backend/README.md).
--
-- GET /jobs (filtrsiz)            ORDER BY created_at DESC LIMIT n   -> job_created_idx (Seq Scan + Sort o'rniga)
-- GET /jobs?status=running         status = ANY(..) ORDER BY created_at -> job_status_idx (001) yetarli
-- POST /jobs dublikat tekshiruvi   cache_key + status IN (queued, running) -> job_inflight_idx
-- GET /datasets (filtrsiz / kind / project_id) ORDER BY created_at DESC  -> dataset_created_idx va kompozitlar
-- GET /datasets?q=...              name ILIKE (qism-satr) -> pg_trgm GIN (kengaytma bo'lsa)

CREATE INDEX IF NOT EXISTS job_created_idx ON job (created_at DESC);
CREATE INDEX IF NOT EXISTS job_inflight_idx ON job (cache_key, created_at) WHERE status IN ('queued', 'running');

CREATE INDEX IF NOT EXISTS dataset_created_idx ON dataset (created_at DESC);
CREATE INDEX IF NOT EXISTS dataset_project_created_idx ON dataset (project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS dataset_kind_created_idx ON dataset (kind, created_at DESC);

CREATE INDEX IF NOT EXISTS project_updated_idx ON project (updated_at DESC);
CREATE INDEX IF NOT EXISTS pipeline_project_updated_idx ON pipeline (project_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS pipeline_run_created_idx ON pipeline_run (created_at DESC);
CREATE INDEX IF NOT EXISTS training_set_updated_idx ON training_set (updated_at DESC);

-- Nom bo'yicha qism-satr qidiruvi (ILIKE, qism-satr) uchun trigram indeks. pg_trgm "trusted" kengaytma
-- (PostgreSQL 13+): baza egasi yarata oladi. Huquq yetmasa — indekssiz ishlaydi (faqat sekinroq), xato emas.
DO $$
BEGIN
    BEGIN
        CREATE EXTENSION IF NOT EXISTS pg_trgm;
    EXCEPTION WHEN insufficient_privilege OR feature_not_supported OR undefined_file THEN
        RAISE NOTICE USING MESSAGE = 'pg_trgm kengaytmasi yaratilmadi, nom qidiruvi indekssiz ishlaydi: ' || SQLERRM;
    END;
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm') THEN
        EXECUTE 'CREATE INDEX IF NOT EXISTS dataset_name_trgm_idx ON dataset USING gin (name gin_trgm_ops)';
        EXECUTE 'CREATE INDEX IF NOT EXISTS project_name_trgm_idx ON project USING gin (name gin_trgm_ops)';
        EXECUTE 'CREATE INDEX IF NOT EXISTS pipeline_name_trgm_idx ON pipeline USING gin (name gin_trgm_ops)';
    END IF;
END
$$;
