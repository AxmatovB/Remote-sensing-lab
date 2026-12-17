# Remote Sensing Lab — QA va integratsiya hisoboti

**QA & Integration** · sana: 2026-12-17

Maqsad: tizimni bitta mahsulot sifatida mustaqil tekshirish — backend HTTP orqali (faqat `httpx`, ichki
modullarni chaqirmasdan), frontend esa build, statik audit va `next start` orqali. Ilova kodi o'zgartirilmadi.

---

## 1. Xulosa

| Ko'rsatkich | Natija |
|---|---|
| E2E testlar (backend, HTTP) | **60 o'tdi, 4 xfail (ma'lum nuqson), 1 o'tkazib yuborildi**, 0 yiqildi — ~65 s |
| `RSLAB_E2E_URL` berilmaganda | 65 ta test hammasi `skipped` (oddiy `pytest` buzilmaydi) |
| Frontend `tsc --noEmit` | 0 xato |
| Frontend `npm run lint` | 0 xato |
| Frontend `npm run build` | muvaffaqiyatli (`/` 45 kB, `/learn` 19.3 kB) |
| `next start`: `/`, `/learn`, `/nonexistent` | 200 (24 203 B), 200 (23 112 B), 404 |
| Frontend → backend API chaqiruvlari | 50 ta chaqiruv, **50 tasi** backend marshrutlariga mos (43 marshrut) |
| Topilgan nuqsonlar | **Critical 1, High 1, Medium 3, Low 10** |

Asosiy xulosa: backend ish oqimlari (jonli ma'lumot, yuklangan fayl, pipeline, o'zgarish tahlili, nazoratli
tasniflash) haqiqiy ma'lumot bilan to'g'ri va ilmiy jihatdan izchil ishlaydi. Lekin **hujjatlashtirilgan
Docker/`.env` sozlamasida frontend backendga ulana olmaydi** (QA-C1) — bu nashrdan oldin tuzatilishi shart.

---

## 2. Muhit

| Narsa | Qiymat |
|---|---|
| Python | `.venv` (Python 3.13), `PYTHONPATH=.` (`backend/` dan) |
| Ma'lumotlar bazasi | PostgreSQL 16 + PostGIS 3.4.2, socket `/tmp`, port 5433, alohida DB `rslab_qa` |
| Saqlash | `/tmp/rslab_qa_storage` |
| Server | `uvicorn app.main:app --port 8899`, `RSLAB_INLINE_WORKER=true`, `RSLAB_WORKERS=2`, `RSLAB_HEAVY_WORKERS=1`, `RSLAB_CANCEL_GRACE_S=5` |
| Fiksturalar | `/data/fixtures/S2C_42TWL_20250831_0_L2A_tashkent.tif`, `S2B_42TWL_20200822_0_L2A_tashkent.tif`, `tashkent_aoi.geojson` |
| Tarmoq | Earth Search STAC API, Planetary Computer, geoBoundaries — proksi tomonidan bloklangan; AWS `sentinel-cogs` va `esa-worldcover` S3 — ishlaydi |

Tekshiruvdan keyin: server to'xtatildi, `rslab_qa` bazasi o'chirildi, `/tmp/rslab_qa_storage` o'chirildi.
`rslab` bazasiga tegilmadi.

---

## 3. Ishga tushirish buyruqlari

```bash
# Backend (alohida DB va storage bilan)
createdb -h /tmp -p 5433 -U postgres rslab_qa
cd backend
export RSLAB_DATABASE_URL='postgresql+psycopg://postgres@/rslab_qa?host=/tmp&port=5433'
export RSLAB_STORAGE_DIR=/tmp/rslab_qa_storage RSLAB_INLINE_WORKER=true RSLAB_WORKERS=2 RSLAB_HEAVY_WORKERS=1
PYTHONPATH=. .venv/bin/uvicorn app.main:app --port 8899

# E2E testlar (boshqa terminalda)
cd backend
RSLAB_E2E_URL=http://localhost:8899 PYTHONPATH=. .venv/bin/python -m pytest tests/e2e -q -rxs
# Internetsiz rejim (AWS S3 / WorldCover talab qiladigan testlar o'tkazib yuboriladi):
RSLAB_E2E_URL=http://localhost:8899 RSLAB_E2E_LIVE=0 PYTHONPATH=. python -m pytest tests/e2e -q
# Landsat / Planetary Computer testi faqat ruxsat etilgan tarmoqda:
RSLAB_E2E_LANDSAT=1 ...

# Frontend: tsc, lint, build, next start (3899-port), sahifalar va API kontrakt auditi
RSLAB_E2E_URL=http://localhost:8899 bash frontend/tests/run_frontend_checks.sh
# Faqat statik audit:
RSLAB_E2E_URL=http://localhost:8899 python3 frontend/tests/ui_audit.py
```

