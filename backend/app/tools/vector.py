"""Vector Analysis / Geometry / Conversion tool'lari. Barcha chiqishlar — EPSG:4326 FeatureCollection."""
from __future__ import annotations

from shapely.geometry import shape

from ..engine import postprocess as P
from ..engine import vectorops as V
from .base import Output, Param, Tool, ToolContext, ToolError, register
from .classification import read_classes


def _features(ctx: ToolContext, name: str) -> list[dict]:
    try:
        feats = V.features_of(ctx.vector(name))
        V.check_lonlat(feats)
    except ValueError as e:
        raise ToolError(str(e)) from e
    if not feats:
        raise ToolError(f"'{name}' vektorida geometriyali obyekt yo'q.")
    return feats


# ---------------------------------------------------------------- raster -> vector


def run_raster_to_vector(ctx: ToolContext) -> None:
    r, cls, names, classes = read_classes(ctx)
    p = ctx.params
    min_m2 = float(p.get("min_area_ha") or 0) * 1e4
    try:
        fc = P.vectorize(cls, r.grid, names, min_area_m2=min_m2, simplify_m=float(p.get("simplify_m") or 0) or None,
                         connectivity=int(p.get("connectivity") or 8), dissolve=bool(p.get("dissolve")),
                         max_features=200_000)
    except ValueError as e:
        raise ToolError(str(e)) from e
    n = len(fc["features"])
    kind = "MultiPolygon (sinf bo'yicha)" if p.get("dissolve") else "poligon"
    ctx.log(f"{n} ta {kind} hosil qilindi.")
    if n > 20000:
        ctx.log("Poligonlar juda ko'p — brauzerda sekin ko'rinishi mumkin. Avval classify.sieve / majority filter qo'llang.", "warning")
    style = {"type": "vector", "by": "class_code", "classes": classes}
    ctx.save_vector("polygons", fc, style=style, label=f"{r.name} — poligonlar")
    by: dict[int, dict] = {}
    for f in fc["features"]:
        pr = f["properties"]
        d = by.setdefault(pr["class_code"], {"code": pr["class_code"], "class": pr["class_name"], "polygons": 0, "area_ha": 0.0})
        d["polygons"] += pr.get("parts", 1)
        d["area_ha"] += pr["area_ha"]
    ctx.report("polygons_by_class", [{**d, "area_ha": round(d["area_ha"], 4)} for _, d in sorted(by.items())])
    ctx.report("raster_class_areas", P.class_areas(cls, r.grid, names))
    ctx.progress(100)


register(Tool(
    id="vector.raster_to_vector", category="Conversion", name="Rasterdan vektorga (poligonlash)",
    description="Sinflar rasterini sinf nomi va maydoni (ga) atributli poligonlarga aylantiradi.",
    params=[
        Param("raster", "raster", "Sinflar rasteri", "Klassifikatsiya yoki o'zgarish xaritasi (uint8, 0 = nodata)."),
        Param("min_area_ha", "number", "Minimal maydon (ga)", "Shundan kichik poligonlar tashlanadi (0 — hammasi).", default=0.0, min=0.0, max=10000),
        Param("simplify_m", "number", "Soddalashtirish (m)", "Douglas–Peucker tolerantligi; 0 — piksel chegaralari saqlanadi.", default=0.0, min=0.0, max=1000),
        Param("dissolve", "bool", "Sinf bo'yicha birlashtirish", "Har sinf uchun bitta MultiPolygon.", default=False, required=False),
        Param("connectivity", "enum", "Bog'lanish", options=[{"value": 4, "label": "4"}, {"value": 8, "label": "8"}], default=8, advanced=True),
    ],
    outputs=[Output("polygons", "vector", "Poligonlar"), Output("report", "report", "Sinflar bo'yicha poligonlar")],
    run=run_raster_to_vector, version="2",
    edu={
        "what": "Rasterni vektorga o'tkazish (polygonize): bir xil sinfli bog'langan piksellar guruhi bitta poligonga aylanadi (GDAL Polygonize algoritmi, rasterio.features.shapes). Har poligonga class_code, class_name, area_m2 va area_ha yoziladi.",
        "why": "GIS tahlil (buffer, clip, dissolve, zonal statistika), xaritalarni chop etish, kadastr va boshqa vektor qatlamlar bilan birlashtirish, GeoJSON/KML eksporti uchun.",
        "inputs": "Sinflar rasteri; minimal maydon; soddalashtirish tolerantligi; sinf bo'yicha birlashtirish; bog'lanish (8 — diagonal piksellar bitta poligon).",
        "formula": "Poligon maydoni = undagi piksellar soni × piksel maydoni (UTM'da 10 m → 100 m²); maydon soddalashtirishdan OLDIN hisoblanadi. Douglas–Peucker: tolerantlikdan kam og'adigan uchlar olib tashlanadi.",
        "interpretation": "Sinflar bo'yicha poligonlar maydoni yig'indisi raster sinf maydonlariga teng bo'ladi (minimal maydon filtri bo'lmasa). Poligonlar 'zinapoya' ko'rinishida — bu piksel chegaralari.",
        "limitations": "Shovqinli klassifikatsiyadan juda ko'p mayda poligon chiqadi — avval majority/sieve qo'llang. Soddalashtirish qo'shni poligonlar orasida bo'shliq/ustma-ustlik keltirib chiqarishi mumkin (har poligon alohida soddalashtiriladi). Raster proyeksiyalangan (metrli) CRS'da bo'lishi kerak.",
        "references": ["GDAL: GDALPolygonize — https://gdal.org/en/stable/programs/gdal_polygonize.html",
                       "Douglas D.H., Peucker T.K., 1973. Algorithms for the reduction of the number of points required to represent a digitized line or its caricature. Cartographica 10(2), 112–122."],
    }))

