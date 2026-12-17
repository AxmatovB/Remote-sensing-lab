"""Sentinel-1 SAR: kalibrlash, geokodlash, speckle filtrlari, kompozit, suv.

DIQQAT: bu yerdagi barcha radar massivlari va calibration XML — SINTETIK test ma'lumotlari (haqiqiy sahna emas).
Ular faqat formulalar va tool'larning to'g'riligini tekshirish uchun yasalgan.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.control import GroundControlPoint
from rasterio.transform import from_origin

from app.engine import sar
from app.engine.grid import Grid, grid_for_aoi
from app.tools import sar as sar_tools
from app.tools.base import REGISTRY, RasterData, ToolError, read_raster_file, run_tool_local

RNG = np.random.default_rng(42)


def cal_xml(lines, pixels, value_fn) -> bytes:
    vecs = []
    for ln in lines:
        vals = " ".join(f"{value_fn(ln, p):.4f}" for p in pixels)
        vecs.append(f"<calibrationVector><azimuthTime>2024-01-01T00:00:00</azimuthTime><line>{ln}</line>"
                    f"<pixel count=\"{len(pixels)}\">{' '.join(str(p) for p in pixels)}</pixel>"
                    f"<sigmaNought count=\"{len(pixels)}\">{vals}</sigmaNought>"
                    f"<betaNought count=\"{len(pixels)}\">{vals}</betaNought>"
                    f"<gamma count=\"{len(pixels)}\">{vals}</gamma><dn count=\"{len(pixels)}\">{vals}</dn>"
                    f"</calibrationVector>")
    return (f"<?xml version=\"1.0\"?><calibration><calibrationVectorList count=\"{len(lines)}\">"
            f"{''.join(vecs)}</calibrationVectorList></calibration>").encode()


def raster(bands: dict, unit="linear power", res=10.0) -> RasterData:
    h, w = next(iter(bands.values())).shape
    g = Grid("EPSG:32642", from_origin(500000, 4600000, res, res), w, h)
    arrs = {k: v.astype("float32") for k, v in bands.items()}
    return RasterData("synthetic", g, arrs, [{"name": k, "unit": unit} for k in arrs],
                      np.isfinite(next(iter(arrs.values()))), {"synthetic": True}, name="SINTETIK")


def run(tid, inputs, params, tmp_path):
    return run_tool_local(REGISTRY[tid], inputs, params, tmp_path)


# ---------------------------------------------------------------- dB va kalibrlash
def test_db_roundtrip_and_floor():
    x = np.array([1.0, 0.1, 0.01, 0.0, np.nan])
    d = sar.to_db(x)
    assert np.allclose(d[:3], [0, -10, -20])
    assert d[3] == pytest.approx(-60.0)
    assert np.isnan(d[4])
    assert np.allclose(sar.from_db(d[:3]), x[:3])


def test_parse_calibration_and_lut_bilinear():
    xml = cal_xml([0, 100, 200], [0, 50, 100], lambda ln, p: 400 + ln + p)
    lines, pixels, vals = sar.parse_calibration(xml)
    assert list(lines) == [0, 100, 200] and list(pixels) == [0, 50, 100]
    a = sar.lut_at(lines, pixels, vals, np.array([50.0, 150.0, 999.0]), np.array([25.0, 75.0, 999.0]))
    assert np.allclose(a, [475, 625, 700])   # chiziqli; chegaradan tashqari — chetki qiymat
    assert np.allclose(sar.calibrate_dn(np.array([100.0]), np.array([500.0])), 0.04)
    with pytest.raises(ValueError):
        sar.parse_calibration("<calibration/>")


def _synthetic_grd(path: Path, dn_value=100, size=600):
    """Radar geometriyasidagi sintetik GRD: qator -> kenglik (shimoldan janubga), ustun -> uzunlik; GCP'lar bilan."""
    lon0, lat0, step = 69.0, 41.5, 0.0001     # ~10 m
    gcps = [GroundControlPoint(row=r, col=c, x=lon0 + c * step, y=lat0 - r * step, z=0.0)
            for r in range(0, size + 1, 100) for c in range(0, size + 1, 100)]
    dn = np.full((size, size), dn_value, "uint16")
    dn[:, :5] = 0      # nodata chekka
    with rasterio.open(path, "w", driver="GTiff", width=size, height=size, count=1, dtype="uint16") as dst:
        dst.write(dn, 1)
        dst.gcps = (gcps, "EPSG:4326")
    return lon0, lat0, step


