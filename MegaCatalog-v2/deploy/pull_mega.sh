#!/usr/bin/env bash
# MegaCatalog pull-and-redeploy script (cron: every 2 minutes).
#
# Boundaries:
# - Runs from /home/ubuntu/mega_catalog (sparse checkout of MegaCatalog-v2).
# - Never pushes; the deploy key stays strictly read-only.
# - Does NOT touch /opt/megacatalog (live pipeline) or /home/ubuntu/shorts_bot.
# - If /home/ubuntu/mega_catalog/.deploy_lock exists -> exit 0 immediately.
# - Restarts mega-catalog.service ONLY when api_server/ or deploy/ files change.
set -uo pipefail

REPO_DIR="/home/ubuntu/mega_catalog"
LOG_FILE="${REPO_DIR}/deploy.log"
LOCK_FILE="${REPO_DIR}/.deploy_lock"
LOG_MAX_LINES=500

log() {
    # Append with timestamp; rotate to keep only the last LOG_MAX_LINES lines.
    local line
    line="$(date -u '+%Y-%m-%dT%H:%M:%SZ') $*"
    printf '%s\n' "$line" >> "$LOG_FILE"
    if [ -f "$LOG_FILE" ]; then
        local lines
        lines=$(wc -l < "$LOG_FILE")
        if [ "$lines" -gt "$LOG_MAX_LINES" ]; then
            tail -n "$LOG_MAX_LINES" "$LOG_FILE" > "${LOG_FILE}.tmp" && mv "${LOG_FILE}.tmp" "$LOG_FILE"
        fi
    fi
}

cd "$REPO_DIR" || { log "FATAL: repo dir not found: $REPO_DIR"; exit 1; }

# 1. Lock guard — never run two deploys concurrently.
if [ -f "$LOCK_FILE" ]; then
    exit 0
fi

# 2. Acquire lock for the duration of this run.
: > "$LOCK_FILE"
trap 'rm -f "$LOCK_FILE"' EXIT

log "=== pull start ==="

# 3. Record current HEAD before updating.
OLD_HEAD=$(git rev-parse HEAD 2>/dev/null || echo "")

# 4. Fetch and hard-reset to origin/main (sparse checkout already configured).
if ! git fetch --quiet origin main; then
    log "ERROR: git fetch failed"
    exit 1
fi
if ! git reset --hard --quiet origin/main; then
    log "ERROR: git reset --hard failed"
    exit 1
fi

NEW_HEAD=$(git rev-parse HEAD 2>/dev/null || echo "")
log "pulled: ${OLD_HEAD:-none} -> ${NEW_HEAD}"

# 5. Restart only if api_server/ or deploy/ files changed.
NEED_RESTART=0
if [ -n "$OLD_HEAD" ] && [ "$OLD_HEAD" != "$NEW_HEAD" ]; then
    if git diff --name-only "$OLD_HEAD" "$NEW_HEAD" 2>/dev/null | grep -Eq '^MegaCatalog-v2/(api_server|deploy)/'; then
        NEED_RESTART=1
        log "changed files detected in api_server/ or deploy/"
    fi
fi

if [ "$NEED_RESTART" -eq 1 ]; then
    if sudo systemctl restart mega-catalog; then
        log "mega-catalog restarted"
    else
        log "ERROR: systemctl restart mega-catalog failed"
    fi
else
    log "no api_server/deploy changes; no restart"
fi

log "=== pull done ==="
exit 0
