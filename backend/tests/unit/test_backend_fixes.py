"""QA "Low" nuqsonlari tuzatishlari uchun testlar (docs/QA_REPORT.md, 5-bo'lim):

1. data.acquire / data.cloud_stats: AOI majburiy — navbatga qo'yishdan oldin o'zbekcha xato
   (AOI inputs yoki params orqali qabul qilinadi).
2. coerce_params: butun son parametriga kasr (3.7) — xato; 3.0 va "3" qabul qilinadi.
3. Manba xatolari (Planetary Computer va boshqalar) — xabar manba nomini aytadi, API 502.
   Tarmoqqa chiqilmaydi: httpx.MockTransport / monkeypatch.
4. Loyihani o'chirish: datasetlar (yozuv + fayl, faqat storage ichida), vazifalar o'chadi, faol vazifalar
   bekor qilinadi; ?keep_data=true — faqat ajratadi.
5. Ro'yxatlarda `q` (nom bo'yicha ILIKE qidiruv): /datasets, /projects, /pipelines.
6. Sentinel-2 platformasiga mos markaziy to'lqin uzunliklari (S2A / S2B; S2C -> S2A qiymatlari).
7. EVI: ko'rsatish diapazoni va nazariy chegaralanmaganlik izohi.
"""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

import httpx
import numpy as np
import pytest

from app.catalog import planetary, sensors, service, stac_client
from app.tools.base import Param, Tool, ToolError, coerce_params

AOI = {"type": "Polygon", "coordinates": [[[69.20, 41.28], [69.30, 41.28], [69.30, 41.35],
                                           [69.20, 41.35], [69.20, 41.28]]]}
SCENE_ID = "S2B_42TWL_20200822_0_L2A"


def _fake_scene(platform: str = "sentinel-2b") -> dict:
    """Tarmoqsiz testlar uchun sahna yozuvi tuzilmasi (piksel qiymatlari emas — faqat kod mantiqi)."""
    assets = {k: {"href": f"https://sentinel-cogs.s3.us-west-2.amazonaws.com/x/{k}.tif", "scale": 0.0001,
                  "offset": 0.0, "nodata": 0, "res_m": 10}
              for k in ("blue", "green", "red", "nir")}
    assets["scl"] = {"href": "https://sentinel-cogs.s3.us-west-2.amazonaws.com/x/scl.tif", "nodata": 0, "res_m": 20}
    return {"id": SCENE_ID, "collection": "sentinel-2-l2a", "provider": "s3-sentinel-cogs", "kind": "optical",
            "platform": platform, "geometry": None, "assets": assets,
            "band_assets": {"blue": "blue", "green": "green", "red": "red", "nir": "nir", "qa": "scl"},
            "properties": {}, "datetime": "2020-08-22T06:28:00Z"}


@pytest.fixture
def no_network_scene(monkeypatch):
    """get_scene tarmoqqa chiqmasin: sahna tuzilmasini qaytaradi."""
    monkeypatch.setattr(service, "get_scene", lambda sid: _fake_scene())


# ================================================================== 1. AOI majburiy
def test_acquire_aoi_param_is_required_in_spec():
    from app.tools import registry
    for tid in ("data.acquire", "data.cloud_stats"):
        p = next(p for p in registry.get_tool(tid).params if p.name == "aoi")
        assert p.required is True, tid


def test_prepare_missing_aoi_fails_early_with_uzbek_message(no_network_scene):
    from app.jobs import inputs as inp
    with pytest.raises(ToolError) as e:
        inp.prepare("data.acquire", {"scene": SCENE_ID}, {})
    assert "Hudud (AOI)" in str(e.value) and "majburiy" in str(e.value)
    with pytest.raises(ToolError, match="majburiy"):
        inp.prepare("data.cloud_stats", {"scene": SCENE_ID}, {})


