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

echo "== redeploy-site: профиль=$MC_PROFILE catalog=${MC_CATALOG:-main} =="
echo "   MC_DATA=$MC_DATA"
echo "   MC_EXPORTS_DIR=$MC_EXPORTS_DIR"
echo "   VERCEL_PROJECT=$VERCEL_PROJECT"

mkdir -p "$MC_DATA/discovery" "$MC_DATA/research" "$MC_DATA/rejected-runs" "$MC_EXPORTS_DIR"

# 1. Пересобираем site-live из существующего датасета (заголовки, тема, шрифты, i18n).
echo "[1] пересборка site-live ..."
"$PY" -u "$MC_ROOT/scripts/build-full-cards.py" || { echo "ERROR: build-full-cards.py упал"; exit 1; }

# 2. Деплой на Vercel.
SITE="$MC_EXPORTS_DIR/site-live"
printf '{"cleanUrls":true,"trailingSlash":true,"redirects":[{"source":"/","destination":"/ru/","permanent":false}]}\n' > "$SITE/vercel.json"
if [ -n "${VERCEL_TOKEN:-}" ]; then
  echo "[2] деплой на Vercel ($VERCEL_PROJECT) ..."
  npx --yes vercel --cwd "$SITE" --prod --yes --project "$VERCEL_PROJECT" --create-if-missing --token "$VERCEL_TOKEN" || {
    echo "ERROR: vercel deploy упал"
    exit 1
  }
else
  echo "[2] SKIP: нет VERCEL_TOKEN — site-live пересобран, но не деплойд"
fi

echo "REDEPLOY_OK: site-live пересобран и деплой завершён"