# ---------------------------------------------------------------- buffer


def run_buffer(ctx: ToolContext) -> None:
    feats = _features(ctx, "vector")
    p = ctx.params
    d = float(p["distance_m"])
    out = V.buffer_features(feats, d, int(p.get("segments") or 16), bool(p.get("dissolve")))
    if not out:
        raise ToolError("Bufer natijasi bo'sh (manfiy masofa obyektlarni to'liq yo'qotdi).")
    zones = sorted({V.utm_crs_of(shape(f["geometry"])) for f in feats})
    ctx.log(f"Bufer {d} m: {len(feats)} obyekt → {len(out)}; mahalliy UTM: {', '.join(zones)}")
    ctx.save_vector("buffer", V.fc(out), label=f"Bufer {d:g} m")
    ctx.report("summary", {"distance_m": d, "input_features": len(feats), "output_features": len(out),
                           "total_area_km2": round(sum(f["properties"].get("area_km2", 0) for f in out), 6),
                           "utm_zones": zones})
    ctx.progress(100)


register(Tool(
    id="vector.buffer", category="Geometry", name="Bufer zona (buffer)",
    description="Obyektlar atrofida metrda berilgan masofadagi zona yasaydi (hisob mahalliy UTM proyeksiyasida).",
    params=[
        Param("vector", "vector", "Kirish vektori", "Nuqta, chiziq yoki poligonlar (EPSG:4326)."),
        Param("distance_m", "number", "Masofa (m)", "Manfiy qiymat poligonni ichkariga qisqartiradi.", default=100.0, min=-100000, max=100000),
        Param("dissolve", "bool", "Natijani birlashtirish", default=False, required=False),
        Param("segments", "integer", "Chorak aylana segmentlari", default=16, min=2, max=64, advanced=True),
    ],
    outputs=[Output("buffer", "vector", "Bufer poligonlar")],
    run=run_buffer, version="1",
    edu={
        "what": "Buffer — obyektdan berilgan masofa d gacha bo'lgan barcha nuqtalar to'plami (Minkowski yig'indisi). Nuqta atrofida doira, chiziq atrofida 'kolbasa', poligon atrofida kengaytirilgan poligon hosil bo'ladi.",
        "why": "Suv obyektlari qo'riqlash zonasi, yo'l bo'yidagi ta'sir zonasi, qudug' atrofidagi sanitariya zonasi, xizmat ko'rsatish radiusi kabi tahlillar uchun.",
        "inputs": "Vektor (EPSG:4326) va masofa metrda. Gradusda bufer qilish noto'g'ri (1° uzunlik kenglikka bog'liq), shuning uchun har obyekt o'z markazi tushgan UTM zonasiga o'tkaziladi, buferlanadi va EPSG:4326 ga qaytariladi.",
        "formula": "B(G, d) = {p : dist(p, G) ≤ d}. Nuqta uchun maydon = π d² (masalan d = 1000 m → 3.1416 km²; aylana ko'pburchak bilan yaqinlashtiriladi, 16 segment/chorakda xato < 0.2%).",
        "interpretation": "Natijaga geodezik area_m2/area_ha/perimeter_m qo'shiladi. 'Birlashtirish' ustma-ust tushgan zonalarni bitta geometriyaga aylantiradi.",
        "limitations": "UTM masshtab xatosi zona chetida ~0.1%; bir necha UTM zonasini kesib o'tadigan juda katta obyektlarda xato oshadi. Antimeridian (180°) kesishuvi qo'llab-quvvatlanmaydi.",
        "references": ["Snyder J.P., 1987. Map Projections — A Working Manual. USGS Professional Paper 1395 (UTM).",
                       "Shapely documentation: buffer — https://shapely.readthedocs.io/"],
    }))

