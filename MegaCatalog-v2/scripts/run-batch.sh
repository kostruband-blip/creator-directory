#!/usr/bin/env bash
set -euo pipefail
# Multi-catalog: все пути и профиль — из env с дефолтами, защищающими текущий
# каталог. Второй каталог задаёт MC_DATA/MC_EXPORTS_DIR/MC_PROFILE и не
# перезаписывает датасет и site-live первого.
export MC_ROOT="${MC_ROOT:-/opt/megacatalog}"
export MC_DATA="${MC_DATA:-/var/lib/megacatalog}"
export MC_EXPORTS_DIR="${MC_EXPORTS_DIR:-$MC_ROOT/data/exports}"
export MC_PROFILE="${MC_PROFILE:-saas}"
export MC_CATALOG="${MC_CATALOG:-}"
# Vercel-проект зависит от каталога: для основного — megacatalog-ai,
# для параллельного — megacatalog-<catalog> (или явное VERCEL_PROJECT).
if [ -n "$MC_CATALOG" ]; then
  export VERCEL_PROJECT="${VERCEL_PROJECT:-megacatalog-$MC_CATALOG}"
else
  export VERCEL_PROJECT="${VERCEL_PROJECT:-megacatalog-ai}"
fi
export PATH="$MC_ROOT/node/bin:$PATH"
export NODE_OPTIONS="--experimental-strip-types"
export MC_PYTHON="$MC_ROOT/.venv/bin/python"
export PYTHONPATH="$MC_ROOT"
_MC_DATA="$MC_DATA"
_MC_EXPORTS_DIR="$MC_EXPORTS_DIR"
if [ -f /etc/megacatalog.env ]; then set -a; source /etc/megacatalog.env; set +a; fi
# Защита путей параллельного каталога: после загрузки secrets-файла
# восстанавливаем MC_DATA/MC_EXPORTS_DIR по catalog, чтобы env-файл
# не переопределил их на путь основного каталога.
if [ -n "$MC_CATALOG" ]; then
  export MC_DATA="${MC_CATALOG_DATA:-/var/lib/megacatalog-$MC_CATALOG}"
  export MC_EXPORTS_DIR="${MC_CATALOG_EXPORTS:-$MC_DATA/exports}"
fi
cd "$MC_ROOT"
PY="$MC_PYTHON"
# Гарантируем структуру каталога до конвейера: run-draft-pipeline.mjs читает
# $MC_DATA/research, pipeline_guards/enqueue — discovery и rejected-runs.
mkdir -p "$MC_DATA/discovery" "$MC_DATA/research" "$MC_DATA/rejected-runs" "$MC_EXPORTS_DIR"
TOPIC="${1:-AI video editing, subtitles, dubbing and shorts generators}"
COUNT="${2:-5}"
# Дополнительные флаги конвейера (например, --refresh-editorial — пересоздавать
# editorial.json для уже кэшированных карточек). Пробрасываются в
# run-draft-pipeline.mjs.
EXTRA_FLAGS="${3:-}"
"$PY" -u "$MC_ROOT/scripts/pipeline_guards.py" clean
MC_TOPIC="$TOPIC" MC_COUNT="$COUNT" "$PY" -u "$MC_ROOT/scripts/enqueue_batch.py"
NEW_SLUGS=$("$PY" -c 'import json, os, pathlib; d=json.loads((pathlib.Path(os.environ["MC_DATA"])/"discovery"/"queue.json").read_text(encoding="utf-8")); xs=d if isinstance(d,list) else (d.get("items") or d.get("queue") or d.get("candidates") or []); print(" ".join(str(x.get("slug","")).strip() for x in xs if x.get("status")=="queued" and x.get("slug")))')
for _ in $(seq 1 "$COUNT"); do
  nice -n 15 ionice -c 3 "$PY" -u -m research.gemini_pipeline process-one || true
done
if [ -n "${NEW_SLUGS:-}" ]; then
  nice -n 15 "$PY" -u -m research.use_case_agent $NEW_SLUGS || true
fi
node "$MC_ROOT/scripts/run-draft-pipeline.mjs" ${EXTRA_FLAGS:-}
node "$MC_ROOT/scripts/export-approved-dataset.mjs"
# Предложения новых вкладок витрины: запуск только при >= 8 новых одобренных
# карточек (черновик, без переименования существующих вкладок).
nice -n 15 "$PY" -u "$MC_ROOT/scripts/suggest_tabs.py" || true
"$PY" -u "$MC_ROOT/scripts/build-full-cards.py"
"$PY" -u "$MC_ROOT/scripts/pipeline_guards.py" archive
SITE="$MC_EXPORTS_DIR/site-live"
printf '{"cleanUrls":true,"trailingSlash":true,"redirects":[{"source":"/","destination":"/ru/","permanent":false}]}\n' > "$SITE/vercel.json"
if [ -n "${VERCEL_TOKEN:-}" ]; then
  npx --yes vercel --cwd "$SITE" --prod --yes --project "${VERCEL_PROJECT:-megacatalog-ai}" --create-if-missing --token "$VERCEL_TOKEN"
fi
