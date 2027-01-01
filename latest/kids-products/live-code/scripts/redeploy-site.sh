#!/usr/bin/env bash
# redeploy-site.sh — быстрая пересборка сайта из существующего датасета + деплой на Vercel.
#
# Для чего: живой сайт (Vercel) пересобирается только при прогоне конвейера
# run-batch.sh. Merge в main (pull_mega.sh) обновляет код, но НЕ пересобирает сайт.
# Этот скрипт позволяет пересобрать site-live из уже готового
# auto-approved-dataset.json и передеплойить на Vercel — без полноценного прогона.
#
# Пример (kids-каталог):
#   MC_ROOT=/opt/megacatalog \
#   MC_DATA=/var/lib/megacatalog-kids-products \
#   MC_EXPORTS_DIR=/var/lib/megacatalog-kids-products/exports \
#   MC_PROFILE=kids-products MC_CATALOG=kids-products \
#   bash scripts/redeploy-site.sh
set -euo pipefail

MC_ROOT="${MC_ROOT:-/opt/megacatalog}"
export MC_ROOT
export MC_DATA="${MC_DATA:-/var/lib/megacatalog}"
export MC_EXPORTS_DIR="${MC_EXPORTS_DIR:-$MC_ROOT/data/exports}"
export MC_PROFILE="${MC_PROFILE:-saas}"
export MC_CATALOG="${MC_CATALOG:-}"
if [ -n "$MC_CATALOG" ]; then
  export MC_DATA="${MC_CATALOG_DATA:-/var/lib/megacatalog-$MC_CATALOG}"
  export MC_EXPORTS_DIR="${MC_CATALOG_EXPORTS:-$MC_DATA/exports}"
fi
export MC_PYTHON="${MC_PYTHON:-$MC_ROOT/.venv/bin/python}"
export PYTHONPATH="$MC_ROOT"
export PATH="$MC_ROOT/node/bin:$PATH"

cd "$MC_ROOT"
PY="$MC_PYTHON"

# FIX-1: сохраняем явно переданный вызывающей стороной SITE_ORIGIN до
# загрузки /etc/megacatalog.env (глобальная строка SITE_ORIGIN в этом файле
# перетирает домен дочернего каталога).
_CALLER_SITE_ORIGIN="${SITE_ORIGIN:-}"
if [ -f /etc/megacatalog.env ]; then set -a; source /etc/megacatalog.env; set +a; fi
if [ -n "$MC_CATALOG" ]; then
  export MC_DATA="${MC_CATALOG_DATA:-/var/lib/megacatalog-$MC_CATALOG}"
  export MC_EXPORTS_DIR="${MC_CATALOG_EXPORTS:-$MC_DATA/exports}"
fi

DS="$MC_EXPORTS_DIR/auto-approved-dataset.json"
if [ ! -f "$DS" ]; then
  echo "ERROR: нет датасета для пересборки: $DS"
  echo "Сначала запустите конвейер (run-batch.sh), чтобы получить auto-approved-dataset.json."
  exit 1
fi

if [ -n "$MC_CATALOG" ]; then
  export VERCEL_PROJECT="${VERCEL_PROJECT:-megacatalog-$MC_CATALOG}"
else
  export VERCEL_PROJECT="${VERCEL_PROJECT:-megacatalog-ai}"
fi

# B.1: обработчик прав при выходе — гарантированно убирает корень root:root,
# не меняя код завершения скрипта (сохраняет исходный rc).
trap 'rc=$?; chown -R ubuntu:ubuntu "${MC_DATA:-/var/lib/megacatalog}" 2>/dev/null || true; exit "$rc"' EXIT

# B.5 + FIX-1: SITE_ORIGIN не принимает унаследованный из /etc/megacatalog.env
# домен основного каталога. Приоритет: 1) явно переданное вызывающей стороной
# значение; 2) https://${VERCEL_PROJECT}.vercel.app, если задан MC_CATALOG или
# VERCEL_PROJECT отличен от megacatalog-ai; 3) для основного каталога —
# https://megacatalog-ai.vercel.app.
# === FIX-1-START: восстановление SITE_ORIGIN после /etc/megacatalog.env (tests/test_fix_site_origin_deploy.py) ===
if [ -n "$_CALLER_SITE_ORIGIN" ]; then
  SITE_ORIGIN="$_CALLER_SITE_ORIGIN"
elif [ -n "$MC_CATALOG" ] || { [ -n "${VERCEL_PROJECT:-}" ] && [ "${VERCEL_PROJECT:-}" != "megacatalog-ai" ]; }; then
  SITE_ORIGIN="https://${VERCEL_PROJECT}.vercel.app"
else
  SITE_ORIGIN="https://megacatalog-ai.vercel.app"
fi
export SITE_ORIGIN
unset _CALLER_SITE_ORIGIN
# === FIX-1-END ===

echo "== redeploy-site: профиль=$MC_PROFILE catalog=${MC_CATALOG:-main} =="
echo "   MC_DATA=$MC_DATA"
echo "   MC_EXPORTS_DIR=$MC_EXPORTS_DIR"
echo "   VERCEL_PROJECT=$VERCEL_PROJECT"

mkdir -p "$MC_DATA/discovery" "$MC_DATA/research" "$MC_DATA/rejected-runs" "$MC_EXPORTS_DIR"

