"""4. Ish oqimi C: xuddi shu zanjir pipeline sifatida (/pipelines/validate + /pipelines/run), noto'g'ri pipeline,
saqlangan pipeline'ni qayta ishga tushirish (kesh)."""
from __future__ import annotations

import time

import pytest

from .conftest import is_uzbek


def ref(node, output):
    return {"node": node, "output": output}


def chain_graph(ds_id: str) -> dict:
    nodes = [
        {"id": "cm", "tool_id": "raster.cloudmask", "inputs": {"input": ds_id}, "params": {"buffer_pixels": 1}},
        {"id": "cir", "tool_id": "raster.composite", "inputs": {"input": ref("cm", "masked")}, "params": {"preset": "cir"}},
        {"id": "clahe", "tool_id": "enhance.clahe", "inputs": {"input": ref("cm", "masked")}, "params": {}},
        {"id": "ndvi", "tool_id": "indices.ndvi", "inputs": {"input": ref("cm", "masked")}, "params": {}},
        {"id": "km", "tool_id": "classify.kmeans", "inputs": {"raster": ref("cm", "masked")},
         "params": {"n_clusters": 4, "bands": ["blue", "green", "red", "nir", "swir16"]}},
        {"id": "mj", "tool_id": "classify.majority_filter", "inputs": {"raster": ref("km", "classes")}, "params": {"size": 3}},
        {"id": "vec", "tool_id": "vector.raster_to_vector", "inputs": {"raster": ref("mj", "classes")}, "params": {}},
        {"id": "area", "tool_id": "stats.class_area", "inputs": {"raster": ref("mj", "classes")}, "params": {}},
    ]
    edges = [{"id": f"e{i}", "source": v["node"], "source_output": v["output"], "target": n["id"], "target_input": k}
             for i, n in enumerate(nodes) for k, v in n["inputs"].items() if isinstance(v, dict)]
    return {"nodes": nodes, "edges": edges}


def wait_run(api, run_id, timeout=600):
    t0 = time.time()
    while True:
        st = api.get(f"/pipelines/runs/{run_id}").json()
        if st["status"] in ("done", "failed", "cancelled"):
            return st
        assert time.time() - t0 < timeout, st
        time.sleep(0.5)


def test_validate_ok(api, ds2025):
    r = api.post("/pipelines/validate", json={"graph": chain_graph(ds2025["id"])})
    assert r.status_code == 200
    assert r.json() == {"ok": True, "errors": []}


def test_validate_invalid_band_mismatch(api, ds2025):
    g = {"nodes": [
        {"id": "ndvi", "tool_id": "indices.ndvi", "inputs": {"input": ds2025["id"]}, "params": {}},
        {"id": "ndwi", "tool_id": "indices.ndwi", "inputs": {"input": ref("ndvi", "ndvi")}, "params": {}},
    ], "edges": []}
    v = api.post("/pipelines/validate", json={"graph": g}).json()
    assert v["ok"] is False
    errs = [e for e in v["errors"] if e["node"] == "ndwi"]
    assert errs, v
    assert all(is_uzbek(e["message"]) for e in errs), errs
    assert any("green" in e["message"] or "nir" in e["message"] for e in errs), errs
    # run ham xuddi shu xatolarni 422 bilan qaytaradi
    r = api.post("/pipelines/run", json={"graph": g})
    assert r.status_code == 422 and r.json()["errors"]


def test_validate_structural_errors(api, ds2025):
    cyc = {"nodes": [
        {"id": "a", "tool_id": "enhance.gamma", "inputs": {"input": ref("b", "gamma")}, "params": {}},
        {"id": "b", "tool_id": "enhance.gamma", "inputs": {"input": ref("a", "gamma")}, "params": {}},
    ]}
    v = api.post("/pipelines/validate", json={"graph": cyc}).json()
    assert not v["ok"] and any("sikl" in e["message"].lower() for e in v["errors"]), v
    bad = {"nodes": [{"id": "x", "tool_id": "yoq.tool", "inputs": {}, "params": {}},
                     {"id": "y", "tool_id": "indices.ndvi", "inputs": {}, "params": {}},
                     {"id": "z", "tool_id": "indices.ndvi", "inputs": {"input": ref("nope", "out")}, "params": {}}]}
    v = api.post("/pipelines/validate", json={"graph": bad}).json()
    nodes = {e["node"] for e in v["errors"]}
    assert {"x", "y", "z"} <= nodes, v
    assert api.post("/pipelines/validate", json={"graph": {"nodes": []}}).json()["ok"] is False