def test_prepare_accepts_aoi_from_inputs_or_params(no_network_scene):
    from app.jobs import inputs as inp
    a = inp.prepare("data.acquire", {"scene": SCENE_ID, "aoi": AOI}, {})
    b = inp.prepare("data.acquire", {"scene": SCENE_ID}, {"aoi": AOI})
    for prep in (a, b):
        assert prep["inputs"]["aoi"]["type"] == "Polygon"
        assert prep["params"]["aoi"]["type"] == "Polygon"
    assert a["cache_key"] == b["cache_key"]


def test_run_tool_local_without_aoi_still_clear(tmp_path, monkeypatch):
    """DB'siz (test) ishga tushirishda ham AOI yo'qligi tushunarli xato bilan to'xtaydi."""
    from app.tools.base import REGISTRY, run_tool_local
    monkeypatch.setattr(service, "ensure_readable", lambda sc: None)
    with pytest.raises(ToolError, match="AOI"):
        run_tool_local(REGISTRY["data.acquire"], {"scene": _fake_scene()}, {}, tmp_path)


def test_api_job_without_aoi_is_422(client, no_network_scene):
    r = client.post("/api/jobs", json={"tool_id": "data.acquire", "inputs": {"scene": SCENE_ID}})
    assert r.status_code == 422, r.text
    assert "Hudud (AOI)" in r.json()["detail"] and "majburiy" in r.json()["detail"]


def test_pipeline_validate_flags_missing_aoi(client, no_network_scene):
    g = {"nodes": [{"id": "a", "tool_id": "data.acquire", "inputs": {"scene": SCENE_ID}, "params": {}}], "edges": []}
    v = client.post("/api/pipelines/validate", json={"graph": g}).json()
    assert v["ok"] is False
    assert any(e.get("node") == "a" and "AOI" in e["message"] for e in v["errors"]), v


# ================================================================== 2. butun son parametrlari
_INT_TOOL = Tool("x.int", "Test", "Butun son testi", "", [
    Param("k", "integer", "Klasterlar soni (K)", min=2, max=15),
    Param("x", "number", "Son", required=False)], [], run=lambda ctx: None)


@pytest.mark.parametrize("v,expected", [(3, 3), (3.0, 3), ("3", 3), (" 7 ", 7), ("3.0", 3), (np.int64(4), 4),
                                        (np.float32(5.0), 5)])
def test_integer_param_accepts_integral_values(v, expected):
    out = coerce_params(_INT_TOOL, {"k": v})
    assert out["k"] == expected and type(out["k"]) is int


@pytest.mark.parametrize("v", [3.7, "3.7", 2.5, "abc", True, float("nan"), float("inf"), [3]])
def test_integer_param_rejects_fractional_and_invalid(v):
    with pytest.raises(ToolError) as e:
        coerce_params(_INT_TOOL, {"k": v})
    assert "Klasterlar soni (K)" in str(e.value) and "butun son" in str(e.value)


def test_integer_param_min_max_still_checked():
    with pytest.raises(ToolError, match="kamida 2"):
        coerce_params(_INT_TOOL, {"k": 1.0})


def test_number_param_rejects_non_finite():
    with pytest.raises(ToolError, match="chekli son"):
        coerce_params(_INT_TOOL, {"k": 3, "x": float("nan")})
    assert coerce_params(_INT_TOOL, {"k": 3, "x": "0.25"})["x"] == 0.25


def test_api_kmeans_fractional_k_is_422(client, s2_dataset):
    r = client.post("/api/jobs", json={"tool_id": "classify.kmeans", "inputs": {"raster": s2_dataset["id"]},
                                       "params": {"n_clusters": 3.7}})
    assert r.status_code == 422, r.text
    assert "butun son" in r.json()["detail"]


# ================================================================== 3. manba xatolari
def _mock_transport(handler):
    real = stac_client.search_items

    def search_items(url, body, **kw):
        kw["client"] = httpx.Client(transport=httpx.MockTransport(handler))
        return real(url, body, **kw)
    return search_items


def _proxy_refused(request):
    raise httpx.ProxyError("403 Forbidden", request=request)


