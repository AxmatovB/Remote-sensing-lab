#!/usr/bin/env bash
# Frontend QA tekshiruvlari: tip tekshiruvi, lint, production build, `next start` bilan / va /learn HTML,
# so'ng statik audit (ui_audit.py: API yo'llari ↔ backend marshrutlari, bo'sh tugmalar, konfiguratsiya).
#   RSLAB_E2E_URL=http://localhost:8899 bash frontend/tests/run_frontend_checks.sh
# Brauzer kerak emas (haqiqiy renderlash bu yerda tekshirilmaydi).
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${QA_NEXT_PORT:-3899}"
: "${RSLAB_E2E_URL:?RSLAB_E2E_URL kerak, masalan http://localhost:8899}"
export NEXT_TELEMETRY_DISABLED=1
export NEXT_PUBLIC_API_URL="${NEXT_PUBLIC_API_URL:-$RSLAB_E2E_URL/api}"

echo "== tsc --noEmit";  npx tsc --noEmit
echo "== eslint";        npm run lint --silent
echo "== next build";    npm run build --silent

echo "== next start :$PORT"
npx next start -p "$PORT" >/tmp/rslab_qa_next_check.log 2>&1 &
PID=$!
trap 'kill $PID 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do curl -sf "http://localhost:$PORT/" >/dev/null && break; sleep 1; done
for p in / /learn; do
  code=$(curl -s -o /tmp/rslab_qa_page.html -w "%{http_code}" "http://localhost:$PORT$p")
  echo "GET $p -> $code ($(wc -c </tmp/rslab_qa_page.html) bayt)"
  [ "$code" = "200" ] || { echo "XATO: $p"; exit 1; }
done
grep -q "Remote Sensing Lab" /tmp/rslab_qa_page.html

echo "== statik audit"
python3 tests/ui_audit.py