@pytest.fixture(scope="module")
def run1(api, ds2025):
    r = api.post("/pipelines/run", json={"graph": chain_graph(ds2025["id"])})
    assert r.status_code == 200, r.text
    st = r.json()
    statuses = {s["node"]: s["status"] for s in st["steps"]}
    return st, statuses, wait_run(api, st["run_id"])


def test_run_unsaved(api, run1):
    start, statuses0, st = run1
    assert st["status"] == "done", [(s["node"], s["status"], (s["job"] or {}).get("error")) for s in st["steps"]]
    # boshlanishda bog'liq qadamlar "waiting" bo'lishi kerak (cm keshda bo'lmasa)
    if statuses0["cm"] != "done":
        assert statuses0["mj"] == "waiting"
    rows = {s["node"]: s for s in st["steps"]}
    area = rows["area"]["job"]["result"]["report"]["class_areas"]
    assert len(area) == 5 and area[-1]["code"] is None
    # oraliq natijalar zanjir bo'ylab ulangan: mj kirishi = km chiqishi
    assert rows["mj"]["job"]["inputs"]["raster"] == rows["km"]["outputs"]["classes"]


def test_saved_pipeline_rerun_cached(api, ds2025, run1):
    r = api.post("/pipelines", json={"name": "E2E zanjir", "graph": chain_graph(ds2025["id"])})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["validation"]["ok"] is True
    r = api.post(f"/pipelines/{p['id']}/run", json={})
    assert r.status_code == 200, r.text
    st = wait_run(api, r.json()["run_id"])
    assert st["status"] == "done"
    assert all(s["job"]["cached"] for s in st["steps"]), [(s["node"], s["job"]["cached"]) for s in st["steps"]]
    _, _, first = run1
    a = {s["node"]: s["outputs"] for s in first["steps"]}
    b = {s["node"]: s["outputs"] for s in st["steps"]}
    assert a == b
    assert api.get(f"/pipelines/{p['id']}").json()["name"] == "E2E zanjir"
    assert api.delete(f"/pipelines/{p['id']}").status_code == 204
    assert api.get(f"/pipelines/{p['id']}").status_code == 404


def _failing_graph(ds_id):
    return {"nodes": [
        {"id": "nd", "tool_id": "indices.ndvi", "inputs": {"input": ds_id}, "params": {"lat": 41.3001}},
        {"id": "chg", "tool_id": "change.index_difference",
         "inputs": {"before": ref("nd", "ndvi"), "after": ds_id}, "params": {"index": "ndvi", "threshold": 0.137}},
        {"id": "area", "tool_id": "stats.class_area", "inputs": {"raster": ref("chg", "change")}, "params": {}},
    ]}


def test_failed_step_propagates_with_reason(api, ds2025):
    r = api.post("/pipelines/run", json={"graph": _failing_graph(ds2025["id"])})
    if r.status_code == 422:      # validatsiya xatoni oldindan topsa ham to'g'ri
        assert is_uzbek(r.json()["detail"])
        return
    st = wait_run(api, r.json()["run_id"])
    rows = {s["node"]: s for s in st["steps"]}
    assert st["status"] == "failed"
    assert rows["nd"]["status"] == "done"
    assert rows["chg"]["status"] == "failed" and is_uzbek(rows["chg"]["job"]["error"])
    assert rows["area"]["status"] == "failed" and "chg" in rows["area"]["job"]["error"]


def test_validate_catches_index_difference_band_mismatch(api, ds2025):
    v = api.post("/pipelines/validate", json={"graph": _failing_graph(ds2025["id"])}).json()
    assert v["ok"] is False
