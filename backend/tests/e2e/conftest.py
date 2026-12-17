"""E2E (QA & Integration) testlari: ishlab turgan serverga faqat HTTP orqali murojaat qiladi.

Ishga tushirish (backend/ papkasidan, server alohida ishga tushirilgan bo'lishi kerak):

    RSLAB_E2E_URL=http://localhost:8899 PYTHONPATH=. python -m pytest tests/e2e -q

`RSLAB_E2E_URL` berilmasa, barcha e2e testlar skip bo'ladi (oddiy test to'plamiga ta'sir qilmaydi).
`RSLAB_E2E_LIVE=0` — internetga chiqadigan (AWS sentinel-cogs, ESA WorldCover, Planetary Computer) testlarni
o'tkazib yuborish. Fiksturalar: `RSLAB_FIXTURES` (standart /data/fixtures).
"""
from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path

import pytest

E2E_URL = os.environ.get("RSLAB_E2E_URL", "").rstrip("/")
LIVE = os.environ.get("RSLAB_E2E_LIVE", "1") not in ("0", "false", "no")
FIXTURES = Path(os.environ.get("RSLAB_FIXTURES", "/data/fixtures"))
S2_2025 = FIXTURES / "S2C_42TWL_20250831_0_L2A_tashkent.tif"
S2_2020 = FIXTURES / "S2B_42TWL_20200822_0_L2A_tashkent.tif"
AOI_FILE = FIXTURES / "tashkent_aoi.geojson"

# Real fikstura (2025-08-31) ichidan tanlangan nuqtalar: 7×7 oynada NDVI eng yuqori (park, SCL=4 Vegetation)
# va 5×5 oynada NDWI eng yuqori (suv, SCL=6 Water). Koordinatalar fiksturaning o'zidan hisoblangan.
PARK_PT = (69.29485882932526, 41.30083141342991)
WATER_PT = (69.21679302755365, 41.28091756686528)
LIVE_SCENE_2025 = "S2C_42TWL_20250831_0_L2A"

# O'zbekcha matnni aniqlash uchun belgilar (lotin yozuvi): o', g', sh, ch va tez-tez uchraydigan so'zlar
UZ_MARKERS = ("o'", "g'", "o‘", "g‘", "kerak", "noto'g'ri", "majburiy", "yo'q", "topilmadi", "bo'lishi", "tanlang",
              "kiriting", "mumkin emas", "sozlanmagan", "yuklanmagan", "ruxsat", "juda katta", "maydon", "xato",
              "tekshiring", "ulanib bo'lmadi", "manba", "uchun", "bilan", " va ", "lar", "ning", "indeks", "kesish",
              "kalkulyator", "hisob", "qayta", "sinf", "kanal", "hudud")


def is_uzbek(text: str) -> bool:
    t = (text or "").lower()
    return any(m in t for m in UZ_MARKERS)


def pytest_collection_modifyitems(config, items):
    here = Path(__file__).parent
    for it in items:
        if Path(str(it.fspath)).parent != here:
            continue
        if not E2E_URL:
            it.add_marker(pytest.mark.skip(reason="RSLAB_E2E_URL berilmagan — e2e testlar o'tkazib yuborildi"))
        elif "live" in it.keywords and not LIVE:
            it.add_marker(pytest.mark.skip(reason="RSLAB_E2E_LIVE=0 — internet talab qiladigan test"))


def pytest_configure(config):
    config.addinivalue_line("markers", "live: internetdagi real ma'lumot manbasiga murojaat qiladi")


