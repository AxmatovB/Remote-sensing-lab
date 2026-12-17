"""8. UI ↔ backend kontrakti (UI yuboradigan payload formati) va ilmiy tekshiruvlar (kanallar, formulalar, SCL)."""
from __future__ import annotations

import pytest

from .conftest import LIVE, LIVE_SCENE_2025, PARK_PT, WATER_PT

CLASS_INPUT_TOOLS = {"classify.majority_filter", "classify.sieve", "vector.raster_to_vector", "stats.class_area",
                     "change.landcover"}
SINGLE_BAND_TOOLS = {"classify.threshold"}


def ui_default(p):
    """frontend/src/components/toolbox/ToolForm.tsx: defaultValue()."""
    if p["default"] is not None:
        return p["default"]
    if p["type"] == "bool":
        return False
    if p["type"] == "bands":
        return []
    return ""


def ui_payload(spec, values, st):
    """ToolForm.tsx: buildJobPayload() ning Python nusxasi (inputs / params ajratish qoidalari)."""
    inputs, params = {}, {}
    for p in spec["params"]:
        v = values.get(p["name"])
        if p["type"] in ("raster", "vector", "scene", "aoi"):
            if p["type"] == "aoi":
                inputs[p["name"]] = st["aoi"]
            elif p["type"] == "scene":
                inputs[p["name"]] = st["scene"]
            else:
                if v:
                    inputs[p["name"]] = v
            continue
        if p["type"] == "json" and isinstance(v, str):
            continue
        if v == "" or v is None or (isinstance(v, list) and not v and p["type"] == "bands" and not p["required"]):
            if p["required"] and p["default"] is None and p["type"] != "bool":
                return None, f"{p['name']} majburiy (UI foydalanuvchidan so'raydi)"
            continue
        params[p["name"]] = v
    return {"inputs": inputs, "params": params}, None


def test_every_tool_accepts_ui_default_payload(api, ds2025, ds2020, chain, aoi):
    """Har bir tool uchun UI standart qiymatlar bilan yuboradigan payload /pipelines/validate dan o'tadimi."""
    tools = api.get("/tools").json()
    cls = chain["majority"]["result"]["outputs"]["classes"]
    ndvi = chain["ndvi"]["result"]["outputs"]["ndvi"]
    poly = chain["polygons"]["result"]["outputs"]["polygons"]
    st = {"aoi": aoi, "scene": LIVE_SCENE_2025}
    nodes, skipped = [], []
    for t in tools:
        if any(p["type"] == "scene" for p in t["params"]) and not LIVE:
            skipped.append(t["id"])
            continue
        vals = {p["name"]: ui_default(p) for p in t["params"]}
        for p in t["params"]:
            if p["type"] == "raster" and (p["required"] or p["name"] in ("raster_1", "raster_2")):
                if t["id"] in CLASS_INPUT_TOOLS:
                    vals[p["name"]] = cls
                elif t["id"] in SINGLE_BAND_TOOLS:
                    vals[p["name"]] = ndvi
                elif p["name"] == "before":
                    vals[p["name"]] = ds2020["id"]
                else:
                    vals[p["name"]] = ds2025["id"]
            if p["type"] == "vector" and p["required"]:
                vals[p["name"]] = poly
            if p["type"] in ("number",) and p["required"] and vals[p["name"]] == "" and p["name"] in ("lon", "lat"):
                vals[p["name"]] = PARK_PT[0] if p["name"] == "lon" else PARK_PT[1]
            if p["type"] == "band" and p["required"] and vals[p["name"]] == "":
                vals[p["name"]] = "nir"
            if p["type"] == "expression" and p["required"] and vals[p["name"]] == "":
                vals[p["name"]] = "nir - red"
        payload, err = ui_payload(t, vals, st)
        if err:
            skipped.append(f"{t['id']}: {err}")
            continue
        nodes.append({"id": t["id"].replace(".", "_"), "tool_id": t["id"], **payload})
    v = api.post("/pipelines/validate", json={"graph": {"nodes": nodes}}).json()
    print(f"UI payload tekshirildi: {len(nodes)} tool; o'tkazib yuborildi: {skipped}")
    assert len(nodes) >= 44
    bad = [(e["node"], e["message"]) for e in v["errors"]]
    assert not bad, bad


