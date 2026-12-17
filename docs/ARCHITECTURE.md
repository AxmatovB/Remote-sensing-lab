# Remote Sensing Lab — arxitektura

Ushbu hujjat platformaning texnik tuzilishini tushuntiradi. Asosiy tamoyil: **har bir xarita va raqam real sun'iy yo'ldosh ma'lumotidan real algoritm bilan hisoblanadi**. Demo ma'lumot ishlatilgan joyda u `DEMO` deb belgilanadi.

## 1. Umumiy sxema

```
┌──────────────────────────┐        ┌───────────────────────────────┐
│  Frontend (Next.js, TS)  │  HTTP  │  Backend (FastAPI, Python)     │
│  Tailwind, MapLibre GL,  │ ─────► │  /api/catalog   STAC qidiruv   │
│  ECharts                 │        │  /api/scenes    metadata, piksel│
│  - xarita, layer manager │ ◄───── │  /api/process   qayta ishlash  │
│  - bo'limlar va labs     │  PNG,  │  /api/jobs      holat, eksport │
└──────────────────────────┘  JSON  └──────────────┬────────────────┘
                                                   │
                     ┌─────────────────────────────┼─────────────────────────┐
                     ▼                             ▼                         ▼
          PostgreSQL + PostGIS          Processing engine             Ochiq ma'lumot manbalari
          aoi, scene, job, output,      (rasterio/GDAL, NumPy,        - Element 84 Earth Search STAC
          training_sample               scikit-learn, SciPy,            (Sentinel-2 L2A, kalitsiz)
                                        OpenCV, Shapely, GeoPandas)   - AWS sentinel-cogs (COG)
                                        storage/ (GeoTIFF, PNG,       - Planetary Computer STAC
                                        GeoJSON)                        (Landsat 8/9 C2 L2, kalitsiz)
                                                                      - CDSE / USGS / Earthdata / GEE
                                                                        (kalit bilan, .env orqali)
```

Og'ir hisoblash faqat backendda. Brauzerga faqat tayyor PNG (xaritada ko'rsatish uchun), statistikalar va GeoJSON keladi.

## 2. Ma'lumot manbalari

| Manba | Nima beradi | Kalit kerakmi | Holat |
|---|---|---|---|
| Earth Search STAC (`earth-search.aws.element84.com/v1`) | Sentinel-2 L2A sahnalar qidiruvi | Yo'q | Asosiy |
| AWS `sentinel-cogs` bucket | Sentinel-2 L2A COG fayllari va STAC item JSON | Yo'q | Asosiy (STAC API ishlamasa ham zaxira qidiruv shu orqali) |
| Microsoft Planetary Computer STAC | Landsat 8/9 Collection 2 Level-2 | Yo'q (anonim SAS token) | Asosiy Landsat manbasi |
| Copernicus Data Space Ecosystem | Sentinel-1/2 to'liq arxiv | Ha | `.env` ga kalit qo'shilsa yoqiladi |
| USGS EarthExplorer / M2M | Landsat original arxivi | Ha | Ta'lim bo'limida qo'lda yuklash yo'riqnomasi |
| NASA Earthdata | MODIS | Ha | `.env` orqali |
| Google Earth Engine | Bulutli hisoblash | Ha (service account) | Ta'lim bo'limida taqqoslash uchun |

Platforma hech qayerda foydalanuvchi nomidan akkaunt ochmaydi. Kalit kerak bo'lgan manbalar `.env` faylida o'zingiz to'ldiradigan sozlama.

## 3. Papka tuzilmasi

