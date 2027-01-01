#!/usr/bin/env bash
set -euo pipefail
[ -f "${MC_DEPLOY_LOCK:-/home/ubuntu/mega_catalog/.deploy_lock}" ] && exit 0

# Multi-catalog: пути и профиль — из env с дефолтами, защищающими текущий каталог.
MC_ROOT="${MC_ROOT:-/opt/megacatalog}"
export MC_ROOT

REPO="${MC_REPO_GIT:-/opt/creator-directory-git}"
REQ="$REPO/MegaCatalog-v2/deploy/batch-request.json"
REQ_MC="$MC_ROOT/deploy/batch-request.json"

[ -d "$REPO/.git" ] || exit 0
sudo -u ubuntu git -C "$REPO" fetch --quiet origin main
sudo -u ubuntu git -C "$REPO" reset --quiet --hard origin/main
rsync -a --exclude ".venv/" --exclude "node/" --exclude "node_modules/" --exclude "__pycache__/" --exclude "*.pyc" --exclude "*.bak" --exclude ".env" --exclude "*.env" --exclude "data/" "$REPO/MegaCatalog-v2/" "$MC_ROOT/"
# Права исполнения .sh не сбрасываем при синхронизации с Git.
chmod +x "$MC_ROOT"/scripts/*.sh
# scheduler.py ниже может dispatch'нуть слоты и перезаписать заявку в $REQ_MC
# (MC_ROOT). Поэтому заявку читаем из $REQ_MC — после scheduler.
[ -f "$REQ_MC" ] || [ -f "$REQ" ] || exit 0

# Планировщик: при наступлении слота deploy/schedule.json пишет новую
# batch-request.json (редкий ритм, 2-4 слота/день, разнесены от 04:09 UTC).
# Идемпотентно: слоты не отправляются повторно, не перекрывают вручную
# поставленную заявку, которая ещё не прошла.
# Запускаем ДО разбора полей — scheduler может dispatch'нуть заявку в $REQ_MC.
if [ -f "$MC_ROOT/scripts/scheduler.py" ]; then
  mkdir -p "$MC_ROOT/data"
  _sched_start=$(date -u +%FT%TZ)
  echo "SCHEDULER_START: script=scheduler.py started=$_sched_start" | tee -a "$MC_ROOT/data/scheduler.log"
  # Код берём у scheduler.py (PIPESTATUS[0]), а не у tee. Без || true: ненулевой код
  # явно логируется и останавливает запуск (заявка не разбирается при неизвестном состоянии
  # планировщика; следующий запуск по расписанию попробует снова). SCHEDULER_SKIP — штатный код 0.
  set +e
  nice -n 15 "$MC_ROOT/.venv/bin/python" -u "$MC_ROOT/scripts/scheduler.py" "$REQ_MC" 2>&1 | tee -a "$MC_ROOT/data/scheduler.log"
  _sched_rc=${PIPESTATUS[0]}
  set -e
  if [ "$_sched_rc" -ne 0 ]; then
    echo "SCHEDULER_FAILED: rc=$_sched_rc started=$_sched_start finished=$(date -u +%FT%TZ) (запуск остановлен)" | tee -a "$MC_ROOT/data/scheduler.log"
    exit "$_sched_rc"
  fi
  echo "SCHEDULER_DONE: rc=0 started=$_sched_start finished=$(date -u +%FT%TZ)" | tee -a "$MC_ROOT/data/scheduler.log"
fi
# scheduler писал в $REQ_MC; если он его не создал/не перезаписал — берём из REPO.
_REQ_FINAL="$REQ_MC"
[ -f "$REQ_MC" ] || _REQ_FINAL="$REQ"

# Разделение по '|' — темы содержат пробелы, поэтому read по пробелам склеивал
# TOPIC/PROFILE. Поля topic/profile/catalog/site_title не содержат '|'.
IFS='|' read -r REQ_ID COUNT TOPIC PROFILE CATALOG REDEPLOY SITE_TITLE EXTRA_FLAGS < <("$MC_ROOT/.venv/bin/python" -c "
import json, sys
d = json.loads(open(sys.argv[1], encoding=\"utf-8\").read())
rid = str(d.get(\"id\") or \"\").strip()
cnt = max(1, min(8, int(d.get(\"count\") or 1)))
top = str(d.get(\"topic\") or \"AI video editing, subtitles, dubbing and shorts generators\").strip()
prof = str(d.get(\"profile\") or \"saas\").strip() or \"saas\"
cat = str(d.get(\"catalog\") or \"\").strip()
# \"redeploy\": true => только пересоборка site-live из существующего
# auto-approved-dataset.json + деплой на Vercel (redeploy-site.sh), без
# полноценного прогона конвейера (no Gemini, no regeneration карточек).
rd = str(d.get(\"redeploy\") or \"\").strip().lower() in (\"1\", \"true\", \"yes\", \"on\")
# \"refresh_editorial\": true => пересоздавать editorial.json для уже
# кэшированных карточек по новым промптам (без полной перегенерации
# фактов). Пробрасывается как --refresh-editorial в run-batch.sh.
re = str(d.get(\"refresh_editorial\") or \"\").strip().lower() in (\"1\", \"true\", \"yes\", \"on\")
flags = \"--refresh-editorial\" if re else \"\"
st_raw = d.get(\"site_title\")
st = (json.dumps(st_raw, ensure_ascii=False) if isinstance(st_raw, (dict, list))
      else str(st_raw or \"\").strip())
print(f\"{rid}|{cnt}|{top}|{prof}|{cat}|{'1' if rd else '0'}|{st}|{flags}\")
" "$_REQ_FINAL")

# site_title из заявки → MC_SITE_TITLE (высший приоритет заголовка). Так
# заголовок живого сайта детерминирован и не «залипает» на старое
# $MC_DATA/site.json или дефолт шаблона.
if [ -n "$SITE_TITLE" ]; then
  export MC_SITE_TITLE="$SITE_TITLE"
else
  # Заяка (особенно от планировщика) не задаёт site_title: берём заголовок
  # из профиля storefront.title. Профиль синхронизируется из repo при каждом
  # запуске, поэтому каталог (kids → «MegaCatalog Kids…») и новые каталоги,
  # созданные через new-catalog.sh, всегда получают свой заголовок — не
  # «залипают» на дефолт шаблона или $MC_DATA/site.json.
  _TITLE_JSON=$( "$MC_ROOT/.venv/bin/python" - "$MC_ROOT" "$PROFILE" <<'PYEOF' || true
import json, os, sys
root, prof = sys.argv[1], sys.argv[2]
try:
    p = os.path.join(root, "profiles", prof + ".json")
    d = json.load(open(p, encoding="utf-8-sig"))
    title = (d.get("storefront") or {}).get("title")
    if isinstance(title, dict):
        out = {k: str(v).strip() for k, v in title.items() if str(v).strip()}
        if out:
            print(json.dumps(out, ensure_ascii=False))
except Exception:
    pass
PYEOF
  )
  [ -n "$_TITLE_JSON" ] && export MC_SITE_TITLE="$_TITLE_JSON"
fi

# Выбор путей: если заявка задаёт catalog (отдельный каталог), пути каталога
# принудительно изолируются от env (crontab/megacatalog.env могут переопределить
# MC_DATA), иначе второй каталог попал бы в данные первого.
if [ -n "${CATALOG:-}" ]; then
  export MC_CATALOG="$CATALOG"
  MC_DATA="${MC_CATALOG_DATA:-/var/lib/megacatalog-$CATALOG}"
  MC_EXPORTS_DIR="${MC_CATALOG_EXPORTS:-$MC_DATA/exports}"
else
  export MC_CATALOG=""
  MC_DATA="${MC_DATA:-/var/lib/megacatalog}"
  MC_EXPORTS_DIR="${MC_EXPORTS_DIR:-$MC_ROOT/data/exports}"
fi
export MC_DATA MC_EXPORTS_DIR

# A.3: Вычисляем VERCEL_PROJECT и SITE_ORIGIN для конкретного каталога, чтобы
# второй каталог никогда не наследовал домен основного megacatalog-ai.vercel.app.
# Приоритет: явная env -> https://<VERCEL_PROJECT>.vercel.app -> дефолт основного.
if [ -n "${VERCEL_PROJECT:-}" ]; then
  :
elif [ -n "${MC_CATALOG:-}" ]; then
  export VERCEL_PROJECT="megacatalog-$MC_CATALOG"
else
  export VERCEL_PROJECT="megacatalog-ai"
fi
if [ -n "${SITE_ORIGIN:-}" ]; then
  :
elif [ -n "${VERCEL_PROJECT:-}" ]; then
  export SITE_ORIGIN="https://${VERCEL_PROJECT}.vercel.app"
else
  export SITE_ORIGIN="https://megacatalog-ai.vercel.app"
fi
export SITE_ORIGIN

# Создаём полную структуру каталога до flock — lock-файл лежит в $MC_DATA,
# а run-draft-pipeline.mjs читает $MC_DATA/research (ENOENT при первом запуске
# нового каталога). Все рабочие подпапки создаются заранее.
mkdir -p "$MC_DATA" "$MC_DATA/discovery" "$MC_DATA/research" "$MC_DATA/rejected-runs" "$MC_EXPORTS_DIR"

DONE="$MC_DATA/.last-batch-request-id"

PREV=$(cat "$DONE" 2>/dev/null || true)
[ -n "$REQ_ID" ] && [ "$REQ_ID" != "$PREV" ] || exit 0

flock -n "$MC_DATA/megacatalog.lock" bash -c "
  echo \"$REQ_ID\" > \"$DONE\"
  # A.2: перехватываем реальный код завершения пакета (set +e), пускаем
  # отчёт, и только затем выходим с исходным BATCH_RC. Никакого безусловного
  # || true — код сбоя пакета не теряется.
  set +e
  if [ \"$REDEPLOY\" = \"1\" ]; then
    # Режим redeploy: пересоборка site-live из существующего датасета + деплой
    # на Vercel (redeploy-site.sh). Без прогона конвейера: карточки не
    # пересоздаются, заголовок/тема/шрифты пересбираются из текущего датасета.
    nice -n 15 ionice -c 3 env MC_ROOT=\"$MC_ROOT\" MC_DATA=\"$MC_DATA\" MC_EXPORTS_DIR=\"$MC_EXPORTS_DIR\" MC_CATALOG=\"$MC_CATALOG\" MC_PROFILE=\"$PROFILE\" \"$MC_ROOT/scripts/redeploy-site.sh\" 2>&1 | tee \"$MC_DATA/run-$REQ_ID.log\"
  else
    nice -n 15 ionice -c 3 env MC_PUBLISH_STATUS=0 MC_ROOT=\"$MC_ROOT\" MC_DATA=\"$MC_DATA\" MC_EXPORTS_DIR=\"$MC_EXPORTS_DIR\" MC_CATALOG=\"$MC_CATALOG\" MC_PROFILE=\"$PROFILE\" \"$MC_ROOT/scripts/run-batch.sh\" \"$TOPIC\" \"$COUNT\" \"$EXTRA_FLAGS\" 2>&1 | tee \"$MC_DATA/run-$REQ_ID.log\"
  fi
  BATCH_RC=\${PIPESTATUS[0]}
  set -e
  # A.1: три независимые команды — chmod, chown, publish-run-report.py.
  # Сбой одной из них не затирает BATCH_RC (отчёт всё равно публикуется).
  chmod -R a+rX \"$MC_DATA/research\" \"$MC_DATA/rejected-runs\" \"$MC_DATA/raw-http\" 2>/dev/null || true
  chown -R ubuntu:ubuntu \"$MC_DATA\" 2>/dev/null || true
  # A.3 + изоляция: передаем все переменные каталога, чтобы publish-run-report.py
  # не откатывался к дефолтам основного каталога (profile=saas, exports основного).
  # PR-4: публикация обязательна. Без || true: код publish-run-report.py (PIPESTATUS[0])
  # фиксируется в логе; при ошибке итог RUN_RESULT не ok и выход ненулевой.
  _pub_start=\$(date -u +%FT%TZ)
  echo \"PUBLISH_START: name=publish-run-report.py request_id=$REQ_ID catalog=${MC_CATALOG:-main} started=\$_pub_start\" | tee -a \"$MC_DATA/run-$REQ_ID.log\"
  set +e
  sudo --preserve-env=MC_SITE_TITLE,SITE_ORIGIN,VERCEL_PROJECT -u ubuntu env MC_ROOT=\"$MC_ROOT\" MC_DATA=\"$MC_DATA\" MC_EXPORTS_DIR=\"$MC_EXPORTS_DIR\" MC_CATALOG=\"$MC_CATALOG\" MC_PROFILE=\"$PROFILE\" \"$MC_ROOT/.venv/bin/python\" \"$MC_ROOT/scripts/publish-run-report.py\" \"$REQ_ID\" 2>&1 | tee -a \"$MC_DATA/run-$REQ_ID.log\"
  _pub_rc=\${PIPESTATUS[0]}
  _pub_end=\$(date -u +%FT%TZ)
  if [ \"\$_pub_rc\" -eq 0 ]; then
    echo \"PUBLISH_CONFIRMED: request_id=$REQ_ID rc=0 started=\$_pub_start finished=\$_pub_end\" | tee -a \"$MC_DATA/run-$REQ_ID.log\"
  else
    echo \"PUBLISH_FAILED: request_id=$REQ_ID rc=\$_pub_rc started=\$_pub_start finished=\$_pub_end\" | tee -a \"$MC_DATA/run-$REQ_ID.log\"
  fi
  if [ \"\$BATCH_RC\" -ne 0 ]; then
    echo \"RUN_RESULT: failed batch_rc=\$BATCH_RC publish_rc=\$_pub_rc request_id=$REQ_ID\" | tee -a \"$MC_DATA/run-$REQ_ID.log\"
    exit \"\$BATCH_RC\"
  fi
  if [ \"\$_pub_rc\" -ne 0 ]; then
    echo \"RUN_RESULT: failed publish_rc=\$_pub_rc request_id=$REQ_ID\" | tee -a \"$MC_DATA/run-$REQ_ID.log\"
    exit \"\$_pub_rc\"
  fi
  echo \"RUN_RESULT: ok request_id=$REQ_ID\" | tee -a \"$MC_DATA/run-$REQ_ID.log\"
  exit 0
"