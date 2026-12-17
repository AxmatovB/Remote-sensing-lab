# Remote Sensing Lab — backend

FastAPI + PostgreSQL/PostGIS + alohida worker jarayonlari. Barcha xarita va raqamlar real sun'iy yo'ldosh
ma'lumotidan real algoritm bilan hisoblanadi. API kontrakti: `docs/API_CONTRACT.md`, interaktiv hujjat: `/docs`.

## Tuzilma

| Papka/fayl | Vazifasi |
|---|---|
| `app/main.py` | FastAPI ilova, router'lar (`/api`), CORS, xatolarni o'zbekcha JSON qilib qaytarish |
| `app/config.py` | Sozlamalar (`RSLAB_*` muhit o'zgaruvchilari / `.env`) |
| `app/db.py` | PostgreSQL ulanishi, `init_db()` — `sql/*.sql` ni tartib bilan, idempotent bajaradi |
| `app/schemas.py` | Pydantic sxemalar |
| `app/api/` | Endpoint'lar: health, reference, catalog/scenes, aoi, boundaries, tools, jobs, datasets, projects, pipelines |
| `app/jobs/` | Navbat (`queue.py`), kirish tekshiruvi (`inputs.py`), worker supervisor (`worker.py`), bajaruvchi (`runner.py`), DB'ga yozuvchi ToolContext (`context.py`), pipeline'lar (`pipeline.py`) |
| `app/tools/registry.py` | Processing Toolbox modullarini yuklaydi (buzilgan modul ilovani to'xtatmaydi) |
| `app/boundaries/` + `scripts/load_boundaries.py` | Real ma'muriy chegaralar (geoBoundaries, Natural Earth) |
| `app/api/tile_cache.py` | Tile HTTP keshi: ETag, chizilgan PNG'lar uchun LRU, ochiq rio-tiler Reader'lar pooli |
| `app/engine/cog.py` | Natija va yuklangan rasterlarni COG (Cloud Optimized GeoTIFF) qilib yozish va tekshirish |
| `app/security.py` | So'rov tanasi hajmi, Origin (CSRF) tekshiruvi, GeoJSON uch soni, KML'ni xavfsiz oldindan tekshirish |
| `app/jobs/cleanup.py` | Storage tozalash (`python -m app.jobs.cleanup`; worker supervisor ham davriy ishga tushiradi) |
| `sql/` | `001_init.sql` (asosiy sxema), `002_jobs_pipelines.sql` (navbat, pipeline run, heartbeat), `003_training.sql` (o'quv namunalari to'plamlari), `004_indexes.sql` (ro'yxat/filtr indekslari, `pg_trgm` bo'lsa nom qidiruvi uchun trigram GIN) |

## Job navbati: nega Redis emas, PostgreSQL

- Bitta servis kam: PostgreSQL (PostGIS) baribir kerak.
- Vazifa holati, natija datasetlari va log bitta tranzaksiyada yoziladi — vazifa "yo'qolmaydi".
- Worker'lar vazifani `SELECT ... FOR UPDATE SKIP LOCKED` bilan oladi: bitta vazifani ikki worker ololmaydi,
  qulflangan qatorni kutmasdan keyingisiga o'tadi.
- Bu loyihadagi yuklama (og'ir, lekin kam sonli raster vazifalar) uchun 0.5 s polling yetarli.

Ishlash tartibi:
1. `POST /api/jobs` — kirishlar navbatga qo'yishdan **oldin** tekshiriladi: dataset bormi, kerakli kanallar bormi
   (masalan NDVI uchun `nir` va `red`), parametrlar chegarasi, AOI maydoni. Xato bo'lsa — 422 va o'zbekcha xabar.
2. `cache_key = sha256(tool, versiya, kirishlar, parametrlar)`. Shunday `done` vazifa bor va natija fayllari
   hali mavjud bo'lsa — qayta hisoblanmaydi, o'sha vazifa `cached: true` bilan qaytadi.
3. Worker supervisor (`python -m app.jobs.worker`) `RSLAB_WORKERS` ta jarayon ochadi. Tool har doim worker
   jarayonida bajariladi (API jarayonida emas). Og'ir tool'lar (`heavy=True`, masalan klassifikatsiya) bir vaqtda
   `RSLAB_HEAVY_WORKERS` tadan oshmaydi.
4. Progress va log DB'ga yoziladi (0.5 s da bir marta), `POST /api/jobs/{id}/cancel` — algoritm
   `ctx.check_cancelled()` da to'xtaydi; to'xtamasa `RSLAB_CANCEL_GRACE_S` dan keyin supervisor jarayonni
   o'ldiradi. `RSLAB_JOB_TIMEOUT_S` dan uzoq vazifa ham o'ldiriladi va `failed` bo'ladi.
5. Natijalar `dataset` jadvaliga (fayl yo'li storage'ga nisbatan, chegaralar, kanallar, statistika, uslub,
   provenance) yoziladi; `job.result = {outputs: {nom: dataset_id}, report: {...}}`.
6. Worker o'lsa yoki server qayta ishga tushsa, "running" bo'lib qolgan vazifalar `failed` qilinadi (xabar bilan).

Pipeline: `POST /api/pipelines/run` (yoki saqlangan `/api/pipelines/{id}/run`) barcha qadamlar uchun job'larni
bitta tranzaksiyada yaratadi. Kirishi tayyor qadamlar `queued`, oldingi qadamni kutayotganlar `waiting`.
Qadam tugagach keyingi qadamning `{"node": "...", "output": "..."}` havolasi dataset id bilan almashtiriladi.
Ota-qadam xato bilan tugasa yoki bekor qilinsa, bog'liq qadamlar sababini aytgan holda `failed` bo'ladi.
`POST /api/pipelines/validate` — sikllar, ulanmagan majburiy kirishlar, mavjud bo'lmagan tool/chiqish,
raster/vektor turi va kanal mosligi (masalan `data.acquire` so'ragan kanallar, indeks natijasi bitta kanal).

## Lokal ishga tushirish (Docker'siz)

Talablar: Python 3.12+, PostgreSQL 16 + PostGIS 3.4.

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

createdb rslab && psql rslab -c "CREATE EXTENSION postgis"     # sxemani API o'zi yaratadi
cp ../.env.example .env        # RSLAB_DATABASE_URL va boshqalarni tahrirlang

# 1-terminal: API
uvicorn app.main:app --reload --port 8000
# 2-terminal: worker supervisor
python -m app.jobs.worker
```

Faqat bitta buyruq bilan (ishlab chiqish uchun): `RSLAB_INLINE_WORKER=true uvicorn app.main:app --reload` —
API ishga tushganda worker supervisor'ni subprocess sifatida ochadi va to'xtaganda yopadi.

Tekshirish: `curl localhost:8000/api/health` — `db.ok`, `storage.ok`, `worker.ok` (heartbeat), yuklangan va
yuklanmagan tool modullari.

## Natija fayllari: COG

Har bir natija rasteri va yuklangan GeoTIFF GDAL `COG` drayveri bilan yoziladi: DEFLATE (+ PREDICTOR),
256×256 bloklar, ichki overview'lar (sinf/butun son rasterlari va palitrali rasterlar uchun NEAREST, qolganlari
AVERAGE), ko'p kanalli rasterlarda `INTERLEAVE=BAND`; kanal nomlari, nodata, palitra va teglar saqlanadi.
Tekshirish: `app.engine.cog.cog_info(path)` (rio-cogeo'ga o'xshash: overview'lar, blok o'lchami, tartib).

## Tile'lar va kesh

- `GET /api/datasets/{id}/tiles/{z}/{x}/{y}.png` va `/preview.png` javoblarida `ETag` (dataset id + uslub xeshi +
  fayl imzosi (mtime, hajm) + tile) bor; `If-None-Match` mos kelsa — `304 Not Modified` (tanasiz).
- `Cache-Control`: uslub URL'da to'liq berilgan bo'lsa (`bands` + `min` + `max`, bitta kanalda `cmap` ham) —
  `private, max-age=86400`; aks holda (dataset'ning saqlangan uslubi ishlatiladi va PATCH bilan o'zgarishi
  mumkin) — `private, no-cache` (brauzer har safar ETag bilan tekshiradi, odatda 304 oladi).
- API jarayoni ichida chizilgan PNG'lar LRU'da (`RSLAB_TILE_CACHE_MB`, 64 MB) va ochiq fayllar pool'ida
  (`RSLAB_READER_CACHE_SIZE` ta fayl × `RSLAB_READERS_PER_FILE` handle; bitta handle bir vaqtda bitta oqimda).
  Fayl o'zgarsa (mtime/hajm) yoki dataset o'chirilsa — kesh yozuvlari va handle'lar tashlanadi.
- Reprojeksiya NEAREST (QGIS kabi aniq piksellar va ~2× tezroq); kanal ichida resampling — sinf rasterlari uchun
  NEAREST, qolganlar BILINEAR. PNG siqish darajasi 4.
- `identify` faylni to'liq o'qimaydi: ochiq handle orqali bitta piksellik oyna (`Window(col, row, 1, 1)`).
- Keshlar har uvicorn jarayoni uchun alohida (`--workers N` bo'lsa N nusxa).

- Past zoomda (tile pikseli raster pikselidan 8× katta) faqat raster va tile kesishmasi kichik o'lchamda
  o'qiladi: avval Toshkent fiksturasida z6 tile > 30 s, z0 > 3 daqiqa edi (uvicorn oqimini band qilardi), endi ~0.1 s.

O'lchov (M5; Toshkent fiksturasi 840×781×12 float32, bitta uvicorn jarayoni, 8 parallel mijoz, z12–15 dagi
50 ta noyob tile × 4 uslub): yangi tile'lar 24–28 → 38–45 tile/s; takroriy so'rovlar (LRU) 28 → ~195 tile/s;
`If-None-Match` → 304 (tanasiz); identify 48–50 → 150–167 so'rov/s.

## Storage tozalash

```bash
python -m app.jobs.cleanup --dry-run          # nima o'chishini ko'rsatadi, hech narsa o'chirmaydi
python -m app.jobs.cleanup --json             # bajaradi va JSON hisobot chiqaradi
python -m app.jobs.cleanup --orphan-hours 48 --preview-days 7 --failed-job-hours 12
```

O'chiriladi (faqat `RSLAB_STORAGE_DIR` ichida): `uploads/`, `jobs/<id>/`, `training/` dagi hech bir
`dataset.path` ga tegishli bo'lmagan va `RSLAB_CLEANUP_ORPHAN_HOURS` (24) soatdan eski fayllar; failed/cancelled
vazifa papkalari tugaganidan `RSLAB_CLEANUP_FAILED_JOB_HOURS` (6) soat keyin; bo'sh vazifa papkalari;
`previews/` dagi `RSLAB_CLEANUP_PREVIEW_DAYS` (14) kundan eski yoki dataseti o'chirilgan PNG/JSON'lar.
Hech qachon: dataset fayli va uning `.aux.xml/.ovr/.msk` yon fayllari, faol (queued/waiting/running) vazifa
papkasi, symlink'lar (kuzatilmaydi va o'chirilmaydi). Har o'chirishdan oldin yo'l qayta `resolve()` qilinib
storage ichida ekanligi tekshiriladi. Worker supervisor uni har `RSLAB_CLEANUP_INTERVAL_MIN` (60) daqiqada fon
oqimida ishga tushiradi (0 — o'chirilgan); `RSLAB_CLEANUP_DRY_RUN=true` — faqat log. Bir vaqtda bitta tozalash
(PostgreSQL advisory lock).

## Docker bilan

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec api python scripts/load_boundaries.py
```

Servislar: `db` (postgis/postgis:16-3.4), `api` (port 8000), `worker` (`python -m app.jobs.worker`),
`frontend` (port 3000, `NEXT_PUBLIC_API_URL`). `api` va `worker` bir xil `storage` volume'dan foydalanadi.

## Muhit o'zgaruvchilari

To'liq ro'yxat izohlari bilan: loyiha ildizidagi `.env.example`. Asosiylari:

| O'zgaruvchi | Standart | Ma'nosi |
|---|---|---|
| `RSLAB_DATABASE_URL` | `postgresql+psycopg://rslab:rslab@localhost:5432/rslab` | PostGIS ulanishi |
| `RSLAB_STORAGE_DIR` | `./storage` | Natija fayllari (API va worker uchun umumiy) |
| `RSLAB_WORKERS` / `RSLAB_HEAVY_WORKERS` | 2 / 1 | Parallel vazifalar / ulardan og'irlari |
| `RSLAB_JOB_TIMEOUT_S` | 900 | Vazifa vaqt limiti |
| `RSLAB_CANCEL_GRACE_S` | 10 | Bekor qilingach majburan to'xtatishgacha kutish |
| `RSLAB_INLINE_WORKER` | false | API bilan birga worker ochish (dev) |
| `RSLAB_MAX_AOI_KM2` | 2500 | Qayta ishlanadigan AOI maksimal maydoni |
| `RSLAB_MAX_UPLOAD_MB` | 512 | Yuklanadigan fayl hajmi |
| `RSLAB_CORS_ORIGINS` | `http://localhost:3000` | Frontend manzillari (internetda `*` ishlatmang) |
| `RSLAB_ORIGIN_CHECK` | true | Brauzerdan kelgan yozuvchi so'rovlar faqat shu Origin'lardan (CSRF himoyasi) |
| `RSLAB_MAX_PAGE_SIZE` | 200 | Ro'yxatlarda `limit` chegarasi |
| `RSLAB_MAX_JSON_BODY_MB` | 16 | JSON so'rov tanasi (413) |
| `RSLAB_MAX_JOB_PARAMS_KB` | 64 | Vazifa `params` hajmi (kirish geometriyalaridan tashqari) |
| `RSLAB_MAX_PIXELS` / `RSLAB_MAX_RASTER_VALUES` | 25 mln / 300 mln | Yuklangan raster: piksellar / kenglik×balandlik×kanal |
| `RSLAB_MAX_VECTOR_MB` / `RSLAB_MAX_VECTOR_VERTICES` | 100 / 2 mln | GeoJSON/KML hajmi va uchlar soni (inline GeoJSON ham) |
| `RSLAB_TILE_CACHE_MB` | 64 | Chizilgan tile'lar LRU keshi (0 — o'chirilgan) |
| `RSLAB_READER_CACHE_SIZE` / `RSLAB_READERS_PER_FILE` | 16 / 4 | Ochiq raster fayllar va har biriga handle'lar |
| `RSLAB_CLEANUP_INTERVAL_MIN` | 60 | Davriy storage tozalash (0 — o'chirilgan) |
| `RSLAB_CLEANUP_ORPHAN_HOURS` / `_PREVIEW_DAYS` / `_FAILED_JOB_HOURS` | 24 / 14 / 6 | Tozalash yosh chegaralari |
| `RSLAB_CLEANUP_DRY_RUN` | false | Tozalash faqat hisobot beradi |
| `RSLAB_CDSE_CLIENT_ID/SECRET`, `RSLAB_CDSE_S3_ACCESS_KEY/SECRET_KEY` | — | Copernicus Data Space (ixtiyoriy) |
| `RSLAB_EARTHDATA_TOKEN` | — | NASA Earthdata: HLS/MODIS (ixtiyoriy) |

## Ma'muriy chegaralar

```bash
python scripts/load_boundaries.py                    # UZB ADM0–2 (geoBoundaries gbOpen) + dunyo ADM0 (Natural Earth)
python scripts/load_boundaries.py --world-source cgaz
python scripts/load_boundaries.py --from-dir ~/Downloads/chegaralar   # internet bo'lmasa, qo'lda yuklangan fayllar
```

Manba va litsenziya har bir yozuvda saqlanadi. geoBoundaries — CC BY 4.0, iqtibos: Runfola D. et al. (2020)
*geoBoundaries: A global database of political administrative boundaries.* PLoS ONE 15(4): e0231866.
Natural Earth — public domain. ADM2 → ADM1 bog'lanishi (`parent_id`) eng katta kesishma maydoni bo'yicha.
Skript har bir hostga bir marta urinadi; proksi rad etsa, boshqa hostlarni sinab ko'rmaydi va hisobot beradi.
Chegaralar yuklanmagan bo'lsa `/api/boundaries` 503 va qanday yuklash haqida xabar qaytaradi.
Chegaralar hech qachon o'ylab topilmaydi.

## Xavfsizlik

Batafsil: `docs/SECURITY.md` (tahdid modeli, nima himoyalangan/himoyalanmagan, tavsiya etilgan ishga tushirish).
Qisqacha: **autentifikatsiya yo'q — faqat lokal, bitta foydalanuvchi uchun; internetga auth/reverse proxy'siz
ochmang.** Faqat parametrlangan SQL; ro'yxatlarda `limit` ≤ 200; yuklashda hajm, tur, GTiff drayveri (VRT rad
etiladi), dekompressiya bombasi, GeoJSON/KML hajmi va uchlar soni, KML'da DOCTYPE/ENTITY taqiqi; so'rov tanasi va
job parametrlari hajmi; CORS + Origin tekshiruvi (CSRF); path traversal himoyasi; raster kalkulyator AST oq
ro'yxati. Rate limiting yo'q (reverse proxy'da qo'ying).

## Testlar

Testlar alohida `rslab_test_backend` bazasida (avtomatik yaratiladi) va vaqtinchalik storage'da ishlaydi,
worker'ni alohida jarayon sifatida ishga tushiradi, real Sentinel-2 L2A fiksturasini `/api/datasets/upload`
orqali yuklaydi.

```bash
cd backend
PYTHONPATH=. python -m pytest tests -q --ignore=tests/e2e     # barcha backend testlari
RSLAB_TEST_DB_NAME=rslab_test_meniki PYTHONPATH=. python -m pytest tests -q --ignore=tests/e2e   # boshqa test bazasi
# boshqa PostgreSQL: RSLAB_TEST_DATABASE_URL=... RSLAB_TEST_ADMIN_URL=... ; fiksturalar: RSLAB_FIXTURES=/papka
```

`tests/unit/test_api_plugin_tools.py` — faqat testlar uchun tool'lar (worker ularni `RSLAB_EXTRA_TOOL_MODULES`
orqali yuklaydi); ilova kodida test tool'lari yo'q.