# ---------------------------------------------------------------- dissolve


def run_dissolve(ctx: ToolContext) -> None:
    feats = _features(ctx, "vector")
    field = (ctx.params.get("field") or "").strip() or None
    try:
        out = V.dissolve(feats, field)
    except ValueError as e:
        raise ToolError(str(e)) from e
    by = f" ({field} bo'yicha)" if field else ""
    ctx.log(f"Dissolve{by}: {len(feats)} → {len(out)} obyekt")
    ctx.save_vector("dissolved", V.fc(out), label=f"Dissolve{(': ' + field) if field else ''}")
    ctx.report("groups", [f["properties"] for f in out])
    ctx.progress(100)


register(Tool(
    id="vector.dissolve", category="Vector Analysis", name="Birlashtirish (dissolve)",
    description="Bir xil atribut qiymatiga ega obyektlarni bitta geometriyaga birlashtiradi (ichki chegaralar yo'qoladi).",
    params=[
        Param("vector", "vector", "Kirish vektori", "Odatda poligonlar (masalan vector.raster_to_vector natijasi)."),
        Param("field", "string", "Atribut", "Masalan class_name. Bo'sh — barcha obyektlar bitta geometriyaga.", default="", required=False),
    ],
    outputs=[Output("dissolved", "vector", "Birlashtirilgan obyektlar")],
    run=run_dissolve, version="1",
    edu={
        "what": "Dissolve — atribut bo'yicha guruhlab geometriyalarni birlashtirish (union). Natijada har guruhga bitta (Multi)Polygon va obyektlar soni (count), geodezik maydon va perimetr yoziladi.",
        "why": "Masalan klassifikatsiya poligonlarini sinf bo'yicha birlashtirib har sinf umumiy maydonini olish, tumanlar chegarasidan viloyat chegarasini yasash.",
        "inputs": "Vektor va guruhlash atributi (bo'sh — hammasi bitta).",
        "formula": "G_k = ∪ {g_i : atribut(i) = k}. Maydon — WGS84 ellipsoidida geodezik (pyproj.Geod).",
        "interpretation": "count — guruhdagi asl obyektlar soni. Ustma-ust tushgan poligonlar birlashganda umumiy maydon ular maydonlari yig'indisidan kichik bo'ladi.",
        "limitations": "Boshqa atributlar (guruhlash atributidan tashqari) saqlanmaydi. Juda ko'p murakkab poligonlarda sekin.",
        "references": ["Shapely: unary_union — https://shapely.readthedocs.io/",
                       "Karney C.F.F., 2013. Algorithms for geodesics. Journal of Geodesy 87, 43–55."],
    }))

# ---------------------------------------------------------------- area


def run_area(ctx: ToolContext) -> None:
    feats = _features(ctx, "vector")
    out = V.add_area(feats)
    ctx.save_vector("measured", V.fc(out), label="Maydon va perimetr")
    rows = [{"feature": i + 1, **{k: v for k, v in f["properties"].items()
                                  if k in ("area_m2", "area_ha", "area_km2", "perimeter_m", "length_m")}} for i, f in enumerate(out)]
    ctx.report("measurements", rows[:1000])
    ctx.report("summary", {"features": len(out), "total_area_ha": round(sum(r.get("area_ha", 0) for r in rows), 4),
                           "total_area_km2": round(sum(r.get("area_km2", 0) for r in rows), 6),
                           "total_length_m": round(sum(r.get("length_m", 0) for r in rows), 2)})
    ctx.progress(100)


