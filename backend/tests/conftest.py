"""Backend API testlari uchun umumiy sozlama.

Testlar alohida bazada ishlaydi (standart: `rslab_test_backend`, lokal PostgreSQL /tmp:5433).
O'zgartirish: RSLAB_TEST_DATABASE_URL va RSLAB_TEST_ADMIN_URL (CREATE DATABASE uchun).
Storage — vaqtinchalik papka. Asosiy `rslab` bazasiga tegilmaydi.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
TEST_DB = os.environ.get("RSLAB_TEST_DB_NAME", "rslab_test_backend")
TEST_URL = os.environ.get("RSLAB_TEST_DATABASE_URL", f"postgresql+psycopg://postgres@/{TEST_DB}?host=/tmp&port=5433")
ADMIN_URL = os.environ.get("RSLAB_TEST_ADMIN_URL", "postgresql+psycopg://postgres@/postgres?host=/tmp&port=5433")
FIXTURES = Path(os.environ.get("RSLAB_FIXTURES", "/data/fixtures"))
S2_2025 = FIXTURES / "S2C_42TWL_20250831_0_L2A_tashkent.tif"
S2_2020 = FIXTURES / "S2B_42TWL_20200822_0_L2A_tashkent.tif"

_STORAGE = tempfile.mkdtemp(prefix="rslab_test_storage_")
os.environ["RSLAB_DATABASE_URL"] = TEST_URL
os.environ["RSLAB_STORAGE_DIR"] = _STORAGE
os.environ["RSLAB_EXTRA_TOOL_MODULES"] = "tests.unit.test_api_plugin_tools"
os.environ.setdefault("RSLAB_AUTOLOAD_BOUNDARIES", "false")  # chegaralar to'plami alohida testda yuklanadi
os.environ["RSLAB_INLINE_WORKER"] = "false"
os.environ.setdefault("RSLAB_WORKERS", "2")
os.environ.setdefault("RSLAB_HEAVY_WORKERS", "1")
os.environ["RSLAB_JOB_TIMEOUT_S"] = "20"
os.environ["RSLAB_CANCEL_GRACE_S"] = "3"
os.environ["RSLAB_HEARTBEAT_S"] = "1"
os.environ["RSLAB_WORKER_POLL_S"] = "0.2"
os.environ["RSLAB_MAX_UPLOAD_MB"] = "64"
os.environ["RSLAB_CLEANUP_INTERVAL_MIN"] = "0"     # davriy tozalash testlarda o'chiq (test_m5 uni bevosita chaqiradi)


def _ensure_db() -> None:
    from sqlalchemy import create_engine, text
    eng = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        if not c.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": TEST_DB}).first():
            c.execute(text(f'CREATE DATABASE "{TEST_DB}"'))
    eng.dispose()


@pytest.fixture(scope="session")
def db():
    try:
        _ensure_db()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"Test PostgreSQL bazasiga ulanib bo'lmadi: {e}")
    from app.db import init_db, q
    init_db()
    q("""TRUNCATE job, dataset, pipeline_run, pipeline, project, worker_heartbeat, admin_boundary, scene CASCADE""")
    yield
    from app.db import dispose
    dispose()


@pytest.fixture(scope="session")
def worker(db):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND)
    log = open(Path(_STORAGE) / "worker.log", "w")
    p = subprocess.Popen([sys.executable, "-m", "app.jobs.worker"], cwd=str(BACKEND), env=env,
                         stdout=log, stderr=subprocess.STDOUT)
    from app.db import q
    t0 = time.time()
    while time.time() - t0 < 60:
        if q("SELECT count(*) FROM worker_heartbeat WHERE last_seen > now() - interval '10 seconds'").scalar():
            break
        if p.poll() is not None:
            raise RuntimeError("Worker ishga tushmadi:\n" + (Path(_STORAGE) / "worker.log").read_text())
        time.sleep(0.3)
    time.sleep(2)   # spawn qilingan worker jarayonlari import qilib bo'lsin
    yield p
    p.terminate()
    try:
        p.wait(20)
    except subprocess.TimeoutExpired:
        p.kill()
    log.close()


@pytest.fixture(scope="session")
def client(db):
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as c:
        yield c


def wait_job(client, job_id: str, timeout: float = 90, statuses=("done", "failed", "cancelled")) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["status"] in statuses:
            return j
        time.sleep(0.3)
    raise AssertionError(f"Vazifa {job_id} {timeout}s ichida tugamadi: {j}")


@pytest.fixture(scope="session")
def s2_dataset(client):
    """Real Sentinel-2 L2A fiksturasi /api/datasets/upload orqali yuklanadi."""
    if not S2_2025.exists():
        pytest.skip("Real Sentinel-2 fikstura fayli topilmadi")
    with S2_2025.open("rb") as f:
        r = client.post("/api/datasets/upload", files={"file": (S2_2025.name, f, "image/tiff")},
                        data={"name": "S2C 2025-08-31 Toshkent"})
    assert r.status_code == 200, r.text
    return r.json()