Ixtiyoriy o'zgaruvchilar (`backend/tests/e2e/conftest.py`): `RSLAB_E2E_FIXTURES` (fiksturalar papkasi),
`RSLAB_E2E_LIVE` (standart 1), `RSLAB_E2E_LANDSAT` (standart 0).

---

## 4. Ish oqimlari bo'yicha natijalar

### 4.1 Sog'liq va vositalar katalogi — `test_01_health.py` (4/4 o'tdi)

- `/api/health`: db ✓, PostGIS 3.4.2 ✓, storage ✓, worker heartbeat ✓ (2 worker), 8 ta modul hammasi `available`,
  `tool_count = 48`.
- Eslatma: arxitektor topshirig'ida "10 modul" deyilgan, aslida **8 modul / 10 kategoriya** — bu nuqson emas,
  `TOOL_MODULES` va `ARCHITECTURE.md` ga mos.
- `/api/tools`: 48 vositaning har birida `edu` to'liq (what, why, inputs, formula, interpretation, limitations,
  references), nomlar va tavsiflar o'zbekcha. `/api/tools/<yo'q>` → 404.
- Ma'lumotnoma endpointlari (sun'iy yo'ldoshlar, indekslar, SCL/QA) javob beradi.

### 4.2 Jonli A ish oqimi (Toshkent AOI) — `test_02_live_workflow_a.py` (8/8 o'tdi)

| Qadam | Natija |
|---|---|
| `/aoi/describe` | maydon **65.096 km²**, perimetr **32.295 km**, EPSG:32642 — `pyproj.Geod` bilan mustaqil hisob mos |
| `/catalog/search` (sentinel-2-l2a, 2025-08) | 10+ real sahna, masalan `S2C_42TWL_20250831_0_L2A` (bulut 0.011 %), ~1.3 s. Earth Search API bloklangani uchun o'zbekcha izoh: "Earth Search STAC API javob bermadi (ProxyError 403)… AWS sentinel-cogs bucket orqali qidirildi" |
| Sahna metadata | barcha maydonlar bor; `boa_offset_applied` → offset 0, scale 0.0001 |
| Spektr | park nuqtasi: NIR > 4·RED (o'simlik); suv nuqtasi: NIR < GREEN, 0 ≤ NIR < 0.03 |
| `data.acquire` | 4.2 s, 840×781 piksel, 10 m; provenance `real=true`; B08/B8A/B11/B12 to'g'ri; **fiksturaga piksel-pikselga teng (< 1e-4)** |
| Tile | z13 AOI ichida 200 (187 KB PNG), uzoq tile 204, noto'g'ri tile 422 |
| `identify` | NDVI 0.9325 — qo'lda hisoblangan qiymatga teng |

### 4.3 B ish oqimi (yuklangan fayl) — `test_03_workflow_b.py` (10/10 o'tdi)

Zanjir: yuklash → `cloudmask` → `composite` (CIR) → `clahe` → `ndvi` → `kmeans k=5` → `majority 3×3` →
`raster_to_vector` → `class_area`.

- Yuklangan dataset: `real=false`, manba `upload` — to'g'ri.
- Cloudmask: SCL 4 — 12.6 %, 5 — 86.9 %, 6 — 0.15 %; maskalangan kodlar {0,1,3,8,9,10}.
- NDVI hisobot izi (`ndvi.trace`): NIR 0.3748, RED 0.0131 → **0.9325** (formula bilan tekshirildi); o'rtacha NDVI 0.258.
- K-means: 5 klaster; majority filtri yolg'iz piksellarni 10 030 → 2 074 ga kamaytirdi.
- `class_area`: jami 652 038 piksel = **65.2038 km²** (AOI bilan izchil); vektor poligon maydonlari rastr bilan mos.
- Yuklab olish: GeoTIFF (EPSG:32642, qiymatlar [-1, 1], mediana 0.1–0.4), PNG, GeoJSON — hammasi to'g'ri.
- Sinf uslubi va `identify` sinf nomini qaytaradi; preview URL `/api/datasets/.../preview.png`.

### 4.4 C pipeline — `test_04_pipeline.py` (6 o'tdi, 1 xfail)

- To'g'ri graf `/pipelines/validate` → `ok`.
- Noto'g'ri pipeline (`ndwi` ← `ndvi` chiqishi): tugun bo'yicha o'zbekcha xato, `run` → 422 ✓.
- Strukturaviy xatolar: sikl, noma'lum vosita, yo'q kirish, noto'g'ri havola, bo'sh graf — hammasi aniq xato bilan rad etiladi ✓.
- Saqlanmagan pipeline: tugunlar `waiting` → `done` ✓; xatolik keyingi tugunlarga sababi bilan uzatiladi ✓.
- Saqlangan pipeline qayta ishga tushirilganda **barcha tugunlar keshdan** (`cached=true`), chiqishlar bir xil ✓; o'chirish ✓.
- **xfail (QA-M2):** `validate` `change.index_difference` uchun kanal mosligini tekshirmaydi.

### 4.5 O'zgarish tahlili 2020 ↔ 2025 — `test_05_change.py` (3 o'tdi, 1 xfail)

- `change.index_difference` (NDVI): yaroqli 651 554 piksel (65.16 km²); kamayish **1 199.55 ga**, o'sish
  **1 075.79 ga**, ΔNDVI o'rtacha −0.006. ΔNDVI mustaqil qayta hisoblandi — farq < 1e-4 ✓.
- `landcover` o'zgarish matritsasi (ikki threshold xaritasi): matritsa yig'indilari izchil, o'zgargan qism **32.24 %** ✓.
- Noto'g'ri kanallar berilganda ish vaqtida toza, o'zbekcha xato bilan to'xtaydi ✓.
- **xfail (QA-M2):** kanallar navbatga qo'yishdan oldin tekshirilmaydi.

### 4.6 Nazoratli tasniflash (RF + ESA WorldCover) — `test_06_supervised.py` (2/2 o'tdi)

- `classify.sample_reference`: ESA WorldCover 2021 v200, litsenziya CC BY 4.0, har sinfga 150 namuna,
  "Built-up" > 50 % — Toshkent uchun real.
- `classify.random_forest`: OA **0.7867**, Kappa **0.7333**, Pe 0.2, OOB 0.798, poligon bo'yicha ajratish, test 225.
  OA/Pe/Kappa/PA/UA/omission/commission matritsadan qayta hisoblanib tekshirildi; feature importance yig'indisi = 1 ✓.

### 4.7 Mustahkamlik — `test_07_robustness.py` (20 o'tdi, 1 o'tkazib yuborildi)

- 6 ta parallel vazifa (3 og'ir kmeans + 3 gaussian): bir vaqtda ishlayotganlar ≤ 2, og'irlar ≤ 1,
  intervallar ustma-ust ≥ 2 — `RSLAB_WORKERS`/`RSLAB_HEAVY_WORKERS` chegaralari ishlaydi ✓ (3 marta takrorlandi).
- Ishlayotgan og'ir vazifani bekor qilish: < 30 s ichida `cancelled`, worker keyin yangi vazifani bajaradi ✓.
- Bir xil vazifa qayta yuborilsa — `cached` ✓. Chiqish dataseti o'chirilib qayta yuborilsa — qayta hisoblanadi ✓.
- Noto'g'ri parametrlar/so'rovlar → 422, o'zbekcha xabar ✓.
- Yuklash: georeferenssiz TIFF → 422 ("CRS"), buzilgan tif → 422, `.exe` → 415, bo'sh GeoJSON → 422, KML ✓;
  fayl nomida `../` tozalanadi ✓; yuklab olishda path traversal → 404/422 ✓; noto'g'ri format → 422 ✓.
- Juda katta AOI: `describe.processable=false`, `data.acquire` → 422 ✓.
- Chegaralar yuklanmagan: 503 va `load_boundaries` haqida halol xabar ✓.
- Planetary Computer testi standart holatda o'tkazib yuboriladi (`RSLAB_E2E_LANDSAT=1` bilan yoqiladi), chunki
  bu xost bu muhitda bloklangan. Oldingi ishga tushirishda 502 va o'zbekcha xabar qaytgan.

### 4.8 UI kontrakti va ilmiy tekshiruvlar — `test_08_ui_contract_science.py` (7 o'tdi, 2 xfail)

- `ToolForm` dagi `buildJobPayload/defaultValue` mantiqining Python nusxasi bilan **48 vositaning standart
  payload'i** `/pipelines/validate` dan o'tdi (0 xato); enum/bool turlari backend kutganiga mos.
- Sentinel-2 kanal markazlari ESA S2A SRF bilan mos (B08 832.8, B8A 864.7, B11 1613.7, B12 2202.4 nm);
  B-id → common nom xaritasi to'g'ri; Landsat diapazonlari ±0.025 µm ichida; B5 = nir (asset `nir08`).
- SCL ro'yxati va Landsat QA_PIXEL bitlari to'g'ri; Landsat SR scale 0.0000275/−0.2, ST 0.00341802/149.0 to'g'ri.
- 7 ta indeks formulasi `identify` qiymatlari bilan park va suv nuqtalarida tekshirildi ✓.
- 2020 va 2025 medianlari izchil — `boa_offset_applied` tuzatishi fizik jihatdan to'g'ri (suv NIR ≈ 0.003).
- Backendda sun'iy/demo ma'lumot generatori yo'q ✓.
- **2 xfail (QA-H1):** vektor chiqishlar yuklangan/chizilgan kirishlardan ham `real=true` deb belgilanadi.

### 4.9 Frontend — `frontend/tests/run_frontend_checks.sh`, `frontend/tests/ui_audit.py`

- `tsc` 0 xato, `eslint` 0 xato, `next build` OK, `next start`: `/` 200, `/learn` 200, `/nonexistent` 404.
- Statik audit: `lib/api.ts` va to'g'ridan-to'g'ri `fetch/apiGet` dagi 50 yo'l — backend OpenAPI bilan **50/50 mos**;
  bo'sh handler / TODO / qattiq kodlangan sahna ID: 0; inglizcha UI matn nomzodlari: 0 (audit evristikasi bo'yicha).
- Payload formati (`inputs`/`params`, raqamli enum, JSON boolean, pipeline `{node, output}`) backend bilan mos.
- Audit **exit 1** — sababi QA-C1 (konfiguratsiya xatosi, quyida).

---

## 5. Nuqsonlar (jiddiylik bo'yicha)

### CRITICAL

**QA-C1 — Hujjatlashtirilgan sozlamada frontend backendga ulana olmaydi (`/api` prefiksi yo'qoladi)**
- Joylashuv: `.env.example:27` → `NEXT_PUBLIC_API_URL=http://localhost:8000`;
  `docker-compose.yml:78` va `:80` → `${NEXT_PUBLIC_API_URL:-http://localhost:8000}`;
  kod esa `frontend/src/lib/store.ts:166` → `API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api"`,
  `lib/api.ts` yo'llarni (`"/health"`, `"/tools"` …) to'g'ridan-to'g'ri qo'shadi.