def test_planetary_search_error_names_source(monkeypatch):
    monkeypatch.setattr(stac_client, "search_items", _mock_transport(_proxy_refused))
    with pytest.raises(service.ProviderError) as e:
        service.search("landsat-c2-l2", AOI, "2025-08-01", "2025-08-31", 30, 5)
    msg = str(e.value)
    assert msg.startswith("Microsoft Planetary Computer (Landsat C2 L2) bilan bog'lanib bo'lmadi: ProxyError")
    assert e.value.source == planetary.source_name(planetary.LANDSAT)


def test_planetary_http_status_error_reason(monkeypatch):
    monkeypatch.setattr(stac_client, "search_items",
                        _mock_transport(lambda req: httpx.Response(503, json={"detail": "down"})))
    with pytest.raises(service.ProviderError, match=r"Landsat C2 L2\) bilan bog'lanib bo'lmadi: HTTP 503"):
        service.search("landsat-c2-l2", AOI, "2025-08-01", "2025-08-31", 30, 5)


def test_api_catalog_search_502_names_planetary(client, monkeypatch):
    monkeypatch.setattr(stac_client, "search_items", _mock_transport(_proxy_refused))
    r = client.post("/api/catalog/search", json={"collection": "landsat-c2-l2", "aoi": AOI,
                                                  "start": "2025-08-01", "end": "2025-08-31"})
    assert r.status_code == 502, r.text
    d = r.json()["detail"]
    assert "Microsoft Planetary Computer (Landsat C2 L2) bilan bog'lanib bo'lmadi" in d and "ProxyError" in d


def test_sentinel1_both_sources_named(monkeypatch):
    from app.catalog import cdse
    monkeypatch.setattr(stac_client, "search_items", _mock_transport(_proxy_refused))
    monkeypatch.setattr(cdse, "search", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectTimeout("timeout")))
    with pytest.raises(service.ProviderError) as e:
        service.search("sentinel-1-grd", AOI, "2025-08-01", "2025-08-31", 100, 5)
    assert "Microsoft Planetary Computer (Sentinel-1 GRD)" in str(e.value)
    assert "Copernicus Data Space" in str(e.value) and "ConnectTimeout" in str(e.value)


def test_other_providers_named(monkeypatch):
    from app.catalog import cdse, earthdata, s3_sentinel
    boom = lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("refused"))  # noqa: E731
    monkeypatch.setattr(cdse, "search", boom)
    monkeypatch.setattr(earthdata, "search", boom)
    monkeypatch.setattr(s3_sentinel, "search_with_notes", boom)
    monkeypatch.setattr(service, "_is_down", lambda name: "test")       # Earth Search API'ga urinmaydi
    with pytest.raises(service.ProviderError, match=r"^Copernicus Data Space Ecosystem \(CDSE STAC\) bilan"):
        service.search("cdse-sentinel-2-l2a", AOI, "2025-08-01", "2025-08-31", 30, 5)
    with pytest.raises(service.ProviderError, match=r"^NASA Earthdata CMR-STAC \(HLS\) bilan"):
        service.search("hls-s30", AOI, "2025-08-01", "2025-08-31", 30, 5)
    with pytest.raises(service.ProviderError, match=r"^AWS sentinel-cogs \(Sentinel-2 L2A\) bilan"):
        service.search("sentinel-2-l2a", AOI, "2025-08-01", "2025-08-31", 30, 5)
    with pytest.raises(ValueError, match="Noma'lum kolleksiya"):       # 422 bo'lib qoladi
        service.search("yoq-kolleksiya", AOI, "2025-08-01", "2025-08-31", 30, 5)


def test_scene_fetch_error_502_and_404(client, monkeypatch):
    sid = "LC09_L2SP_999999_20250101_20250102_02_T1"     # keshda yo'q

    def get_item(url, collection, item_id, **kw):
        req = httpx.Request("GET", f"{url}/collections/{collection}/items/{item_id}")
        raise httpx.ProxyError("403 Forbidden", request=req)
    monkeypatch.setattr(stac_client, "get_item", get_item)
    r = client.get(f"/api/scenes/{sid}")
    assert r.status_code == 502, r.text
    assert "Microsoft Planetary Computer (Landsat C2 L2) bilan bog'lanib bo'lmadi" in r.json()["detail"]

    def not_found(url, collection, item_id, **kw):
        req = httpx.Request("GET", url)
        raise httpx.HTTPStatusError("404", request=req, response=httpx.Response(404, request=req))
    monkeypatch.setattr(stac_client, "get_item", not_found)
    assert client.get(f"/api/scenes/{sid}").status_code == 404


