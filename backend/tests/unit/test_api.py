"""Backend API testlari: health, AOI, tools, datasets (upload/tile/identify/download), jobs, kesh, bekor qilish,
pipeline, boundaries. Real Sentinel-2 L2A fiksturasi ishlatiladi; worker alohida jarayonda ishlaydi."""
from __future__ import annotations

import io
import json
import time
import uuid

import numpy as np
import pytest
import rasterio
from PIL import Image
from pyproj import Geod
from shapely.geometry import shape

from tests.conftest import S2_2020, wait_job

TASHKENT_AOI = {"type": "Polygon", "coordinates": [[[69.20, 41.28], [69.30, 41.28], [69.30, 41.35],
                                                     [69.20, 41.35], [69.20, 41.28]]]}


# ------------------------------------------------------------------ system
def test_health(client, worker):
    r = client.get("/api/health")
    assert r.status_code == 200
    h = r.json()
    assert h["db"]["ok"] and h["db"]["postgis"]
    assert h["storage"]["ok"]
    assert h["worker"]["ok"], h["worker"]
    assert "app.tools.base" not in h["tools"]["unavailable"]
    assert "tests.unit.test_api_plugin_tools" in h["tools"]["available"]


def test_aoi_describe_matches_geod(client):
    r = client.post("/api/aoi/describe", json={"geometry": TASHKENT_AOI})
    assert r.status_code == 200, r.text
    info = r.json()
    area, perim = Geod(ellps="WGS84").geometry_area_perimeter(shape(TASHKENT_AOI))
    assert info["area_km2"] == pytest.approx(abs(area) / 1e6, rel=1e-9)
    assert info["perimeter_km"] == pytest.approx(perim / 1000, rel=1e-9)
    assert 60 < info["area_km2"] < 70          # ~8.4 km x 7.8 km
    assert info["utm_crs"] == "EPSG:32642"
    assert info["bbox"] == pytest.approx([69.2, 41.28, 69.3, 41.35])
    assert info["processable"] is True


def test_aoi_describe_feature_invalid_and_too_big(client):
    bowtie = {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [
        [[69.2, 41.28], [69.3, 41.35], [69.3, 41.28], [69.2, 41.35], [69.2, 41.28]]]}}
    r = client.post("/api/aoi/describe", json={"geometry": bowtie})
    assert r.status_code == 200
    assert r.json()["fixed"] is True and r.json()["area_km2"] > 0
    big = {"type": "Polygon", "coordinates": [[[60, 38], [70, 38], [70, 44], [60, 44], [60, 38]]]}
    r = client.post("/api/aoi/describe", json={"geometry": big})
    assert r.status_code == 200
    assert r.json()["processable"] is False and "km²" in r.json()["message"]
    r = client.post("/api/aoi/describe", json={"geometry": {"type": "Point", "coordinates": [69, 41]}})
    assert r.status_code == 422 and "poligon" in r.json()["detail"]


def test_tools_list_and_get(client):
    r = client.get("/api/tools")
    assert r.status_code == 200
    ids = {t["id"] for t in r.json()}
    assert "test.ndvi" in ids
    t = client.get("/api/tools/test.ndvi").json()
    assert t["params"][0]["requires_bands"] == ["nir", "red"]
    assert "run" not in t
    assert client.get("/api/tools/yoq.tool").status_code == 404


def test_reference(client):
    assert "ndvi" in client.get("/api/reference/indices").json()
    assert "sentinel-2-l2a" in client.get("/api/reference/composites").json()
    assert client.get("/api/reference/satellites").json()["satellites"]
    assert client.get("/api/catalog/collections").status_code == 200


# ------------------------------------------------------------------ datasets
def test_upload_real_geotiff(client, s2_dataset):
    d = s2_dataset
    assert d["kind"] == "raster" and d["crs"] == "EPSG:32642"
    assert [b["name"] for b in d["bands"]][:4] == ["coastal", "blue", "green", "red"]
    assert d["provenance"]["source"] == "upload" and d["provenance"]["real"] is False
    assert d["width"] == 840 and d["height"] == 781
    lon0, lat0, lon1, lat1 = d["bounds_lonlat"]
    assert 69.19 < lon0 < 69.21 and 41.34 < lat1 < 41.36
    assert d["style"]["type"] == "rgb"
    assert 0 < d["stats"]["nir"]["mean"] < 1
    assert client.get("/api/datasets", params={"kind": "raster"}).json()["total"] >= 1


