<p align="center">
  <img src="docs/assets/banner.svg" alt="Remote Sensing Lab — веб-лаборатория обработки спутниковых снимков" width="100%">
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white">
  <img alt="PostGIS" src="https://img.shields.io/badge/PostgreSQL-PostGIS-336791?logo=postgresql&logoColor=white">
  <img alt="Next.js" src="https://img.shields.io/badge/Next.js-15-000000?logo=nextdotjs&logoColor=white">
  <img alt="MapLibre" src="https://img.shields.io/badge/MapLibre_GL-globe-396CB2">
  <img alt="Tests" src="https://img.shields.io/badge/tests-288%20unit%20%2B%2065%20e2e-2ea44f">
</p>

<p align="center">
  <b>Интерактивная веб-платформа для обучения обработке спутниковых снимков.</b><br>
  Рабочее место в стиле QGIS прямо в браузере: реальные снимки Sentinel-2 и Landsat,<br>
  реальные алгоритмы, наглядные лабораторные работы — без поддельных данных и «анимаций вместо расчётов».
</p>

<p align="center">
  <a href="#-скриншоты">Скриншоты</a> ·
  <a href="#-возможности">Возможности</a> ·
  <a href="#-как-это-работает">Как это работает</a> ·
  <a href="#-быстрый-старт">Быстрый старт</a> ·
  <a href="#-источники-данных-и-настройка-env">Данные и .env</a> ·
  <a href="STRUCTURE.md">Структура проекта</a>
</p>

---

## 📌 Что это и зачем

**Remote Sensing Lab** — учебная и рабочая среда для дистанционного зондирования Земли (ДЗЗ). Вы выбираете
территорию на карте, находите реальные спутниковые снимки, загружаете нужные каналы и применяете
к ним алгоритмы: индексы растительности и воды, улучшение изображения, классификацию, обнаружение изменений,
статистику. Каждый результат — это настоящий расчёт на сервере, а не картинка-заглушка.

**Кому полезно:**

- **Студентам и преподавателям** ГИС и ДЗЗ: 10 пошаговых лабораторных и 3 реальных проекта
  (рост Ташкента 2020→2025, сокращение Аральского моря, сезонный NDVI полей).
- **Аналитикам**, которым нужен быстрый расчёт NDVI, NDWI или классификации по своей территории без установки QGIS.
- **Разработчикам**, которым нужен пример полноценной архитектуры: STAC-каталоги, COG, очередь задач
  в PostGIS, тайлы, конвейеры обработки.

**Главные принципы:**

| Принцип | Что это значит на практике |
|---|---|
| Только реальные данные | Каждый снимок и производный набор данных хранит `provenance`: источник, коллекция, STAC-ссылка, `scale` / `offset` каналов. На слоях стоит значок **REAL**. |
| Демо помечается явно | Если где-то используется демонстрационный пример, он подписан **DEMO**. |
| Прозрачные расчёты | У каждого результата есть отчёт: формула, параметры, входы, время, журнал, статистика и **pixel trace** — расчёт по одному пикселю, который можно проверить вручную. |
| Научная корректность | Индексы считаются только по физической отражательной способности (reflectance). Если подать на NDVI изображение, растянутое для показа, система откажет с понятной ошибкой. |
| Никаких аккаунтов за вас | Платформа никогда не создаёт аккаунты от имени пользователя. Ключи для закрытых источников вы вписываете в `.env` сами. |

> Интерфейс на трёх языках: **узбекский** (латиница, новый алфавит с oʻ/gʻ), **русский** и **английский**.
> Язык переключается в верхней панели (UZ / RU / EN) или в настройках, выбор сохраняется в браузере.

---

## 🖼 Скриншоты

> Сняты в headless Chromium на реальных снимках Sentinel-2 (S2B_42TWL_20250912, Ташкент; 17.12.2026).
> В среде, где делались скриншоты, тайлы OpenStreetMap были недоступны, поэтому выбрана подложка
> «без базовой карты (офлайн)». При обычном запуске подложка (OSM, Esri, EOX) будет видна.

