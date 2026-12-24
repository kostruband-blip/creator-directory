#!/usr/bin/env bash
# new-catalog.sh — инициализация нового каталога MegaCatalog (третья тема и дальше).
#
# Делает дублирование каталога тривиальной, повторяемой процедурой в 2 минуты:
#   1) создаёт профиль    profiles/<catalog>.json  (по шаблону, с правильным profile_id
#                          и заголовком каталога storefront.title — переносится автоматически);
#   2) добавляет слоты    в deploy/schedule.json  (идемпотентно, не ломает существующие);
#   3) создаёт серверные папки MC_DATA и exports со структурой конвейера;
#   4) печатает cron-строку и systemd-юнит для отдельной API (по желанию).
#
# Всё идемпотентно: повторный вызов не ломает уже созданное. Код ядра не
# дублируется — параллельные каталоги используют один и тот же /opt/megacatalog.
#
# Пример:
#   bash scripts/new-catalog.sh --catalog music2 \
#       --base kids-products --label "Музыка и релизы" \
#       --title-ru "MegaCatalog Music — каталог музыки и релизов" \
#       --title-uk "MegaCatalog Music — каталог музыки і релизів" \
#       --title-en "MegaCatalog Music — Music & Releases Directory" \
#       --topic "music streaming, artists and releases" \
#       --slots 04:09,12:09,20:09 --count 3
set -euo pipefail

usage() {
    cat >&2 <<'USAGE'
new-catalog.sh — инициализация нового каталога MegaCatalog (третья тема и дальше).

Параметры:
  --catalog <id>        имя каталога (обязательно) — используется в пути данных,
                         Vercel-проекте и slot-id.
  --base <profile>      шаблон профиля: saas | kids-products | kids-stories | music
  --label "<text>"      человеческое название темы (профиль.label)
  --title-ru <text>     заголовок каталога (storefront.title.ru) — переносится
  --title-uk <text>     при дублировании; при опустошении — дефолт AI-инструментов
  --title-en <text>
  --topic "<text>"      тема discovery
  --slots HH:MM,HH:MM   слоты планировщика (по умолчанию 04:09,12:09,20:09)
  --count <n>           размер пачки карточек
  --root <dir>          MC_ROOT (по умолчанию /opt/megacatalog)
  --data-prefix <dir>   prefix путей данных (по умолчанию /var/lib)
USAGE
    exit 2
}

MC_ROOT="${MC_ROOT:-/opt/megacatalog}"
DATA_PREFIX="/var/lib"
CATALOG=""
BASE="saas"
LABEL=""
TOPIC=""
SLOTS="04:09,12:09,20:09"
COUNT="3"
TITLE_RU=""
TITLE_UK=""
TITLE_EN=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --catalog) CATALOG="${2:-}"; shift 2 ;;
        --base)    BASE="${2:-}"; shift 2 ;;
        --label)   LABEL="${2:-}"; shift 2 ;;
        --topic)   TOPIC="${2:-}"; shift 2 ;;
        --slots)   SLOTS="${2:-}"; shift 2 ;;
        --count)   COUNT="${2:-}"; shift 2 ;;
        --root)    MC_ROOT="${2:-}"; shift 2 ;;
        --data-prefix) DATA_PREFIX="${2:-}"; shift 2 ;;
        --title-ru) TITLE_RU="${2:-}"; shift 2 ;;
        --title-uk) TITLE_UK="${2:-}"; shift 2 ;;
        --title-en) TITLE_EN="${2:-}"; shift 2 ;;
        -h|--help) usage ;;
        *) echo "unknown arg: $1" >&2; usage ;;
    esac
done

if [[ -z "$CATALOG" ]]; then
    echo "ERROR: --catalog обязательно" >&2
    usage
fi
if [[ ! -d "$MC_ROOT" ]]; then
    echo "ERROR: MC_ROOT не найден: $MC_ROOT" >&2
    exit 1
fi
if [[ ! -f "$MC_ROOT/profiles/$BASE.json" ]]; then
    echo "ERROR: базовый профиль не найден: profiles/$BASE.json (базовые: saas, kids-products, kids-stories, music)" >&2
    exit 1
fi

cd "$MC_ROOT"
PY="${MC_PYTHON:-python3}"

echo "== Создание каталога '$CATALOG' (root: $MC_ROOT, base: $BASE) =="

# --- 1. Профиль ---
PROFILE="profiles/$CATALOG.json"
if [[ -f "$PROFILE" ]]; then
    echo "[1] профиль уже существует — пропускаю: $PROFILE"
