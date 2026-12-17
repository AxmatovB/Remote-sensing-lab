# Структура проекта Remote Sensing Lab

Этот файл — карта репозитория: где что лежит и за что отвечает. Общий обзор, запуск и скриншоты —
в [README.md](README.md).

## Содержание

- [Схема верхнего уровня](#схема-верхнего-уровня)
- [Быстрый поиск: «хочу изменить X — куда смотреть»](#быстрый-поиск-хочу-изменить-x--куда-смотреть)
- [backend/ — API, worker, алгоритмы](#backend--api-worker-алгоритмы)
- [frontend/ — веб-интерфейс](#frontend--веб-интерфейс)
- [docs/ — документация и изображения](#docs--документация-и-изображения)
- [Файлы в корне](#файлы-в-корне)
- [Что не хранится в git](#что-не-хранится-в-git)

---

## Схема верхнего уровня

```
remote-sensing-lab/
├── README.md                 обзор проекта (рус.)
├── STRUCTURE.md              этот файл
├── .env.example              все настройки RSLAB_* с комментариями
├── docker-compose.yml        db (PostGIS) + api + worker + frontend
│
├── backend/                  Python: FastAPI + очередь задач + обработка растров
│   ├── app/
│   │   ├── main.py           точка входа FastAPI
│   │   ├── api/              HTTP-слой (эндпоинты /api/...)
│   │   ├── catalog/          поиск снимков: STAC, S3, CDSE, Earthdata
│   │   ├── engine/           научное ядро (чистые функции над массивами)
│   │   ├── tools/            53 алгоритма Processing Toolbox
│   │   ├── jobs/             очередь, worker, конвейеры, очистка
│   │   ├── boundaries/       административные границы
│   │   └── i18n/             перевод названий и параметров алгоритмов (uz / ru / en)
│   ├── sql/                  миграции схемы БД
│   ├── scripts/              служебные скрипты
│   └── tests/
│       ├── unit/             288 тестов с реальной фикстурой Sentinel-2
│       └── e2e/              сквозные сценарии против запущенного API
│
├── frontend/                 Next.js 15 + TypeScript
│   ├── src/
│   │   ├── app/              страницы: / (рабочее место), /learn (обучение)
│   │   ├── components/       карта, панели, toolbox, pipeline, обучение, UI
│   │   └── lib/              API-клиент, состояние (Zustand), типы, геодезия
│   └── tests/                проверки сборки и статический аудит UI
│
└── docs/                     архитектура, API, источники, безопасность, QA
    ├── assets/               баннер README
    └── screenshots/          скриншоты интерфейса
```

Как связаны слои:

```
 браузер ──► frontend/src/lib/api.ts ──► backend/app/api/* ──► backend/app/jobs/queue.py ──► PostgreSQL
                                                                                                │
                      backend/app/jobs/worker.py ◄── забирает задачу (SKIP LOCKED) ◄────────────┘
                               │
                               ▼
                   backend/app/jobs/runner.py ──► backend/app/tools/<категория>.py
                                                         │
                                                         ▼
                                           backend/app/engine/<алгоритм>.py ──► COG в storage/
```

---

## Быстрый поиск: «хочу изменить X — куда смотреть»

| Задача | Где |
|---|---|
| Добавить новый алгоритм в Toolbox | `backend/app/tools/<категория>.py` (описание, параметры, `run`) + расчёт в `backend/app/engine/` |
| Изменить формулу индекса | `backend/app/engine/indices.py` |
| Добавить источник снимков | `backend/app/catalog/` (новый модуль) + регистрация в `catalog/service.py` |
| Каналы и характеристики спутников | `backend/app/catalog/sensors.py` |
| Новый HTTP-эндпоинт | `backend/app/api/` + подключение в `backend/app/main.py` |
| Изменить схему БД | новый файл `backend/sql/00N_*.sql` (применяется автоматически по порядку) |
| Настройки и лимиты | `backend/app/config.py` и `.env.example` |
| Логика очереди и worker | `backend/app/jobs/queue.py`, `worker.py`, `runner.py` |
| Тайлы и их кэш | `backend/app/api/render_tiles.py`, `tile_cache.py` |
| Карта (MapLibre) | `frontend/src/components/map/MapCanvas.tsx`, `layerSync.ts` |
| Подложки карты | `frontend/src/components/map/basemaps.ts` |
| Панели слева и справа | `frontend/src/components/panels/`, `frontend/src/components/layout/` |
| Форма параметров алгоритма | `frontend/src/components/toolbox/ToolForm.tsx` (строится из описания tool) |
| Отчёт о результате | `frontend/src/components/toolbox/JobReport.tsx` |
| Редактор конвейеров | `frontend/src/components/pipeline/` |
| Тексты лабораторных | `frontend/src/components/learn/labData.ts` |
| Реальные проекты | `frontend/src/components/learn/projectData.ts` |
| Тексты интерфейса, выбор языка | `frontend/src/lib/i18n.ts`, переводы — `frontend/src/lib/locales/ru.ts`, `en.ts` |
| Перевод названий и параметров алгоритмов | `backend/app/i18n/tools_tr.json` (ключ — узбекский текст) |
| Общее состояние приложения | `frontend/src/lib/store.ts` |
| Типы API (фронтенд ↔ бэкенд) | `frontend/src/lib/types.ts` ↔ `backend/app/schemas.py` |
| Тема (светлая / тёмная), стили форм | `frontend/src/app/globals.css` |

---

## backend/ — API, worker, алгоритмы

```
backend/
├── Dockerfile                образ для api и worker
├── requirements.txt          зависимости Python
├── README.md                 подробности backend (на узбекском)
├── app/
│   ├── main.py               FastAPI: роутеры под /api, CORS, проверка Origin, единый формат ошибок
│   ├── config.py             настройки из .env (префикс RSLAB_)
│   ├── db.py                 подключение к PostgreSQL/PostGIS, применение sql/*.sql
│   ├── schemas.py            Pydantic-схемы запросов и ответов
│   ├── security.py           лимиты: размер тела, число вершин GeoJSON, проверка KML и растров
│   │
│   ├── api/                  HTTP-слой (без научной логики)
│   │   ├── system.py         /health, /reference (справочники), /aoi/describe, /tools (язык: Accept-Language или ?lang=)
│   │   ├── catalog.py        /catalog (коллекции, поиск), /scenes (метаданные сцены)
│   │   ├── datasets.py       /datasets: список, загрузка файлов, экспорт, стили
│   │   ├── render_tiles.py   XYZ-тайлы, PNG-превью, identify по пикселю
│   │   ├── tile_cache.py     кэш тайлов (ETag, LRU, пул открытых файлов)
│   │   ├── jobs.py           /jobs (задачи), /projects (проекты), /pipelines (конвейеры)
│   │   ├── training.py       /training-sets: обучающие выборки для классификации
│   │   ├── boundaries.py     /boundaries: административные границы
│   │   └── common.py         пагинация, 404, безопасные имена файлов
│   │
│   ├── catalog/              откуда берутся снимки
│   │   ├── service.py        единая точка входа: коллекции, поиск с автоматическим резервом, кэш сцен
│   │   ├── stac_client.py    общий STAC-клиент (POST /search, пагинация)
│   │   ├── earth_search.py   Element 84 Earth Search — Sentinel-2 L2A
│   │   ├── s3_sentinel.py    резервный поиск прямо в бакете AWS sentinel-cogs по MGRS-тайлам
│   │   ├── planetary.py      Microsoft Planetary Computer — Landsat 8/9 C2 L2, Sentinel-1 GRD и RTC
│   │   ├── cdse.py           Copernicus Data Space Ecosystem (нужен ключ; токен по логину/паролю или client_id)
│   │   ├── earthdata.py      NASA Earthdata — HLS (нужен токен)
│   │   ├── keys.py           чтение ключей и понятные ошибки, если ключа нет
│   │   ├── sensors.py        справочник спутников и каналов со ссылками на источники
│   │   └── base.py           нормализация STAC-item, белый список хостов файлов
│   │
│   ├── engine/               научное ядро: функции над массивами NumPy
│   │   ├── reader.py         чтение окна AOI из COG, scale/offset → reflectance
│   │   ├── grid.py           общая растровая сетка: CRS, affine, размер
│   │   ├── cloudmask.py      маска облаков по SCL (Sentinel-2) и QA_PIXEL (Landsat)
│   │   ├── composite.py      RGB-композиты и растяжение контраста
│   │   ├── enhance.py        улучшение: histeq, CLAHE, гамма, DOS, фильтры
│   │   ├── indices.py        спектральные индексы (формулы из первоисточников)
│   │   ├── rastercalc.py     безопасный калькулятор растров по именам каналов
│   │   ├── rasterops.py      clip, reproject, resample, mosaic, layer stack
│   │   ├── preprocess.py     предобработка с видом «до / после»
│   │   ├── classify.py       K-Means, ISODATA, Random Forest, SVM
│   │   ├── accuracy.py       матрица ошибок, OA, Producer's/User's accuracy, Kappa
│   │   ├── postprocess.py    majority filter, sieve, векторизация классов
│   │   ├── change.py         разность изображений и индексов, матрица переходов
│   │   ├── zonal.py          зональная статистика
│   │   ├── vectorops.py      buffer, dissolve, геодезическая площадь, clip
│   │   ├── sar.py            Sentinel-1: sigma0/gamma0, дБ, фильтры спекла (Lee, Frost), маска воды (Оцу)
│   │   ├── render.py         запись GeoTIFF и PNG для карты
│   │   └── cog.py            запись и проверка Cloud Optimized GeoTIFF
│   │
│   ├── tools/                Processing Toolbox: описание + параметры + вызов engine
│   │   ├── base.py           контракт Tool (общий интерфейс всех алгоритмов)
│   │   ├── registry.py       загрузка всех модулей с алгоритмами
│   │   ├── data.py           Data: загрузка сцены по AOI, облачность, спектр
│   │   ├── raster.py         Raster Analysis (10 алгоритмов)
│   │   ├── enhance.py        Image Enhancement (8)
│   │   ├── indices.py        Spectral Indices (8) + проверка, что вход — reflectance
│   │   ├── classification.py Classification (8)
│   │   ├── change.py         Change Detection (3)
│   │   ├── sar.py            SAR (Radar) (5): калибровка, дБ, спекл, композит VV/VH, маска воды
│   │   ├── vector.py         Vector / Geometry / Conversion
│   │   └── statistics.py     Statistics (3)
│   │
│   ├── jobs/                 выполнение задач
│   │   ├── queue.py          постановка в очередь, кэш одинаковых задач, отмена
│   │   ├── inputs.py         проверка входов до постановки в очередь
│   │   ├── worker.py         supervisor: `python -m app.jobs.worker`
│   │   ├── runner.py         выполнение одной задачи: входы → tool.run → сохранение
│   │   ├── context.py        ToolContext: прогресс и журнал пишутся в БД
│   │   ├── pipeline.py       проверка и запуск графа конвейера
│   │   ├── store.py          чтение задач и датасетов, пути в хранилище
│   │   ├── geo.py            проверка GeoJSON, геодезические измерения
│   │   └── cleanup.py        очистка хранилища: `python -m app.jobs.cleanup`
│   │
│   ├── boundaries/
│   │   ├── loader.py         загрузка набора из репозитория (Overture / OSM) или geoBoundaries в admin_boundary;
│   │   │                     при первом запуске API вызывается автоматически
│   │   └── service.py        чтение границ для API (поиск и по русским названиям)
│   │
│   └── i18n/
│       ├── __init__.py       выбор языка, перевод описаний алгоритмов, приведение к новому алфавиту (oʻ, gʻ)
│       └── tools_tr.json     521 строка: названия, параметры, варианты и выходы 53 алгоритмов → ru, en
│
├── data/boundaries/
│   └── central_asia_overture.geojson.gz  границы Узбекистана (страна, 14 регионов, 203 района) и соседей;
│                                         Overture Maps, © OpenStreetMap contributors, ODbL
│
├── sql/                      применяются по порядку при старте API (идемпотентно)
│   ├── 001_init.sql          основная схема: AOI, сцены, датасеты, проекты, задачи, конвейеры, границы
│   ├── 002_jobs_pipelines.sql очередь задач, запуски конвейеров, heartbeat
│   ├── 003_training.sql      обучающие выборки
│   ├── 004_indexes.sql       индексы для списков, фильтров и поиска по имени
│   └── 005_boundary_names.sql названия границ на русском и местном языке
│
├── scripts/
│   ├── load_boundaries.py    загрузка границ вручную: --source bundle (по умолчанию) | geoboundaries
│   └── build_boundaries_bundle.py  пересборка набора границ из Overture Maps (воспроизводимо)
│
└── tests/
    ├── conftest.py           общие фикстуры: тестовая БД, отдельный worker, реальный снимок Ташкента
    ├── unit/                 тесты API, алгоритмов, каталога, безопасности (288)
    │   ├── test_api.py                API и очередь целиком
    │   ├── test_api_plugin_tools.py   алгоритмы-заглушки только для тестов
    │   ├── test_raster_tools.py       растровые алгоритмы
    │   ├── test_enhance_tools.py      улучшение изображения
    │   ├── test_indices_tools.py      спектральные индексы
    │   ├── test_analytics.py          классификация, изменения, статистика
    │   ├── test_data_acquire.py       загрузка сцены по AOI
    │   ├── test_catalog_offline.py    каталог без сети
    │   ├── test_large_aoi.py          большой AOI: обзоры COG, укрупнение пикселя
    │   ├── test_sar.py                SAR: калибровка, спекл, маска воды, токен CDSE
    │   ├── test_i18n.py               переводы алгоритмов, выбор языка, новый алфавит
    │   ├── test_catalog_live.py       каталог с сетью (помечены live)
    │   ├── test_training_api.py       обучающие выборки
    │   ├── test_backend_fixes.py      регрессии по отчёту QA
    │   └── test_m5_*.py               кэш тайлов, COG, безопасность, проекты, цвета классов
    └── e2e/                  сценарии против запущенного API (RSLAB_E2E_URL)
        ├── conftest.py
        └── test_01…test_08   здоровье, рабочие процессы, конвейер, изменения, классификация, устойчивость
```

---

## frontend/ — веб-интерфейс

```
frontend/
├── package.json              зависимости и команды: dev, build, start, lint
├── next.config.ts            настройки Next.js
├── tsconfig.json, eslint.config.mjs, postcss.config.mjs
├── tests/
│   ├── run_frontend_checks.sh  tsc, lint, сборка, запуск и проверка страниц / и /learn
│   └── ui_audit.py             статический аудит: пути API ↔ маршруты backend, пустые кнопки
└── src/
    ├── app/
    │   ├── layout.tsx        корневой layout, применение темы до первой отрисовки
    │   ├── page.tsx          / — рабочее место
    │   ├── learn/page.tsx    /learn — раздел обучения
    │   └── globals.css       тема (светлая/тёмная), базовые стили форм
    │
    ├── components/
    │   ├── layout/           каркас рабочего места
    │   │   ├── Workstation.tsx   сборка: верхняя панель, левая, карта, правая, задачи, статус
    │   │   ├── TopBar.tsx        меню проекта, источники, Processing, экспорт, настройки
    │   │   ├── LeftSidebar.tsx   вкладки: Browser, источники, слои, toolbox, AOI, выборки, проекты, pipeline
    │   │   ├── RightSidebar.tsx  контекстная панель (сцена, алгоритм, слой, identify)
    │   │   ├── BottomPanel.tsx   задачи текущей сессии и история
    │   │   ├── StatusBar.tsx     состояние backend, координаты курсора, AOI
    │   │   ├── Dialogs.tsx       диалоги (настройки и др.)
    │   │   ├── AppEffects.tsx    глобальные эффекты: тема, health, горячие клавиши, автосохранение
    │   │   ├── LanguageSwitcher.tsx  выбор языка UZ / RU / EN
    │   │   └── LocaleRoot.tsx    применяет выбранный язык и перерисовывает интерфейс при смене
    │   │
    │   ├── map/              карта
    │   │   ├── MapCanvas.tsx     MapLibre GL v6, 2D и глобус
    │   │   ├── MapToolbar.tsx    инструменты: pan, identify, измерения, рисование AOI, глобус, подложка
    │   │   ├── MapOverlays.tsx   координаты курсора, результат измерения
    │   │   ├── layerSync.ts      синхронизация слоёв store → MapLibre
    │   │   ├── basemaps.ts       подложки и атрибуция
    │   │   ├── AoiManager.tsx    панель AOI: границы, координаты, импорт файлов
    │   │   ├── aoiActions.ts     установка AOI и расчёт его характеристик
    │   │   ├── IdentifyPanel.tsx инспектор пикселя
    │   │   ├── TrainingDraw.tsx  рисование обучающих выборок
    │   │   ├── measure.ts        геодезические измерения
    │   │   ├── mapState.ts       внутреннее состояние карты
    │   │   └── worker.ts         путь к web-worker MapLibre
    │   │
    │   ├── panels/           панели данных
    │   │   ├── DataSourcesPanel.tsx  поиск сцен в каталоге
    │   │   ├── SceneDetails.tsx      метаданные сцены и форма «загрузить по AOI»
    │   │   ├── LayersPanel.tsx       список слоёв (как Layers в QGIS)
    │   │   ├── LayerProperties.tsx   свойства слоя: provenance, каналы, статистика
    │   │   ├── StyleEditor.tsx       стиль растра/вектора, палитра
    │   │   ├── BrowserPanel.tsx      датасеты на сервере
    │   │   ├── ProjectsPanel.tsx     проекты
    │   │   ├── AoiInfoPanel.tsx      характеристики AOI
    │   │   ├── SpectralPanel.tsx, SpectralPin.tsx, spectral.ts   спектральный анализ (до 8 пикселей)
    │   │   ├── TrainingPanel.tsx, trainingApi.ts                 обучающие выборки
    │   │   └── projectActions.ts     сохранение и восстановление состояния проекта
    │   │
    │   ├── toolbox/          Processing Toolbox
    │   │   ├── ToolboxPanel.tsx  список алгоритмов по категориям и поиск
    │   │   ├── ToolPanel.tsx     выбранный алгоритм: описание, форма, запуск, результат
    │   │   ├── ToolForm.tsx      форма параметров, строится автоматически
    │   │   ├── JobReport.tsx     отчёт: статистика, гистограммы, таблицы, pixel trace
    │   │   ├── EduBlock.tsx      блок теории «O'rganish»
    │   │   └── useTools.ts       загрузка списка алгоритмов
    │   │
    │   ├── pipeline/         конвейеры
    │   │   ├── PipelineEditor.tsx  редактор графа (React Flow), проверка, запуск
    │   │   ├── PipelinePanel.tsx   список сохранённых конвейеров
    │   │   ├── StepNode.tsx        узел графа
    │   │   ├── graph.ts            преобразование граф ↔ формат backend, стартовый шаблон
    │   │   └── projectTemplate.ts  шаблоны для «реальных проектов» (две даты)
    │   │
    │   ├── jobs/             задачи
    │   │   ├── JobPoller.tsx   опрос активных задач
    │   │   ├── JobView.tsx     карточка задачи
    │   │   └── actions.ts      добавление результатов на карту
    │   │
    │   ├── learn/            раздел обучения
    │   │   ├── LearnPage.tsx       вкладки раздела
    │   │   ├── Basics.tsx          основы ДЗЗ
    │   │   ├── SpectrumWidget.tsx  интерактивный электромагнитный спектр
    │   │   ├── SatelliteTables.tsx таблицы спутников и каналов
    │   │   ├── IndicesReference.tsx справочник индексов
    │   │   ├── Labs.tsx, labData.ts, LabGuide.tsx         10 лабораторных и подсказка на карте
    │   │   ├── RealProjects.tsx, projectData.ts, ProjectGuide.tsx   3 реальных проекта
    │   │   └── refdata.ts          чтение справочников /reference
    │   │
    │   └── ui/               общие элементы: Badge (REAL/DEMO), Button, Dialog, Section, Toasts,
    │                         Chart (ECharts), Feedback, download, useDebounced
    │
    └── lib/
        ├── api.ts            типизированный клиент backend API (все запросы идут через него)
        ├── types.ts          общие типы (совпадают с backend/app/schemas.py)
        ├── store.ts          центральное состояние (Zustand)
        ├── i18n.ts           tr() / tx(): перевод интерфейса, выбор языка, новый узбекский алфавит
        ├── locales/          ru.ts, en.ts — переводы (~980 строк), ключ — узбекский текст
        ├── format.ts         форматирование чисел, дат, площадей
        ├── labs.ts           прогресс лабораторных (localStorage)
        ├── projects.ts       прогресс реальных проектов (localStorage)
        └── geo/              геодезия без внешних зависимостей
            ├── geodesy.ts    расчёты на эллипсоиде WGS84
            ├── utm.ts        зона UTM, EPSG, проекция WGS84 → UTM
            ├── aoi.ts        нормализация геометрии AOI
            ├── parse.ts      чтение GeoJSON и KML в браузере
            ├── bounds.ts     проверка bbox и координат
            ├── format.ts     форматирование координат
            └── index.ts      реэкспорт
```

---

## docs/ — документация и изображения

```
docs/
├── ARCHITECTURE.md       архитектура и потоки данных
├── API_CONTRACT.md       контракт REST API
├── DATA_SOURCES.md       источники снимков, запросы, проверка значений
├── SECURITY.md           модель угроз и рекомендации по развёртыванию
├── QA_REPORT.md          отчёт о тестировании
├── assets/
│   └── banner.svg        баннер для README
└── screenshots/          скриншоты для README (01…10)
```

Документы в `docs/` написаны на узбекском языке.

---

## Файлы в корне

| Файл | Назначение |
|---|---|
| `README.md` | обзор проекта, запуск, скриншоты |
| `STRUCTURE.md` | эта карта репозитория |
| `.env.example` | образец настроек; скопируйте в `.env` (для Docker) или `backend/.env` (локально) |
| `docker-compose.yml` | запуск всех сервисов одной командой |
| `.gitignore` | что не попадает в git |

---

## Что не хранится в git

| Путь | Что это |
|---|---|
| `.env`, `backend/.env` | ваши настройки и ключи |
| `backend/storage/`, `storage/` | результаты обработки (COG, PNG, GeoJSON) |
| `frontend/node_modules/`, `frontend/.next/` | зависимости и сборка фронтенда |
| `__pycache__/`, `.pytest_cache/`, `.ruff_cache/` | кэши Python |
