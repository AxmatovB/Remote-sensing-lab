"""O'quv namunalari API testlari (QA-M3): to'plam CRUD, geometriya/sinf tekshiruvi, xulosa ogohlantirishlari,
vektor datasetga eksport/import va real Sentinel-2 fiksturasida Random Forest'ni boshidan oxirigacha ishga tushirish.

Testlar tests/unit/test_api.py bilan bir xil fiksturalarni ishlatadi (alohida `rslab_test_backend` bazasi,
vaqtinchalik storage, alohida worker jarayoni, /api/datasets/upload orqali yuklangan real S2 L2A fiksturasi).
"""
from __future__ import annotations

import numpy as np
import pytest
import rasterio
from pyproj import Transformer
from scipy import ndimage

from tests.conftest import S2_2025, wait_job

# Toshkent markazidagi kichik kvadratlar (EPSG:4326, ~ 100 m)
def sq(lon: float, lat: float, d: float = 0.001) -> dict:
    return {"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}


def feat(geom: dict, code) -> dict:
    return {"type": "Feature", "properties": {"class_code": code}, "geometry": geom}


@pytest.fixture()
def tset(client):
    r = client.post("/api/training-sets", json={"name": "Test to'plami"})
    assert r.status_code == 201, r.text
    s = r.json()
    yield s
    client.delete(f"/api/training-sets/{s['id']}")


# ------------------------------------------------------------------ CRUD
def test_set_crud_and_default_classes(client):
    r = client.post("/api/training-sets", json={"name": "Toshkent namunalari"})
    assert r.status_code == 201, r.text
    s = r.json()
    assert [(c["code"], c["name"], c["color"]) for c in s["classes"]] == [
        (1, "Suv", "#2b6cb0"), (2, "O'simlik", "#2f855a"), (3, "Shahar hududi", "#c53030"),
        (4, "Ochiq tuproq", "#b7791f"), (5, "Qishloq xo'jaligi", "#d69e2e")]
    assert s["samples"] == 0 and s["export_stale"] is True
    sid = s["id"]
    assert client.get(f"/api/training-sets/{sid}").json()["name"] == "Toshkent namunalari"
    assert any(x["id"] == sid for x in client.get("/api/training-sets").json()["items"])

    classes = s["classes"]
    classes[1] = {"code": 2, "name": "Yashil hudud", "color": "#22AA44"}
    classes.append({"code": 12, "name": "Bulut", "color": "#ffffff"})
    r = client.patch(f"/api/training-sets/{sid}", json={"name": "Yangi nom", "classes": classes})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["name"] == "Yangi nom"
    assert {c["code"]: c["name"] for c in p["classes"]}[2] == "Yashil hudud"
    assert {c["code"]: c["color"] for c in p["classes"]}[2] == "#22aa44"
    assert [c["code"] for c in p["classes"]] == [1, 2, 3, 4, 5, 12]

    bad = [
        ([{"code": 1, "name": "A", "color": "#000000"}, {"code": 1, "name": "B", "color": "#111111"}], "takrorlangan"),
        ([{"code": 0, "name": "A", "color": "#000000"}], "1 dan 255"),
        ([{"code": 256, "name": "A", "color": "#000000"}], "1 dan 255"),
        ([{"code": 1, "name": "A", "color": "qizil"}], "#rrggbb"),
        ([{"code": 1, "name": "", "color": "#000000"}], "nomi"),
        ([{"code": 1, "name": "A", "color": "#000000"}, {"code": 2, "name": "a", "color": "#111111"}], "noyob"),
        ([], "bo'sh"),
    ]
    for cl, word in bad:
        r = client.patch(f"/api/training-sets/{sid}", json={"classes": cl})
        assert r.status_code == 422, (cl, r.text)
        assert word in r.json()["detail"], r.json()["detail"]

    assert client.delete(f"/api/training-sets/{sid}").status_code == 204
    assert client.get(f"/api/training-sets/{sid}").status_code == 404
    assert client.get("/api/training-sets/yoq").status_code == 404


# ------------------------------------------------------------------ namunalar va tekshiruv
def test_samples_validation(client, tset):
    sid = tset["id"]
    url = f"/api/training-sets/{sid}/samples"
    r = client.post(url, json=feat(sq(69.24, 41.30), 2))
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["properties"]["class_code"] == 2 and f["properties"]["class_name"] == "O'simlik"
    # 0.001° x 0.001° Toshkentda ≈ 84 m x 111 m ≈ 0.93 ga (geodezik)
    assert 0.85 < f["properties"]["area_ha"] < 1.0
    assert f["properties"]["fixed"] is False
    # nuqta (top-level class_code bilan)
    r = client.post(url, json={"geometry": {"type": "Point", "coordinates": [69.25, 41.31]}, "class_code": 3})
    assert r.status_code == 201, r.text
    assert r.json()["properties"]["area_ha"] is None
    # o'zini kesib o'tgan poligon (bowtie) — make_valid bilan tuzatiladi
    bowtie = {"type": "Polygon", "coordinates": [[[69.26, 41.30], [69.262, 41.302], [69.262, 41.30], [69.26, 41.302],
                                                  [69.26, 41.30]]]}
    r = client.post(url, json=feat(bowtie, 1))
    assert r.status_code == 201, r.text
    assert r.json()["properties"]["fixed"] is True and "make_valid" in r.json()["properties"]["message"]
    assert r.json()["geometry"]["type"] == "MultiPolygon"

    errors = [
        (feat(sq(69.24, 41.30), 7), "bu to'plamda yo'q"),                     # noma'lum sinf
        (feat(sq(69.24, 41.30), 0), "1 dan 255"),
        (feat(sq(69.24, 41.30), "suv"), "butun son"),
        (feat(sq(69.24, 41.30), True), "butun son"),
        ({"type": "Feature", "properties": {}, "geometry": sq(69.24, 41.30)}, "class_code berilmagan"),
        (feat({"type": "LineString", "coordinates": [[69.2, 41.3], [69.3, 41.3]]}, 1), "Polygon"),
        (feat({"type": "Polygon", "coordinates": [[[200, 41], [201, 41], [201, 42], [200, 41]]]}, 1), "EPSG:4326"),
        (feat({"type": "Polygon", "coordinates": [[[69.2, 41.3], [69.21, 41.3], [69.22, 41.3], [69.2, 41.3]]]}, 1),
         "maydoni nol"),                                                         # barcha uchlar bitta chiziqda
        (feat({"type": "Polygon", "coordinates": [[[69.2, 41.3]]]}, 1), "o'qilmadi"),
        (feat({"type": "Polygon", "coordinates": [[[60, 38], [70, 38], [70, 44], [60, 44], [60, 38]]]}, 1), "juda katta"),
        ({"class_code": 1}, "geometriyasi berilmagan"),
    ]
    for body, word in errors:
        r = client.post(url, json=body)
        assert r.status_code == 422, (body, r.text)
        assert word in r.json()["detail"], (word, r.json()["detail"])

    fc = client.get(url).json()
    assert fc["type"] == "FeatureCollection" and len(fc["features"]) == 3
    s = client.get(f"/api/training-sets/{sid}").json()
    assert (s["samples"], s["polygons"], s["points"]) == (3, 2, 1)

    # namunasi bor sinfni o'chirib bo'lmaydi; nomini o'zgartirsa namunalardagi class_name ham yangilanadi
    cl = [c for c in s["classes"] if c["code"] != 2]
    r = client.patch(f"/api/training-sets/{sid}", json={"classes": cl})
    assert r.status_code == 422 and "o'chirib bo'lmaydi" in r.json()["detail"]
    cl = [dict(c, name="Daraxtzor") if c["code"] == 2 else c for c in s["classes"]]
    assert client.patch(f"/api/training-sets/{sid}", json={"classes": cl}).status_code == 200
    names = {f["properties"]["class_code"]: f["properties"]["class_name"] for f in client.get(url).json()["features"]}
    assert names[2] == "Daraxtzor"

    # o'chirish
    sample_id = fc["features"][0]["id"]
    assert client.delete(f"{url}/{sample_id}").status_code == 204
    assert client.delete(f"{url}/{sample_id}").status_code == 404
    assert client.delete(f"{url}/yoq").status_code == 404
    assert len(client.get(url).json()["features"]) == 2


def test_summary_warnings(client, tset):
    sid = tset["id"]
    url = f"/api/training-sets/{sid}/samples"
    sm = client.get(f"/api/training-sets/{sid}/summary").json()
    assert sm["ready"] is False and sm["warnings"][0]["code"] == "empty"

    assert client.post(url, json=feat(sq(69.24, 41.30), 1)).status_code == 201
    sm = client.get(f"/api/training-sets/{sid}/summary").json()
    assert sm["ready"] is False
    assert "few_classes" in {w["code"] for w in sm["warnings"]}

    # ikkinchi sinf: bitta katta poligon (o'simlik), birinchisi bilan ustma-ust
    assert client.post(url, json=feat(sq(69.2405, 41.3005, 0.01), 2)).status_code == 201
    sm = client.get(f"/api/training-sets/{sid}/summary").json()
    assert sm["ready"] is True
    codes = [w["code"] for w in sm["warnings"]]
    single = [w for w in sm["warnings"] if w["code"] == "single_sample"]
    assert {w["class_code"] for w in single} == {1, 2}
    assert all("avtokorrelyatsiya" in w["message"] and "train/test" in w["message"] for w in single)
    assert "overlap" in codes and "imbalance" in codes
    assert all(w["level"] == "warning" for w in single)
    by = {c["code"]: c for c in sm["classes"]}
    assert by[1]["polygons"] == 1 and by[2]["polygons"] == 1 and by[3]["samples"] == 0
    assert by[2]["area_ha"] > 50 * by[1]["area_ha"]
    assert sm["totals"]["classes_with_samples"] == 2

    # sinf 1 ga yana ikki poligon (alohida joylarda) — "single_sample" yo'qoladi, "few_samples" (info) qoladi
    for lon in (69.21, 69.28):
        assert client.post(url, json=feat(sq(lon, 41.33), 1)).status_code == 201
    sm = client.get(f"/api/training-sets/{sid}/summary").json()
    w1 = [w for w in sm["warnings"] if w["class_code"] == 1]
    assert [w["code"] for w in w1] == ["few_samples"] and w1[0]["level"] == "info"
    # juda kichik poligon (< 1 piksel)
    assert client.post(url, json=feat(sq(69.29, 41.29, 0.00005), 2)).status_code == 201
    sm = client.get(f"/api/training-sets/{sid}/summary").json()
    assert any(w["code"] == "tiny_polygons" and w["class_code"] == 2 for w in sm["warnings"])


def test_export_reuse_and_import(client, tset):
    sid = tset["id"]
    url = f"/api/training-sets/{sid}/samples"
    r = client.post(f"/api/training-sets/{sid}/export", json={})
    assert r.status_code == 422 and "namuna yo'q" in r.json()["detail"]
    client.post(url, json=feat(sq(69.24, 41.30), 1))
    client.post(url, json=feat(sq(69.26, 41.31), 2))
    client.post(url, json={"geometry": {"type": "Point", "coordinates": [69.27, 41.32]}, "class_code": 5})

    r = client.post(f"/api/training-sets/{sid}/export", json={})
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["reused"] is False and e["features"] == 3
    d = e["dataset"]
    assert d["kind"] == "vector" and d["format"] == "GeoJSON" and d["crs"] == "EPSG:4326"
    assert d["provenance"]["source"] == "user_training" and d["provenance"]["real"] is False
    assert d["provenance"]["demo"] is False and d["provenance"]["training_set_id"] == sid
    assert "qo'lda" in d["provenance"]["note"]
    assert {c["value"]: c["color"] for c in d["style"]["classes"]}[1] == "#2b6cb0"
    lon0, lat0, lon1, lat1 = d["bounds_lonlat"]
    assert lon0 == pytest.approx(69.24) and lat1 == pytest.approx(41.32)
    # dataset qatori va fayli: /datasets orqali ham ko'rinadi
    assert client.get(f"/api/datasets/{d['id']}").json()["name"].endswith("(o'quv namunalari)")
    fc = client.get(f"/api/datasets/{d['id']}/geojson").json()
    props = sorted((f["properties"]["class_code"], f["properties"]["class_name"]) for f in fc["features"])
    assert props == [(1, "Suv"), (2, "O'simlik"), (5, "Qishloq xo'jaligi")]
    assert all("area_ha" in f["properties"] for f in fc["features"])
    assert client.get(f"/api/training-sets/{sid}/geojson").json()["features"][0]["properties"]["class_code"] == 1
    s = client.get(f"/api/training-sets/{sid}").json()
    assert s["export_dataset_id"] == d["id"] and s["export_stale"] is False

    # o'zgarmagan to'plam — o'sha dataset; o'zgarsa — yangisi
    e2 = client.post(f"/api/training-sets/{sid}/export", json={}).json()
    assert e2["reused"] is True and e2["dataset"]["id"] == d["id"]
    client.post(url, json=feat(sq(69.25, 41.29), 3))
    assert client.get(f"/api/training-sets/{sid}").json()["export_stale"] is True
    e3 = client.post(f"/api/training-sets/{sid}/export", json={"name": "Mening namunalarim"}).json()
    assert e3["reused"] is False and e3["dataset"]["id"] != d["id"] and e3["features"] == 4
    assert e3["dataset"]["name"] == "Mening namunalarim"

    # import: boshqa to'plamga, kodi to'plamda yo'q sinf avtomatik qo'shiladi
    other = client.post("/api/training-sets", json={"name": "Import", "classes": [
        {"code": 1, "name": "Water", "color": "#0000ff"}]}).json()
    try:
        r = client.post(f"/api/training-sets/{other['id']}/import", json={"dataset_id": e3["dataset"]["id"]})
        assert r.status_code == 200, r.text
        im = r.json()
        assert im["imported"] == 4 and im["skipped"] == {"no_class": 0, "bad_class": 0, "geometry": 0}
        assert sorted(c["code"] for c in im["added_classes"]) == [2, 3, 5]
        assert {c["code"]: c["name"] for c in im["set"]["classes"]} == {
            1: "Water", 2: "O'simlik", 3: "Shahar hududi", 5: "Qishloq xo'jaligi"}
        assert (im["set"]["polygons"], im["set"]["points"]) == (3, 1)
        src = {f["properties"]["source"] for f in client.get(f"/api/training-sets/{other['id']}/samples").json()["features"]}
        assert src == {f"dataset:{e3['dataset']['id']}"}
        # replace=true — avvalgilari o'chiriladi
        im = client.post(f"/api/training-sets/{other['id']}/import",
                         json={"dataset_id": e3["dataset"]["id"], "replace": True}).json()
        assert im["set"]["samples"] == 4
        # raster dataset yoki noto'g'ri id — 422
        assert client.post(f"/api/training-sets/{other['id']}/import", json={"dataset_id": "x"}).status_code == 422
    finally:
        client.delete(f"/api/training-sets/{other['id']}")
    assert client.delete(f"/api/datasets/{d['id']}").status_code == 204


def test_import_rejects_raster(client, tset, s2_dataset):
    r = client.post(f"/api/training-sets/{tset['id']}/import", json={"dataset_id": s2_dataset["id"]})
    assert r.status_code == 422 and "raster" in r.json()["detail"]


# ------------------------------------------------------------------ boshidan oxirigacha: chizilgan namunalar → RF
def scl_polygons(path, scl_value: int, n: int, r: int = 2) -> list[dict]:
    """FAQAT TEST UCHUN yorliqlar: real fiksturaning SCL (Sentinel-2 Scene Classification, 'qa' kanali) qatlamida
    (2r+1)×(2r+1) oynasi to'liq `scl_value` bo'lgan joylardan bir-biridan uzoq `n` ta kvadrat poligon (EPSG:4326).

    Bu foydalanuvchi xaritada chizadigan namunalarning o'rnini bosadi. SCL — ESA Sen2Cor'ning avtomatik sinflashi
    (4 vegetation, 5 not vegetated, 6 water); u ground truth emas, faqat API → worker → RF zanjirini real
    piksellarda tekshirish uchun ishlatiladi.
    """
    with rasterio.open(path) as src:
        qa = src.read(src.descriptions.index("qa") + 1)
        t, crs = src.transform, src.crs
    ok = ndimage.minimum_filter((qa == scl_value).astype(np.uint8), 2 * r + 1) == 1
    rows, cols = np.nonzero(ok)
    order = np.random.default_rng(0).permutation(rows.size)
    picks: list[tuple[int, int]] = []
    gap = 2 * (2 * r + 1)          # oynalar ustma-ust tushmaydi va orasida kamida bitta oyna bor
    for i in order:
        a, b = int(rows[i]), int(cols[i])
        if all(max(abs(a - x), abs(b - y)) > gap for x, y in picks):
            picks.append((a, b))
            if len(picks) == n:
                break
    tf = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    polys = []
    for a, b in picks:
        # oynaning tashqi chegarasidan 2 m ichkarida — faqat shu (2r+1)² piksel markazlari poligon ichida
        x0, x1 = t.c + (b - r) * t.a + 2, t.c + (b + r + 1) * t.a - 2
        y1, y0 = t.f + (a - r) * t.e - 2, t.f + (a + r + 1) * t.e + 2
        ring = [tf.transform(x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))]
        polys.append({"type": "Polygon", "coordinates": [[[round(lo, 8), round(la, 8)] for lo, la in ring]]})
    return polys