def test_planetary_sas_token_error_names_source(monkeypatch):
    def token(collection):
        raise httpx.ProxyError("403 Forbidden")
    monkeypatch.setattr(planetary, "_token", token)
    sc = {"id": "LC09_x", "provider": "planetary-computer", "collection": "landsat-c2-l2",
          "assets": {"red": {"href": "https://landsateuwest.blob.core.windows.net/landsat-c2/x_SR_B4.TIF"}}}
    with pytest.raises(service.ProviderError, match=r"Landsat C2 L2\) SAS token xizmati bilan bog'lanib bo'lmadi"):
        service.asset_href(sc, "red")


# ================================================================== 4. loyihani o'chirish
def _copy_into_storage(src: Path, rel: str) -> Path:
    from app.jobs.store import storage_dir
    dst = storage_dir() / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return dst


def _insert_job(project_id: str | None, status: str, **kw) -> str:
    from app.db import engine
    from app.jobs.queue import insert_job
    with engine().begin() as conn:
        jid = insert_job(conn, tool_id="test.sleep", inputs={}, params={"seconds": 1, "nonce": str(uuid.uuid4())},
                         cache_key=None, heavy=False, project_id=project_id, status=status, **kw)
    return jid


def _insert_ds(path: Path | str, *, project_id: str | None, job_id: str | None = None, name: str = "ds") -> str:
    from app.jobs.store import insert_dataset, storage_dir
    rec = {"id": str(uuid.uuid4()), "name": name, "kind": "vector", "format": "GeoJSON",
           "path": str(path) if Path(path).is_absolute() else str(storage_dir() / path), "bands": []}
    return insert_dataset(rec, job_id=job_id, project_id=project_id)


def _fc_file(rel: str) -> Path:
    from app.jobs.store import storage_dir
    p = storage_dir() / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"type": "FeatureCollection", "features": []}))
    return p


def test_delete_project_removes_datasets_jobs_and_files(client, s2_dataset, tmp_path):
    from app.db import q
    from tests.conftest import S2_2025
    pid = client.post("/api/projects", json={"name": "O'chiriladigan loyiha"}).json()["id"]
    other = client.post("/api/projects", json={"name": "Boshqa loyiha"}).json()["id"]

    # yuklangan dataset (loyihaga bog'langan, haqiqiy fayl)
    with S2_2025.open("rb") as f:
        up = client.post("/api/datasets/upload", files={"file": (S2_2025.name, f, "image/tiff")},
                         data={"name": "loyiha fayli", "project_id": pid}).json()
    up_path = q("SELECT path FROM dataset WHERE id = :id", id=up["id"]).scalar()
    from app.jobs.store import abs_path
    assert abs_path(up_path).exists()

    # tugagan vazifa + uning natijasi (job_id orqali bog'langan, project_id yo'q)
    done = _insert_job(pid, "done")          # worker olmasligi uchun to'g'ridan-to'g'ri 'done'
    q("UPDATE job SET finished_at = now() WHERE id = :id", id=done)
    out_file = _fc_file(f"jobs/{done}/out.geojson")
    out_ds = _insert_ds(out_file, project_id=None, job_id=done, name="natija")
    # kutayotgan (waiting) vazifa — bekor qilinishi va o'chirilishi kerak
    waiting = _insert_job(pid, "waiting")
    # storage'dan tashqariga ishora qiluvchi buzilgan yo'l: yozuv o'chadi, fayl TEGILMAYDI
    outside = tmp_path / "tashqi.geojson"
    outside.write_text("{}")
    from app.db import engine
    from sqlalchemy import text
    evil = str(uuid.uuid4())
    with engine().begin() as c:
        c.execute(text("INSERT INTO dataset (id, project_id, name, kind, format, path) "
                       "VALUES (:id, :p, 'yomon', 'vector', 'GeoJSON', :path)"),
                  {"id": evil, "p": pid, "path": "../../" + str(outside).lstrip("/")})
    # boshqa loyihaning dataseti saqlanib qolishi kerak
    keep_file = _fc_file(f"uploads/keep_{uuid.uuid4().hex[:8]}.geojson")
    keep = _insert_ds(keep_file, project_id=other, name="boshqa")

    usage = client.get(f"/api/projects/{pid}/usage").json()
    assert usage["datasets"] == 3 and usage["jobs"] == 2 and usage["active_jobs"] == 1

    r = client.delete(f"/api/projects/{pid}")
    assert r.status_code == 204, r.text
    h = r.headers
    assert h["X-Deleted-Datasets"] == "3" and h["X-Deleted-Jobs"] == "2" and h["X-Cancelled-Jobs"] == "1"
    assert h["X-Deleted-Files"] == "2"

    assert client.get(f"/api/projects/{pid}").status_code == 404
    for did in (up["id"], out_ds, evil):
        assert client.get(f"/api/datasets/{did}").status_code == 404
    for jid in (done, waiting):
        assert client.get(f"/api/jobs/{jid}").status_code == 404
    assert not abs_path(up_path).exists() and not out_file.exists() and not out_file.parent.exists()
    assert outside.exists(), "storage'dan tashqaridagi fayl o'chirilmasligi kerak"
    assert keep_file.exists() and client.get(f"/api/datasets/{keep}").status_code == 200
    assert client.get(f"/api/projects/{other}").status_code == 200
    assert client.delete(f"/api/projects/{pid}").status_code == 404


