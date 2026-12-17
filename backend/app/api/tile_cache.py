"""Tile server uchun jarayon ichidagi keshlar va HTTP kesh yordamchilari.

1. `ReaderCache` — ochiq rio-tiler `Reader` obyektlarining chegaralangan LRU keshi. Har tile uchun faylni
   qayta ochish GDAL blok keshini ham yo'qotadi (blok har safar qayta deflate qilinadi) — qayta ishlatish
   tile'ni ~2–4 marta tezlashtiradi. rasterio/GDAL dataset handle'i bir vaqtda bir nechta oqim (thread) uchun
   xavfsiz EMAS, shuning uchun har fayl uchun kichik "pool": handle bir vaqtda faqat bitta oqimga beriladi
   (`checkout`), bo'sh bo'lmasa yangisi ochiladi (`readers_per_file` gacha), undan ko'p bo'lsa kutadi.
   Kalit — (yo'l, mtime_ns, hajm): fayl o'zgarsa eski handle ishlatilmaydi.
2. `BytesLRU` — chizilgan PNG tile'lar (va bo'sh tile = None) uchun hajm bo'yicha chegaralangan LRU.
3. `file_sig`, `etag_for`, `if_none_match` — ETag/304 uchun.

Barcha keshlar faqat shu API jarayoni xotirasida (uvicorn worker'lari soniga ko'paytiring).
"""
from __future__ import annotations

import atexit
import hashlib
import os
import threading
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


def file_sig(path: Path) -> tuple[int, int]:
    """(mtime_ns, hajm) — fayl o'zgarganini aniqlash uchun."""
    st = os.stat(path)
    return st.st_mtime_ns, st.st_size


def etag_for(*parts: Any) -> str:
    """Kuchli ETag (qo'shtirnoq bilan). Qismlar: dataset id, uslub xeshi, fayl imzosi, tile koordinatalari..."""
    h = hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:24]
    return f'"{h}"'


def if_none_match(header: str | None, etag: str) -> bool:
    """If-None-Match sarlavhasi shu ETag'ga mosmi (RFC 9110: zaif taqqoslash, '*' va ro'yxat)."""
    if not header:
        return False
    header = header.strip()
    if header == "*":
        return True
    want = etag[2:] if etag.startswith("W/") else etag
    for tag in header.split(","):
        t = tag.strip()
        if t.startswith("W/"):
            t = t[2:]
        if t == want:
            return True
    return False


# ====================================================================== PNG tile LRU
class BytesLRU:
    """Hajm (bayt) bo'yicha chegaralangan, oqimlar uchun xavfsiz LRU. Qiymat: bytes yoki None (bo'sh tile)."""

    _MISS = object()

    def __init__(self, max_bytes: int):
        self.max_bytes = max(0, int(max_bytes))
        self._d: OrderedDict[Any, bytes | None] = OrderedDict()
        self._size = 0
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def _cost(v: bytes | None) -> int:
        return (len(v) if v else 0) + 200          # kalit/obyekt uchun taxminiy qo'shimcha

    def get(self, key):
        """Topilmasa `BytesLRU.MISS` qaytaradi (None — "bo'sh tile" degan saqlangan qiymat)."""
        with self._lock:
            v = self._d.get(key, self._MISS)
            if v is self._MISS:
                self.misses += 1
                return self._MISS
            self._d.move_to_end(key)
            self.hits += 1
            return v

    def put(self, key, value: bytes | None) -> None:
        if self.max_bytes <= 0:
            return
        c = self._cost(value)
        if c > self.max_bytes // 4:                # bitta juda katta yozuv keshni siqib chiqarmasin
            return
        with self._lock:
            old = self._d.pop(key, self._MISS)
            if old is not self._MISS:
                self._size -= self._cost(old)
            self._d[key] = value
            self._size += c
            while self._size > self.max_bytes and self._d:
                _, ev = self._d.popitem(last=False)
                self._size -= self._cost(ev)

    def drop_prefix(self, first: Any) -> int:
        """Kalitning birinchi elementi `first` bo'lgan yozuvlarni o'chiradi (masalan dataset id)."""
        with self._lock:
            ks = [k for k in self._d if isinstance(k, tuple) and k and k[0] == first]
            for k in ks:
                self._size -= self._cost(self._d.pop(k))
            return len(ks)

    def clear(self) -> None:
        with self._lock:
            self._d.clear()
            self._size = 0

    def stats(self) -> dict:
        with self._lock:
            return {"entries": len(self._d), "bytes": self._size, "max_bytes": self.max_bytes,
                    "hits": self.hits, "misses": self.misses}


BytesLRU.MISS = BytesLRU._MISS


# ====================================================================== ochiq Reader'lar
class _Pool:
    def __init__(self, path: str):
        self.path = path
        self.idle: list[Any] = []
        self.count = 0          # ochilgan handle'lar soni (band + bo'sh)
        self.closed = False


