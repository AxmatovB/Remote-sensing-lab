"""M5: vazifa ishlayotganda uning loyihasi o'chirilsa natija FK xatosisiz saqlanadi (runner.py)."""
from __future__ import annotations

import time

from tests.conftest import wait_job


def _wait_running(client, jid: str, timeout: float = 30) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if client.get(f"/api/jobs/{jid}").json()["status"] == "running":
            return
        time.sleep(0.1)
    raise AssertionError("vazifa running holatiga o'tmadi")


def test_project_deleted_keep_data_while_job_running_saves_result(client, worker, s2_dataset):
    pid = client.post("/api/projects", json={"name": "m5 runner FK"}).json()["id"]
    r = client.post("/api/jobs", json={"tool_id": "test.ndvi_slow", "project_id": pid,
                                       "inputs": {"input": s2_dataset["id"]},
                                       "params": {"seconds": 2.5, "nonce": f"fk-{time.time()}"}})
    assert r.status_code == 200, r.text
    jid = r.json()["id"]
    _wait_running(client, jid)
    d = client.delete(f"/api/projects/{pid}", params={"keep_data": "true"})
    assert d.status_code == 204
    j = wait_job(client, jid, timeout=60)
    assert j["status"] == "done", j["error"]
    assert j["project_id"] is None
    out = j["result"]["outputs"]["ndvi"]
    ds = client.get(f"/api/datasets/{out}").json()
    assert ds["project_id"] is None          # loyiha yo'q — dataset loyihasiz saqlandi (FK xatosi emas)


def test_project_deleted_default_while_job_running_no_fk_error(client, worker, s2_dataset):
    """Standart o'chirish: ishlayotgan vazifa bekor qilish so'rovini oladi va loyihadan ajratiladi.
    U `cancelled` yoki (bekor qilish tekshiruvidan oldin tugasa) `done` bo'ladi — lekin hech qachon FK xatosi bilan
    `failed` emas."""
    pid = client.post("/api/projects", json={"name": "m5 runner FK 2"}).json()["id"]
    r = client.post("/api/jobs", json={"tool_id": "test.ndvi_slow", "project_id": pid,
                                       "inputs": {"input": s2_dataset["id"]},
                                       "params": {"seconds": 1.5, "nonce": f"fk2-{time.time()}"}})
    jid = r.json()["id"]
    _wait_running(client, jid)
    assert client.delete(f"/api/projects/{pid}").status_code == 204
    j = wait_job(client, jid, timeout=60)
    assert j["status"] in ("cancelled", "done"), j
    assert "foreign key" not in (j["error"] or "").lower()
