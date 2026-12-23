#!/usr/bin/env bash
set -euo pipefail
[ -f /home/ubuntu/mega_catalog/.deploy_lock ] && exit 0

REPO=/opt/creator-directory-git
REQ="$REPO/MegaCatalog-v2/deploy/batch-request.json"
DONE=/var/lib/megacatalog/.last-batch-request-id

[ -d "$REPO/.git" ] || exit 0
sudo -u ubuntu git -C "$REPO" fetch --quiet origin main
sudo -u ubuntu git -C "$REPO" reset --quiet --hard origin/main
rsync -a --exclude ".venv/" --exclude "node/" --exclude "node_modules/" --exclude "__pycache__/" --exclude "*.pyc" --exclude "*.bak" --exclude ".env" --exclude "*.env" --exclude "data/" "$REPO/MegaCatalog-v2/" /opt/megacatalog/
chmod +x /opt/megacatalog/scripts/*.sh
[ -f "$REQ" ] || exit 0

read -r REQ_ID COUNT TOPIC < <(/opt/megacatalog/.venv/bin/python -c "
import json, sys
d = json.loads(open(sys.argv[1], encoding=\"utf-8\").read())
rid = str(d.get(\"id\") or \"\").strip()
cnt = max(1, min(5, int(d.get(\"count\") or 1)))
top = str(d.get(\"topic\") or \"AI video editing, subtitles, dubbing and shorts generators\").strip()
print(f\"{rid}\t{cnt}\t{top}\")
" "$REQ")

PREV=$(cat "$DONE" 2>/dev/null || true)
[ -n "$REQ_ID" ] && [ "$REQ_ID" != "$PREV" ] || exit 0

flock -n /var/lib/megacatalog/megacatalog.lock bash -c "
  echo \"$REQ_ID\" > \"$DONE\"
  nice -n 15 ionice -c 3 /opt/megacatalog/scripts/run-batch.sh \"$TOPIC\" \"$COUNT\" || true
  sudo -u ubuntu /opt/megacatalog/.venv/bin/python /opt/megacatalog/scripts/publish-run-report.py \"$REQ_ID\"
"
