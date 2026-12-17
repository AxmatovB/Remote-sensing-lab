# Remote Sensing Lab — backend (API va worker uchun bitta image)
# GDAL alohida o'rnatilmaydi: rasterio va pyogrio PyPI wheel'lari GDAL'ni o'z ichida olib keladi.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    RSLAB_STORAGE_DIR=/data/storage \
    GDAL_DISABLE_READDIR_ON_OPEN=EMPTY_DIR \
    GDAL_HTTP_MULTIRANGE=YES \
    GDAL_HTTP_MERGE_CONSECUTIVE_RANGES=YES \
    VSI_CACHE=TRUE

# libexpat1 — GDAL KML drayveri uchun; curl — healthcheck uchun
RUN apt-get update \
 && apt-get install -y --no-install-recommends libexpat1 curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY sql ./sql
COPY scripts ./scripts
COPY data ./data
COPY tests ./tests

RUN useradd --create-home --uid 1000 rslab && mkdir -p /data/storage && chown -R rslab /data /app
USER rslab
VOLUME ["/data/storage"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD curl -fsS http://localhost:8000/api/health > /dev/null || exit 1

# Standart: API. Worker uchun docker-compose'da command: python -m app.jobs.worker
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--proxy-headers"]