def test_tile_preview_identify_download(client, s2_dataset):
    did = s2_dataset["id"]
    # z13 tile Toshkent markazida
    r = client.get(f"/api/datasets/{did}/tiles/13/5671/3062.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    im = Image.open(io.BytesIO(r.content))
    assert im.size == (256, 256) and im.mode == "RGBA"
    a = np.array(im)
    assert a[..., 3].max() == 255 and a[..., :3].std() > 5
    # singleband + cmap override
    r = client.get(f"/api/datasets/{did}/tiles/13/5671/3062.png", params={"bands": "nir", "cmap": "viridis",
                                                                          "min": 0, "max": 0.5})
    assert r.status_code == 200
    # chegaradan tashqarida -> 204
    assert client.get(f"/api/datasets/{did}/tiles/13/0/0.png").status_code == 204
    # noto'g'ri kanal -> 422 o'zbekcha
    r = client.get(f"/api/datasets/{did}/tiles/13/5671/3062.png", params={"bands": "thermal"})
    assert r.status_code == 422 and "kanali" in r.json()["detail"]
    # preview
    p = client.get(f"/api/datasets/{did}/preview").json()
    assert len(p["coordinates"]) == 4
    png = client.get(p["url"].removeprefix("http://testserver"))
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
    # identify: fayldan to'g'ridan-to'g'ri o'qilgan qiymat bilan solishtirish
    lon, lat = 69.25, 41.31
    idf = client.get(f"/api/datasets/{did}/identify", params={"lon": lon, "lat": lat}).json()
    with rasterio.open(S2_2020.parent / "S2C_42TWL_20250831_0_L2A_tashkent.tif") as src:
        from rasterio.warp import transform
        xs, ys = transform("EPSG:4326", src.crs, [lon], [lat])
        row, col = src.index(xs[0], ys[0])
        exp = src.read(window=((row, row + 1), (col, col + 1)))[:, 0, 0]
    assert (idf["x"], idf["y"]) == (col, row)
    assert idf["values"]["red"] == pytest.approx(float(exp[3]), abs=1e-6)
    nir, red = float(exp[7]), float(exp[3])
    assert idf["indices"]["ndvi"] == pytest.approx((nir - red) / (nir + red), abs=1e-5)
    assert "ndwi" in idf["indices"] and "ndbi" in idf["indices"]
    assert client.get(f"/api/datasets/{did}/identify", params={"lon": 10, "lat": 10}).status_code == 404
    # download
    r = client.get(f"/api/datasets/{did}/download", params={"format": "tif"})
    assert r.status_code == 200 and len(r.content) > 1_000_000
    with rasterio.MemoryFile(r.content) as mf, mf.open() as ds:
        assert ds.count == 12 and ds.descriptions[7] == "nir"
    r = client.get(f"/api/datasets/{did}/download", params={"format": "png"})
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert client.get(f"/api/datasets/{did}/download", params={"format": "geojson"}).status_code == 422
    assert client.get(f"/api/datasets/{did}/download", params={"format": "exe"}).status_code == 422


def test_patch_dataset(client, s2_dataset):
    did = s2_dataset["id"]
    r = client.patch(f"/api/datasets/{did}", json={"name": "Toshkent 2025",
                                                    "style": {"type": "rgb", "bands": ["nir", "red", "green"]}})
    assert r.status_code == 200 and r.json()["name"] == "Toshkent 2025"
    assert r.json()["style"]["bands"] == ["nir", "red", "green"]
    r = client.patch(f"/api/datasets/{did}", json={"style": {"type": "rgb", "bands": ["x", "y", "z"]}})
    assert r.status_code == 422
    client.patch(f"/api/datasets/{did}", json={"style": s2_dataset["style"]})


def test_upload_vector_and_validation(client):
    fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"name": "AOI"},
                                                      "geometry": TASHKENT_AOI}]}
    r = client.post("/api/datasets/upload",
                    files={"file": ("../../etc/aoi test.geojson", json.dumps(fc).encode(), "application/geo+json")})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["kind"] == "vector" and d["stats"]["features"] == 1
    assert d["name"] == "aoi_test"
    g = client.get(f"/api/datasets/{d['id']}/geojson").json()
    assert g["features"][0]["properties"]["name"] == "AOI"
    kml = """<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>
      <Placemark><name>Nuqta</name><Point><coordinates>69.25,41.31,0</coordinates></Point></Placemark>
      </Document></kml>"""
    r = client.post("/api/datasets/upload", files={"file": ("p.kml", kml.encode(), "application/vnd.google-earth.kml+xml")})
    assert r.status_code == 200, r.text
    assert r.json()["bounds_lonlat"][0] == pytest.approx(69.25)
    # noto'g'ri format va bo'sh fayl
    assert client.post("/api/datasets/upload", files={"file": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 415
    assert client.post("/api/datasets/upload", files={"file": ("x.tif", b"not a tiff", "image/tiff")}).status_code == 422
    # CRS yo'q GeoTIFF
    buf = io.BytesIO()
    with rasterio.MemoryFile() as mf:
        with mf.open(driver="GTiff", width=10, height=10, count=1, dtype="uint8") as ds:
            ds.write(np.ones((1, 10, 10), "uint8"))
        buf.write(mf.read())
    r = client.post("/api/datasets/upload", files={"file": ("nocrs.tif", buf.getvalue(), "image/tiff")})
    assert r.status_code == 422 and "CRS" in r.json()["detail"]


def test_dataset_404_and_bad_ids(client):
    assert client.get("/api/datasets/not-a-uuid").status_code == 404
    assert client.get(f"/api/datasets/{uuid.uuid4()}").status_code == 404
    assert client.get("/api/datasets", params={"limit": 100000}).status_code == 422


# ------------------------------------------------------------------ jobs
def test_job_ndvi_end_to_end_and_cache(client, worker, s2_dataset):
    r = client.post("/api/jobs", json={"tool_id": "test.ndvi", "inputs": {"input": s2_dataset["id"]}})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "queued" and j["cached"] is False
    j = wait_job(client, j["id"])
    assert j["status"] == "done", j
    assert j["exec_ms"] is not None and j["started_at"] and j["finished_at"]
    out_id = j["result"]["outputs"]["ndvi"]
    assert j["result"]["report"]["mean"] > 0
    d = client.get(f"/api/datasets/{out_id}").json()
    assert d["job_id"] == j["id"] and d["bands"][0]["name"] == "ndvi"
    assert d["provenance"]["tool_id"] == "test.ndvi" and d["provenance"]["parent_ids"] == [s2_dataset["id"]]
    assert -1 <= d["stats"]["ndvi"]["min"] <= d["stats"]["ndvi"]["max"] <= 1
    # natija tile'i va identify
    t = client.get(f"/api/datasets/{out_id}/tiles/13/5671/3062.png")
    assert t.status_code == 200
    idf = client.get(f"/api/datasets/{out_id}/identify", params={"lon": 69.25, "lat": 41.31}).json()
    src = client.get(f"/api/datasets/{s2_dataset['id']}/identify", params={"lon": 69.25, "lat": 41.31}).json()
    assert idf["values"]["ndvi"] == pytest.approx(src["indices"]["ndvi"], abs=1e-5)
    # kesh: aynan shu so'rov qayta hisoblanmaydi
    r2 = client.post("/api/jobs", json={"tool_id": "test.ndvi", "inputs": {"input": s2_dataset["id"]}}).json()
    assert r2["cached"] is True and r2["id"] == j["id"] and r2["status"] == "done"
    n = client.get("/api/jobs", params={"status": "done,queued,running"}).json()
    assert sum(1 for x in n["items"] if x["tool_id"] == "test.ndvi") == 1
    # natija o'chirilsa kesh ishlatilmaydi
    assert client.delete(f"/api/datasets/{out_id}").status_code == 204
    r3 = client.post("/api/jobs", json={"tool_id": "test.ndvi", "inputs": {"input": s2_dataset["id"]}}).json()
    assert r3["cached"] is False and r3["id"] != j["id"]
    assert wait_job(client, r3["id"])["status"] == "done"


def test_band_validation_rejected_in_uzbek(client, worker):
    # bitta kanalli (nir yo'q) raster
    buf = io.BytesIO()
    from rasterio.transform import from_origin
    with rasterio.MemoryFile() as mf:
        with mf.open(driver="GTiff", width=32, height=32, count=1, dtype="float32", crs="EPSG:32642",
                     transform=from_origin(516730, 4577660, 10, 10)) as ds:
            ds.write(np.random.default_rng(0).random((1, 32, 32), dtype="float32"))
            ds.set_band_description(1, "red")
        buf.write(mf.read())
    d = client.post("/api/datasets/upload", files={"file": ("red_only.tif", buf.getvalue(), "image/tiff")}).json()
    assert [b["name"] for b in d["bands"]] == ["red"]
    r = client.post("/api/jobs", json={"tool_id": "test.ndvi", "inputs": {"input": d["id"]}})
    assert r.status_code == 422
    msg = r.json()["detail"]
    assert "nir" in msg and "kanal" in msg and "kerak" in msg
    # real indices.ndvi ham (agar modul yuklangan bo'lsa)
    if client.get("/api/tools/indices.ndvi").status_code == 200:
        r = client.post("/api/jobs", json={"tool_id": "indices.ndvi", "inputs": {"input": d["id"]}})
        assert r.status_code == 422 and "nir" in r.json()["detail"]
    # majburiy kirish yo'q, noma'lum tool, noto'g'ri dataset
    assert client.post("/api/jobs", json={"tool_id": "test.ndvi", "inputs": {}}).status_code == 422
    assert client.post("/api/jobs", json={"tool_id": "yoq.tool"}).status_code == 404
    r = client.post("/api/jobs", json={"tool_id": "test.ndvi", "inputs": {"input": str(uuid.uuid4())}})
    assert r.status_code == 422 and "topilmadi" in r.json()["detail"]
    r = client.post("/api/jobs", json={"tool_id": "test.sleep", "params": {"seconds": 9999}})
    assert r.status_code == 422 and "ko'pi bilan" in r.json()["detail"]


def test_failed_job_stores_error(client, worker):
    j = client.post("/api/jobs", json={"tool_id": "test.fail", "params": {"nonce": str(uuid.uuid4())}}).json()
    j = wait_job(client, j["id"])
    assert j["status"] == "failed" and "Sinov xatosi" in j["error"]
    j = client.post("/api/jobs", json={"tool_id": "test.crash", "params": {"nonce": str(uuid.uuid4())}}).json()
    j = wait_job(client, j["id"])
    assert j["status"] == "failed" and "RuntimeError" in j["error"]
    assert any(e["level"] == "error" for e in j["log"])


def test_cancel_cooperative_and_queued(client, worker):
    j = client.post("/api/jobs", json={"tool_id": "test.sleep",
                                       "params": {"seconds": 30, "nonce": str(uuid.uuid4())}}).json()
    wait_job(client, j["id"], 30, statuses=("running",))
    r = client.post(f"/api/jobs/{j['id']}/cancel")
    assert r.status_code == 200 and r.json()["cancel_requested"] is True
    j = wait_job(client, j["id"], 15)
    assert j["status"] == "cancelled" and j["exec_ms"] < 30000
    r = client.post(f"/api/jobs/{j['id']}/cancel")
    assert r.status_code == 409


def test_cancel_force_kill_and_timeout(client, worker):
    # algoritm bekor qilishni tekshirmaydi -> supervisor RSLAB_CANCEL_GRACE_S (3 s) dan keyin jarayonni o'ldiradi
    j = client.post("/api/jobs", json={"tool_id": "test.sleep",
                                       "params": {"seconds": 60, "ignore_cancel": True, "nonce": str(uuid.uuid4())}}).json()
    wait_job(client, j["id"], 30, statuses=("running",))
    client.post(f"/api/jobs/{j['id']}/cancel")
    j = wait_job(client, j["id"], 20)
    assert j["status"] == "cancelled" and "majburan" in j["error"]
    # timeout (RSLAB_JOB_TIMEOUT_S=20)
    j = client.post("/api/jobs", json={"tool_id": "test.sleep",
                                       "params": {"seconds": 60, "ignore_cancel": True, "nonce": str(uuid.uuid4())}}).json()
    j = wait_job(client, j["id"], 60)
    assert j["status"] == "failed" and "Vaqt limiti" in j["error"]
    # worker qayta tiklangan va keyingi vazifani bajaradi
    j2 = client.post("/api/jobs", json={"tool_id": "test.sleep", "params": {"seconds": 0.2, "nonce": str(uuid.uuid4())}}).json()
    assert wait_job(client, j2["id"], 30)["status"] == "done"


def test_heavy_limit(client, worker):
    ids = [client.post("/api/jobs", json={"tool_id": "test.heavy_sleep",
                                          "params": {"seconds": 2, "nonce": str(uuid.uuid4())}}).json()["id"]
           for _ in range(2)]
    max_parallel = 0
    t0 = time.time()
    while time.time() - t0 < 30:
        js = [client.get(f"/api/jobs/{i}").json() for i in ids]
        max_parallel = max(max_parallel, sum(1 for x in js if x["status"] == "running"))
        if all(x["status"] == "done" for x in js):
            break
        time.sleep(0.1)
    assert all(client.get(f"/api/jobs/{i}").json()["status"] == "done" for i in ids)
    assert max_parallel == 1        # RSLAB_HEAVY_WORKERS=1


def test_aoi_input_validation(client, worker):
    big = {"type": "Polygon", "coordinates": [[[60, 38], [70, 38], [70, 44], [60, 44], [60, 38]]]}
    r = client.post("/api/jobs", json={"tool_id": "test.sleep", "inputs": {"aoi": big},
                                       "params": {"seconds": 0.1, "nonce": str(uuid.uuid4())}})
    assert r.status_code == 422 and "km²" in r.json()["detail"]
    r = client.post("/api/jobs", json={"tool_id": "test.sleep", "inputs": {"aoi": {"type": "Polygon", "coordinates": [[[500, 1]]]}},
                                       "params": {"seconds": 0.1}})
    assert r.status_code == 422
    r = client.post("/api/jobs", json={"tool_id": "test.sleep", "inputs": {"aoi": TASHKENT_AOI},
                                       "params": {"seconds": 0.1, "nonce": str(uuid.uuid4())}})
    assert r.status_code == 200 and r.json()["params"]["aoi"]["type"] == "Polygon"
    assert wait_job(client, r.json()["id"])["status"] == "done"


def test_stale_running_job_marked_failed(client, worker):
    from app.db import q
    from app.jobs.worker import Supervisor
    jid = str(uuid.uuid4())
    q("""INSERT INTO job (id, tool_id, status, worker, started_at) VALUES
         (:id, 'test.sleep', 'running', 'olik-supervisor-1/w0/99999', now())""", id=jid)
    Supervisor().fail_stale(on_start=True)
    j = client.get(f"/api/jobs/{jid}").json()
    assert j["status"] == "failed" and "to'xtab qolgan" in j["error"]
    # tirik supervisor'ning vazifalariga tegilmaydi
    j2 = client.post("/api/jobs", json={"tool_id": "test.sleep", "params": {"seconds": 3, "nonce": str(uuid.uuid4())}}).json()
    wait_job(client, j2["id"], 30, statuses=("running",))
    Supervisor().fail_stale(on_start=True)
    assert wait_job(client, j2["id"], 30)["status"] == "done"


# ------------------------------------------------------------------ pipelines
def test_pipeline_validate(client, s2_dataset):
    ok_graph = {"nodes": [
        {"id": "a", "tool_id": "test.ndvi", "inputs": {"input": s2_dataset["id"]}},
        {"id": "b", "tool_id": "test.threshold", "params": {"threshold": 0.3}, "inputs": {"input": {"node": "a"}}}]}
    r = client.post("/api/pipelines/validate", json={"graph": ok_graph}).json()
    assert r == {"ok": True, "errors": []}
    bad = {"nodes": [
        {"id": "a", "tool_id": "test.ndvi", "inputs": {"input": {"node": "c", "output": "classes"}}},
        {"id": "c", "tool_id": "test.threshold", "inputs": {"input": {"node": "a", "output": "ndvi"}}},
        {"id": "d", "tool_id": "yoq.tool"},
        {"id": "e", "tool_id": "test.ndvi"}]}
    r = client.post("/api/pipelines/validate", json={"graph": bad}).json()
    assert r["ok"] is False
    msgs = {e["node"]: e["message"] for e in r["errors"]}
    assert "sikl" in msgs["a"] and "topilmadi" in msgs["d"] and "ulanmagan" in msgs["e"]
    # kanal mosligi: indeks natijasi (1 kanal) -> NDVI (nir+red kerak)
    if client.get("/api/tools/indices.ndvi").status_code == 200:
        g = {"nodes": [{"id": "n1", "tool_id": "indices.ndvi", "inputs": {"input": s2_dataset["id"]}},
                       {"id": "n2", "tool_id": "indices.ndvi", "inputs": {"input": {"node": "n1", "output": "ndvi"}}}]}
        r = client.post("/api/pipelines/validate", json={"graph": g}).json()
        assert r["ok"] is False and r["errors"][0]["node"] == "n2" and "kanal" in r["errors"][0]["message"]
    if client.get("/api/tools/data.acquire").status_code == 200:
        g = {"nodes": [{"id": "acq", "tool_id": "data.acquire", "params": {"bands": ["red", "green"]},
                        "inputs": {"scene": "S2C_42TWL_20250831_0_L2A", "aoi": TASHKENT_AOI}},
                       {"id": "nd", "tool_id": "test.ndvi", "inputs": {"input": {"node": "acq", "output": "reflectance"}}}]}
        r = client.post("/api/pipelines/validate", json={"graph": g}).json()
        assert any(e["node"] == "nd" and "nir" in e["message"] for e in r["errors"]), r


def test_pipeline_run_two_steps(client, worker, s2_dataset):
    graph = {"nodes": [
        {"id": "ndvi", "tool_id": "test.ndvi", "inputs": {"input": s2_dataset["id"]}},
        {"id": "cls", "tool_id": "test.threshold", "params": {"threshold": 0.25},
         "inputs": {"input": {"node": "ndvi", "output": "ndvi"}}}], "edges": [{"source": "ndvi", "target": "cls"}]}
    p = client.post("/api/pipelines", json={"name": "NDVI -> sinflar", "graph": graph})
    assert p.status_code == 201 and p.json()["validation"]["ok"]
    pid = p.json()["id"]
    assert client.get(f"/api/pipelines/{pid}").json()["graph"]["edges"]
    run = client.post(f"/api/pipelines/{pid}/run").json()
    run_id = run["run_id"]
    t0 = time.time()
    while time.time() - t0 < 90:
        st = client.get(f"/api/pipelines/runs/{run_id}").json()
        if st["status"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.3)
    assert st["status"] == "done", st
    s_ndvi, s_cls = st["steps"]
    ndvi_out = s_ndvi["outputs"]["ndvi"]
    cls_job = s_cls["job"]
    assert cls_job["inputs"]["input"] == ndvi_out
    cls_ds = client.get(f"/api/datasets/{s_cls['outputs']['classes']}").json()
    assert cls_ds["style"]["type"] == "classes"
    assert cls_ds["provenance"]["parent_ids"] == [ndvi_out]
    t = client.get(f"/api/datasets/{cls_ds['id']}/tiles/13/5671/3062.png")
    assert t.status_code == 200
    # unsaved graph, ota-qadam xato -> bola tushunarli xabar bilan failed
    g2 = {"nodes": [
        {"id": "x", "tool_id": "test.ndvi", "inputs": {"input": s2_dataset["id"]}},
        {"id": "y", "tool_id": "test.threshold", "params": {"threshold": 0.5}, "inputs": {"input": {"node": "x"}}}]}
    run2 = client.post("/api/pipelines/run", json={"graph": g2}).json()
    st2 = client.get(f"/api/pipelines/runs/{run2['run_id']}").json()
    assert st2["steps"][0]["job"]["cached"] is True             # NDVI avval hisoblangan -> kesh
    t0 = time.time()
    while time.time() - t0 < 60:
        st2 = client.get(f"/api/pipelines/runs/{run2['run_id']}").json()
        if st2["status"] in ("done", "failed"):
            break
        time.sleep(0.3)
    assert st2["status"] == "done"
    g3 = {"nodes": [
        {"id": "f", "tool_id": "test.fail", "params": {"nonce": str(uuid.uuid4())}},
        {"id": "z", "tool_id": "test.threshold", "inputs": {"input": {"node": "ndvi_yoq"}}}]}
    r = client.post("/api/pipelines/run", json={"graph": g3})
    assert r.status_code == 422 and r.json()["errors"]
    # report chiqishidan raster kutayotgan qadam -> validatsiya xatosi
    g4 = {"nodes": [{"id": "f", "tool_id": "test.fail", "params": {"nonce": str(uuid.uuid4())}},
                    {"id": "z", "tool_id": "test.threshold", "inputs": {"input": {"node": "f", "output": "report"}}}]}
    r = client.post("/api/pipelines/run", json={"graph": g4})
    assert r.status_code == 422 and "raster kutadi" in r.json()["errors"][0]["message"]


def _wait_run(client, run_id, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = client.get(f"/api/pipelines/runs/{run_id}").json()
        if all(s["status"] in ("done", "failed", "cancelled") for s in st["steps"]):
            return st
        time.sleep(0.3)
    raise AssertionError(st)


def test_pipeline_parent_failure_propagates(client, worker, s2_dataset):
    # ota-qadam bekor qilinadi -> bola 'failed' va sababi aniq yoziladi
    g = {"nodes": [
        {"id": "n", "tool_id": "test.ndvi_slow", "params": {"seconds": 30, "nonce": str(uuid.uuid4())},
         "inputs": {"input": s2_dataset["id"]}},
        {"id": "t", "tool_id": "test.threshold", "inputs": {"input": {"node": "n"}}}]}
    run = client.post("/api/pipelines/run", json={"graph": g}).json()
    by = {s["node"]: s for s in run["steps"]}
    assert by["n"]["status"] == "queued" and by["t"]["status"] == "waiting"
    wait_job(client, by["n"]["job_id"], 30, statuses=("running",))
    client.post(f"/api/jobs/{by['n']['job_id']}/cancel")
    st = _wait_run(client, run["run_id"])
    by = {s["node"]: s for s in st["steps"]}
    assert by["n"]["status"] == "cancelled" and by["t"]["status"] == "failed"
    assert "'n'" in by["t"]["job"]["error"] and "bekor qilindi" in by["t"]["job"]["error"]
    assert st["status"] == "failed"
    # ota-qadam xato bilan tugaydi -> 2 bosqich chuqurlikdagi bolalar ham failed
    g = {"nodes": [
        {"id": "n", "tool_id": "test.ndvi_slow", "params": {"seconds": 0.1, "fail": True, "nonce": str(uuid.uuid4())},
         "inputs": {"input": s2_dataset["id"]}},
        {"id": "t1", "tool_id": "test.threshold", "inputs": {"input": {"node": "n"}}},
        {"id": "t2", "tool_id": "test.threshold", "params": {"threshold": 1.5}, "inputs": {"input": {"node": "t1"}}}]}
    run = client.post("/api/pipelines/run", json={"graph": g}).json()
    st = _wait_run(client, run["run_id"])
    by = {s["node"]: s for s in st["steps"]}
    assert by["n"]["status"] == "failed" and "ataylab" in by["n"]["job"]["error"]
    assert by["t1"]["status"] == "failed" and "xato bilan tugadi" in by["t1"]["job"]["error"]
    assert by["t2"]["status"] == "failed" and "'t1'" in by["t2"]["job"]["error"]
    # kutayotgan qadamni bekor qilish darhol
    g = {"nodes": [
        {"id": "n", "tool_id": "test.ndvi_slow", "params": {"seconds": 5, "nonce": str(uuid.uuid4())},
         "inputs": {"input": s2_dataset["id"]}},
        {"id": "t", "tool_id": "test.threshold", "params": {"threshold": 0.11}, "inputs": {"input": {"node": "n"}}}]}
    run = client.post("/api/pipelines/run", json={"graph": g}).json()
    waiting = next(s for s in run["steps"] if s["node"] == "t")["job_id"]
    assert client.post(f"/api/jobs/{waiting}/cancel").json()["status"] == "cancelled"


# ------------------------------------------------------------------ projects, boundaries
def test_projects_crud(client):
    p = client.post("/api/projects", json={"name": "Toshkent monitoringi", "state": {"view": {"zoom": 10}}})
    assert p.status_code == 201
    pid = p.json()["id"]
    assert client.get(f"/api/projects/{pid}").json()["state"]["view"]["zoom"] == 10
    r = client.put(f"/api/projects/{pid}", json={"state": {"layers": [1]}})
    assert r.json()["state"] == {"layers": [1]} and r.json()["name"] == "Toshkent monitoringi"
    assert client.get("/api/projects").json()["total"] >= 1
    assert client.delete(f"/api/projects/{pid}").status_code == 204
    assert client.get(f"/api/projects/{pid}").status_code == 404
    assert client.post("/api/jobs", json={"tool_id": "test.sleep", "project_id": pid}).status_code == 422


def test_boundaries_not_loaded_then_loaded(client, db):
    from app.db import q
    q("TRUNCATE admin_boundary")
    r = client.get("/api/boundaries", params={"country": "UZB", "level": 1})
    assert r.status_code == 503 and "load_boundaries.py" in r.json()["detail"]
    # Loader kodini tekshirish: TEST ma'lumoti (real chegara EMAS, faqat test bazasida, aniq belgilangan)
    from app.boundaries import loader
    outer = {"type": "Feature", "properties": {"shapeID": "TEST-ADM1-1", "shapeName": "TEST viloyat"},
             "geometry": {"type": "Polygon", "coordinates": [[[69.0, 41.0], [69.6, 41.0], [69.6, 41.6], [69.0, 41.6], [69.0, 41.0]]]}}
    inner = {"type": "Feature", "properties": {"shapeID": "TEST-ADM2-1", "shapeName": "TEST tuman"},
             "geometry": TASHKENT_AOI}
    loader._gb_store({"features": [outer]}, "TST", 1, {"boundaryYearRepresented": "test"}, "test://")
    loader._gb_store({"features": [inner]}, "TST", 2, {}, "test://")
    loader.set_parents("TST")
    lst = client.get("/api/boundaries", params={"country": "TST", "level": 2}).json()
    assert lst[0]["parent_id"] == "TEST-ADM1-1" and lst[0]["bbox"] == pytest.approx([69.2, 41.28, 69.3, 41.35])
    f = client.get("/api/boundaries/TEST-ADM2-1", params={"simplify": 0.001}).json()
    assert f["type"] == "Feature" and f["geometry"]["type"] == "MultiPolygon"
    assert "CC BY 4.0" in f["properties"]["license"]
    assert client.get("/api/boundaries/search", params={"q": "tum"}).json()[0]["id"] == "TEST-ADM2-1"
    assert client.get("/api/boundaries/yoq").status_code == 404
    q("TRUNCATE admin_boundary")


def test_boundaries_bundle_autoload(client, db):
    """Repodagi real to'plam (Overture Maps / OpenStreetMap, ODbL): bo'sh jadvalga avtomatik yuklanadi."""
    from app.boundaries import loader
    from app.db import q
    q("TRUNCATE admin_boundary")
    n = loader.autoload_if_empty()
    assert n > 200
    assert loader.autoload_if_empty() == 0  # ikkinchi marta — jadval bo'sh emas, hech narsa qilmaydi
    regions = client.get("/api/boundaries", params={"country": "UZB", "level": 1}).json()
    assert len(regions) == 14
    uz = client.get("/api/boundaries", params={"country": "UZB", "level": 0}).json()
    assert len(uz) == 1 and all(r["parent_id"] == uz[0]["id"] for r in regions)
    sam = next(r for r in regions if r["name_ru"] == "Самаркандская область")
    assert 64.5 < sam["bbox"][0] < 67 and 38.5 < sam["bbox"][1] < 40.5
    f = client.get(f"/api/boundaries/{sam['id']}").json()
    assert 15000 < f["properties"]["area_km2"] < 18500 and "ODbL" in f["properties"]["license"]
    districts = client.get("/api/boundaries", params={"country": "UZB", "level": 2, "parent": sam["id"]}).json()
    assert len(districts) >= 14
    assert client.get("/api/boundaries/search", params={"q": "Ташкент"}).json()
    q("TRUNCATE admin_boundary")