def test_delete_project_running_job_is_cancelled_and_detached(client):
    from app.db import q
    pid = client.post("/api/projects", json={"name": "Ishlayotgan vazifali loyiha"}).json()["id"]
    jid = _insert_job(pid, "waiting")
    # vazifani worker'siz 'running' holatiga o'tkazamiz (worker nomi — tirik supervisor'niki emas)
    q("UPDATE job SET status = 'running', started_at = now(), worker = 'test-sup/w0' WHERE id = :id", id=jid)
    r = client.delete(f"/api/projects/{pid}")
    assert r.status_code == 204
    row = q("SELECT status, project_id, cancel_requested FROM job WHERE id = :id", id=jid).mappings().first()
    if row is not None:          # supervisor shu orada 'failed' qilgan bo'lsa — u o'chirilgan bo'ladi
        assert row["project_id"] is None and row["cancel_requested"] is True
        assert r.headers["X-Detached-Jobs"] == "1" and r.headers["X-Cancelled-Jobs"] == "1"
        q("DELETE FROM job WHERE id = :id", id=jid)


def test_delete_project_keep_data_only_detaches(client):
    from app.db import q
    pid = client.post("/api/projects", json={"name": "Ajratiladigan loyiha"}).json()["id"]
    f = _fc_file(f"uploads/keepdata_{uuid.uuid4().hex[:8]}.geojson")
    did = _insert_ds(f, project_id=pid, name="saqlanadi")
    jid = _insert_job(pid, "waiting")
    r = client.delete(f"/api/projects/{pid}", params={"keep_data": "true"})
    assert r.status_code == 204
    assert r.headers["X-Detached-Datasets"] == "1" and r.headers["X-Detached-Jobs"] == "1"
    assert r.headers["X-Deleted-Datasets"] == "0" and r.headers["X-Cancelled-Jobs"] == "0"
    d = client.get(f"/api/datasets/{did}").json()
    assert d["project_id"] is None and f.exists()
    j = client.get(f"/api/jobs/{jid}").json()
    assert j["project_id"] is None and j["status"] == "waiting"
    q("DELETE FROM job WHERE id = :id", id=jid)