- Takrorlash: `cp .env.example .env && docker compose up` (yoki `NEXT_PUBLIC_API_URL=http://localhost:8000 npm run build`)
  → brauzer `http://localhost:8000/health` ga so'rov yuboradi → backend 404 (tekshirildi: `/health` 404, `/api/health` 200).
- Kutilgan: UI `http://localhost:8000/api/...` ga murojaat qiladi. Haqiqiy: butun UI "Backend bilan aloqa yo'q" holatida.
- Tuzatish: `.env.example` va `docker-compose.yml` da `http://localhost:8000/api` yozish, **yoki** kodda `/api` ni
  avtomatik qo'shish (bittasini tanlab, README bilan moslash). Env bo'lmasa (standart) — ishlaydi.

### HIGH

**QA-H1 — Vektor natijalar kirishdan qat'i nazar `REAL` deb belgilanadi**
- Joylashuv: `backend/app/tools/base.py:309` — `save_vector` `prov = {"real": True, "demo": False, ...}` ni
  shartsiz qo'yadi; `save_raster` (`base.py:281` atrofi) esa `real` ni kirishlardan meros oladi.
- Takrorlash: fiksturani yuklash (`real=false`) → `cloudmask` → `kmeans` → `vector.raster_to_vector` →
  `GET /api/datasets/{id}` → `provenance.real = true`. Xuddi shunday, foydalanuvchi chizgan GeoJSON'ga
  `vector.buffer` → `real = true`.
