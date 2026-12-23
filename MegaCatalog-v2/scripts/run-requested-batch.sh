#!/usr/bin/env bash
set -euo pipefail
[ -f /home/ubuntu/mega_catalog/.deploy_lock ] && exit 0

# Multi-catalog: пути и профиль — из env с дефолтами, защищающими текущий каталог.
MC_ROOT="${MC_ROOT:-/opt/megacatalog}"
MC_DATA="${MC_DATA:-/var/lib/megacatalog}"
MC_EXPORTS_DIR="${MC_EXPORTS_DIR:-$MC_ROOT/data/exports}"
export MC_ROOT MC_DATA MC_EXPORTS_DIR

REPO=/opt/creator-directory-git
REQ="$REPO/MegaCatalog-v2/deploy/batch-request.json"
DONE="$MC_DATA/.last-batch-request-id"

[ -d "$REPO/.git" ] || exit 0
sudo -u ubuntu git -C "$REPO" fetch --quiet origin main
sudo -u ubuntu git -C "$REPO" reset --quiet --hard origin/main
rsync -a --exclude ".venv/" --exclude "node/" --exclude "node_modules/" --exclude "__pycache__/" --exclude "*.pyc" --exclude "*.bak" --exclude ".env" --exclude "*.env" --exclude "data/" "$REPO/MegaCatalog-v2/" "$MC_ROOT/"
# Права исполнения .sh не сбрасываем при синхронизации с Git.
chmod +x "$MC_ROOT"/scripts/*.sh
[ -f "$REQ" ] || exit 0

# Разделение по '|' — темы содержат пробелы, поэтому read по пробелам склеивал
# TOPIC/PROFILE. Поле topic/profile не содержит '|'.
IFS='|' read -r REQ_ID COUNT TOPIC PROFILE < <("$MC_ROOT/.venv/bin/python" -c "
import json, sys
d = json.loads(open(sys.argv[1], encoding=\"utf-8\").read())
rid = str(d.get(\"id\") or \"\").strip()
cnt = max(1, min(5, int(d.get(\"count\") or 1)))
top = str(d.get(\"topic\") or \"AI video editing, subtitles, dubbing and shorts generators\").strip()
prof = str(d.get(\"profile\") or \"saas\").strip() or \"saas\"
print(f\"{rid}|{cnt}|{top}|{prof}\")
" "$REQ")

PREV=$(cat "$DONE" 2>/dev/null || true)
[ -n "$REQ_ID" ] && [ "$REQ_ID" != "$PREV" ] || exit 0

flock -n "$MC_DATA/megacatalog.lock" bash -c "
  echo \"$REQ_ID\" > \"$DONE\"
  nice -n 15 ionice -c 3 MC_PROFILE=\"$PROFILE\" \"$MC_ROOT/scripts/run-batch.sh\" \"$TOPIC\" \"$COUNT\" || true
  sudo -u ubuntu \"$MC_ROOT/.venv/bin/python\" \"$MC_ROOT/scripts/publish-run-report.py\" \"$REQ_ID\"
"
