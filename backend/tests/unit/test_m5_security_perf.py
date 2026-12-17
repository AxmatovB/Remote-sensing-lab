"""M5: tile keshi (ETag/304/LRU/ReaderCache), COG natijalar, storage tozalash va xavfsizlik cheklovlari."""
from __future__ import annotations

import io
import json
import math
import os
import threading
import time
import uuid
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from app.api import tile_cache as tc
from app.engine.cog import cog_info
from app.engine.rastercalc import CalcError, evaluate
from app.security import count_vertices, InputTooLarge, kml_prescan
from tests.conftest import S2_2025, wait_job


def _tile(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 2 ** z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return x, y


def _storage() -> Path:
    from app.config import get_settings
    return Path(get_settings().storage_dir).resolve()


# ====================================================================== tile HTTP keshi
def test_tile_etag_304_and_cache_control(client, s2_dataset):
    did = s2_dataset["id"]
    x, y = _tile(69.27, 41.31, 13)
    url = f"/api/datasets/{did}/tiles/13/{x}/{y}.png"
    r = client.get(url)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    etag = r.headers["etag"]
    assert etag.startswith('"') and r.headers["cache-control"] == "private, no-cache"
    # ikkinchi so'rov — LRU'dan, bir xil baytlar
    hits0 = tc.tiles().stats()["hits"]
    r2 = client.get(url)
    assert r2.content == r.content and r2.headers["etag"] == etag
    assert tc.tiles().stats()["hits"] == hits0 + 1
    # If-None-Match -> 304, tanasiz
    r3 = client.get(url, headers={"If-None-Match": etag})
    assert r3.status_code == 304 and r3.content == b"" and r3.headers["etag"] == etag
    assert client.get(url, headers={"If-None-Match": f'W/{etag}, "boshqa"'}).status_code == 304
    assert client.get(url, headers={"If-None-Match": '"boshqa"'}).status_code == 200
    # uslub to'liq URL'da — uzoq muddatli kesh; uslub o'zgarsa ETag ham o'zgaradi
    q = "?bands=nir&min=0&max=0.5&cmap=viridis"
    r4 = client.get(url + q)
    assert r4.status_code == 200 and r4.headers["cache-control"] == "private, max-age=86400"
    assert r4.headers["etag"] != etag
    r5 = client.get(url + "?bands=red,green,blue&min=0,0,0&max=0.3,0.3,0.3")
    assert r5.headers["cache-control"] == "private, max-age=86400"
    # dataset uslubi PATCH bilan o'zgarsa (URL'da uslub yo'q) — yangi ETag
    st = client.get(f"/api/datasets/{did}").json()["style"]
    try:
        new = dict(st or {}, bands=["nir", "red", "green"])
        assert client.patch(f"/api/datasets/{did}", json={"style": new}).status_code == 200
        r6 = client.get(url)
        assert r6.headers["etag"] != etag
        assert client.get(url, headers={"If-None-Match": etag}).status_code == 200
    finally:
        client.patch(f"/api/datasets/{did}", json={"style": st})


def test_tile_outside_and_bad_coords(client, s2_dataset):
    did = s2_dataset["id"]
    x, y = _tile(10.0, 50.0, 12)                      # Yevropa — rasterdan tashqarida
    r = client.get(f"/api/datasets/{did}/tiles/12/{x}/{y}.png")
    assert r.status_code == 204 and "etag" in r.headers
    assert client.get(f"/api/datasets/{did}/tiles/3/9/0.png").status_code == 422
    assert client.get(f"/api/datasets/{did}/tiles/30/0/0.png").status_code == 422


def test_preview_png_etag(client, s2_dataset):
    did = s2_dataset["id"]
    r = client.get(f"/api/datasets/{did}/preview.png", params={"size": 256})
    assert r.status_code == 200 and r.headers.get("etag")
    assert client.get(f"/api/datasets/{did}/preview.png", params={"size": 256},
                      headers={"If-None-Match": r.headers["etag"]}).status_code == 304


def test_identify_single_pixel_matches_file(client, s2_dataset):
    did = s2_dataset["id"]
    with rasterio.open(S2_2025) as ds:
        from rasterio.warp import transform
        col, row = 400, 300
        xx, yy = ds.xy(row, col)
        lon, lat = transform(ds.crs, "EPSG:4326", [xx], [yy])
        want = ds.read(window=((row, row + 1), (col, col + 1)))[:, 0, 0]
    r = client.get(f"/api/datasets/{did}/identify", params={"lon": lon[0], "lat": lat[0]})
    assert r.status_code == 200, r.text
    got = [np.nan if v is None else v for v in r.json()["values"].values()]
    assert r.json()["x"] == col and r.json()["y"] == row
    assert np.allclose(got, want, rtol=1e-5, equal_nan=True)


# ====================================================================== LRU va ReaderCache
def test_bytes_lru_bounds_and_none():
    lru = tc.BytesLRU(4000)
    assert lru.get("a") is tc.BytesLRU.MISS
    lru.put("a", None)                     # bo'sh tile ham keshlanadi
    assert lru.get("a") is None
    for i in range(20):
        lru.put(("d1", i), b"x" * 200)     # har biri ~400 bayt (qo'shimcha bilan)
    st = lru.stats()
    assert st["bytes"] <= 4000 and st["entries"] <= 10
    assert lru.get(("d1", 0)) is tc.BytesLRU.MISS and lru.get(("d1", 19)) == b"x" * 200
    lru.put("big", b"x" * 1000)            # max/4 dan katta — saqlanmaydi
    assert lru.get("big") is tc.BytesLRU.MISS
    assert lru.drop_prefix("d1") > 0 and lru.get(("d1", 9)) is tc.BytesLRU.MISS


class _FakeReader:
    live = 0
    lock = threading.Lock()

    def __init__(self, path):
        self.path = path
        self.busy = False
        self.closed = False
        with _FakeReader.lock:
            _FakeReader.live += 1

    def use(self):
        assert not self.busy, "bitta handle ikki oqimda bir vaqtda ishlatildi"
        self.busy = True
        time.sleep(0.002)
        self.busy = False

    def close(self):
        self.closed = True
        with _FakeReader.lock:
            _FakeReader.live -= 1


def test_reader_cache_thread_safety(tmp_path):
    files = []
    for i in range(3):
        p = tmp_path / f"f{i}.tif"
        p.write_bytes(b"x")
        files.append(p)
    cache = tc.ReaderCache(max_files=2, per_file=2, opener=_FakeReader)
    errors = []

    def work(k):
        try:
            for j in range(40):
                with cache.checkout(files[(k + j) % 3]) as r:
                    assert not r.closed
                    r.use()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    ts = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    assert not errors, errors
    st = cache.stats()
    assert st["files"] <= 2 and st["handles"] <= 4 and st["reused"] > 0
    # fayl o'zgarsa (mtime/hajm) — eski handle'lar yopiladi, yangisi ochiladi
    with cache.checkout(files[0]) as r1:
        pass
    files[0].write_bytes(b"xyz")
    with cache.checkout(files[0]) as r2:
        assert r2 is not r1
    assert r1.closed
    # xato bo'lgan handle qayta ishlatilmaydi
    with pytest.raises(RuntimeError):
        with cache.checkout(files[1]) as bad:
            raise RuntimeError("x")
    assert bad.closed
    cache.invalidate(files[0])
    assert r2.closed
    cache.clear()
    assert cache.stats()["files"] == 0 and _FakeReader.live == 0


# ====================================================================== COG
def test_uploaded_raster_is_cog(client, s2_dataset):
    from app.db import q
    path = _storage() / q("SELECT path FROM dataset WHERE id = :i", i=s2_dataset["id"]).scalar()
    info = cog_info(path)
    assert info["valid"], info
    with rasterio.open(path) as ds:
        assert ds.block_shapes[0] == (256, 256) and ds.overviews(1)
        assert ds.compression.name.lower() == "deflate"
        assert ds.descriptions[3]                       # kanal nomlari saqlangan


def test_job_outputs_are_cog(client, worker, s2_dataset):
    r = client.post("/api/jobs", json={"tool_id": "classify.kmeans", "inputs": {"raster": s2_dataset["id"]},
                                       "params": {"n_clusters": 4, "seed": 5, "sample": 5000}})
    assert r.status_code == 200, r.text
    j = wait_job(client, r.json()["id"], timeout=120)
    assert j["status"] == "done", j.get("error")
    from app.db import q
    for did in j["result"]["outputs"].values():
        rel = q("SELECT path FROM dataset WHERE id = :i", i=did).scalar()
        p = _storage() / rel
        if p.suffix != ".tif":
            continue
        info = cog_info(p)
        assert info["valid"], info
        with rasterio.open(p) as ds:
            assert ds.overviews(1) and ds.block_shapes[0][0] in (256, 512)
            if ds.dtypes[0] == "uint8":
                # sinf rasteri: overview'lar NEAREST (yangi qiymat paydo bo'lmaydi)
                full = set(np.unique(ds.read(1)))
                ov = set(np.unique(ds.read(1, out_shape=(ds.height // 4, ds.width // 4))))
                assert ov <= full


# ====================================================================== storage tozalash
def _old(p: Path, hours: float) -> None:
    t = time.time() - hours * 3600
    os.utime(p, (t, t), follow_symlinks=False)


def test_cleanup_dry_run_and_real(client, s2_dataset, tmp_path):
    from app.db import q
    from app.jobs import cleanup
    root = _storage()
    up = root / "uploads"
    orphan = up / f"{uuid.uuid4()}.tif"
    orphan.write_bytes(b"0" * 1000)
    _old(orphan, 48)
    fresh = up / f".{uuid.uuid4()}.tif.part"          # yuklanayotgan (yangi) fayl — tegilmaydi
    fresh.write_bytes(b"1")
    ref_rel = q("SELECT path FROM dataset WHERE id = :i", i=s2_dataset["id"]).scalar()
    ref = root / ref_rel
    os.utime(ref, (time.time() - 99 * 3600,) * 2)       # eski, lekin datasetga tegishli
    side = Path(str(ref) + ".aux.xml")
    side.write_text("<PAMDataset/>")
    _old(side, 48)
    # failed vazifa papkasi
    jid = str(uuid.uuid4())
    q("""INSERT INTO job (id, tool_id, status, inputs, params, finished_at, created_at)
         VALUES (:i, 'raster.calculator', 'failed', '{}', '{}', now() - interval '10 hours', now())""", i=jid)
    jd = root / "jobs" / jid
    (jd / "sub").mkdir(parents=True)
    (jd / "sub" / "out.tif").write_bytes(b"2" * 500)
    # faol vazifa papkasi — tegilmaydi (eski fayl bo'lsa ham)
    aid = str(uuid.uuid4())
    q("""INSERT INTO job (id, tool_id, status, inputs, params, created_at)
         VALUES (:i, 'raster.calculator', 'running', '{}', '{}', now())""", i=aid)
    ad = root / "jobs" / aid
    ad.mkdir(parents=True)
    (ad / "partial.tif").write_bytes(b"3")
    _old(ad / "partial.tif", 72)
    # bo'sh vazifa papkasi (DB'da yo'q)
    empty = root / "jobs" / str(uuid.uuid4())
    empty.mkdir(parents=True)
    # eski va dataseti yo'q preview'lar
    pv = root / "previews"
    pv.mkdir(exist_ok=True)
    pv_gone = pv / f"{uuid.uuid4()}_abc.png"
    pv_gone.write_bytes(b"p")
    pv_keep = pv / f"{s2_dataset['id']}_m5keep.png"
    pv_keep.write_bytes(b"p")
    # storage tashqarisiga ishora qiluvchi symlink'lar — kuzatilmaydi, o'chirilmaydi
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "victim.tif"
    victim.write_bytes(b"v")
    _old(victim, 100)
    link_file = up / f"{uuid.uuid4()}.tif"
    link_file.symlink_to(victim)
    link_dir = root / "training" / "linkdir"
    link_dir.parent.mkdir(exist_ok=True)
    link_dir.symlink_to(outside, target_is_directory=True)
    try:
        rep = cleanup.run_cleanup(dry_run=True, orphan_hours=24, preview_days=14, failed_job_hours=6)
        assert rep.dry_run and not rep.errors, rep.errors
        paths = {it["path"] for it in rep.items}
        assert f"uploads/{orphan.name}" in paths and f"jobs/{jid}/sub/out.tif" in paths
        assert f"previews/{pv_gone.name}" in paths
        assert rep.skipped_active_jobs >= 1 and rep.skipped_symlinks >= 2
        for p in (orphan, side, jd / "sub" / "out.tif", empty, pv_gone, victim, link_file):
            assert os.path.lexists(p), f"dry-run o'chirdi: {p}"

        rep = cleanup.run_cleanup(dry_run=False, orphan_hours=24, preview_days=14, failed_job_hours=6)
        assert not rep.errors, rep.errors
        assert not orphan.exists() and not jd.exists() and not empty.exists() and not pv_gone.exists()
        assert rep.orphan_files >= 1 and rep.failed_job_dirs == 1 and rep.empty_job_dirs >= 2
        assert rep.preview_files >= 1 and rep.freed_bytes >= 1500
        assert fresh.exists() and ref.exists() and side.exists() and pv_keep.exists()
        assert (ad / "partial.tif").exists()
        assert victim.exists() and os.path.islink(link_file) and os.path.islink(link_dir)
        # dataset fayli hali ham ishlaydi
        assert client.get(f"/api/datasets/{s2_dataset['id']}/preview.png", params={"size": 128}).status_code == 200
    finally:
        for p in (fresh, side, pv_keep, link_file, link_dir):
            if os.path.lexists(p):
                p.unlink()
        import shutil
        shutil.rmtree(ad, ignore_errors=True)
        q("DELETE FROM job WHERE id IN (:a, :b)", a=jid, b=aid)


def test_cleanup_refuses_paths_outside(tmp_path):
    from app.jobs.cleanup import _Cleaner
    root = tmp_path / "st"
    (root / "uploads").mkdir(parents=True)
    other = tmp_path / "other.tif"
    other.write_bytes(b"x")
    c = _Cleaner(root, dry_run=False, orphan_s=0, preview_s=0, failed_s=0)
    assert c._rm_file(other, "test") is False and other.exists()
    assert c._rm_file(root / "uploads" / ".." / ".." / "other.tif", "test") is False and other.exists()
    lk = root / "uploads" / "l.tif"
    lk.symlink_to(other)
    assert c._rm_file(lk, "test") is False and other.exists() and os.path.islink(lk)


def test_cleanup_cli_json(db, capsys):
    from app.jobs import cleanup
    assert cleanup.main(["--dry-run", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True and "deleted_files" in out and "items" in out


# ====================================================================== yuklash xavfsizligi
def _upload(client, name: str, data: bytes, ctype="application/octet-stream"):
    return client.post("/api/datasets/upload", files={"file": (name, io.BytesIO(data), ctype)})


def test_upload_vrt_disguised_as_tif_rejected(client):
    vrt = (f'<VRTDataset rasterXSize="10" rasterYSize="10"><SRS>EPSG:4326</SRS>'
           f'<VRTRasterBand dataType="Byte" band="1"><SimpleSource><SourceFilename>{S2_2025}</SourceFilename>'
           f'<SourceBand>1</SourceBand></SimpleSource></VRTRasterBand></VRTDataset>').encode()
    r = _upload(client, "evil.tif", vrt)
    assert r.status_code == 422, r.text


def test_upload_decompression_bomb_rejected(client, tmp_path, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "max_raster_values", 1_000_000)
    p = tmp_path / "bomb.tif"
    with rasterio.open(p, "w", driver="GTiff", width=1000, height=1000, count=2, dtype="uint8", crs="EPSG:4326",
                       transform=from_origin(69, 41.5, 0.0001, 0.0001), compress="deflate", tiled=True) as ds:
        ds.write(np.zeros((2, 1000, 1000), "uint8"))
    assert p.stat().st_size < 100_000               # kichik fayl, ulkan raster
    r = _upload(client, "bomb.tif", p.read_bytes())
    assert r.status_code == 422 and "qiymat" in r.json()["detail"]


def test_upload_bad_dtype_rejected(client, tmp_path):
    p = tmp_path / "c.tif"
    with rasterio.open(p, "w", driver="GTiff", width=4, height=4, count=1, dtype="complex64", crs="EPSG:4326",
                       transform=from_origin(69, 41.5, 0.001, 0.001)) as ds:
        ds.write(np.zeros((1, 4, 4), "complex64"))
    r = _upload(client, "c.tif", p.read_bytes())
    assert r.status_code == 422


KML_OK = b"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark><name>A</name>
<Polygon><outerBoundaryIs><LinearRing><coordinates>69.2,41.3 69.21,41.3 69.21,41.31 69.2,41.31 69.2,41.3
</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></Document></kml>"""


def test_kml_prescan(tmp_path):
    p = tmp_path / "a.kml"
    p.write_bytes(KML_OK)
    assert kml_prescan(p, 100) == 5
    with pytest.raises(InputTooLarge):
        kml_prescan(p, 4)
    xxe = b"""<?xml version="1.0"?><!DOCTYPE kml [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><name>&x;</name><Point><coordinates>69,41</coordinates></Point></Placemark></kml>"""
    p.write_bytes(xxe)
    with pytest.raises(ValueError, match="DOCTYPE"):
        kml_prescan(p, 100)
    laughs = b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]><kml>&lol2;</kml>'
    p.write_bytes(laughs)
    with pytest.raises(ValueError):
        kml_prescan(p, 100)
    p.write_bytes(b'<OGRVRTDataSource><OGRVRTLayer name="x"><SrcDataSource>/etc/passwd</SrcDataSource>'
                  b'</OGRVRTLayer></OGRVRTDataSource>')
    with pytest.raises(ValueError, match="KML fayl emas"):
        kml_prescan(p, 100)
    p.write_bytes(b"<kml><Placemark>")
    with pytest.raises(ValueError):
        kml_prescan(p, 100)


def test_upload_kml_ok_and_xxe_rejected(client):
    r = _upload(client, "ok.kml", KML_OK, "application/vnd.google-earth.kml+xml")
    assert r.status_code == 200, r.text
    client.delete(f"/api/datasets/{r.json()['id']}")
    xxe = b"""<?xml version="1.0"?><!DOCTYPE kml [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><name>&x;</name><Point><coordinates>69,41</coordinates></Point></Placemark></kml>"""
    r = _upload(client, "xxe.kml", xxe)
    assert r.status_code == 422 and "DOCTYPE" in r.json()["detail"]
    r = _upload(client, "vrt.kml", b'<OGRVRTDataSource><OGRVRTLayer name="x"><SrcDataSource>/etc/passwd'
                                   b'</SrcDataSource></OGRVRTLayer></OGRVRTDataSource>')
    assert r.status_code == 422


def test_geojson_vertex_and_size_limits(client, monkeypatch):
    from app.config import get_settings
    ring = [[69.2 + 0.0001 * i, 41.3 + 0.00005 * (i % 2)] for i in range(2000)] + [[69.2, 41.3]]
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": {"type": "LineString", "coordinates": ring}}]}
    assert count_vertices(fc) == 2001
    monkeypatch.setattr(get_settings(), "max_vector_vertices", 1000)
    r = _upload(client, "big.geojson", json.dumps(fc).encode())
    assert r.status_code == 422 and "vertex" in r.json()["detail"]
    monkeypatch.setattr(get_settings(), "max_vector_vertices", 2_000_000)
    monkeypatch.setattr(get_settings(), "max_vector_mb", 0)
    r = _upload(client, "big.geojson", json.dumps(fc).encode())
    assert r.status_code == 413
    monkeypatch.setattr(get_settings(), "max_vector_mb", 100)
    deep = b"[" * 100_000 + b"]" * 100_000
    r = _upload(client, "deep.geojson", deep)
    assert r.status_code == 422
    with pytest.raises(InputTooLarge):
        count_vertices({"type": "GeometryCollection", "geometries": [{"type": "GeometryCollection",
                        "geometries": []}]}, max_depth=1)


def test_inline_geojson_vertex_limit_in_jobs(client, s2_dataset, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "max_vector_vertices", 50)
    ring = [[69.2 + 0.001 * math.cos(t / 10), 41.3 + 0.001 * math.sin(t / 10)] for t in range(63)]
    ring.append(ring[0])
    aoi = {"type": "Polygon", "coordinates": [ring]}
    r = client.post("/api/jobs", json={"tool_id": "raster.clip", "inputs": {"input": s2_dataset["id"], "mask": aoi},
                                       "params": {}})
    assert r.status_code == 422 and "vertex" in r.json()["detail"], r.text


def test_job_params_size_limit(client, s2_dataset):
    r = client.post("/api/jobs", json={"tool_id": "raster.calculator", "inputs": {"input": s2_dataset["id"]},
                                       "params": {"expression": "nir", "junk": "x" * 70_000}})
    assert r.status_code == 422 and "Parametrlar juda katta" in r.json()["detail"], r.text


def test_request_body_size_limit(client, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "max_json_body_mb", 0.01)       # ~10 KB
    body = json.dumps({"tool_id": "raster.calculator", "params": {"x": "y" * 20_000}})
    r = client.post("/api/jobs", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 413 and "juda katta" in r.json()["detail"]

    def gen():                                   # Content-Length'siz (chunked) — oqimda sanaladi
        for _ in range(5):
            yield b'{"a": "' + b"z" * 5000 + b'"}'
    r = client.post("/api/jobs", content=gen(), headers={"content-type": "application/json"})
    assert r.status_code == 413
    # GET so'rovlari va kichik tanalar ta'sirlanmaydi
    assert client.get("/api/health").status_code == 200


def test_origin_guard_blocks_foreign_writes(client):
    r = client.post("/api/projects", json={"name": "csrf"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/datasets/upload", files={"file": ("a.geojson", b"{}", "application/json")},
                    headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/projects", json={"name": "csrf ok"}, headers={"Origin": "http://localhost:3000"})
    assert r.status_code in (200, 201), r.text
    client.delete(f"/api/projects/{r.json()['id']}", headers={"Origin": "http://localhost:3000"})
    # shu serverning o'zi (/docs) va Origin'siz mijozlar (curl) — ruxsat
    r = client.post("/api/projects", json={"name": "same"}, headers={"Origin": "http://testserver"})
    assert r.status_code in (200, 201)
    client.delete(f"/api/projects/{r.json()['id']}")
    # GET va preflight (OPTIONS) to'silmaydi
    assert client.get("/api/health", headers={"Origin": "https://evil.example"}).status_code == 200
    pf = client.options("/api/projects", headers={"Origin": "http://localhost:3000",
                                                   "Access-Control-Request-Method": "POST"})
    assert pf.status_code == 200 and pf.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_download_path_traversal(client):
    for bad in ("../../etc/passwd", "..%2F..%2Fetc%2Fpasswd", "%2e%2e"):
        r = client.get(f"/api/datasets/{bad}/download")
        assert r.status_code in (404, 422), (bad, r.status_code)


# ====================================================================== raster kalkulyator
@pytest.mark.parametrize("expr,ok", [
    ("9**9**9", True), ("1e308**1e308", True), ("nir**1e308", True), ("exp(exp(exp(nir*1000)))", True),
    ("nir/0", True), ("9" * 999, False), ("1e999", False), ("-" * 500 + "nir", False),
    ("(" * 300 + "nir" + ")" * 300, False), ("sqrt(" * 100 + "nir" + ")" * 100, False),
    ("nir.__class__", False), ("__import__('os')", False), ("[x for x in nir]", False), ("nir[0]", False),
    ("(lambda: 1)()", False), ("f'{nir}'", False), ("'a'*10", False), ("(a:=nir)", False), ("1j*nir", False),
    ("nir if nir else red", False), ("__builtins__", False), ("nir@red", False), ("log(x=nir)", False),
])
def test_calculator_nasty_expressions(expr, ok):
    bands = {"nir": np.random.rand(20, 20).astype("float32"), "red": np.random.rand(20, 20).astype("float32")}
    t = time.perf_counter()
    if ok:
        out = evaluate(expr, bands)
        assert out.dtype == np.float32 and out.shape == (20, 20)
    else:
        with pytest.raises(CalcError):
            evaluate(expr, bands)
    assert time.perf_counter() - t < 1.0


def test_real_reader_closes_from_other_thread():
    """Reader bir oqimda ochilib, boshqasida yopilganda EnvError bo'lmasligi kerak (LRU chiqarish holati)."""
    box: dict = {}
    t = threading.Thread(target=lambda: box.setdefault("r", tc._open_reader(str(S2_2025))))
    t.start()
    t.join()
    errs = []

    def close():
        try:
            box["r"].close()
        except Exception as e:  # noqa: BLE001
            errs.append(e)
    t = threading.Thread(target=close)
    t.start()
    t.join()
    assert not errs, errs


def test_low_zoom_tiles_fast_and_placed(client, s2_dataset):
    """Past zoomda (z0–z11) tile tez chiziladi va raster o'z joyida (HEAD'da z6 > 15 s, z0 > 3 daqiqa edi)."""
    from PIL import Image
    from rasterio.warp import transform_bounds
    with rasterio.open(S2_2025) as ds:
        l, b, r_, t = transform_bounds(ds.crs, "EPSG:3857", *ds.bounds, densify_pts=21)
    R = 20037508.342789244
    did = s2_dataset["id"]
    q = "?bands=red,green,blue&min=0,0,0&max=0.3,0.3,0.3"
    for z in (0, 3, 6, 8, 10, 11):
        x, y = _tile(69.26, 41.315, z)
        t0 = time.perf_counter()
        resp = client.get(f"/api/datasets/{did}/tiles/{z}/{x}/{y}.png{q}")
        dt = time.perf_counter() - t0
        assert resp.status_code == 200, (z, resp.status_code)
        assert dt < 5, (z, dt)
        a = np.asarray(Image.open(io.BytesIO(resp.content)))
        ys, xs = np.nonzero(a[..., 3])
        assert len(xs) > 0, z
        # kutilgan joy: raster chegarasi (EPSG:3857) shu tile piksellarida
        size = 2 * R / 2 ** z
        tl, tt = -R + x * size, R - y * size
        res = size / 256
        ex0, ex1 = max(0, (l - tl) / res), min(256, (r_ - tl) / res)
        ey0, ey1 = max(0, (tt - t) / res), min(256, (tt - b) / res)
        tol = 2.5
        assert abs(xs.min() - ex0) <= tol and abs(xs.max() + 1 - ex1) <= tol, (z, xs.min(), xs.max(), ex0, ex1)
        assert abs(ys.min() - ey0) <= tol and abs(ys.max() + 1 - ey1) <= tol, (z, ys.min(), ys.max(), ey0, ey1)


def test_supervisor_schedules_cleanup(monkeypatch):
    from app.config import get_settings
    from app.jobs import cleanup, worker
    calls = []
    monkeypatch.setattr(cleanup, "run_cleanup", lambda **kw: calls.append(kw))
    sup = worker.Supervisor()
    monkeypatch.setattr(get_settings(), "cleanup_interval_min", 0)
    assert sup.maybe_cleanup(time.monotonic() + 10_000) is False          # 0 — o'chirilgan
    monkeypatch.setattr(get_settings(), "cleanup_interval_min", 5)
    now = time.monotonic()
    assert sup.maybe_cleanup(now) is False                                # birinchisi 2 daqiqadan keyin
    assert sup.maybe_cleanup(now + 121) is True
    sup._cleanup_thread.join(5)
    assert len(calls) == 1
    assert sup.maybe_cleanup(now + 122) is False                          # keyingisi 5 daqiqadan keyin
    assert sup.maybe_cleanup(now + 121 + 301) is True
    sup._cleanup_thread.join(5)
    assert len(calls) == 2
