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

# B.1: обработчик прав при выходе. Гарантированно не меняет код завершения
# скрипта (сохраняет исходный rc): убирает корень root:root, оставшийся после
# запусков от root (cron), чтобы megacatalog.service (User=ubuntu) не падала на
# PermissionError в prepare_clean_start(). Защищает основный каталог и все будущие.
trap 'rc=$?; chown -R ubuntu:ubuntu "${MC_DATA:-/var/lib/megacatalog}" 2>/dev/null || true; exit "$rc"' EXIT

# Vercel-проект зависит от каталога: для основного — megacatalog-ai,
# для параллельного — megacatalog-<catalog> (или явное VERCEL_PROJECT).
if [ -n "$MC_CATALOG" ]; then
  export VERCEL_PROJECT="${VERCEL_PROJECT:-megacatalog-$MC_CATALOG}"
else
  export VERCEL_PROJECT="${VERCEL_PROJECT:-megacatalog-ai}"
fi
# B.5: SITE_ORIGIN в строгом порядке: env -> https://<VERCEL_PROJECT>.vercel.app
# -> https://megacatalog-ai.vercel.app (без завершающего /). Так второй каталог
# никогда не наследует домен основного megacatalog-ai.vercel.app.
if [ -n "${SITE_ORIGIN:-}" ]; then
  export SITE_ORIGIN
elif [ -n "${VERCEL_PROJECT:-}" ]; then
  export SITE_ORIGIN="https://${VERCEL_PROJECT}.vercel.app"
else
  export SITE_ORIGIN="https://megacatalog-ai.vercel.app"
fi

export PATH="$MC_ROOT/node/bin:$PATH"
export NODE_OPTIONS="--experimental-strip-types"
export MC_PYTHON="$MC_ROOT/.venv/bin/python"
export PYTHONPATH="$MC_ROOT"
_MC_DATA="$MC_DATA"
_MC_EXPORTS_DIR="$MC_EXPORTS_DIR"
# FIX-1: сохраняем явно переданный вызывающей стороной SITE_ORIGIN до
# загрузки /etc/megacatalog.env: глобальная строка
# SITE_ORIGIN=https://megacatalog-ai.vercel.app в этом файле перетирает
# домен дочернего каталога.
_CALLER_SITE_ORIGIN="${SITE_ORIGIN:-}"
if [ -f /etc/megacatalog.env ]; then set -a; source /etc/megacatalog.env; set +a; fi
# Защита путей параллельного каталога: после загрузки secrets-файла
# восстанавливаем MC_DATA/MC_EXPORTS_DIR по catalog, чтобы env-файл
# не переопределил их на путь основного каталога.
if [ -n "$MC_CATALOG" ]; then
  export MC_DATA="${MC_CATALOG_DATA:-/var/lib/megacatalog-$MC_CATALOG}"
  export MC_EXPORTS_DIR="${MC_CATALOG_EXPORTS:-$MC_DATA/exports}"
fi
# === FIX-1-START: восстановление SITE_ORIGIN после /etc/megacatalog.env (tests/test_fix_site_origin_deploy.py) ===
# Приоритет: 1) явно переданное вызывающей стороной значение; 2) домен
# текущего каталога https://${VERCEL_PROJECT}.vercel.app, если задан
# MC_CATALOG или VERCEL_PROJECT отличен от megacatalog-ai (иначе унаследованный
# из env-файла домен основного каталога перетирал домен дочернего); 3) для
# основного каталога (MC_CATALOG="" и VERCEL_PROJECT=megacatalog-ai) —
# https://megacatalog-ai.vercel.app.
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
# [0.1.20] Проверка конфигурации волн до старта: MC_TARGET_APPROVED, MC_MAX_WAVES,
# MC_MAX_CANDIDATES — положительные целые; иначе выход с кодом 2 без запуска конвейера.
"$PY" -u -m scripts.batch_waves validate --target "$COUNT" || exit $?
"$PY" -u "$MC_ROOT/scripts/pipeline_guards.py" clean
export MC_TOPIC="$TOPIC"
export MC_DRAFT_FLAGS="$EXTRA_FLAGS"
# Волны: добор -> process-one только для новых slug -> run-draft только для них ->
# учёт отчётов -> архив окончательных REJECT. При критической ошибке — ненулевой код
# (set -e завершит скрипт до выкладки). При штатной остановке экспорт, сборка и
# suggest_tabs выполняются внутри оркестратора ровно один раз.
"$PY" -u -m scripts.batch_waves run --target "$COUNT"
SITE="$MC_EXPORTS_DIR/site-live"
printf '{"cleanUrls":true,"trailingSlash":true,"redirects":[{"source":"/","destination":"/ru/","permanent":false}]}\n' > "$SITE/vercel.json"

# --- B.3–B.7: статус деплоя в $MC_DATA/.last-deploy-status.json (ровно 5 полей).
# Деплой только когда токена есть; отсутствие токена — skipped_no_token (НЕ молчок).
_status_file="$MC_DATA/.last-deploy-status.json"
_write_status() {
  # $1 = vercel_deploy_status, $2 = deployment_id, $3 = deployment_url,
  # $4 = production_verified (true/false), $5 = deployment_error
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

# B.4: skipped_unchanged допускается ТОЛЬКО если датасет не изменился
# (SHA-256 auto-approved-dataset.json == .last-deployed-dataset.sha256) и
# предыдущий статус = deployed + production_verified=true.
_ds="$MC_EXPORTS_DIR/auto-approved-dataset.json"
_ds_sha=""
if [ -f "$_ds" ]; then
  _ds_sha="$("$MC_PYTHON" - "$_ds" <<'PYEOF'
import hashlib, sys
print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())
PYEOF
)"
fi
_prev_status=""
_prev_verified="false"
_prev_sha=""
if [ -f "$_status_file" ]; then
  _prev_status="$("$MC_PYTHON" - "$_status_file" <<'PYEOF'
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    print(d.get("vercel_deploy_status") or "")
except Exception:
    pass
