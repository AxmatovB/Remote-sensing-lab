#!/usr/bin/env python3
"""Frontend statik auditi (QA & Integration). Faqat o'qiydi, hech narsani o'zgartirmaydi.

Tekshiradi:
  1. lib/api.ts dagi har bir endpoint yo'li va to'g'ridan-to'g'ri fetch() yo'llari backend FastAPI marshrutlariga mosmi
     (backend /openapi.json — RSLAB_E2E_URL orqali, yoki app.main ni import qilib).
  2. Bo'sh/hech narsa qilmaydigan tugmalar (onClick={() => {}}), TODO/FIXME/"coming soon" matnlari.
  3. Qattiq yozilgan sahna id'lari (S2A_..., LC08_...) — soxta ma'lumot belgisi.
  4. Inglizcha (o'zbekcha emas) foydalanuvchiga ko'rinadigan matnlar — nomzodlar ro'yxati (qo'lda ko'rib chiqish uchun).

Ishga tushirish:  RSLAB_E2E_URL=http://localhost:8899 python3 frontend/tests/ui_audit.py
Chiqish kodi: 1 — agar marshrut mos kelmasa yoki bo'sh handler/TODO topilsa.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"


def backend_routes() -> list[tuple[str, str]]:
    url = os.environ.get("RSLAB_E2E_URL", "").rstrip("/")
    if not url:
        sys.exit("RSLAB_E2E_URL kerak (masalan http://localhost:8899)")
    spec = json.load(urllib.request.urlopen(url + "/openapi.json", timeout=30))
    out = []
    for path, ops in spec["paths"].items():
        for m in ops:
            out.append((m.upper(), path))
    # include_in_schema=False marshrutlar: preview.png
    return out


def route_regex(path: str) -> re.Pattern:
    p = re.escape(path)
    p = re.sub(r"\\\{[^}]+\\\}", r"[^/]+", p)
    return re.compile("^" + p + "$")


def api_ts_calls() -> list[tuple[str, str, str]]:
    """lib/api.ts dan (metod, yo'l, nom) — template literal ${...} → {x}."""
    s = (SRC / "lib/api.ts").read_text()
    calls = []
    for m in re.finditer(r"(\w+): \(([^)]*)\) =>\s*(?:\{[^}]*?)?request<[^>]*>\((`[^`]+`|\"[^\"]+\")(?:, \{([^}]*)\})?", s, re.S):
        name, path, opts = m.group(1), m.group(3).strip('`"'), m.group(4) or ""
        path = re.sub(r"\$\{[^}]+\}", "{x}", path)
        mm = re.search(r'method: "(\w+)"', opts)
        if mm:
            method = mm.group(1)
        elif "body:" in opts or "form:" in opts:
            method = "POST"
        else:
            method = "GET"
        calls.append((method, path, name))
    # upload: FormData bilan request("/datasets/upload", { form: f })
    for m in re.finditer(r'request<[^>]*>\("(/[^"]+)", \{ form', s):
        calls.append(("POST", m.group(1), "upload"))
    for m in re.finditer(r"buildUrl\(`([^`]+)`", s):
        calls.append(("GET", re.sub(r"\$\{[^}]+\}", "{x}", m.group(1)).replace("{z}", "{x}").replace("{y}", "{x}"), "url"))
    return calls


def direct_fetches() -> list[tuple[str, str, str]]:
    """API_BASE bilan to'g'ridan-to'g'ri fetch() va AoiManager'dagi apiGet(`...`) chaqiruvlari."""
    out = []
    for f in SRC.rglob("*.ts*"):
        lines = f.read_text().splitlines()
        for i, line in enumerate(lines, 1):
            for m in re.finditer(r"fetch\(`\$\{API_BASE\}([^`?]+)", line):
                if m.group(1).startswith("${"):
                    continue  # yo'l o'zgaruvchida (apiGet) — pastda alohida
                ctx = " ".join(lines[i - 1:i + 3])
                mm = re.search(r'method: "(\w+)"', ctx)
                out.append((mm.group(1) if mm else "GET", re.sub(r"\$\{[^}]+\}", "{x}", m.group(1)),
                            f"{f.relative_to(SRC)}:{i}"))
            for m in re.finditer(r"apiGet<[^>]*>\(`([^`?]+)", line):
                out.append(("GET", re.sub(r"\$\{[^}]+\}", "{x}", m.group(1)), f"{f.relative_to(SRC)}:{i}"))
    return out


UZ = re.compile(r"(o'|g'|o‘|g‘|&apos;|sh|ch|\b(va|uchun|bilan|yo'q|qilish|kerak|tanlang|yuklash|ochish|saqlash)\b)", re.I)
EN_WORDS = re.compile(r"\b(the|and|loading|error|click|select|please|failed|save|open|delete|cancel|add|remove|"
                      r"settings|upload|download|search|no data|not found|close|show|hide|run|apply)\b", re.I)


def english_candidates() -> list[str]:
    out = []
    for f in sorted(SRC.rglob("*.tsx")):
        txt = f.read_text()
        for i, line in enumerate(txt.splitlines(), 1):
            if line.strip().startswith(("//", "*", "/*", "import")):
                continue
            pieces = re.findall(r">([^<>{}]{3,})<", line)
            pieces += re.findall(r'(?:title|label|placeholder|aria-label)="([^"]{3,})"', line)
            pieces += re.findall(r'toast\("(?:error|info|success|warn)", "([^"]+)"', line)
            for p in pieces:
                t = p.strip()
                if not re.search(r"[A-Za-z]{3,}", t):
                    continue
                if UZ.search(t):
                    continue
                if EN_WORDS.search(t):
                    out.append(f"{f.relative_to(SRC)}:{i}: {t}")
    return out


def main() -> int:
    fail = False
    routes = backend_routes()
    regs = [(m, route_regex(p)) for m, p in routes]
    print(f"Backend marshrutlari: {len(routes)}")
    calls = api_ts_calls() + direct_fetches()
    print(f"Frontend chaqiruvlari: {len(calls)}")
    for method, path, name in calls:
        full = "/api" + path if not path.startswith("/api") else path
        ok = any(m == method and r.match(full) for m, r in regs)
        if not ok and path.endswith(".png") and "/tiles/" in path:
            ok = any(r.match(full) for m, r in regs)
        print(f"  {'OK ' if ok else 'YOQ'} {method:6} {full:55} ({name})")
        fail |= not ok

    bad = []
    for f in SRC.rglob("*.ts*"):
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if re.search(r"onClick=\{\(\) => \{\s*\}\}|onClick=\{\(\) => (undefined|null)\}", line):
                bad.append(f"bo'sh handler {f.relative_to(SRC)}:{i}")
            if re.search(r"TODO|FIXME|coming soon|tez orada|not implemented", line, re.I):
                bad.append(f"TODO/coming soon {f.relative_to(SRC)}:{i}: {line.strip()[:100]}")
            if re.search(r"\bS2[ABC]_\d{2}[A-Z]{3}_\d{8}|\bL[CO]0[89]_", line):
                bad.append(f"qattiq yozilgan sahna id {f.relative_to(SRC)}:{i}")
    print(f"Bo'sh handler / TODO / qattiq sahna: {len(bad)}")
    for b in bad:
        print("  " + b)
    fail |= bool(bad)

    # NEXT_PUBLIC_API_URL: kod yo'llarni API_BASE ga to'g'ridan-to'g'ri qo'shadi ("/health"), shuning uchun
    # qiymat "/api" bilan tugashi shart. .env.example va docker-compose qiymatlarini tekshiramiz.
    root = SRC.parent.parent
    store = (SRC / "lib/store.ts").read_text()
    m = re.search(r'API_BASE = process\.env\.NEXT_PUBLIC_API_URL \?\? "([^"]+)"', store)
    print(f"API_BASE standart qiymati: {m.group(1) if m else '?'}")
    for cfg in (root / ".env.example", root / "docker-compose.yml"):
        if not cfg.exists():
            continue
        for i, line in enumerate(cfg.read_text().splitlines(), 1):
            for v in re.findall(r"NEXT_PUBLIC_API_URL(?:=|:-)\s*(http[^\s}'\"]+)", line):
                if v.startswith("http") and not v.rstrip("/").endswith("/api"):
                    print(f"  KONFIG XATO {cfg.name}:{i}: NEXT_PUBLIC_API_URL={v} — '/api' yo'q, frontend {v}/health ga "
                          f"murojaat qiladi (backend marshrutlari /api ostida)")
                    fail = True

    en = english_candidates()
    print(f"Inglizcha matn nomzodlari (qo'lda ko'rib chiqish): {len(en)}")
    for e in en:
        print("  " + e)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