class ReaderCache:
    """Fayl -> bir nechta ochiq rio-tiler Reader (pool). LRU bo'yicha `max_files` ta fayl ochiq turadi."""

    def __init__(self, max_files: int = 16, per_file: int = 4, opener=None):
        self.max_files = max(1, int(max_files))
        self.per_file = max(1, int(per_file))
        self._opener = opener or _open_reader
        self._pools: OrderedDict[tuple, _Pool] = OrderedDict()
        self._cv = threading.Condition()
        self.opened = 0
        self.reused = 0

    @contextmanager
    def checkout(self, path: Path) -> Iterator[Any]:
        """`with cache.checkout(path) as reader:` — handle faqat shu oqimga tegishli bo'ladi."""
        sig = file_sig(path)
        key = (str(path), sig)
        pool, reader = self._acquire(key)
        ok = False
        try:
            yield reader
            ok = True
        finally:
            self._release(key, pool, reader, ok)

    def _acquire(self, key: tuple):
        to_close: list[Any] = []
        with self._cv:
            while True:
                pool = self._pools.get(key)
                if pool is None:
                    pool = _Pool(key[0])
                    self._pools[key] = pool
                    to_close += self._evict_locked(keep=key)
                self._pools.move_to_end(key)
                if pool.idle:
                    self.reused += 1
                    reader = pool.idle.pop()
                    break
                if pool.count < self.per_file:
                    pool.count += 1             # joy band qilindi; fayl qulfdan tashqarida ochiladi
                    reader = None
                    break
                self._cv.wait(timeout=30)
        _close_all(to_close)
        if reader is None:
            try:
                reader = self._opener(key[0])
            except BaseException:
                with self._cv:
                    pool.count -= 1
                    self._cv.notify_all()
                raise
            with self._cv:
                self.opened += 1
        return pool, reader

    def _release(self, key: tuple, pool: _Pool, reader: Any, ok: bool) -> None:
        close = False
        with self._cv:
            if pool.closed or not ok:
                # xato bo'lgan handle'ni qayta ishlatmaymiz (holati noma'lum)
                pool.count -= 1
                close = True
            else:
                pool.idle.append(reader)
            self._cv.notify_all()
        if close:
            _close_all([reader])

    def _evict_locked(self, keep: tuple) -> list[Any]:
        out: list[Any] = []
        # eski imzoli (o'zgargan fayl) pool'lar va LRU bo'yicha ortiqchalari
        for k in [k for k in self._pools if k[0] == keep[0] and k != keep]:
            out += self._close_pool_locked(k)
        while len(self._pools) > self.max_files:
            k = next(iter(self._pools))
            if k == keep:
                break
            out += self._close_pool_locked(k)
        return out

    def _close_pool_locked(self, k: tuple) -> list[Any]:
        p = self._pools.pop(k)
        p.closed = True
        idle, p.idle = p.idle, []
        p.count -= len(idle)
        return idle

    def invalidate(self, path: Path | str) -> None:
        """Fayl o'chirilganda: uning handle'larini yopadi (Linux'da ochiq handle disk joyini band qilib turadi)."""
        sp = str(path)
        with self._cv:
            out = []
            for k in [k for k in self._pools if k[0] == sp]:
                out += self._close_pool_locked(k)
        _close_all(out)

    def clear(self) -> None:
        with self._cv:
            out = []
            for k in list(self._pools):
                out += self._close_pool_locked(k)
        _close_all(out)

    def stats(self) -> dict:
        with self._cv:
            return {"files": len(self._pools), "handles": sum(p.count for p in self._pools.values()),
                    "max_files": self.max_files, "per_file": self.per_file, "opened": self.opened,
                    "reused": self.reused}


def _open_reader(path: str):
    """Reader'ni mavjud rasterio.Env ichida ochamiz: shunda dataset o'ziga oqimga bog'liq (thread-local) Env
    biriktirmaydi va uni boshqa oqimda (LRU chiqarish, dataset o'chirish) yoki jarayon tugashida xatosiz yopish
    mumkin ("No GDAL environment exists" EnvError bo'lmaydi). O'qishlar har chaqiruvda o'z Env'ini ochadi."""
    import rasterio
    from rio_tiler.io import Reader
    with rasterio.Env():
        return Reader(path)


def _close_all(readers: list[Any]) -> None:
    for r in readers:
        try:
            r.close()
        except Exception:  # noqa: BLE001
            pass


# ====================================================================== jarayon uchun yagona keshlar
_lock = threading.Lock()
_tiles: BytesLRU | None = None
_readers: ReaderCache | None = None


def tiles() -> BytesLRU:
    global _tiles
    if _tiles is None:
        with _lock:
            if _tiles is None:
                from ..config import get_settings
                _tiles = BytesLRU(get_settings().tile_cache_mb * 1024 * 1024)
    return _tiles


def readers() -> ReaderCache:
    global _readers
    if _readers is None:
        with _lock:
            if _readers is None:
                from ..config import get_settings
                s = get_settings()
                _readers = ReaderCache(s.reader_cache_size, s.readers_per_file)
                atexit.register(_readers.clear)     # GDAL'dan oldin yopiladi (interpreter tugashida __del__ emas)
    return _readers


def forget_dataset(dataset_id: str, path: Path | str | None) -> None:
    """Dataset o'chirilganda: tile keshi va ochiq handle'lar tozalanadi."""
    if _tiles is not None:
        _tiles.drop_prefix(dataset_id)
    if _readers is not None and path is not None:
        _readers.invalidate(path)


def stats() -> dict:
    return {"tiles": tiles().stats(), "readers": readers().stats()}
