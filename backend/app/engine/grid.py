"""Umumiy raster grid: CRS, affine transform, o'lcham."""
from __future__ import annotations

import math
from dataclasses import dataclass

from affine import Affine
from pyproj import CRS, Transformer
from rasterio.warp import transform_geom
from shapely.geometry import mapping, shape


@dataclass(frozen=True)
class Grid:
    crs: str
    transform: Affine
    width: int
    height: int

    @property
    def res(self) -> float:
        return self.transform.a

    @property
    def bounds(self):
        t = self.transform
        return (t.c, t.f + t.e * self.height, t.c + t.a * self.width, t.f)

    @property
    def pixel_area_m2(self) -> float:
        return abs(self.transform.a * self.transform.e)

    def to_dict(self) -> dict:
        return {"crs": self.crs, "res_m": self.res, "width": self.width, "height": self.height,
                "bounds": self.bounds, "transform": list(self.transform)[:6]}


def grid_for_aoi(aoi_geojson: dict, crs: str, res: float) -> Grid:
    """AOI'ni berilgan proyeksiyaga o'tkazib, piksel chegaralariga moslangan grid yasaydi.

    Grid koordinatalari `res` ga karrali qilib olinadi — Sentinel-2/Landsat tile gridlari
    ham shunday tuzilgan, shuning uchun piksellar siljimaydi (resampling xatosi kamayadi).
    """
    g = shape(transform_geom("EPSG:4326", crs, aoi_geojson))
    minx, miny, maxx, maxy = g.bounds
    minx = math.floor(minx / res) * res
    miny = math.floor(miny / res) * res
    maxx = math.ceil(maxx / res) * res
    maxy = math.ceil(maxy / res) * res
    w, h = int(round((maxx - minx) / res)), int(round((maxy - miny) / res))
    return Grid(crs=crs, transform=Affine(res, 0, minx, 0, -res, maxy), width=w, height=h)


def aoi_in_crs(aoi_geojson: dict, crs: str) -> dict:
    return transform_geom("EPSG:4326", crs, aoi_geojson)


def aoi_area_km2(aoi_geojson: dict) -> float:
    g = shape(aoi_geojson)
    c = g.centroid
    zone = int((c.x + 180) // 6) + 1
    epsg = (32600 if c.y >= 0 else 32700) + zone
    gp = shape(transform_geom("EPSG:4326", f"EPSG:{epsg}", mapping(g)))
    return gp.area / 1e6


def utm_crs_for(lon: float, lat: float) -> str:
    zone = int((lon + 180) // 6) + 1
    return f"EPSG:{(32600 if lat >= 0 else 32700) + zone}"


def to_lonlat(crs: str, x: float, y: float) -> tuple[float, float]:
    return Transformer.from_crs(CRS(crs), CRS("EPSG:4326"), always_xy=True).transform(x, y)


def from_lonlat(crs: str, lon: float, lat: float) -> tuple[float, float]:
    return Transformer.from_crs(CRS("EPSG:4326"), CRS(crs), always_xy=True).transform(lon, lat)
