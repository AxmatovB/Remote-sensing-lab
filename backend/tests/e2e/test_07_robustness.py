"""7. Mustahkamlik: parallel vazifalar, bekor qilish, kesh, noto'g'ri parametrlar, fayl yuklash va yo'l xavfsizligi,
katta AOI, chegaralar, bloklangan manbalar."""
from __future__ import annotations

import time

import os

import numpy as np
import pytest

from .conftest import PARK_PT, is_uzbek


def test_concurrent_jobs_respect_worker_limits(api, ds2025):
    lim = api.get("/health").json()["limits"]
    workers, heavy_workers = lim["workers"], lim["heavy_workers"]
    seed = int(time.time()) % 100000
    jobs = []
    for i in range(3):
        jobs.append(api.submit("classify.kmeans", {"raster": ds2025["id"]},
                               {"n_clusters": 4, "sample": 200000, "seed": seed + i, "bands": ["red", "nir", "swir16"]}))
        jobs.append(api.submit("enhance.gaussian", {"input": ds2025["id"]}, {"sigma": 1.0 + (seed % 97) / 100 + i}))
    ids = [j["id"] for j in jobs]
    max_run = max_heavy = 0
    t0 = time.time()
    while True:
        # bitta so'rov — atomar holat (navbatma-navbat GET qilinsa, tugagan/boshlangan vazifalar ustma-ust ko'rinadi)
        running = [x for x in api.get("/jobs", params={"status": "running", "limit": 200}).json()["items"]
                   if x["id"] in ids]
        max_run = max(max_run, len(running))
        max_heavy = max(max_heavy, sum(1 for x in running if x["heavy"]))
        states = [api.get(f"/jobs/{i}").json() for i in ids]
        if all(s["status"] in ("done", "failed", "cancelled") for s in states):
            break
        assert time.time() - t0 < 600
        time.sleep(0.15)
    # started_at/finished_at oraliqlari bo'yicha maksimal ustma-ustlik (server vaqti)
    from datetime import datetime
    ev = []
    for s in states:
        a, b = datetime.fromisoformat(s["started_at"]), datetime.fromisoformat(s["finished_at"])
        ev += [(a, 1, s["heavy"]), (b, -1, s["heavy"])]
    cur = cur_h = ov = ov_h = 0
    for _, d, h in sorted(ev, key=lambda e: (e[0], e[1])):
        cur += d
        cur_h += d if h else 0
        ov, ov_h = max(ov, cur), max(ov_h, cur_h)
    print(f"parallel: snapshot max_run={max_run}, interval overlap={ov} (workers={workers}); "
          f"heavy snapshot={max_heavy}, overlap={ov_h} (heavy={heavy_workers})")
    assert all(s["status"] == "done" for s in states), [(s["tool_id"], s["status"], s["error"]) for s in states]
    assert max_run <= workers, f"bir vaqtda {max_run} ta vazifa (RSLAB_WORKERS={workers})"
    assert ov <= workers, f"started_at/finished_at bo'yicha {ov} ta vazifa ustma-ust (RSLAB_WORKERS={workers})"
    assert max_heavy <= heavy_workers and ov_h <= heavy_workers
    assert ov >= 2, "parallel bajarilish kuzatilmadi"


def test_cancel_running_heavy_job(api, ds2025):
    j = api.submit("classify.kmeans", {"raster": ds2025["id"]},
                   {"n_clusters": 15, "sample": 500000, "max_iter": 1000, "seed": int(time.time()) % 99991,
                    "standardize": True})
    t0 = time.time()
    while api.get(f"/jobs/{j['id']}").json()["status"] in ("queued", "waiting"):
        assert time.time() - t0 < 120
        time.sleep(0.1)
    time.sleep(0.5)
    st = api.get(f"/jobs/{j['id']}").json()
    if st["status"] == "done":
        pytest.skip("Vazifa bekor qilishdan oldin tugadi (juda tez)")
    r = api.post(f"/jobs/{j['id']}/cancel")
    assert r.status_code == 200, r.text
    t1 = time.time()
    end = api.wait(j, timeout=60)
    assert end["status"] == "cancelled", end
    assert time.time() - t1 < 30
    # qayta bekor qilish — 409 (yoki idempotent 200), hech qachon 500 emas
    assert api.post(f"/jobs/{j['id']}/cancel").status_code in (200, 409)
    # worker'lar tiklangan: yangi vazifa bajariladi
    ok = api.run("enhance.gamma", {"input": ds2025["id"]}, {"gamma": 1.0 + (time.time() % 1)})
    assert ok["status"] == "done"
    h = api.get("/health").json()
    assert h["worker"]["ok"]