def test_random_forest_with_drawn_samples(client, worker, s2_dataset):
    classes = [{"code": 1, "name": "Suv (SCL 6)", "color": "#2b6cb0"},
               {"code": 2, "name": "O'simlik (SCL 4)", "color": "#2f855a"},
               {"code": 3, "name": "O'simliksiz yuza (SCL 5)", "color": "#c53030"}]
    s = client.post("/api/training-sets", json={"name": "SCL test yorliqlari", "classes": classes}).json()
    sid = s["id"]
    try:
        for code, scl in ((1, 6), (2, 4), (3, 5)):
            polys = scl_polygons(S2_2025, scl, 5)
            assert len(polys) == 5, f"SCL {scl}: yetarli bir jinsli joy topilmadi"
            for g in polys:
                r = client.post(f"/api/training-sets/{sid}/samples", json=feat(g, code))
                assert r.status_code == 201, r.text
                assert r.json()["properties"]["fixed"] is False
        sm = client.get(f"/api/training-sets/{sid}/summary").json()
        assert sm["ready"] is True and sm["totals"]["polygons"] == 15
        assert not [w for w in sm["warnings"] if w["level"] in ("error", "warning")], sm["warnings"]
        # 5×5 piksel oyna ichidagi poligon (46 m × 46 m) ≈ 0.21 ga
        assert all(0.15 < c["area_ha"] / c["polygons"] < 0.25 for c in sm["classes"])

        d = client.post(f"/api/training-sets/{sid}/export", json={}).json()["dataset"]
        r = client.post("/api/jobs", json={"tool_id": "classify.random_forest",
                                           "inputs": {"raster": s2_dataset["id"], "training": d["id"]},
                                           "params": {"n_trees": 40, "bands": ["blue", "green", "red", "nir", "swir16", "swir22"]}})
        assert r.status_code == 200, r.text
        j = wait_job(client, r.json()["id"], timeout=120)
        assert j["status"] == "done", (j.get("error"), j.get("log"))
        acc = j["result"]["report"]["accuracy"]
        m = np.array(acc["matrix"])
        assert m.shape == (3, 3) and acc["labels"] == [1, 2, 3]
        assert m.sum() == acc["n"] > 0
        assert acc["split"] == "polygon"                  # har sinfda 5 poligon — poligon bo'yicha bo'linish
        assert acc["overall_accuracy"] == pytest.approx(np.trace(m) / m.sum(), abs=1e-6)
        # SCL yorliqlari ground truth emas (masalan, bitta "suv" oynasi RF'da o'simlik deb chiqishi mumkin —
        # sayoz/o'tli suv havzasi), shuning uchun chegara yumshoq: tasodifiy (1/3) dan ancha yuqori bo'lishi kerak
        assert acc["overall_accuracy"] > 0.6
        assert acc["names"] == ["Suv (SCL 6)", "O'simlik (SCL 4)", "O'simliksiz yuza (SCL 5)"]
        out = j["result"]["outputs"]["classes"]
        cls = client.get(f"/api/datasets/{out}").json()
        assert {c["label"] for c in cls["style"]["classes"]} >= {"Suv (SCL 6)", "O'simlik (SCL 4)"}
        # M5: sinf ranglari to'plamdagi ranglardan (LANDCOVER palitrasidan emas)
        want = {c["code"]: c["color"] for c in classes}
        got = {c["value"]: c["color"].lower() for c in cls["style"]["classes"]}
        assert {k: got[k] for k in got if k in want} == {k: want[k] for k in got if k in want}
    finally:
        client.delete(f"/api/training-sets/{sid}")
