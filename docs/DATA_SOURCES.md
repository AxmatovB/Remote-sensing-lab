# Ma'lumot manbalari (Data Sources)

Remote Sensing Lab faqat **real, ochiq sun'iy yo'ldosh arxivlari**dan foydalanadi. Har bir sahna va undan
hosil bo'lgan dataset `provenance` maydonida qayerdan kelganini saqlaydi: `real: true`, `provider`,
`collection`, `stac_self_href`, `processing_level`, `processing_baseline` va o'qilgan har bir fayl uchun
`scale` / `offset` qiymatlari. Platforma hech qayerda sizning nomingizdan akkaunt ochmaydi — kalit kerak
bo'lgan manbalarni `.env` faylida o'zingiz sozlaysiz.

Kod: `backend/app/catalog/` (`service.py` — umumiy kirish nuqtasi).

## 1. Qisqa jadval

| Kolleksiya (`/api/catalog/collections` id) | Manba | Nima beradi | Kalit | Ishlab chiqishda jonli tekshirilganmi |
|---|---|---|---|---|
| `sentinel-2-l2a` | Element 84 **Earth Search** STAC API | Sentinel-2 L2A qidiruv (COG'lar AWS'da) | Yo'q | **Yo'q** — sandbox proksisi `earth-search.aws.element84.com` ni yopgan. So'rov formati STAC API spetsifikatsiyasi bo'yicha unit-test bilan tekshirilgan |
| `sentinel-2-l2a` (zaxira) | **AWS `sentinel-cogs`** bucket | Sentinel-2 L2A COG + Earth Search STAC item JSON | Yo'q | **Ha** — qidiruv, item, o'qish, spektr, `data.acquire` |
| `landsat-c2-l2` | Microsoft **Planetary Computer** STAC | Landsat 8/9 Collection 2 Level-2 (SR + ST) | Yo'q (anonim SAS token) | **Yo'q** — sandbox proksisi yopgan; kod rasmiy API hujjati bo'yicha, testlar skip bo'ladi |
| `sentinel-1-grd` | Planetary Computer → zaxira: CDSE STAC | Sentinel-1 GRD (SAR) — **faqat qidiruv va metadata** | Yo'q | **Yo'q** (yuqoridagi sabab) |
| `cdse-sentinel-2-l2a` | **Copernicus Data Space Ecosystem** STAC | Sentinel-2 L2A to'liq arxivi | Qidiruv — yo'q; fayl o'qish — **ha** | **Yo'q** (host tekshirilmagan) |
| `hls-s30`, `hls-l30` | **NASA Earthdata** CMR-STAC (LP DAAC) | HLS v2.0 (Landsat + Sentinel-2 uyg'unlashtirilgan, 30 m) | Qidiruv — yo'q; fayl o'qish — **ha** | **Yo'q** (host tekshirilmagan) |

Ruxsat etilgan fayl hostlari (boshqa hostdagi asset o'qilmaydi — `catalog/base.py: ALLOWED_HOSTS`):
`sentinel-cogs.s3.us-west-2.amazonaws.com`, `landsateuwest` / `sentinel1euwest` / `sentinel2l2a01`
`.blob.core.windows.net` (Planetary Computer), `eodata` / `download` / `zipper.dataspace.copernicus.eu` va
`s3://eodata` (CDSE), `data.lpdaac.earthdatacloud.nasa.gov` (NASA).

## 2. Sentinel-2 L2A — Earth Search STAC API (asosiy)

- **URL:** `https://earth-search.aws.element84.com/v1` (`RSLAB_EARTH_SEARCH_URL`), kolleksiya `sentinel-2-l2a`.
- **So'rov:** `POST /search` (STAC API Item Search v1.0.0):
  ```json
  {"collections": ["sentinel-2-l2a"], "intersects": {"type": "Polygon", "coordinates": [...]},
   "datetime": "2025-08-01T00:00:00Z/2025-08-31T23:59:59Z",
   "query": {"eo:cloud_cover": {"lte": 20}},
   "sortby": [{"field": "properties.datetime", "direction": "desc"}], "limit": 50}
  ```
  Sahifalash: javobdagi `links[rel=next]` (POST uchun `method`, `body`, `merge`) — `catalog/stac_client.py`.
  Bulutlilik serverdan tashqari mijoz tomonida ham qayta tekshiriladi.
- **Litsenziya / atribut:** Sentinel ma'lumotlari — *"Contains modified Copernicus Sentinel data [yil]"*
  (Copernicus Sentinel Data Legal Notice). Earth Search — Element 84, AWS Open Data dasturi.
- **Cheklovlar:** rasmiy kvota e'lon qilinmagan; juda ko'p so'rovda 429 qaytishi mumkin. API ishlamasa
  platforma **avtomatik** S3 zaxirasiga o'tadi va bu `notes` maydonida yoziladi; xato 5 daqiqa eslab qolinadi.
- `RSLAB_SENTINEL2_SEARCH_MODE=s3` — API'ni umuman ishlatmay, to'g'ridan-to'g'ri bucket qidiruvi.

### Reflectance va BOA offset

`reflectance = DN × scale + offset`. ESA processing baseline 04.00 (2022-01-25) dan boshlab L2A DN'larga
`BOA_ADD_OFFSET = −1000` qo'shilgan, ya'ni `offset = −0.1`. **Earth Search COG'larida bu offset allaqachon
olib tashlangan** (`earthsearch:boa_offset_applied: true`), shuning uchun platforma bunday sahnalarda offset'ni
**0** qiladi (metadata'dagi −0.1 `offset_in_metadata` sifatida saqlanadi). Bayroq `false` bo'lsa (masalan, 2025-yilda
qayta ishlangan ba'zi nusxalar) metadata'dagi −0.1 qo'llanadi; metadata'da offset bo'lmasa, baseline bo'yicha
aniqlanadi (≥ 04.00 → −0.1, aks holda 0).

Tekshiruv (real fixture'lar, Toshkent): 2020-08-22 (baseline 02.14) va 2025-08-31 (baseline 05.11) sahnalarida
ikkalasida ham SCL = 5 bo'lgan barqaror piksellar medianasi: blue 0.105 / 0.104, green 0.133 / 0.133,
red 0.155 / 0.156, NIR 0.233 / 0.227 — mos keladi (`tests/unit/test_catalog_offline.py`).

## 3. Sentinel-2 L2A — AWS `sentinel-cogs` bucket (zaxira qidiruv, jonli tekshirilgan)

- **URL:** `https://sentinel-cogs.s3.us-west-2.amazonaws.com` (`RSLAB_SENTINEL_COGS_BUCKET_URL`),
  AWS Open Data Registry: *Sentinel-2 Cloud-Optimized GeoTIFFs*. Kalit va akkaunt kerak emas.
- **Tuzilma:** `sentinel-s2-l2a-cogs/{zona}/{kenglik_harfi}/{katak}/{yil}/{oy}/{ID}/{ID}.json` va kanal COG'lari
  (`B04.tif`, `SCL.tif` ...). Item JSON — Earth Search yozgan o'sha STAC item (bir xil metadata).
- **Algoritm (`catalog/s3_sentinel.py`):**
  1. AOI bilan kesishadigan MGRS kataklari **aniq** hisoblanadi: AOI + 12 km bufer nuqtalar bilan qoplanadi,
     UTM zona (6° karrali uzunlik) va kenglik zonasi (8° karrali) chegaralari bo'ylab qo'shimcha nuqtalar
     olinadi, so'ng har bir katakning haqiqiy izi (109.8 × 109.8 km, real COG chegaralari bilan tekshirilgan)
     AOI bilan kesishtiriladi. 42/43 zona chegarasidan o'tgan AOI uchun ikkala zona kataklari topiladi.
  2. `ListObjectsV2` (delimiter `/`, `continuation-token` bilan sahifalash) — har bir katak × oy, parallel,
     eng yangi oydan boshlab; `limit` to'lganda to'xtaydi.
  3. Item JSON'lar parallel o'qiladi; **qayta ishlangan nusxalar** (bir xil sun'iy yo'ldosh, katak, datatake va
     olingan vaqt ±3 s, masalan `_0_` baseline 02.12 va `_2_` baseline 05.00) bittaga keltiriladi — eng yangi
     baseline qoladi, tashlanganlari `superseded_ids` da. Bir kunning turli datastrip bo'laklari (`_0_` / `_1_`,
     olingan vaqti farqli) alohida sahna bo'lib qoladi.
  4. Bulutlilik (`eo:cloud_cover`, butun katak uchun) va AOI qoplami (`aoi_coverage_pct`) bo'yicha filtr.
- **Cheklov:** 24 tadan ortiq katak talab qiladigan AOI rad etiladi. Toshkent AOI, 1 oy — ~1 s.

## 4. Landsat 8/9 Collection 2 Level-2 — Planetary Computer

- **STAC:** `https://planetarycomputer.microsoft.com/api/stac/v1` (`RSLAB_PLANETARY_COMPUTER_URL`),
  kolleksiya `landsat-c2-l2`, `query: {"platform": {"in": ["landsat-8", "landsat-9"]}}`.
- **SAS token (anonim):** `GET https://planetarycomputer.microsoft.com/api/sas/v1/token/landsat-c2-l2`
  (`RSLAB_PLANETARY_COMPUTER_SAS_URL`) → `{"token": ..., "msft:expiry": ...}`; fayl URL'i `href?token`.
  Token muddati tugashidan 5 daqiqa oldin yangilanadi. Imzolangan URL **provenance'ga yozilmaydi**.
- **Koeffitsientlar** (item'dagi `raster:bands` dan; bo'lmasa USGS rasmiy qiymatlari):
  - SR (coastal, blue, green, red, nir08, swir16, swir22): `reflectance = DN × 0.0000275 − 0.2`
  - ST (`lwir11`, B10): `Kelvin = DN × 0.00341802 + 149.0`
  - nodata = 0; QA: `qa_pixel` bit maydoni (0 fill, 1 dilated cloud, 2 cirrus, 3 cloud, 4 shadow, 5 snow, 6 clear, 7 water).
  - Platformada Landsat B5 (NIR, 865 nm) dataset'da `nir` nomi bilan saqlanadi (asset `nir08`).
- **Litsenziya:** Landsat — ochiq (public domain), atribut: *"Landsat data courtesy of the U.S. Geological Survey"*.
  Planetary Computer foydalanish shartlari: https://planetarycomputer.microsoft.com/terms-of-use
- **Cheklov:** anonim token so'rovlari tezligi cheklangan; ko'p parallel so'rovda 429.

## 5. Sentinel-1 GRD (SAR) — faqat qidiruv

- Planetary Computer `sentinel-1-grd` (ishlamasa CDSE STAC `sentinel-1-grd`).
- Natija `kind: "sar"`, `bands: []` — **optik kanal yo'q**: `data.acquire`, indekslar va klassifikatsiya
  tool'lari qo'llanmaydi (aniq o'zbekcha xato beriladi). Metadata: rejim (IW/EW), polarizatsiya (VV/VH),
  orbita yo'nalishi, footprint. Bulutlilik filtri SAR uchun ishlatilmaydi (radar bulutdan o'tadi).

## 6. Copernicus Data Space Ecosystem (CDSE) — ixtiyoriy

- **Qidiruv (kalitsiz):** `https://stac.dataspace.copernicus.eu/v1` (`RSLAB_CDSE_STAC_URL`), kolleksiyalar
  `sentinel-2-l2a`, `sentinel-1-grd`; bulut sharti CQL2-JSON `filter` bilan.
- **Fayllarni o'qish (kalit bilan):** asset'lar `s3://eodata/...`; GDAL `/vsis3/` orqali, endpoint
  `eodata.dataspace.copernicus.eu`. Kerak: `RSLAB_CDSE_S3_ACCESS_KEY`, `RSLAB_CDSE_S3_SECRET_KEY`
  (CDSE S3 kalitlari: https://documentation.dataspace.copernicus.eu/APIs/S3.html — o'zingiz yaratasiz).
- **To'liq mahsulot yuklash (SAFE zip, OData):** `RSLAB_CDSE_CLIENT_ID`, `RSLAB_CDSE_CLIENT_SECRET` (OAuth2
  client credentials, token: `identity.dataspace.copernicus.eu/.../openid-connect/token`) —
  `catalog/cdse.py: download_product()`. Katta fayl (0.5–1 GB), platformaning odatiy ish oqimida ishlatilmaydi.
- Kalit yo'q bo'lsa xato: `kalit sozlanmagan: .env ga RSLAB_CDSE_S3_ACCESS_KEY, RSLAB_CDSE_S3_SECRET_KEY qo'shing`.
- L2A DN'lari baseline ≥ 04.00 da +1000 offset bilan saqlangan — offset −0.1 qo'llanadi (metadata'da bo'lmasa
  baseline bo'yicha aniqlanadi).
- **Litsenziya:** Copernicus Sentinel ma'lumotlari, bepul va ochiq; atribut yuqoridagidek.

## 7. NASA Earthdata — HLS v2.0 (ixtiyoriy)

- **Qidiruv (kalitsiz):** CMR-STAC `https://cmr.earthdata.nasa.gov/stac/LPCLOUD` (`RSLAB_EARTHDATA_STAC_URL`),
  kolleksiyalar `HLSS30_2.0`, `HLSL30_2.0`.
- **Fayllarni o'qish:** `RSLAB_EARTHDATA_TOKEN` (Earthdata Login → *Generate Token*; akkauntni o'zingiz ochasiz).
  GDAL'ga `Authorization: Bearer` sarlavhasi bilan beriladi.
- HLS v2.0: reflectance = DN × 0.0001, nodata −9999; L30 termal B10/B11 = °C × 0.01; QA — Fmask bitlari
  (1 bulut, 2 bulut yonida, 3 soya, 4 qor, 5 suv). Bulut maskasi: bitlar 1–3.
- **Litsenziya:** NASA ma'lumotlari ochiq; atribut: *"HLS data courtesy of NASA LP DAAC"*.

## 8. `.env` o'zgaruvchilari

| O'zgaruvchi | Standart | Izoh |
|---|---|---|
| `RSLAB_EARTH_SEARCH_URL` | `https://earth-search.aws.element84.com/v1` | |
| `RSLAB_SENTINEL_COGS_BUCKET_URL` | `https://sentinel-cogs.s3.us-west-2.amazonaws.com` | |
| `RSLAB_SENTINEL2_SEARCH_MODE` | `stac` | `stac` (API, xato bo'lsa S3) yoki `s3` |
| `RSLAB_PLANETARY_COMPUTER_URL` | `https://planetarycomputer.microsoft.com/api/stac/v1` | |
| `RSLAB_PLANETARY_COMPUTER_SAS_URL` | `https://planetarycomputer.microsoft.com/api/sas/v1/token` | |
| `RSLAB_CDSE_STAC_URL` | `https://stac.dataspace.copernicus.eu/v1` | ixtiyoriy |
| `RSLAB_CDSE_S3_ACCESS_KEY`, `RSLAB_CDSE_S3_SECRET_KEY` | — | CDSE fayllarini o'qish |
| `RSLAB_CDSE_CLIENT_ID`, `RSLAB_CDSE_CLIENT_SECRET` | — | CDSE OData yuklab olish |
| `RSLAB_EARTHDATA_STAC_URL` | `https://cmr.earthdata.nasa.gov/stac/LPCLOUD` | ixtiyoriy |
| `RSLAB_EARTHDATA_TOKEN` | — | NASA HLS fayllarini o'qish |
| `RSLAB_MAX_PIXELS` | `25000000` | `data.acquire` uchun bitta kanaldagi maksimal piksel |
| `RSLAB_MAX_AOI_KM2` | `2500` | |

Eslatma: `CDSE_STAC_URL`, `CDSE_S3_*`, `EARTHDATA_STAC_URL` hozircha `config.py` da e'lon qilinmagan bo'lsa,
ular faqat muhit o'zgaruvchisi sifatida o'qiladi (`.env` fayldan emas) — `catalog/keys.py`.

## 9. Atribut (xaritada va eksportda ko'rsatish uchun)

- Sentinel-1/2: *Contains modified Copernicus Sentinel data {yil}, processed by ESA / Element 84.*
- Landsat: *Landsat-8/9 imagery courtesy of the U.S. Geological Survey.*
- HLS: *HLS v2.0 data courtesy of NASA EOSDIS LP DAAC.*