def test_identical_resubmit_is_cached(api, chain):
    j0 = chain["ndvi"]
    j1 = api.submit("indices.ndvi", j0["inputs"], {"lon": PARK_PT[0], "lat": PARK_PT[1]})
    assert j1["cached"] is True and j1["status"] == "done"
    assert j1["result"]["outputs"] == j0["result"]["outputs"]


@pytest.mark.parametrize("tool,inputs_key,params", [
    ("classify.kmeans", "raster", {"n_clusters": 999}),
    ("classify.kmeans", "raster", {"n_clusters": "abc"}),
    ("raster.composite", "input", {"preset": "yoq"}),
    ("classify.kmeans", "raster", {"bands": ["foo"]}),
    ("enhance.median", "input", {"size": 2}),
])
def test_bad_params_422_uzbek(api, ds2025, tool, inputs_key, params):
    r = api.post("/jobs", json={"tool_id": tool, "inputs": {inputs_key: ds2025["id"]}, "params": params})
    assert r.status_code == 422, r.text
    assert is_uzbek(r.json()["detail"]), r.json()


def test_bad_requests_422_uzbek(api, chain):
    r = api.post("/jobs", json={"inputs": {}})
    assert r.status_code == 422 and is_uzbek(r.json()["detail"])
    r = api.post("/jobs", json={"tool_id": "classify.kmeans", "inputs": {"raster": "../../etc/passwd"}})
    assert r.status_code == 422 and is_uzbek(r.json()["detail"])
    nd = chain["ndvi"]["result"]["outputs"]["ndvi"]
    r = api.post("/jobs", json={"tool_id": "indices.ndwi", "inputs": {"input": nd}})
    assert r.status_code == 422 and "green" in r.json()["detail"] and is_uzbek(r.json()["detail"])
    r = api.post("/jobs", json={"tool_id": "yoq.tool", "inputs": {}})
    assert r.status_code == 404 and is_uzbek(r.json()["detail"])
    r = api.get("/jobs", params={"limit": 100000})
    assert r.status_code == 422 and is_uzbek(r.json()["detail"])
    r = api.get("/jobs/not-a-uuid")
    assert r.status_code == 404


def test_upload_non_georeferenced_tiff_rejected(api, tmp_path):
    import rasterio
    p = tmp_path / "nogeo.tif"
    with rasterio.open(p, "w", driver="GTiff", width=32, height=32, count=1, dtype="uint8") as ds:
        ds.write(np.arange(32 * 32, dtype="uint8").reshape(1, 32, 32))
    with p.open("rb") as f:
        r = api.post("/datasets/upload", files={"file": ("nogeo.tif", f, "image/tiff")})
    assert r.status_code == 422 and "CRS" in r.json()["detail"] and is_uzbek(r.json()["detail"])
    r = api.post("/datasets/upload", files={"file": ("garbage.tif", b"not a tiff at all", "image/tiff")})
    assert r.status_code == 422 and is_uzbek(r.json()["detail"])
    r = api.post("/datasets/upload", files={"file": ("virus.exe", b"MZ....", "application/octet-stream")})
    assert r.status_code == 415 and is_uzbek(r.json()["detail"])
    r = api.post("/datasets/upload", files={"file": ("empty.geojson", b"", "application/geo+json")})
    assert r.status_code == 422


def test_upload_filename_traversal_is_sanitized(api, aoi, tmp_path):
    import json
    import os
    marker = f"rslab_e2e_evil_{int(time.time())}"
    fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"n": 1}, "geometry": aoi}]}
    r = api.post("/datasets/upload",
                 files={"file": (f"../../../../tmp/{marker}.geojson", json.dumps(fc).encode(), "application/geo+json")})
    assert r.status_code == 200, r.text
    d = r.json()
    assert "/" not in d["name"] and ".." not in d["name"]
    assert not os.path.exists(f"/tmp/{marker}.geojson")
    api.delete(f"/datasets/{d['id']}")


