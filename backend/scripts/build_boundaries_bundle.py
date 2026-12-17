#!/usr/bin/env python
"""backend/data/boundaries/central_asia_overture.geojson.gz ni Overture Maps ochiq ma'lumotidan qayta yasash.

Manba: Overture Maps Foundation, divisions theme, `division_area` (AWS Open Data, ochiq S3 bucket, kalit kerak emas):
  https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/release/<RELEASE>/theme=divisions/type=division_area/
Geometriya va nomlar OpenStreetMap'dan — litsenziya ODbL 1.0 (har obyektda `license` maydoni).
Atributsiya: "© OpenStreetMap contributors, Overture Maps Foundation".

Nima olinadi: O'zbekiston — davlat (ADM0), region (ADM1: viloyatlar, Qoraqalpog'iston, Toshkent shahri),
county (ADM2: tumanlar va shaharlar); qo'shni davlatlar (KZ, KG, TJ, TM, AF) — faqat ADM0. Faqat class=land.
Parquet fayllar to'liq yuklanmaydi: footer'dagi bbox statistikasi bo'yicha kerakli row group'lar HTTP Range bilan o'qiladi.

Talab: pip install pyarrow fsspec aiohttp shapely
Ishlatish (backend papkasidan):  python scripts/build_boundaries_bundle.py [--release 2026-12-16.0]
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import urllib.request
from pathlib import Path

BUCKET = "https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com"
UZ_BBOX = (55.9, 37.1, 73.2, 45.6)
ISO3 = {"UZ": "UZB", "KZ": "KAZ", "KG": "KGZ", "TJ": "TJK", "TM": "TKM", "AF": "AFG"}
LEVEL = {"country": 0, "region": 1, "county": 2}
OUT = Path(__file__).resolve().parent.parent / "data" / "boundaries" / "central_asia_overture.geojson.gz"


def latest_release() -> str:
    x = urllib.request.urlopen(f"{BUCKET}/?list-type=2&prefix=release/&delimiter=/", timeout=60).read().decode()
    rels = re.findall(r"<Prefix>release/([^/<]+)/</Prefix>", x)
    if not rels:
        raise SystemExit("Overture release ro'yxati topilmadi")
    return sorted(rels)[-1]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--release", help="Overture release (standart: eng oxirgisi)")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    import fsspec
    import pyarrow.parquet as pq
    import shapely
    from shapely import wkb

    rel = a.release or latest_release()
    prefix = f"release/{rel}/theme=divisions/type=division_area/"
    x = urllib.request.urlopen(f"{BUCKET}/?list-type=2&prefix={prefix}", timeout=60).read().decode()
    keys = re.findall(r"<Key>([^<]+\.parquet)</Key>", x)
    fs = fsspec.filesystem("http")
    rows = []
    for k in keys:
        f = pq.ParquetFile(fs.open(f"{BUCKET}/{k}", block_size=2**20))
        md = f.metadata
        names = [md.schema.column(i).path for i in range(md.num_columns)]
        ix = {n: names.index(n) for n in ("bbox.xmin", "bbox.ymin", "bbox.xmax", "bbox.ymax")}
        for rg in range(md.num_row_groups):
            st = {n: md.row_group(rg).column(i).statistics for n, i in ix.items()}
            if (st["bbox.xmin"].min > UZ_BBOX[2] or st["bbox.xmax"].max < UZ_BBOX[0]
                    or st["bbox.ymin"].min > UZ_BBOX[3] or st["bbox.ymax"].max < UZ_BBOX[1]):
                continue
            tb = f.read_row_group(rg, columns=["id", "country", "subtype", "class", "names", "geometry", "sources",
                                               "division_id"]).to_pylist()
            for r in tb:
                if r["country"] not in ISO3 or r["subtype"] not in LEVEL or r["class"] != "land":
                    continue
                if r["country"] != "UZ" and r["subtype"] != "country":
                    continue
                rows.append(r)
        print(f"{k.rsplit('/', 1)[-1][:10]}: jami {len(rows)}", flush=True)

    feats = []
    for r in rows:
        common = dict(r["names"]["common"] or [])
        lvl = LEVEL[r["subtype"]]
        g = wkb.loads(r["geometry"])
        g = shapely.set_precision(g.simplify(0.0004 if lvl == 2 else 0.0008, preserve_topology=True), 1e-5)
        if g.is_empty:
            continue
        if not g.is_valid:
            g = shapely.make_valid(g)
        lic = sorted({s["license"] for s in (r["sources"] or []) if s.get("license")}) or ["ODbL-1.0"]
        ds = sorted({s["dataset"] for s in (r["sources"] or []) if s.get("dataset")})
        uz = common.get("uz-Latn") or common.get("uz")
        name = (uz or r["names"]["primary"]) if r["country"] == "UZ" else (common.get("en") or r["names"]["primary"])
        feats.append({"type": "Feature", "geometry": shapely.geometry.mapping(g), "properties": {
            "id": "OVT-" + r["id"], "division_id": r["division_id"], "country": ISO3[r["country"]], "level": lvl,
            "name": name, "name_uz": uz, "name_ru": common.get("ru"), "name_en": common.get("en") or r["names"]["primary"],
            "name_local": r["names"]["primary"], "license": ",".join(lic), "datasets": ",".join(ds)}})
    feats.sort(key=lambda f: (f["properties"]["country"], f["properties"]["level"], f["properties"]["name"]))
    fc = {"type": "FeatureCollection", "name": "overture_divisions_central_asia",
          "source": f"Overture Maps Foundation, divisions theme (division_area), release {rel}",
          "source_url": f"{BUCKET}/{prefix}",
          "license": "ODbL-1.0 (OpenStreetMap contributors) — see per-feature license",
          "processing": "class=land only; simplified (0.0004 deg ADM2, 0.0008 deg ADM0-1, topology preserved); "
                        "coordinates rounded to 1e-5 deg",
          "features": feats}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_bytes(gzip.compress(json.dumps(fc, ensure_ascii=False, separators=(",", ":")).encode(), 9))
    print(f"{len(feats)} ta obyekt -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