| Поиск сцен Sentinel-2 по AOI | Снимок в естественных цветах |
|:---:|:---:|
| <img src="docs/screenshots/01-scene-search.jpg" width="420"> | <img src="docs/screenshots/02-true-color.jpg" width="420"> |
| **Processing Toolbox (53 алгоритма)** | **NDVI с отчётом и pixel trace** |
| <img src="docs/screenshots/03-processing-toolbox.jpg" width="420"> | <img src="docs/screenshots/04-ndvi.jpg" width="420"> |
| **Слои и очередь задач** | **Редактор конвейеров (pipeline)** |
| <img src="docs/screenshots/05-layers-jobs.jpg" width="420"> | <img src="docs/screenshots/07-pipeline.jpg" width="420"> |
| **Лабораторная работа «NDVI»** | **Светлая тема** |
| <img src="docs/screenshots/10-lab-ndvi.jpg" width="420"> | <img src="docs/screenshots/09-light-theme.jpg" width="420"> |

| **Русский интерфейс: NDVI с отчётом** | **English interface: SAR speckle filter** |
|:---:|:---:|
| <img src="docs/screenshots/11-ru-ndvi.jpg" width="420"> | <img src="docs/screenshots/12-en-sar-toolbox.jpg" width="420"> |

<details>
<summary>Ещё: режим глобуса, настройки, выбор языка</summary>

| Режим глобуса (MapLibre globe) | Настройки (тема, единицы, формат координат) |
|:---:|:---:|
| <img src="docs/screenshots/06-globe.jpg" width="420"> | <img src="docs/screenshots/08-settings-light.jpg" width="420"> |
| **Settings: interface language** | |
| <img src="docs/screenshots/13-en-settings-language.jpg" width="420"> | |

</details>

---

## ✨ Возможности

### Рабочее место (Workstation)

- **Карта 2D и глобус** (MapLibre GL v6); подложки OpenStreetMap, Esri World Imagery, Sentinel-2 cloudless (EOX)
  или режим без подложки.
- **AOI**: рисование полигона, прямоугольника, круга (радиус в метрах) и свободной формы; импорт GeoJSON и KML;
  геодезическая площадь и периметр, зона UTM.
- **Инструменты карты**: identify (значение пикселя или объекта), геодезическое измерение расстояния и площади.
- **Менеджер слоёв**: порядок, прозрачность, стили, растяжение гистограммы, палитры.
- **Поиск сцен** по AOI, датам и облачности: превью, процент покрытия AOI и полные метаданные
  (углы солнца, MGRS-тайл, уровень обработки, лицензия).
- **Загрузка по AOI**: вырезка нужных каналов из COG, маска облаков по SCL / QA_PIXEL, выбор разрешения.
- **Спектральный анализ**: сравнение спектральных подписей пикселей на графике.
- **Проекты**: сохранение и открытие, отмена и повтор действий, экспорт GeoTIFF / PNG / GeoJSON и JSON-отчётов.
- **Светлая и тёмная темы**, выбор единиц площади и формата координат.

### Processing Toolbox — 53 алгоритма

| Категория | Алгоритмы |
|---|---|
| Получение данных (3) | загрузка сцены по AOI, облачность по AOI, спектральная подпись |
| Растровый анализ (10) | калькулятор растров, обрезка по полигону, маска облаков, RGB-композиты, извлечение каналов, объединение, мозаика, перепроецирование, ресемплинг, статистика каналов |
| Улучшение изображения (8) | линейное растяжение, выравнивание гистограммы, CLAHE, гамма-коррекция, DOS (атмосферная коррекция), фильтры Гаусса, медианный, билатеральный |
| Спектральные индексы (8) | NDVI, EVI, SAVI, NDWI, MNDWI, NDBI, NBR, пользовательский индекс |
| Классификация (8) | порог, K-Means, ISODATA, Random Forest, SVM, мажоритарный фильтр, sieve, выборка эталонных точек |
| Обнаружение изменений (3) | разность изображений, разность индексов (ΔNDVI, ΔNDWI, dNBR…), изменение земного покрова |
| Радар SAR, Sentinel-1 (5) | калибровка в sigma0/gamma0 (GRD, RTC), перевод в дБ, фильтры спекла (Lee, Frost, Median, Boxcar), композит VV/VH, маска воды (порог Оцу) |
| Векторы и геометрия (4) | обрезка, dissolve, площадь, буфер |
| Конвертация (1) | растр → вектор |
| Статистика (3) | площадь классов, гистограмма, зональная статистика |