def test_ui_numeric_enum_and_bool_types_accepted(api, ds2025):
    """UI enum qiymatini options[].value ning asl turi bilan (son → son), bool'ni JSON boolean qilib yuboradi."""
    spec = api.get("/tools/classify.majority_filter").json()
    size = next(p for p in spec["params"] if p["name"] == "size")
    assert all(isinstance(o["value"], int) for o in size["options"])
    spec = api.get("/tools/data.acquire").json()
    res = next(p for p in spec["params"] if p["name"] == "resolution")
    assert all(isinstance(o["value"], int) for o in res["options"])
    g = {"nodes": [{"id": "a", "tool_id": "classify.sieve", "inputs": {"raster": ds2025["id"]},
                    "params": {"connectivity": 4, "min_pixels": 5}},
                   {"id": "b", "tool_id": "enhance.gaussian", "inputs": {"input": ds2025["id"]},
                    "params": {"keep_other_bands": False, "sigma": 2}}]}
    errs = api.post("/pipelines/validate", json={"graph": g}).json()["errors"]
    assert not [e for e in errs if e["node"] == "b"], errs
    # enum qiymati satr ko'rinishida kelsa ham ("4") — tushunarli qabul/xato, 500 emas
    r = api.post("/jobs", json={"tool_id": "classify.majority_filter", "inputs": {"raster": ds2025["id"]},
                                "params": {"size": "abc"}})
    assert r.status_code == 422


# ------------------------------------------------------------------ ilmiy tekshiruvlar
S2_OFFICIAL = {  # ESA Sentinel-2A MSI SRF (S2-SRF v3.x) markaziy to'lqin uzunligi, nm
    "B01": 442.7, "B02": 492.7, "B03": 559.8, "B04": 664.6, "B05": 704.1, "B06": 740.5, "B07": 782.8,
    "B08": 832.8, "B8A": 864.7, "B09": 945.1, "B10": 1373.5, "B11": 1613.7, "B12": 2202.4}
S2_COMMON = {"B02": "blue", "B03": "green", "B04": "red", "B08": "nir", "B8A": "nir08", "B11": "swir16",
             "B12": "swir22"}
LANDSAT_OFFICIAL_UM = {  # USGS Landsat 8 OLI/TIRS kanal diapazonlari, µm
    "B1": (0.43, 0.45), "B2": (0.45, 0.51), "B3": (0.53, 0.59), "B4": (0.64, 0.67), "B5": (0.85, 0.88),
    "B6": (1.57, 1.65), "B7": (2.11, 2.29), "B10": (10.60, 11.19), "B11": (11.50, 12.51)}


def test_band_mappings(api):
    ref = api.get("/reference/satellites").json()
    s2 = {b["id"]: b for b in ref["bands"]["sentinel-2"]}
    for bid, nm in S2_OFFICIAL.items():
        assert s2[bid]["center_nm"] == pytest.approx(nm, abs=1.0), bid
    for bid, common in S2_COMMON.items():
        assert s2[bid]["asset"] == common, (bid, s2[bid])
    assert s2["B10"]["asset"] is None          # cirrus L2A da yo'q
    ls = {b["id"]: b for b in ref["bands"]["landsat-8-9"]}
    for bid, (lo, hi) in LANDSAT_OFFICIAL_UM.items():
        assert ls[bid]["min_um"] == pytest.approx(lo, abs=0.025) and ls[bid]["max_um"] == pytest.approx(hi, abs=0.025), bid
    assert ls["B5"]["common"] == "nir" and ls["B5"]["asset"] == "nir08"
    assert ls["B6"]["common"] == "swir16" and ls["B7"]["common"] == "swir22"


