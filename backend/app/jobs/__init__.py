"""Job tizimi: PostgreSQL navbat (`job` jadvali), worker supervisor, pipeline'lar.

Nega Redis/Celery emas:
- bitta servis kam (PostgreSQL baribir kerak: PostGIS);
- navbat va natija bitta tranzaksiyada yoziladi — vazifa "yo'qolib qolmaydi", holat doim DB'da;
- `SELECT ... FOR UPDATE SKIP LOCKED` bir nechta worker jarayoni bir vazifani ikki marta olmasligini
  kafolatlaydi va qulf kutmasdan keyingi vazifaga o'tadi;
- bu loyiha yuklamasi (soatiga o'nlab–yuzlab og'ir raster vazifa) uchun polling yetarli darajada tez.
"""
