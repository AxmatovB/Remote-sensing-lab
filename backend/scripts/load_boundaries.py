#!/usr/bin/env python
"""Real ma'muriy chegaralarni PostGIS'ga yuklash.

Odatda bu skript KERAK EMAS: API birinchi marta ishga tushganda (jadval bo'sh bo'lsa) repodagi
backend/data/boundaries/central_asia_overture.geojson.gz avtomatik yuklanadi (RSLAB_AUTOLOAD_BOUNDARIES=true).

Ishlatish (backend papkasidan):
    python scripts/load_boundaries.py                       # repodagi to'plam (Overture Maps / OSM, ODbL) — internetsiz
    python scripts/load_boundaries.py --source geoboundaries   # O'zbekiston ADM0-2 (geoBoundaries) + dunyo ADM0 (Natural Earth)
    python scripts/load_boundaries.py --levels 1            # faqat viloyatlar
    python scripts/load_boundaries.py --world-source cgaz   # dunyo ADM0 uchun geoBoundaries CGAZ
    python scripts/load_boundaries.py --no-world
    python scripts/load_boundaries.py --from-dir ~/Downloads/boundaries   # internet yo'q bo'lsa, qo'lda yuklangan fayllar

Qo'lda yuklash uchun fayllar:
  https://www.geoboundaries.org (Download -> gbOpen -> Uzbekistan -> ADM0/ADM1/ADM2, GeoJSON)
     -> geoBoundaries-UZB-ADM1.geojson (yoki _simplified.geojson) va ...-metaData.json
  https://www.naturalearthdata.com/downloads/50m-cultural-vectors/ -> ne_50m_admin_0_countries.zip

Manba va litsenziya har bir yozuvda saqlanadi (geoBoundaries: CC BY 4.0, Runfola et al. 2020).
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.boundaries import loader  # noqa: E402
from app.db import init_db, q  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Ma'muriy chegaralarni yuklash (geoBoundaries / Natural Earth)")
    ap.add_argument("--source", choices=["bundle", "geoboundaries"], default="bundle",
                    help="bundle — repodagi Overture Maps to'plami (standart); geoboundaries — internetdan yuklash")
    ap.add_argument("--country", default="UZB", help="ISO3 kodi (standart: UZB)")
    ap.add_argument("--levels", default="0,1,2", help="ADM darajalari, vergul bilan (standart: 0,1,2)")
    ap.add_argument("--full", action="store_true", help="Soddalashtirilmagan (to'liq aniqlikdagi) geometriya")
    ap.add_argument("--no-world", action="store_true", help="Dunyo davlatlari (ADM0) ni yuklamaslik")
    ap.add_argument("--world-source", choices=["naturalearth", "cgaz"], default="naturalearth")
    ap.add_argument("--from-dir", type=Path, help="Internet o'rniga shu papkadagi fayllardan yuklash")
    ap.add_argument("--timeout", type=float, default=120)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    init_db()

    if a.source == "bundle" and not a.from_dir:
        res = loader.load_bundled()
        for k, n in res.items():
            print(f"  OK   {k}: {n} ta obyekt")
        print(f"\nadmin_boundary jadvalida jami: {q('SELECT count(*) FROM admin_boundary').scalar()} ta yozuv")
        return 0

    if a.from_dir:
        res = loader.load_from_dir(a.from_dir.expanduser(), a.country.upper())
        if not res:
            print(f"XATO: {a.from_dir} papkasida mos fayl topilmadi (docstring'dagi nomlarga qarang).")
            return 2
        for k, n in res.items():
            print(f"  {k}: {n} ta obyekt")
        return 0

    f = loader.Fetcher(timeout=a.timeout)
    ok, failed = {}, {}
    if not a.no_world:
        try:
            ok["world ADM0"] = loader.load_world_adm0(f, a.world_source)
        except loader.HostRefused as e:
            failed["world ADM0"] = str(e)
    for lvl in [int(x) for x in a.levels.split(",") if x.strip()]:
        key = f"{a.country.upper()} ADM{lvl}"
        try:
            ok[key] = loader.load_geoboundaries(f, a.country, lvl, simplified=not a.full)
        except loader.HostRefused as e:
            failed[key] = str(e)
    if ok:
        loader.set_parents(a.country)
    print("\nNatija:")
    for k, n in ok.items():
        print(f"  OK   {k}: {n} ta obyekt")
    for k, e in failed.items():
        print(f"  XATO {k}: {e}")
    if f.refused:
        print("\nRad etilgan hostlar (qayta urinilmadi):")
        for h, why in f.refused.items():
            print(f"  {h}: {why}")
        print("Internet/proksi ruxsatini tekshiring yoki fayllarni qo'lda yuklab --from-dir bilan yuklang.")
    print(f"\nadmin_boundary jadvalida jami: {q('SELECT count(*) FROM admin_boundary').scalar()} ta yozuv")
    return 0 if ok and not failed else (1 if ok else 2)


if __name__ == "__main__":
    sys.exit(main())
