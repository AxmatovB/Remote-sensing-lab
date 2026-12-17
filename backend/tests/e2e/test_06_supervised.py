"""6. Supervised klassifikatsiya: ESA WorldCover reference namunalari (jonli) → Random Forest → aniqlik."""
from __future__ import annotations

import numpy as np
import pytest

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def training(api, chain):
    masked = chain["cloudmask"]["result"]["outputs"]["masked"]
    j = api.wait(api.submit("classify.sample_reference", {"raster": masked}, {"n_per_class": 150}), 600)
    if j["status"] == "failed" and "WorldCover" in (j.get("error") or "") and "ulan" in (j.get("error") or ""):
        pytest.skip(f"ESA WorldCover mavjud emas: {j['error']}")
    assert j["status"] == "done", j.get("error")
    return masked, j


def test_sample_reference(api, training):
    _, j = training
    rep = j["result"]["report"]
    assert rep["summary"]["source"].startswith("ESA WorldCover")
    assert rep["summary"]["license"] == "CC BY 4.0"
    comp = {c["worldcover_code"]: c["percent"] for c in rep["worldcover_composition"]}
    assert comp.get(50, 0) > 50, "Toshkent markazi asosan Built-up bo'lishi kerak"
    assert sum(comp.values()) == pytest.approx(100, abs=0.5)
    fc = api.get(f"/datasets/{j['result']['outputs']['training']}/geojson").json()
    codes = {f["properties"]["class_code"] for f in fc["features"]}
    assert len(codes) >= 3
    assert len(fc["features"]) == rep["summary"]["points"]


def test_random_forest_accuracy_consistency(api, training):
    masked, s = training
    j = api.run("classify.random_forest", {"raster": masked, "training": s["result"]["outputs"]["training"]},
                {"n_trees": 100}, timeout=900)
    acc = j["result"]["report"]["accuracy"]
    m = np.array(acc["matrix"], dtype=float)
    n = m.sum()
    assert n == acc["n"] == acc["test_pixels"]
    oa = np.trace(m) / n
    assert acc["overall_accuracy"] == pytest.approx(oa, abs=1e-5)
    pe = (m.sum(1) * m.sum(0)).sum() / n ** 2
    assert acc["expected_agreement"] == pytest.approx(pe, abs=1e-5)
    assert acc["kappa"] == pytest.approx((oa - pe) / (1 - pe), abs=1e-5)
    assert list(m.sum(1)) == acc["row_totals"] and list(m.sum(0)) == acc["col_totals"]
    for i, pc in enumerate(acc["per_class"]):
        pa = m[i, i] / m[i].sum() if m[i].sum() else 0
        ua = m[i, i] / m[:, i].sum() if m[:, i].sum() else 0
        assert pc["producers_accuracy"] == pytest.approx(pa, abs=1e-5)
        assert pc["users_accuracy"] == pytest.approx(ua, abs=1e-5)
        assert pc["omission_error"] == pytest.approx(1 - pa, abs=1e-5)
        assert pc["commission_error"] == pytest.approx(1 - ua, abs=1e-5)
    assert "Qatorlar — reference" in acc["matrix_note"]
    assert acc["split"] in ("polygon", "point", "sample")
    assert 0.5 < acc["overall_accuracy"] <= 1.0
    rep = j["result"]["report"]
    assert rep["summary"]["algorithm"] == "Random Forest"
    assert sum(rep["feature_importance"].values() if isinstance(rep["feature_importance"], dict)
               else [f["importance"] for f in rep["feature_importance"]]) == pytest.approx(1, abs=0.01)
