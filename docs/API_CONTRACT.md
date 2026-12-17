# API kontrakti va modul egaligi

Bu hujjat parallel ishlayotgan modullar orasidagi kelishuv. Kontraktni o'zgartirish faqat arxitektor orqali.

## 1. Asosiy g'oya

- **Dataset** — platformadagi har qanday ma'lumot: sun'iy yo'ldosh sahnasidan AOI bo'yicha kesilgan raster, algoritm natijasi yoki yuklangan fayl. Raster datasetlar — GeoTIFF (deflate, ichki overview'lar bilan), har bir kanalning nomi bor (`blue`, `green`, `red`, `nir`, `swir16`, `swir22`, `qa` ...). Vektor datasetlar — GeoJSON (EPSG:4326).
- **Tool** — Processing Toolbox'dagi algoritm (`app/tools/base.py`). Barcha tool'lar bir xil kontraktga ega: parametrlar sxemasi, ta'limiy tavsif (`edu`), chiqishlar.
- **Job** — tool'ning bitta ishga tushirilishi. Navbat PostgreSQL `job` jadvalida (`FOR UPDATE SKIP LOCKED`), bajaruvchi — alohida `worker` jarayon(lar)i. Bir xil `cache_key` (tool + kirishlar + parametrlar + versiya) bo'lsa, qayta hisoblanmaydi.
- **Pipeline** — tool'lar zanjiri (graf). Har bir qadam oldingi qadam chiqishini kirish sifatida oladi.
- **Provenance** — har bir datasetda `provenance.real` (haqiqiy sun'iy yo'ldosh ma'lumotidan hosil bo'lganmi), `provenance.demo`, `scene_ids`, `provider`, `tool_id`, `params`, `parent_ids`. UI har doim REAL / DEMO belgisini ko'rsatadi.

## 2. Endpoint'lar (prefiks `/api`)

| Metod | Yo'l | Tavsif |
|---|---|---|
| GET | `/health` | DB, storage, worker holati, cheklovlar, `tile_cache` statistikasi (shu API jarayoni) |
| GET | `/reference/satellites` | `catalog/sensors.py` dagi ma'lumotnoma (manbalar bilan) |
| GET | `/reference/indices` | `engine/indices.py` dagi `INDICES` |
| GET | `/reference/composites` | Sentinel-2 va Landsat RGB presetlari |
| GET | `/catalog/collections` | `[{id, title, provider, requires_key}]` |
| POST | `/catalog/search` | `{collection, aoi, start, end, max_cloud, limit}` → `{provider, count, notes[], scenes: SceneSummary[]}` |
| GET | `/scenes/{id}` | `{scene: SceneSummary, metadata: {...}}` (topshiriqdagi metadata ro'yxati) |
| GET | `/scenes/{id}/spectrum?lon=&lat=` | nuqtadagi barcha kanallar reflectance qiymati (spektral egri chiziq) |
| POST | `/aoi/describe` | `{geometry}` → `AoiInfo` (geodezik maydon, perimetr, bbox, centroid, UTM CRS) |
| GET | `/boundaries?country=UZB&level=1&parent=` | `[{id, name, level, parent_id, bbox, source}]` |
| GET | `/boundaries/{id}` | GeoJSON Feature (geometriya + manba) |
| GET | `/boundaries/search?q=` | nom bo'yicha qidirish |
| GET | `/tools` | `ToolSpec[]` (kategoriya bo'yicha) |
| GET | `/tools/{id}` | `ToolSpec` |
| POST | `/jobs` | `{tool_id, inputs: {param: dataset_id \| scene_id \| GeoJSON}, params, project_id?}` → `Job` (kesh topilsa `cached: true`, `status: done`) |
| GET | `/jobs?project_id=&status=&limit=50&offset=0` | `{items: Job[], total}` |
| GET | `/jobs/{id}` | `Job` |
| POST | `/jobs/{id}/cancel` | bekor qilish |
| GET | `/datasets?project_id=&kind=&job_id=&q=&limit=&offset=` | `{items: Dataset[], total, limit, offset}`; `q` — nom bo'yicha qidiruv (qism satr, katta-kichik harf farqsiz) |
| GET | `/datasets/{id}` | `Dataset` |
| PATCH | `/datasets/{id}` | `{name?, style?}` |
| DELETE | `/datasets/{id}` | o'chirish (fayl, preview va tile keshi ham) |
| GET | `/datasets/{id}/tiles/{z}/{x}/{y}.png` | XYZ tile (style query bilan o'zgartirish mumkin: `bands`, `min`, `max`, `cmap`; `tilesize` 64–512). 200 PNG, rasterdan tashqarida 204; `ETag` + `If-None-Match` → 304 (6-bo'lim) |
| GET | `/datasets/{id}/preview` | `{url, coordinates, bounds_lonlat, width, height, style}` — butun dataset uchun bitta PNG (EPSG:3857); `url` → `/datasets/{id}/preview.png?...` (`ETag`/304) |
| GET | `/datasets/{id}/identify?lon=&lat=` | `{lon, lat, x, y, crs, values: {band: value}, indices?: {...}}` |
| GET | `/datasets/{id}/geojson` | vektor dataset mazmuni |
| GET | `/datasets/{id}/download?format=tif\|png\|geojson` | eksport |
| POST | `/datasets/upload` | multipart (`file`, `name?`, `project_id?`, `band_names?`): GeoTIFF, GeoJSON, KML → `Dataset`. Raster COG qilib saqlanadi. Cheklovlar: 413 hajm, 415 format, 422 (CRS yo'q, VRT/boshqa drayver, piksel/kanal/qiymatlar soni, dtype, KML DOCTYPE/ENTITY, uchlar soni) |
| GET/POST | `/projects?q=&limit=&offset=` | ro'yxat (`q` — nom bo'yicha qidiruv) / yangi loyiha (201) |
| GET/PUT/DELETE | `/projects/{id}` | `{id, name, state}`. `DELETE ?keep_data=false` (standart): faol vazifalar bekor qilinadi, loyiha datasetlari (fayli bilan) va tugagan vazifalari o'chadi, ishlayotgan vazifa loyihadan ajratiladi. `?keep_data=true`: faqat loyiha o'chadi, datasetlar/vazifalar `project_id = null` bo'lib qoladi. Javob 204, sonlar sarlavhalarda: `X-Deleted-Datasets`, `X-Deleted-Files`, `X-Deleted-Jobs`, `X-Cancelled-Jobs`, `X-Detached-Jobs`, `X-Detached-Datasets` (CORS `expose_headers` da) |
| GET | `/projects/{id}/usage` | `{datasets, jobs, active_jobs, pipelines}` — o'chirishdan oldin nima ta'sirlanishini ko'rsatish uchun |
| GET/POST | `/pipelines?project_id=&q=&limit=&offset=` | saqlangan pipeline'lar (`q` — nom bo'yicha qidiruv) |
| GET/PUT/DELETE | `/pipelines/{id}` | `{id, name, graph}` |
| POST | `/pipelines/{id}/run` (yoki `/pipelines/run` graf bilan) | `{run_id, jobs: Job[]}` |
| GET | `/pipelines/runs/{run_id}` | qadamlar holati va oraliq natijalar |
| POST | `/pipelines/validate` | graf tekshiruvi: kanallar mosligi, ulanishlar → `{ok, errors: [{node, message}]}` |

Turlar: `frontend/src/lib/types.ts`.

Ro'yxatlar (`/datasets`, `/jobs`, `/projects`, `/pipelines`, `/training-sets`) — `{items, total, limit, offset}`,
`limit` 1…200 (`RSLAB_MAX_PAGE_SIZE`), standart 50. Istisno: `/boundaries` (geometriyasiz, ≤ 5000).

Xatolar har doim JSON `{"detail": "<o'zbekcha xabar>"}` (validatsiyada qo'shimcha `errors: [{field, message, type}]`):
400 noto'g'ri so'rov, 403 begona Origin (CSRF himoyasi, `docs/SECURITY.md`), 404 topilmadi, 409 vazifa holati
(masalan tugagan vazifani bekor qilish), 413 so'rov tanasi/fayl juda katta, 415 fayl formati, 422 kirish xatosi,
500 kutilmagan xato (tafsilot server log'ida), 503 xizmat tayyor emas (masalan chegaralar yuklanmagan).
**502 — tashqi ma'lumot manbasi xatosi** (`/catalog/search`, `/scenes/{id}`, `/scenes/{id}/spectrum`, katalog
bilan ishlovchi tool'lar): `detail` manba nomi va sababni aytadi, so'ng maslahat, masalan
`"Microsoft Planetary Computer (Landsat C2 L2) bilan bog'lanib bo'lmadi: ProxyError: ... Internet ulanishini
tekshiring yoki keyinroq urinib ko'ring."`. Frontend 502 ni "manba vaqtincha mavjud emas" sifatida ko'rsatadi.

`ToolSpec.params[].type` qiymatlari: `raster`, `vector`, `scene`, `aoi`, `number`, `integer`, `string`, `enum`, `bool`, `bands` (kanal nomlari ro'yxati), `band` (bitta kanal), `expression` (raster calculator), `json`.

## 3. Tool kategoriyalari va id'lar

| Kategoriya | Misollar (`id`) | Fayl |
|---|---|---|
| Data | `data.acquire` (sahna + AOI → kesilgan reflectance raster), `data.spectrum` | `app/tools/data.py` |
| Raster Analysis | `raster.clip`, `raster.merge`, `raster.mosaic`, `raster.reproject`, `raster.resample`, `raster.calculator`, `raster.extract_bands`, `raster.composite`, `raster.statistics`, `raster.cloudmask` | `app/tools/raster.py` |
| Image Enhancement | `enhance.stretch`, `enhance.histeq`, `enhance.clahe`, `enhance.gamma`, `enhance.gaussian`, `enhance.median`, `enhance.bilateral`, `enhance.dos` | `app/tools/enhance.py` |
| Spectral Indices | `indices.ndvi`, `indices.ndwi`, `indices.mndwi`, `indices.ndbi`, `indices.savi`, `indices.evi`, `indices.nbr`, `indices.custom` | `app/tools/indices.py` |
| Classification | `classify.kmeans`, `classify.isodata`, `classify.random_forest`, `classify.svm`, `classify.threshold`, `classify.majority_filter`, `classify.sieve` | `app/tools/classification.py` |
| Change Detection | `change.image_difference`, `change.index_difference`, `change.landcover` | `app/tools/change.py` |
| Vector Analysis / Geometry / Conversion | `vector.raster_to_vector`, `vector.buffer`, `vector.dissolve`, `vector.area`, `vector.clip` | `app/tools/vector.py` |
| Statistics | `stats.zonal`, `stats.histogram`, `stats.class_area` | `app/tools/statistics.py` |

## 4. Fayl egaligi (parallel ishlash qoidasi)

Har bir modul faqat o'z fayllarini o'zgartiradi. Umumiy fayllar faqat o'qiladi; o'zgarish kerak bo'lsa — o'z faylingizda yordamchi yozing va izohda yozing.

| Egasi | Fayllar |
|---|---|
| Arxitektor (umumiy, faqat o'qish) | `docs/ARCHITECTURE.md`, `docs/API_CONTRACT.md`, `backend/sql/001_init.sql`, `backend/app/tools/base.py`, `backend/app/engine/{grid,reader,render}.py`, `frontend/src/lib/{types,store}.ts` |
| Satellite Data Engine | `backend/app/catalog/*`, `backend/app/tools/data.py`, `backend/tests/unit/test_catalog*.py`, `backend/tests/unit/test_data*.py`, `docs/DATA_SOURCES.md` |
| Raster Processing | `backend/app/engine/{composite,indices,preprocess,enhance,rastercalc,rasterops,cloudmask}.py`, `backend/app/tools/{raster,enhance,indices}.py`, `backend/tests/unit/test_raster*.py`, `backend/tests/unit/test_enhance*.py`, `backend/tests/unit/test_indices*.py` |
| Classification & Analytics | `backend/app/engine/{classify,accuracy,change,postprocess,zonal,vectorops}.py`, `backend/app/tools/{classification,change,vector,statistics}.py`, `backend/tests/unit/test_analytics*.py` |
| Database & Backend | `backend/app/{main,config,db,schemas}.py`, `backend/app/api/*`, `backend/app/jobs/*`, `backend/app/boundaries/*`, `backend/app/tools/registry.py`, `backend/sql/002_*.sql` va keyingilar, `backend/Dockerfile`, `docker-compose.yml`, `.env.example`, `backend/scripts/*`, `backend/tests/unit/test_api*.py`, `backend/tests/conftest.py` |
| Frontend & UI/UX | `frontend/src/app/*`, `frontend/src/components/{layout,panels,toolbox,jobs,pipeline,ui,learn}/*`, `frontend/src/lib/{api,format,i18n}.ts`, `frontend/src/lib/store.ts` (faqat yangi maydon qo'shish) |
| Globe & GIS Map | `frontend/src/components/map/*`, `frontend/src/lib/geo/*` |
| QA & Integration | `backend/tests/e2e/*`, `frontend/tests/*`, `docs/QA_REPORT.md` |

## 5. O'quv namunalari (training samples) — `/training-sets`

Foydalanuvchi xaritada chizadigan, sinf bilan belgilangan poligon/nuqtalar (QA-M3). Jadval: `training_set`
(`sql/003_training.sql`) + mavjud `training_sample` (`set_id` ustuni qo'shilgan). Kod: `backend/app/api/training.py`,
UI: `frontend/src/components/panels/{TrainingPanel.tsx,trainingApi.ts}`, `frontend/src/components/map/TrainingDraw.tsx`.
Barcha geometriyalar EPSG:4326 (GeoJSON `[lon, lat]`), maydon geodezik (`ST_Area(geom::geography)`, gektar).
Xatolar — 422 va o'zbekcha `detail`.

| Metod | Yo'l | Tavsif |
|---|---|---|
| GET | `/training-sets?project_id=&limit=&offset=` | `{items: TrainingSet[], total}` |
| POST | `/training-sets` | `{name, project_id?, classes?}` → `TrainingSet` (201). `classes` berilmasa standart 5 sinf: 1 Suv `#2b6cb0`, 2 O'simlik `#2f855a`, 3 Shahar hududi `#c53030`, 4 Ochiq tuproq `#b7791f`, 5 Qishloq xo'jaligi `#d69e2e` (kodlar `classify.sample_reference` bilan mos) |
| GET | `/training-sets/{id}` | `TrainingSet` |
| PATCH | `/training-sets/{id}` | `{name?, classes?}`. Sinf: `{code: 1..255 (noyob), name: 1–60 belgi (noyob), color: "#rrggbb"}`. Namunasi bor sinfni olib tashlash — 422; nom o'zgarsa namunalardagi `class_name` ham yangilanadi |
| DELETE | `/training-sets/{id}` | 204; namunalar ham o'chadi (eksport qilingan datasetlar qoladi) |
| GET | `/training-sets/{id}/samples` | FeatureCollection; `Feature.id` = namuna id, `properties: {sample_id, class_code, class_name, area_ha (nuqtada null), source, created_at}` |
| POST | `/training-sets/{id}/samples` | GeoJSON Feature (`properties.class_code`) yoki `{geometry, class_code}`; Polygon/MultiPolygon/Point/MultiPoint. Tekshiruv: lon/lat oralig'i, NaN, uchlar ≤ 10 000, poligon ≤ `RSLAB_MAX_AOI_KM2`; noto'g'ri poligon shapely `make_valid` bilan tuzatiladi (`properties.fixed = true`, `message`); maydoni nol — 422; sinf to'plamda yo'q — 422. → yaratilgan Feature (201) |
| DELETE | `/training-sets/{id}/samples/{sample_id}` | 204 |
| GET | `/training-sets/{id}/geojson` | FeatureCollection: `class_code, class_name, area_ha, sample_id, source` (RF/SVM formatida) |
| GET | `/training-sets/{id}/summary` | `{classes: [{code, name, color, polygons, points, samples, area_ha, tiny_polygons}], totals, ready, warnings: [{level: error\|warning\|info, code, message, class_code}]}`. Ogohlantirishlar: `empty`, `few_classes` (<2 sinf — `ready=false`), `single_sample` (sinfda 1 ta obyekt — poligon bo'yicha train/test bo'linishi mumkin emas, fazoviy avtokorrelyatsiya tufayli aniqlik oshib ketadi), `few_samples` (2–4 ta), `class_empty`, `tiny_polygons` (< 1 S2 piksel, 0.01 ga), `imbalance` (maydon farqi >10×), `overlap` (turli sinf namunalari ustma-ust) |
| POST | `/training-sets/{id}/export` | `{name?, force?}` → `{dataset: Dataset, reused, features}`. Vektor dataset (GeoJSON fayl `storage/training/`), `provenance: {real: false, demo: false, source: "user_training", training_set_id, note}`, uslub sinf ranglari bilan. To'plam oxirgi eksportdan keyin o'zgarmagan bo'lsa o'sha dataset qaytadi (`reused: true`) — job keshi ishlaydi. Dataset `classify.random_forest` / `classify.svm` ning `training` (yoki `validation`) kirishiga beriladi |
| POST | `/training-sets/{id}/import` | `{dataset_id, class_field="class_code", name_field="class_name", replace=false}` → `{imported, skipped: {no_class, bad_class, geometry}, added_classes, set}`. Vektor datasetdan (masalan `classify.sample_reference` natijasi); to'plamda yo'q kodlar sinf sifatida qo'shiladi, mavjud sinf nomi o'zgarmaydi |

`TrainingSet`: `{id, project_id, name, classes: [{code, name, color}], samples, polygons, points, export_dataset_id,
exported_at, export_stale, created_at, updated_at}`.

UI kontrakti (frontend): `store.leftPanel = "training"` — O'quv namunalari paneli; `store.toolPreset = {toolId, values,
nonce}` — `ToolForm` mos tool ochilganda qiymatlarni oldindan to'ldiradi (masalan `{training: dataset_id, raster: ...}`);
`training`/`validation` nomli vektor kirishlarda `tset:<id>` qiymati — yuborishdan oldin `/export` bilan dataset id ga almashtiriladi.

## 6. M5: kesh sarlavhalari, cheklovlar, xizmat buyruqlari

**HTTP kesh (tile va preview.png).** `ETag` = sha1(dataset id, hal qilingan uslub, fayl mtime/hajmi, z/x/y,
tilesize) — kuchli ETag; `If-None-Match` (ro'yxat, `W/`, `*` qo'llab-quvvatlanadi) mos kelsa 304 tanasiz.
`Cache-Control`: uslub URL'da to'liq (`bands` + `min` + `max`, bitta kanalda `cmap` ham) → `private,
max-age=86400`; aks holda → `private, no-cache` (datasetning saqlangan uslubi PATCH bilan o'zgarishi mumkin —
brauzer har safar ETag bilan tekshiradi). Uslub, fayl yoki dataset o'zgarsa ETag o'zgaradi. Server ichida —
chizilgan PNG'lar LRU (`RSLAB_TILE_CACHE_MB`) va ochiq fayllar pool'i.

**Cheklovlar.** So'rov tanasi: JSON ≤ `RSLAB_MAX_JSON_BODY_MB` (16), yuklash ≤ `RSLAB_MAX_UPLOAD_MB` → 413.
`POST /jobs` va pipeline qadamlari: `params` (kirish geometriyalaridan tashqari) ≤ `RSLAB_MAX_JOB_PARAMS_KB` (64),
inline GeoJSON kirish uchlari ≤ `RSLAB_MAX_VECTOR_VERTICES` → 422. Yuklash: 2-jadvaldagi cheklovlar.
Brauzerdan kelgan POST/PUT/PATCH/DELETE: `Origin` `RSLAB_CORS_ORIGINS` da yoki server o'zi bo'lishi kerak → aks
holda 403 (`Origin`siz mijozlar o'tadi). Rate limiting yo'q — `docs/SECURITY.md`.

**Natija rasterlari — COG** (DEFLATE, 256×256 blok, ichki overview'lar; sinf rasterlarida NEAREST).
RF/SVM natijasi sinf ranglari va nomlarini o'quv namunalaridan oladi: obyekt atributi `class_color`
(`/training-sets/{id}/export` va `/geojson` yozadi) yoki vektor dataset uslubi `style.classes`; bo'lmasa —
standart LANDCOVER palitrasi.

**Storage tozalash.** `python -m app.jobs.cleanup [--dry-run] [--json] [--orphan-hours N] [--preview-days N]
[--failed-job-hours N]`; worker supervisor har `RSLAB_CLEANUP_INTERVAL_MIN` daqiqada. Faqat storage ichida,
symlink'larga tegmaydi, dataset fayllari va faol vazifa papkalari saqlanadi (`backend/README.md`).

**SQL migratsiyalar** (`backend/sql/`, `init_db()` tartib bilan, idempotent): `001_init.sql`,
`002_jobs_pipelines.sql`, `003_training.sql` (o'quv to'plamlari), `004_indexes.sql` (ro'yxat indekslari:
`job(created_at)`, `job(cache_key) WHERE status IN (queued, running)`, `dataset(created_at)`,
`dataset(project_id|kind, created_at)`, `project/pipeline/training_set(updated_at)`; `pg_trgm` mavjud bo'lsa
`name ILIKE` qidiruvi uchun trigram GIN — kengaytma yaratib bo'lmasa NOTICE bilan o'tkazib yuboriladi).