- Kutilgan: kirishlarning hech biri real sun'iy yo'ldosh ma'lumoti bo'lmasa `real=false`.
  Bu loyihaning "yolg'on REAL belgi yo'q" qoidasiga zid. (`classify.sample_reference` ning `real=true` i to'g'ri — WorldCover.)
- Testlar: `test_08_ui_contract_science.py::test_vector_outputs_not_labelled_real_when_inputs_are_uploads`,
  `::test_buffer_of_user_geojson_not_real` (xfail).

### MEDIUM

**QA-M2 — `change.index_difference` kanallari navbatga qo'yishdan oldin tekshirilmaydi**
- Joylashuv: kerakli kanallar `index` parametriga bog'liq, lekin `backend/app/jobs/inputs.py` (`prepare`) va
  `/api/pipelines/validate` buni tekshirmaydi (ehtimol `change.image_difference` ham).
- Takrorlash: NDVI natijasini (1 kanal) `change.index_difference` ga `index=ndvi` bilan berish →
  `POST /api/jobs` 200, vazifa ish vaqtida "'NDVI' datasetida nir, red kanal(lar)i yo'q" bilan yiqiladi;
  `validate` esa `ok: true`.
- Kutilgan (`backend/README.md`: "kirishlar navbatga qo'yishdan OLDIN tekshiriladi"): 422 va pipeline validatsiya xatosi.
- Testlar: `test_04_pipeline.py::test_validate_catches_index_difference_band_mismatch`,
  `test_05_change.py::test_index_difference_prevalidates_bands` (xfail).

