#!/usr/bin/env bash
set -euo pipefail
export MC_ROOT=/opt/megacatalog
export MC_DATA=/var/lib/megacatalog
export PYTHONPATH=/opt/megacatalog
if [ -f /etc/megacatalog.env ]; then set -a; source /etc/megacatalog.env; set +a; fi
cd "$MC_ROOT"
PY="$MC_ROOT/.venv/bin/python"
TOPIC="${1:-AI video editing, subtitles, dubbing and shorts generators}"
COUNT="${2:-5}"
"$PY" -u "$MC_ROOT/scripts/pipeline_guards.py" clean
MC_TOPIC="$TOPIC" MC_COUNT="$COUNT" "$PY" -u "$MC_ROOT/scripts/enqueue_batch.py"
for _ in $(seq 1 "$COUNT"); do
  nice -n 15 ionice -c 3 "$PY" -u -m research.gemini_pipeline process-one || true
done
nice -n 15 "$PY" -u -m research.use_case_agent || true
node "$MC_ROOT/scripts/run-draft-pipeline.mjs"
node "$MC_ROOT/scripts/export-approved-dataset.mjs"
"$PY" -u "$MC_ROOT/scripts/build-full-cards.py"
"$PY" -u "$MC_ROOT/scripts/pipeline_guards.py" archive
SITE="$MC_ROOT/data/exports/site-live"
printf '{"cleanUrls":true,"trailingSlash":true,"redirects":[{"source":"/","destination":"/ru/","permanent":false}]}\n' > "$SITE/vercel.json"
if [ -n "${VERCEL_TOKEN:-}" ]; then
  npx --yes vercel --cwd "$SITE" --prod --yes --name "${VERCEL_PROJECT:-mega-catalog-v2}" --token "$VERCEL_TOKEN"
fi