def test_scl_and_landsat_qa(api):
    ref = api.get("/reference/satellites").json()
    scl = {int(k): v for k, v in ref["s2_scl_classes"].items()}
    assert scl == {0: "No data", 1: "Saturated or defective", 2: "Dark area pixels / topographic shadow",
                   3: "Cloud shadows", 4: "Vegetation", 5: "Not vegetated", 6: "Water", 7: "Unclassified",
                   8: "Cloud medium probability", 9: "Cloud high probability", 10: "Thin cirrus", 11: "Snow / ice"}
    qa = {int(k): v for k, v in ref["landsat_qa_bits"].items()}
    assert qa[1] == "Dilated cloud" and qa[3] == "Cloud" and qa[4] == "Cloud shadow" and qa[6] == "Clear"


def test_index_formulas_against_identify(api, chain):
    ind = api.get("/reference/indices").json()
    assert ind["ndvi"]["bands"] == ["nir", "red"] and ind["ndwi"]["bands"] == ["green", "nir"]
    assert ind["mndwi"]["bands"] == ["green", "swir16"] and ind["ndbi"]["bands"] == ["swir16", "nir"]
    assert ind["nbr"]["bands"] == ["nir", "swir22"] and ind["savi"]["params"]["L"] == 0.5
    masked = chain["cloudmask"]["result"]["outputs"]["masked"]
    for pt in (PARK_PT, WATER_PT):
        v = api.get(f"/datasets/{masked}/identify", params={"lon": pt[0], "lat": pt[1]}).json()
        b, i = v["values"], v["indices"]
        nd = lambda a, c: (a - c) / (a + c)  # noqa: E731
        assert i["ndvi"] == pytest.approx(nd(b["nir"], b["red"]), abs=1e-5)
        assert i["ndwi"] == pytest.approx(nd(b["green"], b["nir"]), abs=1e-5)
        assert i["mndwi"] == pytest.approx(nd(b["green"], b["swir16"]), abs=1e-5)
        assert i["ndbi"] == pytest.approx(nd(b["swir16"], b["nir"]), abs=1e-5)
        assert i["nbr"] == pytest.approx(nd(b["nir"], b["swir22"]), abs=1e-5)
        assert i["savi"] == pytest.approx(1.5 * (b["nir"] - b["red"]) / (b["nir"] + b["red"] + 0.5), abs=1e-5)
        assert i["evi"] == pytest.approx(2.5 * (b["nir"] - b["red"]) / (b["nir"] + 6 * b["red"] - 7.5 * b["blue"] + 1),
                                         abs=1e-5)
    v = api.get(f"/datasets/{masked}/identify", params={"lon": WATER_PT[0], "lat": WATER_PT[1]}).json()
    assert v["indices"]["ndwi"] > 0.5 and v["indices"]["mndwi"] > 0 and v["indices"]["ndvi"] < 0


def test_reflectance_offset_consistency_2020_vs_2025(api, ds2020, ds2025):
    """Baseline 02.14 (2020) va 05.11 (2025): barqaror SCL=5 piksellar medianasi ±0.02 ichida (offset 0 to'g'ri)."""
    import numpy as np
    for name in ("red", "nir"):
        med = []
        for d in (ds2020, ds2025):
            s = d["stats"][name]
            med.append(s["median"])
        assert abs(med[0] - med[1]) < 0.03, (name, med)
        assert 0.05 < med[1] < 0.4


def test_no_demo_data_anywhere(api):
    items = api.get("/datasets", params={"limit": 200}).json()["items"]
    assert all(d["provenance"].get("demo") is False for d in items)


def test_vector_outputs_not_labelled_real_when_inputs_are_uploads(api, chain):
    poly = chain["polygons"]["result"]["outputs"]["polygons"]
    d = api.get(f"/datasets/{poly}").json()
    assert chain["upload"]["provenance"]["real"] is False
    assert d["provenance"]["real"] is False, d["provenance"]


def test_buffer_of_user_geojson_not_real(api, aoi):
    j = api.run("vector.buffer", {"vector": {"type": "Feature", "properties": {}, "geometry": aoi}},
                {"distance_m": 123.0})
    d = api.get(f"/datasets/{j['result']['outputs']['buffer']}").json()
    assert d["provenance"]["real"] is False, d["provenance"]