**QA-M3 — Foydalanuvchi o'zi belgilagan o'quv namunalari uchun UI/API yo'q**
- `training_sample` jadvali (`backend/sql/001_init.sql:118`) hech qayerda ishlatilmaydi; `ToolForm` vektor tanlovlarida
  (AOI/qatlam) `class_code` yo'q. Nazoratli tasniflash faqat `classify.sample_reference` (WorldCover) yoki
  `class_code` maydonli GeoJSON yuklash orqali mumkin. O'quv platformasi uchun asosiy amaliy mashq yetishmaydi.

**QA-M4 — Laboratoriyalar faqat statik matn**
- `frontend/src/components/learn/Labs.tsx`: mashqlar faqat ko'rsatma matni, ilovaga bog'lanmagan (bosilganda vosita/AOI
  ochilmaydi, natija tekshirilmaydi). Lab 9 `classify.sample_reference` ni eslatmaydi — talaba namunani qayerdan olishni bilmaydi.

### LOW

1. `data.acquire` ning `aoi` parametri `required=False` (`backend/app/tools/data.py:387`), lekin AOI siz ish vaqtida
   yiqiladi (o'zbekcha xabar bilan). Formada majburiy deb ko'rsatilishi kerak.
2. Butun son parametrlariga kasr berilsa jim kesiladi (`backend/app/tools/base.py:159` `int(v)`), masalan 3.7 → 3; 422 kutiladi.
3. `frontend/src/components/panels/SceneDetails.tsx:44` — REAL belgisi `detail.provenance` dan hisoblanadi, lekin
   `/api/scenes/...` `provenance` qaytarmaydi → amalda `!!detail`. `scene.real` yoki metadata'dan olish kerak.
4. `frontend/src/components/learn/Basics.tsx:7` — S2 offset −0.1 (baseline 04.00) deyiladi, ammo Earth Search
   `boa_offset_applied` holatida offset 0 ekanligi aytilmaydi (backend buni to'g'ri qiladi, matn chalg'itadi).
5. S2B/S2C uchun ham S2A SRF markazlari ishlatiladi — farq ahamiyatsiz, faqat ma'lumot uchun.
6. EVI diapazoni `INDICES` da [-1, 1], aslida EVI bu chegaradan chiqishi mumkin (rang shkalasi kesiladi).
7. Bir nechta texnik inglizcha UI so'zlar: `SatelliteTables` ("Common"), `LayerProperties` ("mean", "median"),
   `JobReport` ("Overall Accuracy").
8. Planetary Computer 502 xabari "Ma'lumot manbasiga ulanib bo'lmadi (ProxyError)" — qaysi manba ekanini aytmaydi.
9. `lib/api.ts` `datasets` turida `q` parametri bor, backend uni e'tiborsiz qoldiradi; `api.preview`, `api.spectrum`,
   `api.runSavedPipeline` aniqlangan, lekin UI da ishlatilmaydi.
10. Loyihani o'chirish uning vazifalari va datasetlarini qoldiradi (yetim yozuvlar).

Ma'lumot uchun (nuqson emas): Landsat diapazonlari OLI spetsifikatsiyasidan (B6 1.560–1.660, B7 2.100–2.300 µm),
USGS sahifasida 1.57–1.65 va 2.11–2.29 — ikkalasi ham manbaga ega.

---

## 6. Bu muhitda tekshirib bo'lmagan narsalar

- **Haqiqiy brauzer**: MapLibre xaritasi, ECharts grafiklari, drag&drop, AOI chizish, real CORS — brauzer yo'q;
  o'rniga statik audit + `next start` HTML + payload kontrakti tekshirildi.
- **Docker compose** — Docker yo'q; compose fayli o'qib tahlil qilindi (QA-C1 shu yerda topildi).
- **Earth Search STAC API, Planetary Computer (Landsat), geoBoundaries** — proksi bloklaydi. Earth Search o'rniga
  backendning S3 zaxira qidiruvi tekshirildi; Landsat ish oqimi va chegaralarni yuklash (`scripts/load_boundaries.py`) sinalmadi.
  Eslatma: har bir katalog qidiruvida backend avval Earth Search API ga urinadi (bu ilova dizayni).
- **CDSE / NASA Earthdata** — kalit/akkaunt talab qiladi, sinalmadi.
- Uzoq muddatli yuk, ko'p foydalanuvchi va xotira chegaralari sinalmadi.

---

## 7. Yaratilgan fayllar

- `backend/tests/e2e/__init__.py`, `conftest.py`
- `backend/tests/e2e/test_01_health.py`, `test_02_live_workflow_a.py`, `test_03_workflow_b.py`, `test_04_pipeline.py`,
  `test_05_change.py`, `test_06_supervised.py`, `test_07_robustness.py`, `test_08_ui_contract_science.py`
- `frontend/tests/ui_audit.py`, `frontend/tests/run_frontend_checks.sh`
- `docs/QA_REPORT.md` (ushbu hujjat)

Yangi paket o'rnatilmadi (`httpx`, `pytest`, `numpy`, `rasterio`, `pyproj` venv da bor edi).

---

## Tuzatishlardan keyin (2026-12-17)

| Nuqson | Holat | Tuzatish |
|---|---|---|
| QA-C1 | Tuzatildi | `frontend/src/lib/store.ts`: `NEXT_PUBLIC_API_URL` `/api` bilan ham, `/api`siz ham to'g'ri ishlaydi |
| QA-H1 | Tuzatildi | `base.save_vector` provenance'ni kirishlardan meros oladi; faqat foydalanuvchi geometriyasidan hosil bo'lgan vektor `real=false`; vektor datasetlar worker'da provenance bilan yuklanadi |
| QA-M2 | Tuzatildi | `Tool.band_requirements` (parametrga bog'liq kanallar) — `change.index_difference` navbatdan oldin va `/pipelines/validate` da tekshiriladi |
| QA-M3 | Tuzatildi (M4) | O'quv namunalari: `/training-sets` API, xaritada poligon/nuqta chizish, eksport → RF/SVM |
| QA-M4 | Tuzatildi (M4) | Laboratoriyalar 1–10 interaktiv: qadamlar vositani ochadi, progress saqlanadi |
| Low 1–10 | Tuzatildi (M4) | AOI majburiyligi, butun son tekshiruvi, manba nomi bilan 502, loyiha o'chirishda ma'lumot tozalash, `q` qidiruv, S2B to'lqin uzunliklari, EVI izohi, UI o'zbekcha matnlari, REAL belgisi |

Qayta sinov: `pytest tests/e2e` → 64 passed, 1 skipped (Planetary Computer bloklangan), 0 xfail. Unit testlar: 166 passed (live testlardan tashqari). Frontend: tsc + build o'tdi.

M4 dan keyin qayta sinov: unit 211 passed (live'siz), e2e 64 passed / 1 skipped, frontend tsc + build o'tdi.
