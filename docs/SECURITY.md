# Xavfsizlik (M5)

Bu hujjat Remote Sensing Lab backend'ining tahdid modeli, nima himoyalangani, nima himoyalanmagani va
tavsiya etilgan ishga tushirish usulini tavsiflaydi.

> **Muhim:** ilovada **autentifikatsiya (login) yo'q**. Bu bitta foydalanuvchi o'z kompyuterida ishlatadigan
> lokal o'quv laboratoriyasi. API'ni **internetga yoki umumiy tarmoqqa autentifikatsiya va reverse proxy'siz
> ochmang**: API'ga ulana olgan har kim istalgan datasetni o'qishi, o'chirishi, fayl yuklashi va og'ir hisob
> vazifalarini ishga tushirishi mumkin.

## 1. Tahdid modeli

| Kim / nima | Ssenariy | Holat |
|---|---|---|
| Foydalanuvchining o'zi | Xato yoki juda katta fayl/parametr yuboradi | Cheklovlar va o'zbekcha 422/413 xabarlar |
| Zararli fayl | GeoTIFF/GeoJSON/KML ichida hujum (VRT, XXE, "bomba") | Himoyalangan (2-bo'lim) |
| Boshqa veb-sayt (brauzer orqali) | Foydalanuvchi ochgan begona sahifa `localhost:8000` ga so'rov yuboradi (CSRF) | Himoyalangan: CORS + Origin tekshiruvi |
| Lokal tarmoqdagi boshqa qurilma | API 0.0.0.0 da ochiq bo'lsa, unga to'g'ridan-to'g'ri murojaat qiladi | **Himoyalanmagan** — faqat 127.0.0.1 ga bog'lang yoki proxy + auth qo'ying |
| Internet | API ochiq serverda | **Himoyalanmagan** — auth'siz ochmang |
| Tashqi ma'lumot manbalari (STAC) | Noto'g'ri yoki sekin javob | Timeout, 502 o'zbekcha xabar bilan; qaytgan matn faqat ma'lumot |

## 2. Nima himoyalangan

### Fayl yuklash (`POST /api/datasets/upload`)
- **Hajm**: `RSLAB_MAX_UPLOAD_MB` (standart 512). `Content-Length` bo'yicha darhol, keyin oqim davomida
  sanaladi; chegaradan oshsa 413 va vaqtinchalik fayl o'chiriladi.
- **Tur**: faqat `.tif/.tiff`, `.geojson/.json`, `.kml`; fayl nomi tozalanadi (`safe_filename`).
- **GeoTIFF faqat GTiff drayveri bilan ochiladi**: `.tif` nomli VRT (lokal fayllarga, masalan `/etc/passwd`
  yoki boshqa datasetlarga havola qiluvchi XML) yoki boshqa GDAL formati rad etiladi.
- **Dekompressiya "bombasi"**: kichik siqilgan fayl ichida ulkan raster. Tekshiriladi: piksellar
  (`RSLAB_MAX_PIXELS`, 25 mln), kanallar (≤ 64), jami qiymatlar kenglik×balandlik×kanal
  (`RSLAB_MAX_RASTER_VALUES`, 300 mln), ruxsat etilgan dtype (uint8…float64; complex rad etiladi), CRS majburiy.
- Yuklangan raster COG (Cloud Optimized GeoTIFF) sifatida qayta yoziladi — asl fayl saqlanmaydi.
- **GeoJSON**: `RSLAB_MAX_VECTOR_MB` (100 MB), jami uchlar `RSLAB_MAX_VECTOR_VERTICES` (2 mln), ichma-ichlik
  chuqurligi ≤ 64 (rekursiyasiz sanaladi — juda chuqur JSON `RecursionError` bilan serverni yiqitmaydi),
  koordinatalar EPSG:4326 oralig'ida.
- **KML**: GDAL'ga berishdan oldin stdlib `expat` bilan oqimli tekshiriladi:
  `<!DOCTYPE>` va `<!ENTITY>` umuman qabul qilinmaydi (XXE va "billion laughs" himoyasi), tashqi entity'lar
  hech qachon yuklanmaydi, ildiz element `<kml>` bo'lishi shart (`.kml` nomli OGR VRT rad etiladi),
  koordinatalar soni cheklanadi. (`defusedxml`/`lxml` o'rnatilmagan; ular kerak emas.)

### So'rovlar
- **So'rov tanasi hajmi** (`BodySizeLimitMiddleware`): JSON endpoint'lar uchun `RSLAB_MAX_JSON_BODY_MB` (16),
  yuklash uchun `RSLAB_MAX_UPLOAD_MB`; `Content-Length` bo'lmasa ham (chunked) oqimda sanaladi → 413.
- **Job parametrlari**: `params` (kirish geometriyalaridan tashqari) ≤ `RSLAB_MAX_JOB_PARAMS_KB` (64 KB);
  inline GeoJSON kirishlar (vektor/AOI) uchlari soni cheklanadi; AOI maydoni `RSLAB_MAX_AOI_KM2`.
- **O'quv namunalari**: bitta poligonda ≤ 10 000 uch, to'plamda ≤ 20 000 namuna, ≤ 50 sinf.
- **Sahifalash**: barcha ro'yxatlar (`/datasets`, `/jobs`, `/projects`, `/pipelines`, `/training-sets`) —
  `limit` ≤ `RSLAB_MAX_PAGE_SIZE` (200). Ataylab istisnolar: `/boundaries` (geometriyasiz ro'yxat, ≤ 5000 —
  frontend dunyo davlatlarini bitta so'rovda oladi) va `/training-sets/{id}/samples` (to'plam ≤ 20 000 namuna).

### Brauzer orqali hujumlar (CSRF / CORS)
- CORS: faqat `RSLAB_CORS_ORIGINS` (standart `http://localhost:3000`). `"*"` berilsa credentials avtomatik
  o'chadi (`allow_credentials=False`). Internetga ochiq serverda `"*"` ishlatmang.
- CORS faqat javobni o'qishni to'sadi — "oddiy" so'rovlar (masalan multipart forma POST) baribir yuboriladi.
  Shuning uchun **Origin tekshiruvi** (`OriginGuardMiddleware`, `RSLAB_ORIGIN_CHECK=true`): brauzerdan kelgan
  POST/PUT/PATCH/DELETE faqat ruxsat etilgan Origin'dan yoki shu serverning o'zidan (`/docs`) qabul qilinadi,
  aks holda 403. `Origin` sarlavhasi yo'q mijozlar (curl, skriptlar) o'tkaziladi — bu autentifikatsiya emas.

### Fayl tizimi
- Dataset fayl yo'llari DB'da storage'ga nisbatan saqlanadi; berish/o'chirishdan oldin `resolve()` qilinib
  storage ichida ekanligi tekshiriladi (`abs_path`). Barcha `FileResponse` shu orqali; `StaticFiles` yo'q.
- Preview fayl nomi tekshirilgan UUID + uslub xeshidan tuziladi; foydalanuvchi matni yo'lga tushmaydi.
- Storage tozalash (`python -m app.jobs.cleanup`) faqat storage ichida ishlaydi: symlink'larga kirmaydi va
  ularni o'chirmaydi, har o'chirishdan oldin yo'lni qayta tekshiradi, faol vazifa papkalariga tegmaydi,
  `--dry-run` bor.

### SQL
- Barcha foydalanuvchi qiymatlari parametrlangan (`:nom`). f-string'lar faqat kod ichidagi konstantalarni
  (ustunlar ro'yxati, qat'iy WHERE bo'laklari) qo'yadi — tekshirilgan: `queue.py`, `datasets.py`, `jobs.py`,
  `training.py`, `boundaries/service.py`, `pipeline.py`, `runner.py`, `db.py`.

### Raster kalkulyator
- `eval` yo'q: ifoda `ast` bilan tahlil qilinadi va oq ro'yxat bo'yicha tekshiriladi (sonlar, kanal nomlari,
  `+ - * / **`, taqqoslash, `& | ~`, ro'yxatdagi funksiyalar). Atribut, subscript, lambda, comprehension,
  f-string, walrus, nomli argumentlar, `__import__` va h.k. rad etiladi.
- Uzunlik ≤ 1000 belgi, AST tugunlari ≤ 300 (chuqur ichma-ichlik, 500 ta `-`, 100 ta `sqrt(` rad etiladi).
- Barcha sonlar float64: `9**9**9`, `1e308**1e308`, `exp(exp(exp(nir)))` bir zumda `inf` → NaN beradi
  (Python'ning cheksiz butun sonlari hech qachon hisoblanmaydi); float64'ga sig'maydigan literal (`999…9`,
  `1e999`) — tushunarli xato. Hisob bo'laklarga bo'lib bajariladi (xotira cheklangan).

### Sirlar
- Kalitlar faqat `.env` / muhit o'zgaruvchilari orqali (`RSLAB_*`); kodda va log'da sir yo'q.

## 3. Nima himoyalanmagan (ma'lum cheklovlar)

- **Autentifikatsiya va avtorizatsiya yo'q.** Har qanday mijoz barcha amallarni bajara oladi.
- **Rate limiting yo'q.** Bitta mijoz ko'p og'ir vazifa navbatga qo'yishi yoki tile so'rovlari bilan CPU'ni
  band qilishi mumkin. Navbat worker soni bilan (`RSLAB_WORKERS`, `RSLAB_HEAVY_WORKERS`) va vazifa vaqti
  (`RSLAB_JOB_TIMEOUT_S`) bilan cheklangan, lekin navbat uzunligi cheklanmagan. Ochiq muhitda reverse proxy'da
  limit qo'ying (pastga qarang).
- Disk to'lishi: yuklashlar va natijalar storage'da qoladi; davriy tozalash faqat yetim/eski fayllarni oladi.
  Disk hajmini kuzating.
- TLS yo'q (uvicorn oddiy HTTP). Lokal ishlatishda muammo emas; tarmoqda — proxy orqali HTTPS.
- Tashqi STAC/COG manbalariga so'rovlar server nomidan ketadi (SSRF xavfi past: URL'lar foydalanuvchidan emas,
  katalog javobidan olinadi; ammo katalog manbasiga ishonch zarur).
- Tile/reader keshlari har uvicorn jarayoni ichida (umumiy emas).

## 4. Tavsiya etilgan ishga tushirish

**Lokal (asosiy holat):**
```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000     # 0.0.0.0 EMAS
python -m app.jobs.worker
```
`RSLAB_CORS_ORIGINS` — faqat frontend manzili. `RSLAB_ORIGIN_CHECK=true` qoldiring.

**Docker Compose:** port'ni faqat lokalga chiqaring: `ports: ["127.0.0.1:8000:8000"]`, PostgreSQL port'ini
umuman tashqariga chiqarmang.

**Tarmoq / internet (faqat zarurat bo'lsa):** API'ni to'g'ridan-to'g'ri ochmang. Oldiga reverse proxy
(nginx, Caddy, Traefik) qo'ying:
- autentifikatsiya (masalan OAuth2-proxy, Basic auth + HTTPS, yoki VPN/Tailscale ichida ishlatish);
- HTTPS (TLS);
- rate limiting (masalan nginx `limit_req` — `/api/jobs` va `/api/datasets/upload` uchun qattiqroq);
- `client_max_body_size` ≈ `RSLAB_MAX_UPLOAD_MB`;
- `RSLAB_CORS_ORIGINS` — aniq HTTPS frontend manzili, hech qachon `*` emas.

## 5. Tekshiruvlar (testlar)

`backend/tests/unit/test_m5_security_perf.py`: `.tif` nomli VRT rad etilishi, dekompressiya bombasi, complex dtype,
KML'da XXE / billion laughs / VRT, GeoJSON uch soni, hajm va chuqurlik chegaralari, inline GeoJSON (job)
chegarasi, job parametrlari hajmi, so'rov tanasi 413 (Content-Length bilan va chunked), Origin tekshiruvi
(begona sayt 403, frontend va `/docs` ruxsat, preflight ishlaydi), path traversal, raster kalkulyatorga
xavfli ifodalar, storage tozalashda symlink va storage tashqarisidagi yo'llar.