PYEOF
)"
  _prev_verified="$("$MC_PYTHON" - "$_status_file" <<'PYEOF'
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    print("true" if d.get("production_verified") else "false")
except Exception:
    print("false")
PYEOF
)"
fi
if [ -f "$MC_DATA/.last-deployed-dataset.sha256" ]; then
  _prev_sha="$(cat "$MC_DATA/.last-deployed-dataset.sha256" 2>/dev/null || true)"
fi

if [ -z "${VERCEL_TOKEN:-}" ]; then
  # B.2: отсутствие токена — явный skipped_no_token, не молчаливый пропуск.
  _write_status "skipped_no_token" "" "" "false" "VERCEL_TOKEN not set"
  echo "DEPLOY_SKIPPED_NO_TOKEN: $SITE"
elif [ -n "$_ds_sha" ] && [ "$_ds_sha" = "$_prev_sha" ] && [ "$_prev_status" = "deployed" ] && [ "$_prev_verified" = "true" ]; then
  # B.4: датасет не изменился, предыдущий деплой подтверждён — пропускаем.
  _write_status "skipped_unchanged" "" "" "true" ""
  echo "DEPLOY_SKIPPED_UNCHANGED: dataset unchanged"
else
  # B.2: реальный деплой. Ошибки Vercel CLI не маскируем || true.
  # Ненулевой код CLI не должен обрывать скрипт под set -e до записи статуса failed:
  # присваивание выполняется в условии if, код берётся из else.
  if _deploy_out="$("$MC_PYTHON" - "$SITE" "$VERCEL_PROJECT" "$VERCEL_TOKEN" <<'PYEOF'
import subprocess, sys
site, project, token = sys.argv[1:4]
cmd = ["npx", "--yes", "vercel", "--cwd", site, "--prod", "--yes",
       "--project", project, "--create-if-missing", "--token", token]
p = subprocess.run(cmd, capture_output=True, text=True)
sys.stdout.write((p.stdout or "") + (p.stderr or ""))
sys.exit(p.returncode)
PYEOF
)"; then
    _deploy_rc=0
  else
    _deploy_rc=$?
  fi
  if [ $_deploy_rc -ne 0 ]; then
    _write_status "failed" "" "" "false" "vercel deploy failed (rc=$_deploy_rc)"
    echo "DEPLOY_FAILED: rc=$_deploy_rc"
    exit $_deploy_rc
  fi
  # FIX-2: парсим deployment_id (строка Inspect) и deployment_url (строка
  # Production) из сохранённого вывода vercel --prod без ANSI escape-кодов.
  # Отсутствующая строка → пусто (в status.json → null).
  _dep_info="$(printf '%s\n' "$_deploy_out" | "$MC_PYTHON" "$MC_ROOT/scripts/parse_deploy_output.py")"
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
    echo "DEPLOY_VERIFY_FAILED: ${SITE_ORIGIN}/ru/"
    exit 1
  fi
  # B.3: успешный деплой + проверка → deployed, production_verified=true.
  # FIX-2: передаём распарсенные deployment_id / deployment_url.
  _write_status "deployed" "$_dep_id" "$_dep_url" "true" ""
  # B.7: обновляем SHA-256 датасета ТОЛЬКО после подтверждённого деплоя.
  [ -n "$_ds_sha" ] && printf '%s' "$_ds_sha" > "$MC_DATA/.last-deployed-dataset.sha256"
  echo "DEPLOY_OK: $SITE_ORIGIN verified"
fi

# ТЗ4 / P1-C: опциональная публикация снимка статуса.
# Только при точном MC_PUBLISH_STATUS=1 (строка, не логическая истинность), один вызов, после штатного
# завершения партии (при ошибке выше set -e уже завершил скрипт). Не вызывается из trap.
# Результаты раздельно:
#   BATCH_RESULT — партия (здесь уже успешна; статусы кандидатов записаны до публикации);
#   SNAPSHOT     — формирование снимка: publish-run-report.py завершился не 0 и не 6 → exit 5;
#   PUBLISH      — commit/push снимка: publish-run-report.py вернул 6 → exit 4.
# Повторов нет. run-requested-batch.sh публикует сам и передаёт сюда MC_PUBLISH_STATUS=0.
echo "BATCH_RESULT: ok"
if [ "${MC_PUBLISH_STATUS:-}" = "1" ]; then
  _pub_req="${MC_RUN_ID:-manual}"
  _pub_rc=0
  sudo --preserve-env=MC_SITE_TITLE,SITE_ORIGIN,VERCEL_PROJECT -u ubuntu env MC_ROOT="$MC_ROOT" MC_DATA="$MC_DATA" MC_EXPORTS_DIR="$MC_EXPORTS_DIR" MC_CATALOG="$MC_CATALOG" MC_PROFILE="$MC_PROFILE" "$MC_ROOT/.venv/bin/python" "$MC_ROOT/scripts/publish-run-report.py" "$_pub_req" || _pub_rc=$?
  case "$_pub_rc" in
    0) echo "SNAPSHOT: ok" ; echo "PUBLISH_STATUS_OK: $_pub_req" ;;
    6) echo "SNAPSHOT: ok"; echo "PUBLISH_STATUS_FAILED: rc=6 (статусы партии не изменены)"; exit 4 ;;
    *) echo "SNAPSHOT_FAILED: rc=$_pub_rc (статусы партии не изменены)"; exit 5 ;;
  esac
fi