# ================================================================== 5. `q` qidiruvi
def test_q_search_datasets_projects_pipelines(client):
    tag = uuid.uuid4().hex[:6]
    names = [f"Qidiruv NDVI {tag}", f"qidiruv ndvi_x {tag}", f"qidiruv 100% {tag}", f"boshqa {tag}"]
    ids = [_insert_ds(_fc_file(f"uploads/q_{tag}_{i}.geojson"), project_id=None, name=n) for i, n in enumerate(names)]

    def names_for(url, qv, **extra):
        r = client.get(url, params={"q": qv, "limit": 200, **extra})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["total"] == len(body["items"])
        return sorted(x["name"] for x in body["items"])

    assert names_for("/api/datasets", f"ndvi {tag}") == sorted(names[:1])
    assert set(names[:2]) <= set(names_for("/api/datasets", "NDVI"))         # katta-kichik harf farqsiz
    assert names_for("/api/datasets", f"_x {tag}") == [names[1]]               # "_" — literal
    assert names_for("/api/datasets", f"% {tag}") == [names[2]]                # "%" — literal
    assert names_for("/api/datasets", f"'; DROP TABLE dataset; -- {tag}") == []
    assert len(names_for("/api/datasets", tag)) == 4
    assert len(names_for("/api/datasets", "   ")) >= 4                         # bo'sh q — filtr yo'q
    assert client.get("/api/datasets", params={"q": "x" * 201}).status_code == 422

    p1 = client.post("/api/projects", json={"name": f"Alpha qidiruv {tag}"}).json()["id"]
    p2 = client.post("/api/projects", json={"name": f"Beta {tag}"}).json()["id"]
    assert names_for("/api/projects", f"ALPHA QIDIRUV {tag}") == [f"Alpha qidiruv {tag}"]
    assert len(names_for("/api/projects", tag)) == 2

    g = {"nodes": [], "edges": []}
    client.post("/api/pipelines", json={"name": f"NDVI zanjiri {tag}", "graph": g, "project_id": p1})
    client.post("/api/pipelines", json={"name": f"Suv zanjiri {tag}", "graph": g, "project_id": p2})
    assert names_for("/api/pipelines", f"ndvi zanjiri {tag}") == [f"NDVI zanjiri {tag}"]
    assert names_for("/api/pipelines", f"zanjiri {tag}", project_id=p2) == [f"Suv zanjiri {tag}"]

    for pid in (p1, p2):
        client.delete(f"/api/projects/{pid}")
    for did in ids:
        client.delete(f"/api/datasets/{did}")


# ================================================================== 6. S2 platforma markazlari
def test_s2_center_wavelengths_per_platform():
    from app.catalog.sensors import S2_CENTER_NM_BY_PLATFORM, describe_band_for_platform, s2_center_nm
    assert set(S2_CENTER_NM_BY_PLATFORM["S2A"]) == set(S2_CENTER_NM_BY_PLATFORM["S2B"])
    a = describe_band_for_platform("sentinel-2-l2a", "nir", "sentinel-2a")
    b = describe_band_for_platform("sentinel-2-l2a", "nir", "sentinel-2b")
    c = describe_band_for_platform("sentinel-2-l2a", "nir", "sentinel-2c")
    assert a["center_nm"] == 832.8 and a["srf_platform"] == "S2A"
    assert b["center_nm"] == 832.9 and b["srf_platform"] == "S2B" and "832.9 nm" in b["description"]
    assert c["center_nm"] == 832.8 and c["srf_platform"] == "S2A" and "S2C" in c["srf_note"]
    assert s2_center_nm("B12", "Sentinel-2B") == (2185.7, "S2B")
    assert s2_center_nm("B12", None) == (2202.4, "S2A")
    # S2A jadvali o'zgarmagan (ma'lumotnoma va e2e testlari shunga tayanadi)
    assert {b["id"]: b["center_nm"] for b in sensors.SENTINEL2_BANDS} == S2_CENTER_NM_BY_PLATFORM["S2A"]
    # boshqa sensorlar va QA o'zgarmaydi
    assert describe_band_for_platform("landsat-c2-l2", "red", "landsat-9") == sensors.describe_band("landsat-c2-l2", "red")
    assert describe_band_for_platform("sentinel-2-l2a", "qa", "sentinel-2b")["unit"] == "class"
    # S2B markazlari ham to'lqin uzunligi bo'yicha o'sib boradi
    ordered = ["B01", "B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B09", "B10", "B11", "B12"]
    vals = [S2_CENTER_NM_BY_PLATFORM["S2B"][k] for k in ordered]
    assert vals == sorted(vals)