else
    "$PY" - "$BASE" "$CATALOG" "$LABEL" "$TITLE_RU" "$TITLE_UK" "$TITLE_EN" "$PROFILE" <<'PYEOF'
import json, sys
base, catalog, label, tro, tuak, ten, out = sys.argv[1:8]
d = json.load(open(f"profiles/{base}.json", encoding="utf-8"))
d["profile_id"] = catalog
if label:
    d["label"] = label
# Заголовок каталога (storefront.title) — декларативно, переносится при дублировании.
title = {}
if tro: title["ru"] = tro
if tuak: title["uk"] = tuak
if ten: title["en"] = ten
if title:
    d.setdefault("storefront", {})["title"] = title
with open(out, "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False, indent=2)
    f.write("\n")
PYEOF
    echo "[1] профиль создан: $PROFILE"
fi

# --- 2. Слоты планировщика (идемпотентно) ---
TODAY="$(date -u +%Y-%m-%d)"
IFS=',' read -ra SLOT_LIST <<< "$SLOTS"
echo "[2] слоты для $TODAY: ${SLOT_LIST[*]}"
"$PY" - "$TODAY" "$CATALOG" "$BASE" "$TOPIC" "$COUNT" "${SLOT_LIST[@]}" <<'PYEOF'
import json, sys
today, catalog, profile, topic, count = sys.argv[1:6]
slot_times = sys.argv[6:]
path = "deploy/schedule.json"
d = json.load(open(path, encoding="utf-8"))
slots = d.setdefault("slots", [])
existing = {s.get("id") for s in slots if isinstance(s, dict)}
added = 0
for t in slot_times:
    t = t.strip()
    if not t:
        continue
    sid = f"{today}-{catalog}-{t.replace(':', '')}"
    if sid in existing:
        continue
    slots.append({
        "id": sid,
        "catalog": catalog,
        "profile": profile,
        "topic": topic or catalog,
        "count": int(count),
        "at": t,
    })
    existing.add(sid)
    added += 1
d["description"] = (d.get("description", "") +
    f"\nДобавлен каталог '{catalog}' (profile '{profile}'). Слоты добавляются через scripts/new-catalog.sh.")
with open(path, "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False, indent=2)
    f.write("\n")
print(f"[2] слотов добавлено: {added}")
PYEOF

# --- 3. Серверные папки данных и exports ---
MC_DATA="$DATA_PREFIX/megacatalog-$CATALOG"
MC_EXPORTS="$MC_DATA/exports"
echo "[3] структура данных каталога: $MC_DATA"
if ! for d in "$MC_DATA" "$MC_DATA/discovery" "$MC_DATA/research" "$MC_DATA/rejected-runs" "$MC_EXPORTS"; do
    mkdir -p "$d"
done; then
    echo "[3] WARNING: не удалось создать папки данных ($MC_DATA) — нужны права root или пропустите на сервере" >&2
    echo "[3] (профиль и слоты уже созданы; создайте папки на сервере вручную)" >&2
fi

# --- 4. Инструкции по cron / API ---
cat <<EOF

== Готово: каталог '$CATALOG' создан ==

Далее:
1) Отредактируйте профиль $PROFILE (url_suffixes, external_sources, content_rules,
   passes, storefront.tabs) под свою тему — по шаблону профилей.
2) Публикуйте изменения (deploy/schedule.json и profiles/). На сервере они
   подхватятся pull_mega.sh / run-requested-batch.sh.
3) Добавьте cron-строку для каталога (каждые нечётные минуты, свои пути):

   1-59/2 * * *  MC_DATA=$MC_DATA MC_EXPORTS_DIR=$MC_EXPORTS MC_ROOT=$MC_ROOT \\
        /opt/megacatalog/scripts/run-requested-batch.sh

   VCS-проект: megacatalog-$CATALOG (соответствует run-batch.sh по умолчанию).

4) Если нужна отдельная API (опционально), systemd-юнит на основе
   deploy/mega-catalog.service с другим MC_DATASET и портом:

   [Service]
   Environment=MC_DATASET=$MC_EXPORTS/auto-approved-dataset.json
   Environment=MC_PORT=8093
   ExecStart=/usr/bin/python3 /opt/megacatalog/api_server/server.py

5) Прогон вручную для проверки:

   MC_ROOT=$MC_ROOT MC_DATA=$MC_DATA MC_EXPORTS_DIR=$MC_EXPORTS \\
   MC_PROFILE=$CATALOG MC_CATALOG=$CATALOG \\
   bash $MC_ROOT/scripts/run-batch.sh "$TOPIC" $COUNT

Ограничение: suggest_tabs сработает автоматически только при >= 8 новых
одобренных карточек (MIN_NEW_CARDS=8).
EOF