# 1. Пересобираем site-live из существующего датасета (заголовки, тема, шрифты, i18n).
echo "[1] пересборка site-live ..."
"$PY" -u "$MC_ROOT/scripts/build-full-cards.py" || { echo "ERROR: build-full-cards.py упал"; exit 1; }

# 2. Деплой на Vercel + подтверждение.
SITE="$MC_EXPORTS_DIR/site-live"
printf '{"cleanUrls":true,"trailingSlash":true,"redirects":[{"source":"/","destination":"/ru/","permanent":false}]}\n' > "$SITE/vercel.json"

# --- B.3–B.7: статус деплоя в $MC_DATA/.last-deploy-status.json (ровно 5 полей).
_status_file="$MC_DATA/.last-deploy-status.json"
_write_status() {
  "$MC_PYTHON" - "$_status_file" "$1" "$2" "$3" "$4" "$5" <<'PYEOF'
import json, sys
path, status, dep_id, dep_url, verified, error = sys.argv[1:7]
payload = {
    "vercel_deploy_status": status,
    "deployment_id": dep_id if dep_id not in (None, "") else None,
    "deployment_url": dep_url if dep_url not in (None, "") else None,
    "production_verified": verified == "true",
    "deployment_error": error or None,
}
open(path, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
PYEOF
}

_ds="$MC_EXPORTS_DIR/auto-approved-dataset.json"
_ds_sha=""
if [ -f "$_ds" ]; then
  _ds_sha="$("$MC_PYTHON" - "$_ds" <<'PYEOF'
import hashlib, sys
print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())
PYEOF
)"
fi

if [ -z "${VERCEL_TOKEN:-}" ]; then
  # B.2: отсутствие токена — явный skipped_no_token, не молчаливый пропуск.
  _write_status "skipped_no_token" "" "" "false" "VERCEL_TOKEN not set"
  echo "[2] SKIP: нет VERCEL_TOKEN — site-live пересобран, но не деплойд (skipped_no_token)"
else
  # B.2: реальный деплой. Ошибки Vercel CLI не маскируем || true.
  # FIX-2: вывод сохраняем в лог (tee), чтобы парсить deployment_id/
  # deployment_url из строк Inspect/Production без ANSI escape-кодов.
  echo "[2] деплой на Vercel ($VERCEL_PROJECT) ..."
  _deploy_log="$MC_DATA/.vercel-deploy-$$.log"
  # Код CLI берётся из условия if (не через || с PIPESTATUS); set -e не обрывает скрипт до статуса.
  if npx --yes vercel --cwd "$SITE" --prod --yes --project "$VERCEL_PROJECT" --create-if-missing --token "$VERCEL_TOKEN" 2>&1 | tee "$_deploy_log"; then
    _deploy_rc=0
  else
    _deploy_rc=$?
  fi
  if [ "$_deploy_rc" -ne 0 ]; then
    _write_status "failed" "" "" "false" "vercel deploy failed (rc=$_deploy_rc)"
    echo "ERROR: vercel deploy упал"
    exit 1
  fi
  _dep_info="$("$MC_PYTHON" "$MC_ROOT/scripts/parse_deploy_output.py" < "$_deploy_log")"
  _dep_id="${_dep_info%%$'\t'*}"
  _dep_url="${_dep_info#*$'\t'}"
  # B.6: проверка живой страницы ${SITE_ORIGIN}/ru/: HTTP 200, нет NOT_FOUND в теле
  # и нет заголовка x-vercel-error.
  _verify_ok="$("$MC_PYTHON" - "$SITE_ORIGIN" <<'PYEOF'
import sys, urllib.request
origin = sys.argv[1].rstrip("/")
url = origin + "/ru/"
try:
    req = urllib.request.Request(url, headers={"User-Agent": "MegaCatalog-deploy-check/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = (r.read(512) or b"").decode("utf-8", errors="replace")
        not_found = "NOT_FOUND" in body
        # x-vercel-error — фактический заголовок ответа Vercel: любое непустое значение
        # (в т.ч. NOT_FOUND) означает ошибку на стороне платформы, даже при HTTP 200.
        vercel_error = (r.headers.get("x-vercel-error") or "").strip()
        if vercel_error:
            sys.stderr.write(f"x-vercel-error={vercel_error}\n")
        ok = r.status == 200 and not not_found and not vercel_error
        print("true" if ok else "false")
except Exception:
    print("false")
PYEOF
)"
  if [ "$_verify_ok" != "true" ]; then
    _write_status "failed" "" "" "false" "production verification failed at ${SITE_ORIGIN}/ru/"
    echo "ERROR: проверка production не прошла: ${SITE_ORIGIN}/ru/"
    exit 1
  fi
  # B.3: успешный деплой + проверка → deployed, production_verified=true.
  # FIX-2: передаём распарсенные deployment_id / deployment_url.
  _write_status "deployed" "$_dep_id" "$_dep_url" "true" ""
  # B.7: обновляем SHA-256 датасета ТОЛЬКО после подтверждённого деплоя.
  [ -n "$_ds_sha" ] && printf '%s' "$_ds_sha" > "$MC_DATA/.last-deployed-dataset.sha256"
  echo "[2] DEPLOY_OK: $SITE_ORIGIN verified"
fi

echo "REDEPLOY_OK: site-live пересобран и деплой завершён"