```
backend/
  app/
    main.py            FastAPI ilova, router'lar
    config.py          sozlamalar (.env)
    db.py, models.py   SQLAlchemy + GeoAlchemy2 (PostGIS)
    schemas.py         Pydantic sxemalar (API kirish/chiqish)
    jobs.py            ishlov vazifalarini bajarish, vaqtni o'lchash, saqlash
    catalog/
      sensors.py       sun'iy yo'ldosh va kanal ma'lumotlari (rasmiy manbalar bilan)
      earth_search.py  Sentinel-2 STAC qidiruv
      s3_sentinel.py   STAC API'siz zaxira qidiruv (MGRS + S3)
      planetary.py     Landsat 8/9 STAC qidiruv + SAS imzo
    engine/
      reader.py        COG'dan AOI bo'yicha kanallarni o'qish, scale/offset
      composite.py     RGB band combination, stretch
      indices.py       NDVI, NDWI, MNDWI, NDBI, SAVI, EVI, NBR
      cloudmask.py     SCL (Sentinel-2) va QA_PIXEL (Landsat) maskalari
      preprocess.py    resampling, reprojection, clipping, mosaic, shovqin filtri
      classify.py      K-Means, Random Forest, SVM
      accuracy.py      confusion matrix, OA, PA, UA, Kappa
      change.py        image differencing, indeks o'zgarishi, maydon
      postprocess.py   majority filter, sieve, vektorlashtirish, maydon
      render.py        PNG (EPSG:3857), rang shkalalari
    api/               HTTP endpoint'lar
  sql/001_init.sql     PostGIS sxemasi
  tests/               real ma'lumotda testlar
frontend/
  src/app/             Next.js sahifalar (bo'limlar, laboratoriyalar)
  src/components/      xarita, layer manager, grafiklar
  src/lib/             API klient, ma'lumotnoma
docs/                  arxitektura, manbalar ro'yxati
docker-compose.yml     postgis + backend + frontend
```

## 4. Ma'lumotlar bazasi (PostGIS)

| Jadval | Maqsadi | Asosiy ustunlar |
|---|---|---|
| `aoi` | Foydalanuvchi tanlagan hudud | `id`, `name`, `geom geometry(Polygon,4326)`, `area_km2` |
| `scene` | Topilgan real sahnalar keshi | `id` (STAC id), `collection`, `platform`, `sensor`, `datetime`, `cloud_cover`, `epsg`, `processing_level`, `footprint geometry(MultiPolygon,4326)`, `assets jsonb`, `properties jsonb`, `provider` |
| `job` | Har bir qayta ishlash amaliyoti | `id`, `kind`, `status`, `params jsonb`, `aoi_id`, `scene_ids`, `started_at`, `finished_at`, `exec_ms`, `error`, `log jsonb` |
| `output` | Natija fayllari | `id`, `job_id`, `kind` (geotiff/png/geojson), `path`, `crs`, `pixel_size`, `width`, `height`, `bounds geometry(Polygon,4326)`, `stats jsonb` |
| `training_sample` | Supervised classification uchun namunalar | `id`, `aoi_id`, `class_code`, `class_name`, `geom`, `source` (user / reference) |

To'liq SQL: `backend/sql/001_init.sql`.

## 5. Qayta ishlash konveyeri

Har bir `job` quyidagilarni saqlaydi va UI'da ko'rsatadi: **Input Raster → Algorithm → Parameters → Status → Output Raster → Execution Time**.

1. AOI va sahna(lar) tanlanadi.
2. `reader` COG fayllardan faqat AOI oynasini o'qiydi (HTTP range so'rovlari, butun sahna yuklanmaydi), kanallarni umumiy gridga (masalan 10 m, sahnaning UTM proyeksiyasi) keltiradi va `raster:bands` metadata'dagi `scale`/`offset` bilan DN → reflectance'ga o'giradi.
3. Algoritm ishlaydi (indeks, klassifikatsiya, o'zgarish va h.k.).
4. Natija GeoTIFF (float32, asl CRS), xarita uchun PNG (EPSG:3857) va kerak bo'lsa GeoJSON sifatida saqlanadi.
5. Statistika (min/max/mean/histogram, sinflar maydoni) `output.stats` ga yoziladi.

## 6. Ilmiy aniqlik qoidalari

- Kanal to'lqin uzunliklari ESA (Sentinel-2 MSI) va USGS (Landsat 8/9 OLI/TIRS) rasmiy hujjatlaridan olinadi, manbasi `sensors.py` da ko'rsatilgan.
- DN → reflectance o'tkazish sahnaning o'z metadata'sidagi koeffitsientlar bilan bajariladi (Sentinel-2 L2A uchun `scale 0.0001`, `offset -0.1` — processing baseline 04.00 dan keyin; Landsat C2 L2 uchun `scale 0.0000275`, `offset -0.2`).
- Har bir algoritm sahifasida uning cheklovlari yoziladi (masalan, pikselli train/test bo'linishi aniqlikni oshirib ko'rsatishi mumkin).

## 7. Ishlab chiqish tartibi

1. Arxitektura ✔
2. DB sxemasi
3. Backend processing engine
4. Sentinel-2 / Landsat integratsiyasi
5. Interaktiv xarita
6. Image processing modullari
7. Laboratoriyalar
8. Vizualizatsiya
9. Testlar
10. Optimallashtirish