def test_spectrum_reports_platform_centers(monkeypatch):
    sc = _fake_scene("sentinel-2b")
    monkeypatch.setattr(service, "get_scene", lambda sid: sc)
    monkeypatch.setattr(service, "asset_href", lambda s, key: key)
    dn = {"blue": 500, "green": 800, "red": 400, "nir": 3500, "scl": 4}
    monkeypatch.setattr(service, "_sample_asset",
                        lambda href, lon, lat, env: (float(dn[href]), 0, {"x": 0, "y": 0, "crs": "EPSG:32642",
                                                                         "res_m": 10}))
    sp = service.spectrum(SCENE_ID, 69.25, 41.3)
    by = {b["common"]: b for b in sp["bands"]}
    assert by["nir"]["center_nm"] == 832.9 and by["red"]["center_nm"] == 664.9 and by["blue"]["center_nm"] == 492.1
    assert by["nir"]["srf_platform"] == "S2B"
    assert by["nir"]["value"] == pytest.approx(0.35)
    sc["platform"] = "sentinel-2a"
    by = {b["common"]: b for b in service.spectrum(SCENE_ID, 69.25, 41.3)["bands"]}
    assert by["nir"]["center_nm"] == 832.8 and by["red"]["center_nm"] == 664.6


def test_acquire_band_meta_uses_platform(monkeypatch, tmp_path):
    """data.acquire band_meta: S2B sahnasi uchun S2B markazlari (o'qish qismi soxta emas — DN massivlar
    to'g'ridan-to'g'ri beriladi, faqat metadata mantiqi tekshiriladi)."""
    from app.tools import data
    from app.tools.base import REGISTRY, run_tool_local
    sc = _fake_scene("sentinel-2b")
    monkeypatch.setattr(service, "ensure_readable", lambda s: None)
    monkeypatch.setattr(service, "gdal_env_for", lambda s: {})

    def read_parallel(ctx, sc_, names, grid, resampling, env, p0, p1, workers=4):
        arrs, infos = {}, {}
        for n in names:
            arr = np.full((grid.height, grid.width), 4 if n == "qa" else 0.2, "uint16" if n == "qa" else "float32")
            arrs[n] = arr
            infos[n] = {"valid": np.ones(arr.shape, bool), "band": n, "asset": n, "href": n, "scale": None,
                        "offset": None, "src_res_m": 10, "resampling": "nearest", "read_s": 0.0}
        return arrs, infos
    monkeypatch.setattr(data, "_read_parallel", read_parallel)
    ctx = run_tool_local(REGISTRY["data.acquire"], {"scene": sc, "aoi": AOI}, {"bands": ["red", "nir"]}, tmp_path)
    bm = {b["name"]: b for b in ctx.outputs["reflectance"]["bands"]}
    assert bm["nir"]["center_nm"] == 832.9 and bm["red"]["center_nm"] == 664.9 and bm["red"]["srf_platform"] == "S2B"


# ================================================================== 7. EVI diapazoni
def test_evi_display_vs_theoretical_range(client):
    from app.engine import indices as ix
    evi = ix.INDICES["evi"]
    assert evi["range"] == [-1, 1] and evi["display_range"] == [-1, 1]
    assert evi["theoretical_range"] is None and "chegaralanmagan" in evi["range_note"]
    # haqiqatan ham [-1, 1] dan chiqishi mumkin (maxraj 0 ga yaqin): formula bo'yicha tekshiruv
    v = ix.compute("evi", {"nir": np.array([0.30], "float32"), "red": np.array([0.05], "float32"),
                           "blue": np.array([0.2], "float32")})
    assert v[0] > 1
    ref = client.get("/api/reference/indices").json()
    assert ref["evi"]["display_range"] == [-1, 1] and ref["evi"]["theoretical_range"] is None
    assert ref["ndvi"]["range"] == [-1, 1]