register(Tool(
    id="vector.area", category="Geometry", name="Geodezik maydon va perimetr",
    description="Har obyektga WGS84 ellipsoidi bo'yicha aniq (geodezik) maydon, perimetr yoki uzunlik atributlarini qo'shadi.",
    params=[Param("vector", "vector", "Kirish vektori", "Poligon yoki chiziqlar (EPSG:4326).")],
    outputs=[Output("measured", "vector", "Atributlari qo'shilgan vektor"), Output("report", "report", "O'lchovlar")],
    run=run_area, version="1",
    edu={
        "what": "Geodezik o'lchov: maydon va perimetr Yer ellipsoidi (WGS84) sirtida hisoblanadi — proyeksiya buzilishi yo'q. Qo'shiladigan atributlar: area_m2, area_ha, area_km2, perimeter_m (poligonlar), length_m (chiziqlar).",
        "why": "Web Mercator (EPSG:3857) da maydon Toshkent kengligida (~41°) taxminan 1/cos²(41°) ≈ 1.76 marta oshib ketadi; gradusda esa maydon umuman ma'nosiz. Geodezik hisob — eng to'g'ri usul.",
        "inputs": "EPSG:4326 dagi vektor.",
        "formula": "Maydon ellipsoid ustidagi geodezik ko'pburchak uchun Karney (2013) algoritmi (pyproj.Geod.geometry_area_perimeter). 1 ga = 10 000 m², 1 km² = 100 ga.",
        "interpretation": "UTM'dagi tekislik maydoni bilan farq odatda < 0.1% bo'ladi; Web Mercator bilan farq katta.",
        "limitations": "Teshikli poligonlarda teshik maydoni ayiriladi; o'z-o'zini kesib o'tuvchi (yaroqsiz) geometriyalarda natija noto'g'ri bo'lishi mumkin.",
        "references": ["Karney C.F.F., 2013. Algorithms for geodesics. Journal of Geodesy 87, 43–55.",
                       "pyproj Geod — https://pyproj4.github.io/pyproj/stable/api/geod.html"],
    }))

# ---------------------------------------------------------------- clip


def run_clip(ctx: ToolContext) -> None:
    feats = _features(ctx, "vector")
    mask = _features(ctx, "mask")
    try:
        out, dropped = V.clip(feats, mask)
    except ValueError as e:
        raise ToolError(str(e)) from e
    if not out:
        raise ToolError("Kesish natijasi bo'sh: obyektlar maska bilan kesishmaydi.")
    ctx.log(f"Clip: {len(feats)} obyektdan {len(out)} tasi qoldi ({dropped} tasi maskadan tashqarida).")
    ctx.save_vector("clipped", V.fc(out), label="Kesilgan vektor")
    ctx.report("summary", {"input_features": len(feats), "output_features": len(out), "outside_mask": dropped})
    ctx.progress(100)


register(Tool(
    id="vector.clip", category="Vector Analysis", name="Kesish (clip)",
    description="Vektor obyektlarni poligon maska (masalan AOI yoki tuman chegarasi) bilan kesadi.",
    params=[
        Param("vector", "vector", "Kesiladigan vektor", "Har qanday geometriya (EPSG:4326)."),
        Param("mask", "vector", "Maska poligon", "Bir yoki bir nechta poligon; ularning birlashmasi ishlatiladi."),
    ],
    outputs=[Output("clipped", "vector", "Kesilgan vektor")],
    run=run_clip, version="1",
    edu={
        "what": "Clip — kirish obyektlarining faqat maska poligoni ichidagi qismi qoladi (geometrik kesishma), atributlar saqlanadi.",
        "why": "Ma'lumotni o'rganilayotgan hudud (AOI, tuman, viloyat) bilan cheklash: masalan butun shahar poligonlaridan faqat bitta tuman ichidagilarini olish.",
        "inputs": "Kesiladigan vektor va maska (poligon/lar).",
        "formula": "G'_i = G_i ∩ M, M = ∪ maska poligonlari. Bo'sh kesishmali obyektlar tashlanadi.",
        "interpretation": "Kesilgan poligonlarning maydon atributlari (agar bo'lsa) eski bo'lib qoladi — kerak bo'lsa vector.area bilan qayta hisoblang.",
        "limitations": "Kesishma lon/lat tekisligida hisoblanadi (qirralar to'g'ri chiziq deb olinadi) — kichik hududlar uchun farq sezilmaydi. Yaroqsiz poligonlar buffer(0) bilan tuzatiladi.",
        "references": ["Shapely: intersection — https://shapely.readthedocs.io/",
                       "de Smith M.J., Goodchild M.F., Longley P.A., 2018. Geospatial Analysis, 6th ed. (overlay operations)."],
    }))
