"""1. Health va Processing Toolbox spetsifikatsiyalari."""
from __future__ import annotations

from .conftest import is_uzbek

EXPECTED_MODULES = {"app.tools.data", "app.tools.raster", "app.tools.enhance", "app.tools.indices",
                    "app.tools.classification", "app.tools.change", "app.tools.vector", "app.tools.statistics"}
EXPECTED_CATEGORIES = {"Data", "Raster Analysis", "Image Enhancement", "Spectral Indices", "Classification",
                       "Change Detection", "Vector Analysis", "Geometry", "Conversion", "Statistics"}


def test_health_components(api):
    h = api.get("/health").json()
    assert h["status"] == "ok", h
    assert h["db"]["ok"] is True
    assert h["db"]["postgis"], "PostGIS versiyasi qaytmadi"
    assert h["storage"]["ok"] is True
    assert h["worker"]["ok"] is True, h["worker"]
    sup = h["worker"]["supervisors"][0]
    assert sup["age_s"] < 30
    assert sup["info"]["alive"] == sup["info"]["workers"] == h["limits"]["workers"]
    assert set(h["tools"]["available"]) == EXPECTED_MODULES
    assert h["tools"]["unavailable"] == {}
    assert h["tools"]["tool_count"] == 48


def test_tools_list_48_with_edu_and_uzbek(api):
    tools = api.get("/tools").json()
    assert len(tools) == 48
    ids = [t["id"] for t in tools]
    assert len(set(ids)) == 48
    assert {t["category"] for t in tools} == EXPECTED_CATEGORIES
    problems = []
    for t in tools:
        e = t.get("edu") or {}
        for k in ("what", "why", "limitations"):
            if not (e.get(k) or "").strip():
                problems.append(f"{t['id']}: edu.{k} bo'sh")
        if not (e.get("formula") or e.get("interpretation")):
            problems.append(f"{t['id']}: edu.formula/interpretation yo'q")
        if not is_uzbek(t["name"] + " " + t["description"] + " " + e.get("what", "")):
            problems.append(f"{t['id']}: nom/tavsif o'zbekcha emas: {t['name']}")
        for p in t["params"]:
            if not p.get("label"):
                problems.append(f"{t['id']}.{p['name']}: label yo'q")
        assert t["outputs"], t["id"]
    assert not problems, "\n".join(problems)


def test_tool_get_and_404(api):
    assert api.get("/tools/indices.ndvi").json()["id"] == "indices.ndvi"
    r = api.get("/tools/yoq.tool")
    assert r.status_code == 404 and is_uzbek(r.json()["detail"])


def test_reference_endpoints(api):
    sat = api.get("/reference/satellites").json()
    assert {"satellites", "sources", "bands"} <= set(sat)
    ind = api.get("/reference/indices").json()
    assert {"ndvi", "ndwi", "mndwi", "ndbi", "savi", "evi", "nbr"} <= set(ind)
    comp = api.get("/reference/composites").json()
    assert "sentinel-2-l2a" in comp and "landsat-c2-l2" in comp
    cols = api.get("/catalog/collections").json()
    assert any(c["id"] == "sentinel-2-l2a" for c in cols)