class Api:
    def __init__(self, base: str):
        import httpx
        self.base = base + "/api"
        self.c = httpx.Client(base_url=self.base, timeout=httpx.Timeout(180.0, connect=10.0))

    def get(self, path, **kw):
        return self.c.get(path, **kw)

    def post(self, path, **kw):
        return self.c.post(path, **kw)

    def put(self, path, **kw):
        return self.c.put(path, **kw)

    def patch(self, path, **kw):
        return self.c.patch(path, **kw)

    def delete(self, path, **kw):
        return self.c.delete(path, **kw)

    # ---------------------------------------------------------------- jobs
    def submit(self, tool_id: str, inputs: dict, params: dict | None = None, expect: int = 200) -> dict:
        r = self.post("/jobs", json={"tool_id": tool_id, "inputs": inputs, "params": params or {}})
        assert r.status_code == expect, f"{tool_id}: HTTP {r.status_code} {r.text[:500]}"
        return r.json()

    def wait(self, job: dict | str, timeout: float = 600, poll: float = 0.4) -> dict:
        jid = job if isinstance(job, str) else job["id"]
        t0 = time.time()
        while True:
            j = self.get(f"/jobs/{jid}").json()
            if j["status"] in ("done", "failed", "cancelled"):
                return j
            if time.time() - t0 > timeout:
                raise AssertionError(f"Vazifa {jid} {timeout} s ichida tugamadi: {j['status']} {j.get('message')}")
            time.sleep(poll)

    def run(self, tool_id: str, inputs: dict, params: dict | None = None, timeout: float = 600) -> dict:
        j = self.wait(self.submit(tool_id, inputs, params), timeout)
        assert j["status"] == "done", f"{tool_id} bajarilmadi: {j['status']} — {j.get('error')}"
        return j

    def upload(self, path: Path, name: str | None = None) -> dict:
        with path.open("rb") as f:
            r = self.post("/datasets/upload", files={"file": (name or path.name, f, "application/octet-stream")})
        assert r.status_code == 200, f"upload {path.name}: HTTP {r.status_code} {r.text[:300]}"
        return r.json()


@pytest.fixture(scope="session")
def api() -> Api:
    a = Api(E2E_URL)
    try:
        r = a.get("/health")
    except Exception as e:  # noqa: BLE001
        pytest.fail(f"Server {E2E_URL} ga ulanib bo'lmadi: {e}")
    assert r.status_code == 200, r.text
    return a


@pytest.fixture(scope="session")
def aoi() -> dict:
    g = json.loads(AOI_FILE.read_text())
    if g.get("type") == "FeatureCollection":
        g = g["features"][0]["geometry"]
    elif g.get("type") == "Feature":
        g = g["geometry"]
    return g


@pytest.fixture(scope="session")
def ds2025(api) -> dict:
    return api.upload(S2_2025, "e2e_s2_2025.tif")


@pytest.fixture(scope="session")
def ds2020(api) -> dict:
    return api.upload(S2_2020, "e2e_s2_2020.tif")


@pytest.fixture(scope="session")
def chain(api, ds2025) -> dict:
    """B ish oqimining natijalari (boshqa testlar ham foydalanadi): har bir qadam job'i."""
    out: dict = {"upload": ds2025}
    j = api.run("raster.cloudmask", {"input": ds2025["id"]})
    out["cloudmask"] = j
    masked = j["result"]["outputs"]["masked"]
    out["composite"] = api.run("raster.composite", {"input": masked}, {"preset": "cir"})
    out["clahe"] = api.run("enhance.clahe", {"input": masked})
    out["ndvi"] = api.run("indices.ndvi", {"input": masked}, {"lon": PARK_PT[0], "lat": PARK_PT[1]})
    out["kmeans"] = api.run("classify.kmeans", {"raster": masked},
                            {"n_clusters": 5, "bands": ["blue", "green", "red", "nir", "swir16"]})
    out["majority"] = api.run("classify.majority_filter", {"raster": out["kmeans"]["result"]["outputs"]["classes"]},
                              {"size": 3})
    cls = out["majority"]["result"]["outputs"]["classes"]
    out["polygons"] = api.run("vector.raster_to_vector", {"raster": cls})
    out["class_area"] = api.run("stats.class_area", {"raster": cls})
    return out


def tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    return x, y