def test_read_grd_sigma0_constant(tmp_path):
    p = tmp_path / "s1_grd_synthetic.tiff"
    lon0, lat0, step = _synthetic_grd(p)
    xml = cal_xml([0, 300, 600], [0, 300, 600], lambda ln, px: 500.0)
    aoi = {"type": "Polygon", "coordinates": [[[lon0 + 0.01, lat0 - 0.04], [lon0 + 0.04, lat0 - 0.04],
                                               [lon0 + 0.04, lat0 - 0.01], [lon0 + 0.01, lat0 - 0.01],
                                               [lon0 + 0.01, lat0 - 0.04]]]}
    grid = grid_for_aoi(aoi, "EPSG:32642", 20.0)
    out, info = sar_tools.read_grd_sigma0(str(p), xml, grid, block_rows=37)
    v = out[np.isfinite(out)]
    assert v.size > 0.9 * out.size
    assert np.allclose(v, (100 / 500) ** 2, rtol=1e-3)
    assert info["decimation"] == 1 and "terrain correction" in info["geocoding"]


def test_read_grd_outside_scene(tmp_path):
    p = tmp_path / "s1_grd_synthetic.tiff"
    _synthetic_grd(p)
    xml = cal_xml([0, 600], [0, 600], lambda ln, px: 500.0)
    far = {"type": "Polygon", "coordinates": [[[60, 40], [60.1, 40], [60.1, 40.1], [60, 40.1], [60, 40]]]}
    with pytest.raises(ToolError):
        sar_tools.read_grd_sigma0(str(p), xml, grid_for_aoi(far, "EPSG:32641", 50.0))


# ---------------------------------------------------------------- asset kalitlari
def test_find_measurement_and_calibration_pc_and_cdse():
    pc = {"assets": {"vv": {"href": "https://x/measurement/s1a-iw-grd-vv-001.tiff"},
                     "vh": {"href": "https://x/measurement/s1a-iw-grd-vh-001.tiff"},
                     "schemas-calibration-vv": {"href": "https://x/annotation/calibration/calibration-s1a-iw-grd-vv-001.xml"},
                     "schemas-calibration-vh": {"href": "https://x/annotation/calibration/calibration-s1a-iw-grd-vh-001.xml"},
                     "schemas-noise-vv": {"href": "https://x/annotation/calibration/noise-s1a-iw-grd-vv-001.xml"}}}
    assert sar_tools.find_measurement(pc, "vv") == "vv"
    assert sar_tools.find_calibration(pc, "vh") == "schemas-calibration-vh"
    assert sar_tools.available_pols(pc) == ["vv", "vh"]
    cdse_sc = {"assets": {"m1": {"href": "/vsis3/eodata/S1/x.SAFE/measurement/s1a-iw-grd-vh-001.tiff"},
                          "c1": {"href": "/vsis3/eodata/S1/x.SAFE/annotation/calibration/calibration-s1a-iw-grd-vh-001.xml"},
                          "n1": {"href": "/vsis3/eodata/S1/x.SAFE/annotation/calibration/noise-s1a-iw-grd-vh-001.xml"}}}
    assert sar_tools.find_measurement(cdse_sc, "vh") == "m1"
    assert sar_tools.find_calibration(cdse_sc, "vh") == "c1"
    assert sar_tools.find_measurement(cdse_sc, "vv") is None


# ---------------------------------------------------------------- speckle
def _speckled(mean=0.1, looks=1, shape=(120, 120)):
    return mean * RNG.gamma(looks, 1.0 / looks, shape)


@pytest.mark.parametrize("name", ["lee", "frost", "median", "boxcar"])
def test_filters_reduce_speckle(name):
    img = _speckled()
    out = sar.FILTERS[name](img, 5)
    assert out.shape == img.shape
    assert sar.speckle_index(out) < 0.7 * sar.speckle_index(img)
    if name != "median":   # mediana gamma taqsimotida o'rtachani kamaytiradi — kutilgan
        assert abs(np.nanmean(out) / np.nanmean(img) - 1) < 0.05