У каждого алгоритма есть форма параметров, проверка входов, теоретическая справка («O'rganish»),
ссылка на первоисточник (например, для NDVI — Rouse et al., 1974) и подробный отчёт о результате.

### Конвейеры (Pipeline)

Визуальный редактор на React Flow: шаги соединяются в граф (например, *сцена → маска облаков → NDVI → K-Means*
и параллельная ветка *композит → CLAHE*). Редактор проверяет совместимость каналов, а сервер выполняет граф
целиком в правильном порядке. Промежуточные результаты можно добавить на карту.

### Обучение (O'rganish)

- **Теория**: основы ДЗЗ, электромагнитный спектр, спутники и сенсоры (таблицы каналов со ссылками
  на официальные источники), справочник индексов с интерактивным графиком спектра.
- **10 лабораторных**: загрузка снимка → RGB-композиты → радиометрическое улучшение → NDVI → вода (NDWI/MNDWI)
  → застройка (NDBI) → неконтролируемая классификация → контролируемая классификация и оценка точности
  → изменения Ташкента 2020↔2025 → итоговый проект. Кнопка в шаге открывает нужный инструмент на рабочем
  месте; шаг отмечается выполненным, когда его задача успешно завершилась.
- **3 реальных проекта**: рост Ташкента 2020–2025, сокращение Аральского моря (MNDWI), мониторинг посевов
  по NDVI в течение сезона.

---

## ⚙ Как это работает

```
┌───────────────────────────────┐   HTTP / JSON   ┌─────────────────────────────────────┐
│  Frontend  (Next.js 15, TS)   │ ──────────────► │  API  (FastAPI, Python)             │
│  MapLibre GL · terra-draw     │                 │  /api/catalog   поиск сцен (STAC)    │
│  React Flow · ECharts         │ ◄────────────── │  /api/jobs      очередь задач        │
│  Zustand (состояние)          │   PNG-тайлы,    │  /api/datasets  тайлы, экспорт       │
│  рабочее место + обучение     │   отчёты        │  /api/pipelines конвейеры            │
└───────────────────────────────┘                 └───────┬──────────────────┬──────────┘
                                                          │ SKIP LOCKED      │ чтение COG
                                                          ▼                  ▼
                                   ┌──────────────────────────┐   ┌──────────────────────────────┐
                                   │ PostgreSQL + PostGIS     │   │ Открытые архивы снимков      │
                                   │ AOI, сцены, задачи,      │   │ · AWS sentinel-cogs (S2 L2A) │
                                   │ датасеты, проекты,       │   │ · Earth Search STAC          │
                                   │ обучающие выборки,       │   │ · Planetary Computer         │
                                   │ административные границы │   │   (Landsat 8/9, Sentinel-1)  │
                                   └────────────▲─────────────┘   │ · CDSE, NASA Earthdata (ключ)│
                                                │                 └──────────────────────────────┘
                                   ┌────────────┴─────────────┐
                                   │ Worker supervisor        │  rasterio/GDAL · NumPy · SciPy
                                   │ N процессов, таймауты,   │  scikit-learn · OpenCV · Shapely
                                   │ отмена, heartbeat        │  → результаты в COG (storage/)
                                   └──────────────────────────┘
```

**Путь одного расчёта (например, NDVI):**

1. В браузере вы выбираете входной растр и нажимаете «Ishga tushirish» (Запустить).
2. API проверяет входы (есть ли каналы `nir` и `red`, что это reflectance, не превышен ли размер AOI)
   и ставит задачу в очередь — таблицу в PostgreSQL.
3. Свободный worker забирает задачу через `SELECT … FOR UPDATE SKIP LOCKED` (одну задачу не возьмут
   два процесса), выполняет алгоритм и записывает результат как **Cloud Optimized GeoTIFF**.
4. Статус, журнал, статистика и pixel trace сохраняются в той же транзакции, что и набор данных.
5. Фронтенд следит за статусом, добавляет слой на карту и показывает тайлы, которые API рисует
   из COG (rio-tiler, кэш с ETag и LRU).

Почему очередь в PostgreSQL, а не в Redis: на один сервис меньше, состояние задачи и результаты пишутся
атомарно, а для небольшого числа тяжёлых растровых задач опроса раз в 0,5 с достаточно.
Подробнее — [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) и [`backend/README.md`](backend/README.md).

---

## 🚀 Быстрый старт

### Вариант 1. Docker Compose (рекомендуется)

Нужны Docker и Docker Compose.

```bash
git clone https://github.com/AxmatovB/Remote-sensing-lab.git remote-sensing-lab
cd remote-sensing-lab
cp .env.example .env               # при необходимости отредактируйте
docker compose up -d --build

# административные границы Узбекистана загружаются автоматически при первом запуске
# (набор Overture Maps / OpenStreetMap в репозитории); вручную или из geoBoundaries:
# docker compose exec api python scripts/load_boundaries.py [--source geoboundaries]
```

Откройте:

- рабочее место — <http://localhost:3000>
- интерактивная документация API — <http://localhost:8000/docs>
- проверка состояния — <http://localhost:8000/api/health>

Сервисы: `db` (PostGIS 16-3.4), `api` (FastAPI), `worker` (обработка задач), `frontend` (Next.js).

### Вариант 2. Локально без Docker

Требования: Python 3.12+, Node.js 20+, PostgreSQL 16 + PostGIS 3.4.

```bash
# 1) База данных
createdb rslab && psql rslab -c "CREATE EXTENSION postgis"   # схему API создаст сам

# 2) Backend
cd backend
python -m venv .venv && source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example .env                                      # проверьте RSLAB_DATABASE_URL
RSLAB_INLINE_WORKER=true uvicorn app.main:app --reload --port 8000
#   или в двух терминалах: `uvicorn app.main:app --port 8000` и `python -m app.jobs.worker`

# 3) Frontend (в новом терминале)
cd frontend
npm ci
npm run dev                                                  # http://localhost:3000
```

Если API работает не на `http://localhost:8000`, укажите адрес в `NEXT_PUBLIC_API_URL`
или прямо в интерфейсе: «Sozlamalar» → «Backend API manzili».

### Первый результат за пять шагов

1. Слева вкладка **AOI** → нарисуйте полигон или импортируйте GeoJSON / KML.
2. **Ma'lumot manbalari** (Источники данных) → даты и облачность → «Sahnalarni qidirish».
3. Выберите сцену → «Xaritaga yuklash» (загрузить по AOI): на карте появится снимок в естественных цветах.
4. **Processing** → найдите `ndvi` → выберите загруженный растр → «Ishga tushirish».
5. Слой NDVI добавится на карту, а в правой панели появятся формула, статистика, гистограмма и pixel trace.

---

## 🛰 Источники данных и настройка `.env`

Все настройки — переменные `RSLAB_*` в файле `.env` (образец с комментариями: [`.env.example`](.env.example)).

| Источник | Что даёт | Ключ |
|---|---|---|
| **AWS `sentinel-cogs`** | Sentinel-2 L2A (COG) и STAC-item JSON; резервный поиск по MGRS-тайлам | не нужен |
| **Element 84 Earth Search** STAC | Поиск Sentinel-2 L2A | не нужен |
| **Microsoft Planetary Computer** STAC | Landsat 8/9 Collection 2 Level-2, Sentinel-1 RTC (gamma0), поиск Sentinel-1 GRD | не нужен (анонимный SAS-токен) |
| **Copernicus Data Space Ecosystem** | Полный архив Sentinel-1/2 | поиск — нет, чтение файлов — да |
| **NASA Earthdata** (LP DAAC) | HLS (Landsat + Sentinel-2, 30 м), MODIS | поиск — нет, чтение файлов — да |
| **Overture Maps** (OpenStreetMap, ODbL) | Административные границы Узбекистана (страна, 14 регионов, 203 района), уже в репозитории | не нужен |
| **geoBoundaries, Natural Earth** | Административные границы (по желанию, `--source geoboundaries`) | не нужен |

Ключи для закрытых источников. Аккаунт вы создаёте сами, платформа этого не делает. Ключи вписываются
только в файл `.env` на вашем компьютере; никому их не пересылайте. В git они не попадают (`.env` в `.gitignore`).

**1. Copernicus Data Space (CDSE) — чтение Sentinel-2 L2A из полного архива и сцен Sentinel-1 GRD**

1. Зарегистрируйтесь на <https://dataspace.copernicus.eu> (бесплатно) и подтвердите e-mail.
2. Откройте <https://eodata-s3keysmanager.dataspace.copernicus.eu/>, войдите тем же аккаунтом.
3. Нажмите **Add Credentials** → **Confirm**. Секретный ключ показывается **один раз** — сразу скопируйте оба значения.
4. Впишите их в `.env`:

```dotenv
RSLAB_CDSE_S3_ACCESS_KEY=AB12CD34EF56GH78IJ90       # образец, не настоящий ключ
RSLAB_CDSE_S3_SECRET_KEY=abcdEFGHijklMNOPqrstUVWX   # образец, не настоящий ключ
```

По желанию (токен OData для запросов к каталогу CDSE от вашего имени) — логин и пароль того же аккаунта:

```dotenv
RSLAB_CDSE_USERNAME=you@example.com
RSLAB_CDSE_PASSWORD=ваш_пароль
```

**2. NASA Earthdata — чтение HLS S30/L30 (30 м)**

1. Зарегистрируйтесь на <https://urs.earthdata.nasa.gov>.
2. В профиле откройте **Generate Token** → **Generate Token** → **Show Token** и скопируйте длинную строку.
   Токен действует около 60 дней, потом создайте новый.
3. Впишите в `.env`:

```dotenv
RSLAB_EARTHDATA_TOKEN=eyJ0eXAiOiJKV1QiLCJvcmlnaW4i...   # образец, настоящий токен намного длиннее
```

После изменения `.env` перезапустите backend (`docker compose up -d api worker`). Проверка: в
<http://localhost:8000/api/catalog/collections> у коллекции `cdse-sentinel-2-l2a` или `hls-s30` поле
`key_configured` станет `true`, а в панели «Источники данных» появится пометка «ключ настроен».

> ⚠ Работа с CDSE и NASA Earthdata с настоящими ключами **не проверялась** в среде разработки (ключей там
> нет). Проверены поиск без ключа, сообщение «нужен ключ» и формирование запроса токена. Если с вашими
> ключами что-то не заработает, пришлите текст ошибки из журнала задачи (без самих ключей).

Другие полезные параметры: `RSLAB_SENTINEL2_SEARCH_MODE` (`stac` или `s3`), `RSLAB_MAX_AOI_KM2`,
`RSLAB_LARGE_AOI_KM2`, `RSLAB_MAX_PIXELS`, `RSLAB_AUTOLOAD_BOUNDARIES`, `RSLAB_WORKERS`, `RSLAB_HEAVY_WORKERS`, `RSLAB_JOB_TIMEOUT_S`, `RSLAB_CORS_ORIGINS`.
Подробно о каждом источнике, формате запросов и проверке значений — [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md).

**Атрибуция.** Sentinel: *Contains modified Copernicus Sentinel data* (Copernicus Sentinel Data Legal Notice).
Landsat: USGS, общественное достояние. Границы: © OpenStreetMap contributors, ODbL (через Overture Maps);
geoBoundaries: CC BY 4.0 (Runfola et al., 2020).

---

## 🧪 Тесты

```bash
cd backend

# 288 unit-тестов: тестовая БД создаётся автоматически, worker запускается отдельным процессом,
# используется реальный фрагмент Sentinel-2 (Ташкент)
PYTHONPATH=. python -m pytest tests/unit -q -k "not live"

# сквозные (e2e) сценарии против запущенного API
RSLAB_E2E_URL=http://localhost:8000 PYTHONPATH=. python -m pytest tests/e2e -q

# проверки фронтенда: типы, lint, сборка, статический аудит UI
RSLAB_E2E_URL=http://localhost:8000 bash ../frontend/tests/run_frontend_checks.sh
```

Тесты с пометкой `live` обращаются к внешним каталогам и требуют интернета. Путь к фикстурам задаётся
переменной `RSLAB_FIXTURES`. Отчёт о проверке качества — [`docs/QA_REPORT.md`](docs/QA_REPORT.md).

---

## 🗂 Структура проекта

```
.
├── backend/              FastAPI API, worker, алгоритмы обработки, SQL-миграции, тесты
│   ├── app/
│   │   ├── api/          HTTP-эндпоинты
│   │   ├── catalog/      поиск снимков в STAC / S3 / CDSE / Earthdata
│   │   ├── engine/       научное ядро: чтение COG, индексы, классификация, изменения…
│   │   ├── tools/        53 алгоритма Processing Toolbox (обёртки над engine)
│   │   ├── jobs/         очередь задач, worker, конвейеры, очистка хранилища
│   │   └── boundaries/   административные границы
│   ├── sql/              схема БД (001…004)
│   ├── scripts/          загрузка границ
│   └── tests/            unit/ и e2e/
├── frontend/             Next.js: рабочее место, карта, панели, редактор конвейеров, обучение
│   └── src/{app,components,lib}
├── docs/                 архитектура, API, источники данных, безопасность, QA, скриншоты
├── docker-compose.yml    db + api + worker + frontend
└── .env.example          все настройки с комментариями
```

Полное дерево с описанием каждого файла — в **[STRUCTURE.md](STRUCTURE.md)**.

---

## ⚠ Ограничения

- **Регистрации пользователей нет.** Платформа рассчитана на локальный или учебный запуск. Не открывайте
  её в интернет без обратного прокси с авторизацией — см. [`docs/SECURITY.md`](docs/SECURITY.md).
- **Административные границы** уже в репозитории (Узбекистан: страна, 14 регионов, 203 района; соседние
  страны — только контур) и загружаются автоматически при первом запуске. Мелкие объекты (махалли) не входят.
- **Большой AOI.** До 2500 км² (`RSLAB_MAX_AOI_KM2`) снимок обрабатывается в исходном разрешении. До
  500 000 км² (`RSLAB_LARGE_AOI_KM2`) — тоже можно, но размер пикселя автоматически увеличивается так, чтобы
  на канал было не больше 25 млн пикселей (`RSLAB_MAX_PIXELS`); в отчёте указано фактическое разрешение.
- **Sentinel-1 (SAR).** Есть калибровка, дБ, фильтры спекла, композит VV/VH и маска воды. Для GRD нет
  коррекции рельефа и удаления теплового шума — в горах берите коллекцию **Sentinel-1 RTC** (уже исправлена).
  Интерферометрии (InSAR) и поляриметрии нет. Чтение сцены из CDSE не проверено без ключей.
- **CDSE и NASA Earthdata** требуют ваших собственных ключей (см. выше), без них работает только поиск.
- **Языки.** Весь интерфейс и все 53 алгоритма (названия, параметры, подсказки) — на узбекском, русском и
  английском. Учебные тексты («Oʻrganish»: лабораторные, теория, проекты) и сообщения сервера (журналы задач,
  тексты ошибок) пока только на узбекском (новый алфавит).

---

## 📚 Документация

| Документ | О чём |
|---|---|
| [STRUCTURE.md](STRUCTURE.md) | Где что лежит: дерево папок и назначение файлов |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Архитектура и потоки данных |
| [docs/API_CONTRACT.md](docs/API_CONTRACT.md) | Контракт REST API |
| [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) | Источники снимков, форматы запросов, проверка значений |
| [docs/SECURITY.md](docs/SECURITY.md) | Модель угроз и рекомендации по развёртыванию |
| [docs/QA_REPORT.md](docs/QA_REPORT.md) | Отчёт о тестировании |
| [backend/README.md](backend/README.md) | Подробности backend: очередь, тайлы, COG, очистка |

Документы в `docs/` и `backend/README.md` написаны на узбекском языке.

---

<p align="center">
  Автор: <a href="https://github.com/AxmatovB">AxmatovB</a> · Ташкент
</p>