@pytest.mark.parametrize("path", [
    "/datasets/..%2F..%2F..%2Fetc%2Fpasswd/download",
    "/datasets/%2E%2E/%2E%2E/etc/passwd/download",
    "/datasets/../../../etc/passwd",
    "/datasets/00000000-0000-0000-0000-000000000000/download",
])
def test_download_path_traversal_rejected(api, path):
    r = api.get(path, params={"format": "tif"})
    assert r.status_code in (404, 422), (r.status_code, r.text[:200])
    assert b"root:" not in r.content


def test_download_bad_format_rejected(api, chain):
    nid = chain["ndvi"]["result"]["outputs"]["ndvi"]
    r = api.get(f"/datasets/{nid}/download", params={"format": "../../etc/passwd"})
    assert r.status_code == 422


def test_aoi_too_large_rejected_for_processing(api):
    big = {"type": "Polygon", "coordinates": [[[68.0, 40.0], [70.0, 40.0], [70.0, 42.0], [68.0, 42.0], [68.0, 40.0]]]}
    info = api.post("/aoi/describe", json={"geometry": big}).json()
    assert info["processable"] is False and info["area_km2"] > info["max_aoi_km2"] and is_uzbek(info["message"])
    r = api.post("/jobs", json={"tool_id": "data.acquire",
                                "inputs": {"scene": "S2C_42TWL_20250831_0_L2A", "aoi": big}})
    assert r.status_code == 422, r.text
    assert is_uzbek(r.json()["detail"])
    bad = {"type": "Polygon", "coordinates": [[[69.2, 41.28], [69.3, 41.35], [69.3, 41.28], [69.2, 41.35], [69.2, 41.28]]]}
    r = api.post("/aoi/describe", json={"geometry": bad})
    assert r.status_code in (200, 422)
    if r.status_code == 200:
        assert r.json()["fixed"] is True or r.json()["valid"] is False
    r = api.post("/aoi/describe", json={"geometry": {"type": "Point", "coordinates": [69.2, 41.3]}})
    assert r.status_code == 422 and is_uzbek(r.json()["detail"])


def test_boundaries_not_loaded_honest(api):
    loaded = api.get("/health").json().get("boundaries", {}).get("loaded")
    r = api.get("/boundaries", params={"country": "UZB", "level": 1})
    if loaded:
        assert r.status_code == 200 and all(b["source"] for b in r.json())
        return
    assert r.status_code == 503, r.text
    msg = r.json()["detail"]
    assert is_uzbek(msg) and "load_boundaries" in msg
    assert api.get("/boundaries/search", params={"q": "Toshkent"}).status_code == 503
    assert api.get("/boundaries/UZB-ADM1-1").status_code == 503


@pytest.mark.live
@pytest.mark.skipif(os.environ.get("RSLAB_E2E_LANDSAT", "0") != "1",
                    reason="RSLAB_E2E_LANDSAT=1 bo'lganda ishlaydi (Planetary Computer bu muhitda proksi tomonidan bloklangan)")
def test_planetary_computer_blocked_is_clear(api, aoi):
    r = api.post("/catalog/search", json={"collection": "landsat-c2-l2", "aoi": aoi, "start": "2025-08-01",
                                          "end": "2025-08-31", "max_cloud": 20, "limit": 5})
    assert r.status_code in (200, 502), (r.status_code, r.text[:300])
    body = r.json()
    if r.status_code == 502:
        assert is_uzbek(body["detail"]), body
    else:
        assert body["scenes"] or body["notes"]
        for s in body["scenes"]:
            assert s["real"] is True and s["platform"] in ("landsat-8", "landsat-9")


def test_catalog_search_bad_input(api, aoi):
    r = api.post("/catalog/search", json={"collection": "sentinel-2-l2a", "aoi": aoi, "start": "2025-09-01",
                                          "end": "2025-08-01"})
    assert r.status_code == 422 and is_uzbek(r.json()["detail"])
    r = api.post("/catalog/search", json={"collection": "yoq", "aoi": aoi, "start": "2025-08-01", "end": "2025-08-02"})
    assert r.status_code in (422, 404) and is_uzbek(r.json()["detail"])
    r = api.post("/catalog/search", json={"collection": "sentinel-2-l2a", "aoi": aoi, "start": "2025-08-01",
                                          "end": "2025-08-31", "max_cloud": 150})
    assert r.status_code == 422


def test_scene_not_found(api):
    r = api.get("/scenes/S2X_99ZZZ_20250101_0_L2A")
    assert r.status_code in (404, 422) and is_uzbek(r.json()["detail"])