def test_lee_preserves_edge_better_than_boxcar():
    img = np.where(np.arange(100)[None, :] < 50, 0.01, 0.5) * np.ones((100, 1))
    img = img * RNG.gamma(4, 0.25, img.shape)
    lee, box = sar.lee(img, 7), sar.boxcar(img, 7)
    # chegara yonidagi kontrast: Lee kuchliroq saqlaydi
    assert (lee[:, 52].mean() - lee[:, 47].mean()) >= 0.95 * (box[:, 52].mean() - box[:, 47].mean())


def test_enl_and_otsu():
    assert sar.enl_estimate(_speckled(looks=4, shape=(200, 200))) == pytest.approx(4, rel=0.35)
    v = np.r_[RNG.normal(-22, 1.5, 5000), RNG.normal(-8, 2, 5000)]
    assert -18 < sar.otsu_threshold(v) < -12


# ---------------------------------------------------------------- tool'lar
def test_sar_tools_registered():
    ids = {"sar.acquire", "sar.to_db", "sar.speckle", "sar.composite", "sar.water"}
    assert ids <= set(REGISTRY)
    assert all(REGISTRY[i].category == "SAR (Radar)" for i in ids)


def test_tool_to_db_speckle_composite_water(tmp_path):
    vv = np.where(np.arange(80)[:, None] < 30, 0.005, 0.15) * RNG.gamma(4, 0.25, (80, 80))
    vh = vv / 6.0
    r = raster({"vv": vv, "vh": vh})

    ctx = run("sar.to_db", {"input": r}, {}, tmp_path / "a")
    db = read_raster_file(Path(ctx.outputs["db"]["path"]))
    assert np.nanmedian(db["vv"][40:]) == pytest.approx(10 * np.log10(0.15), abs=1.5)
    with pytest.raises(ToolError):      # dB ni yana dB ga o'tkazib bo'lmaydi
        run("sar.to_db", {"input": raster({"vv": db["vv"]}, unit="dB")}, {}, tmp_path / "b")

    ctx = run("sar.speckle", {"input": r}, {"method": "lee", "window": 5}, tmp_path / "c")
    f = read_raster_file(Path(ctx.outputs["filtered"]["path"]))
    assert sar.speckle_index(f["vv"][40:]) < sar.speckle_index(vv[40:])
    with pytest.raises(ToolError):
        run("sar.speckle", {"input": r}, {"window": 4}, tmp_path / "d")

    ctx = run("sar.composite", {"input": r}, {}, tmp_path / "e")
    c = read_raster_file(Path(ctx.outputs["composite"]["path"]))
    assert c.band_names == ["vv_db", "vh_db", "vv_vh_ratio_db"]
    assert np.nanmedian(c["vv_vh_ratio_db"]) == pytest.approx(10 * np.log10(6), abs=0.05)

    ctx = run("sar.water", {"input": r}, {}, tmp_path / "f")
    w = read_raster_file(Path(ctx.outputs["water"]["path"]))
    water = w.bands[w.band_names[0]]
    assert (water[:30] == 1).mean() > 0.95 and (water[40:] == 2).mean() > 0.95


def test_acquire_rejects_optical_scene(tmp_path):
    sc = {"id": "S2_x", "kind": "optical", "assets": {"red": {"href": "x"}}}
    with pytest.raises(ToolError, match="optik"):
        run("sar.acquire", {"scene": sc}, {"aoi": {"type": "Polygon", "coordinates": []}}, tmp_path)


# ---------------------------------------------------------------- CDSE token so'rovi (tarmoqsiz)
def test_cdse_token_request_modes(monkeypatch):
    from app.catalog import cdse
    from app.catalog.keys import MissingKeyError
    for k in ("CDSE_USERNAME", "CDSE_PASSWORD", "CDSE_CLIENT_ID", "CDSE_CLIENT_SECRET"):
        monkeypatch.delenv("RSLAB_" + k, raising=False)
    monkeypatch.setattr(cdse, "setting", lambda n, d=None: {}.get(n, d))
    with pytest.raises(MissingKeyError):
        cdse.token_request()
    vals = {"cdse_username": "u@example.org", "cdse_password": "x", "cdse_client_id": "c", "cdse_client_secret": "s"}
    monkeypatch.setattr(cdse, "setting", lambda n, d=None: vals.get(n, d))
    assert cdse.token_request()["grant_type"] == "password"
    assert cdse.token_request()["client_id"] == "cdse-public"
    vals.pop("cdse_username")
    assert cdse.token_request()["grant_type"] == "client_credentials"
