"""Sozlamalar. Hammasi .env yoki muhit o'zgaruvchilari (RSLAB_* prefiksi) orqali o'zgartiriladi.

To'liq ro'yxat va izohlar: loyiha ildizidagi `.env.example`.
"""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="RSLAB_", extra="ignore")

    database_url: str = "postgresql+psycopg://rslab:rslab@localhost:5432/rslab"
    storage_dir: Path = Path("./storage")

    # Kalitsiz ochiq manbalar
    earth_search_url: str = "https://earth-search.aws.element84.com/v1"
    planetary_computer_url: str = "https://planetarycomputer.microsoft.com/api/stac/v1"
    planetary_computer_sas_url: str = "https://planetarycomputer.microsoft.com/api/sas/v1/token"
    sentinel_cogs_bucket_url: str = "https://sentinel-cogs.s3.us-west-2.amazonaws.com"

    # Sentinel-2 qidiruv usuli: "stac" (Earth Search API) yoki "s3" (bucket ro'yxati, zaxira)
    sentinel2_search_mode: str = "stac"

    # Kalit talab qiladigan manbalar (ixtiyoriy, o'zingiz to'ldirasiz)
    cdse_client_id: str | None = None
    cdse_client_secret: str | None = None
    cdse_username: str | None = None        # CDSE OData token (rasmiy: grant_type=password, client_id=cdse-public)
    cdse_password: str | None = None
    earthdata_token: str | None = None
    cdse_s3_access_key: str | None = None   # CDSE S3 (eodata) kalitlari — Sentinel-2 fayllarini CDSE'dan o'qish
    cdse_s3_secret_key: str | None = None
    cdse_stac_url: str | None = None        # bo'sh bo'lsa catalog/cdse.py dagi rasmiy standart URL
    earthdata_stac_url: str | None = None   # bo'sh bo'lsa catalog/earthdata.py dagi standart (NASA CMR-STAC)

    # Cheklovlar: brauzer emas, server hisoblaydi, lekin AOI juda katta bo'lmasin
    max_aoi_km2: float = 2500.0       # shu maydongacha AOI sensorning asl piksel o'lchamida qayta ishlanadi
    large_aoi_km2: float = 500_000.0  # undan katta (lekin shu chegaragacha) AOI avtomatik kattalashtirilgan pikselda
    max_pixels: int = 25_000_000      # bitta kanaldagi piksellar; oshsa piksel o'lchami avtomatik kattalashtiriladi
    read_block_px: int = 2048         # COG o'qish bloki (qatorlar soni): xotira va bekor qilish uchun
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    origin_check: bool = True         # yozuvchi so'rovlarda Origin tekshiruvi (CSRF himoyasi, docs/SECURITY.md)

    # --- Job navbati va worker (app/jobs) ---
    workers: int = 2                  # bir vaqtda bajariladigan vazifalar soni (worker jarayonlari)
    heavy_workers: int = 1            # ulardan nechtasi og'ir (Tool.heavy=True) vazifa bajarishi mumkin
    job_timeout_s: int = 900          # bitta vazifa uchun maksimal vaqt; oshsa jarayon o'ldiriladi
    cancel_grace_s: float = 10.0      # bekor qilish so'ralgandan keyin shuncha kutib, jarayon majburan to'xtatiladi
    autoload_boundaries: bool = True  # admin_boundary bo'sh bo'lsa, repodagi chegaralar to'plamini yuklash
    inline_worker: bool = False       # true: API ishga tushganda worker supervisor'ni ham subprocess sifatida ochadi
    worker_poll_s: float = 0.5        # navbatni tekshirish oralig'i (soniya)
    heartbeat_s: float = 5.0          # supervisor heartbeat oralig'i (soniya)
    extra_tool_modules: str = ""      # qo'shimcha tool modullari (vergul bilan): plaginlar yoki testlar uchun

    # --- Fayl yuklash va API ---
    max_upload_mb: int = 512
    max_page_size: int = 200
    max_raster_values: int = 300_000_000   # yuklangan raster: kenglik × balandlik × kanallar (dekompressiya bombasi)
    max_vector_mb: int = 100               # GeoJSON/KML fayl hajmi (to'liq xotiraga o'qiladi)
    max_vector_vertices: int = 2_000_000   # vektor fayldagi jami uchlar (koordinata juftlari)
    max_json_body_mb: int = 16             # JSON so'rov tanasi (POST /jobs, /pipelines ...); yuklash bundan mustasno
    max_job_params_kb: int = 64            # vazifa `params` (GeoJSON'dan tashqari) JSON hajmi

    # --- Tile/preview keshi (API jarayoni ichida) ---
    tile_cache_mb: int = 64                # chizilgan PNG tile'lar uchun LRU (0 = o'chirilgan)
    reader_cache_size: int = 16            # ochiq raster fayllar soni (LRU); har biri uchun bir nechta handle
    readers_per_file: int = 4              # bitta faylga parallel o'qish uchun handle'lar soni

    # --- Storage tozalash (app/jobs/cleanup.py) ---
    cleanup_interval_min: float = 60.0     # worker supervisor necha daqiqada bir tozalaydi (0 = o'chirilgan)
    cleanup_orphan_hours: float = 24.0     # DB'da yozuvi yo'q fayl shuncha soatdan eski bo'lsa o'chiriladi
    cleanup_preview_days: float = 14.0     # preview keshi (PNG) shuncha kundan eski bo'lsa o'chiriladi
    cleanup_failed_job_hours: float = 6.0  # failed/cancelled vazifa papkasi tugaganidan shuncha soat keyin
    cleanup_dry_run: bool = False          # true: hech narsa o'chirilmaydi, faqat hisobot (log)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.storage_dir = s.storage_dir.resolve()
    s.storage_dir.mkdir(parents=True, exist_ok=True)
    return s
