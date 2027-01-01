from scripts.paths_cfg import mc_data, mc_root, mc_dataset
import hashlib, json, os, pathlib, sys
from datetime import datetime, timezone
from research.gemini_dispatcher import generate_content
from scripts import discovery_topics as dt
from scripts.pipeline_guards import (
    blocked_slugs, drop_blocked_items, http_candidate_kept,
    parse_json_resilient, probe_candidate_url,
)
from scripts.approved_dataset import ApprovedDatasetError, canon_slug, is_strict_update, load_approved_slugs

qp = mc_data() / "discovery" / "queue.json"
qp.parent.mkdir(parents=True, exist_ok=True)
# candidate_queue.py ждёт схему {"schema": "candidate-queue-v1", "items": []}.
# Для нового каталога инициализируем именно её — иначе claim_next упадёт
# на «Invalid queue schema» (queue.json как пустой список не подходит).
if qp.exists():
    raw = json.loads(qp.read_text(encoding="utf-8"))
else:
    raw = {"schema": "candidate-queue-v1", "items": []}
# Нормализация: candidate_queue.py ждёт именно dict-схему. Старые queue.json
# (список иль dict без "schema") приводим к каноническому виду, иначе
# claim_next упадёт на «Invalid queue schema».
if isinstance(raw, list):
    raw = {"schema": "candidate-queue-v1", "items": raw}
if not isinstance(raw, dict) or "items" not in raw:
    raw = {"schema": "candidate-queue-v1", "items": []}
raw.setdefault("schema", "candidate-queue-v1")
# Список очереди должен оставаться объектом внутри raw: иначе пустой raw["items"]
# (тождественно falsy) подменяется новым [] и добавленные кандидаты теряются при записи.
_xs_key = next((k for k in ("items", "queue", "candidates") if isinstance(raw.get(k), list)), None)
xs = raw if isinstance(raw, list) else (raw[_xs_key] if _xs_key else [])
if _xs_key is None:
    raw["items"] = xs
    _xs_key = "items"
# Постоянные исключения (khan-academy-kids, scratchjr, MC_EXCLUDED_SLUGS) и свежие отказы
# из rejected-runs (MC_REJECTED_COOLDOWN_DAYS, по умолчанию 90) не должны возвращаться в очередь.
_blocked = blocked_slugs(mc_data())
xs, _dropped_q = drop_blocked_items(xs, _blocked)
if _dropped_q:
    print("QUEUE_EXCLUDED:", sorted({canon_slug(x.get("slug")) for x in _dropped_q}))
raw[_xs_key] = xs

# Ключи текущей очереди (slug и имя в нижнем регистре). Фиксированы на время запуска:
# кандидаты, добавленные в этом запуске, проверяются как дубликаты, а не как «в очереди».
# Датасет одобренных карточек. Ошибка файла завершает шаг явно (до любой записи), пустым набором не подменяем.
try:
    dataset_slugs = load_approved_slugs(mc_dataset())
except ApprovedDatasetError as _exc:
    print(f"ENQUEUE_DATASET_INVALID: {_exc}", file=sys.stderr)
    raise SystemExit(2)
# Все сравнения — по каноническому slug (штатный normalize_slug); пустые и нестроковые отбрасываются.
_blocked_c = frozenset(canon_slug(x) for x in _blocked) - {""}
queue_keys = ({canon_slug(x.get("slug")) for x in xs if isinstance(x, dict)}
              | {canon_slug(x.get("name")) for x in xs if isinstance(x, dict)}) - {""}
# Общий набор исключений: очередь + блок-лист (постоянные исключения и карантин rejected-runs).
existing = set(queue_keys) | set(_blocked_c)
n = int(os.environ["MC_COUNT"])
_lt_path = mc_data() / "discovery" / "legacy-targets.json"
_lt_pick = []
if _lt_path.exists():
    _lt_raw = json.loads(_lt_path.read_text(encoding="utf-8"))
    _lt_pick = [m for m in (_lt_raw.get("missing") or [])
                if canon_slug(m.get("slug")) not in _blocked_c
                and canon_slug(m.get("slug")) not in existing and canon_slug(m.get("name")) not in existing][:max(n * 3, n + 4)]

# Пул поисковых подтем рядом с очередью. Для запуска берём следующую активную подтему;
# если активных нет, используем MC_TOPIC (прежнее поведение).
topics_path = qp.parent / "discovery-topics.json"
topic_pool = dt.load_pool(topics_path)
_topic_idx = dt.pick_next(topic_pool["items"])
topic_text = os.environ.get("MC_TOPIC", "") if _topic_idx is None else topic_pool["items"][_topic_idx]["topic"]

# Счётчики ENQUEUE_STATS: каждый рассмотренный кандидат попадает ровно в один класс.
stats = {"generated": 0, "added": 0, "skipped_existing": 0, "skipped_blocked": 0,
         "skipped_duplicate": 0, "skipped_invalid": 0, "refill_added": 0}
refill_attempted = 0
refill_requested = 0
added = 0
seen = set()        # ключи кандидатов, уже рассмотренных в этом запуске (slug и имя)
step_names = set()  # все имена/slug, которые вернул первый шаг (для исключений добора)
returned = set()
probe_failed = set()


def _keys(slug, name):
    return {k for k in (canon_slug(slug), canon_slug(name)) if k}


def _consider(item, from_refill=False, probed=None):
    """Классифицирует одного кандидата строго по порядку; возвращает True, если добавлен.

    Порядок (первое сработавшее условие): skipped_invalid -> skipped_existing ->
    skipped_blocked -> skipped_duplicate -> added. Пробу URL выполняем только для
    кандидатов, прошедших проверки 1–4; неуспешная проба считается skipped_invalid.
    """
    global added
    if added >= n:
        return False
    stats["generated"] += 1
    if not isinstance(item, dict):
        stats["skipped_invalid"] += 1
        return False
    name = str(item.get("name", "")).strip()
    slug = canon_slug(item.get("slug"))
    url = str(item.get("url", "")).strip()
    if not (name and slug and url.startswith("http")):
        stats["skipped_invalid"] += 1
        return False
    if dt.official_discontinuation(item):
        # Снятие с производства — только по прямому официальному заявлению (см. dt).
        print("SKIP_DISCONTINUED:", slug, item.get("discontinuation_source_url"))
        stats["skipped_invalid"] += 1
        return False
    keys = _keys(slug, name)
    # Существующий в датасете slug повторно добавляется только при строгом operation == "update".
    if (keys & queue_keys) or (slug in dataset_slugs and not is_strict_update(item)):
        stats["skipped_existing"] += 1
        return False
    if slug in _blocked_c:
        stats["skipped_blocked"] += 1
        return False
    if keys & seen:
        stats["skipped_duplicate"] += 1
        return False
    seen.update(keys)
    returned.update(keys)
    ok, reason = probed if probed is not None else probe_candidate_url(url)
    if not http_candidate_kept(ok, reason):
        print("SKIP_URL:", slug, url, reason)
        probe_failed.update(keys)
        stats["skipped_invalid"] += 1
        return False
    cid = hashlib.sha1(f"{slug}|{url}".encode("utf-8")).hexdigest()[:20]
    xs.append({
        "candidate_id": cid,
        "slug": slug,
        "name": name,
        "url": url,
        "status": "queued",
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "discovered_data": {"source_record": {"id": slug, "slug": slug, "name": name, "url": url}},
    })
    added += 1
    stats["added"] += 1
    if from_refill:
        stats["refill_added"] += 1
    return True


def _parse_items(text):
    parsed = parse_json_resilient(text)
    if isinstance(parsed, dict):
        parsed = parsed.get("items") or parsed.get("tools") or [parsed]
    return parsed if isinstance(parsed, list) else []


# Запрос кандидатов: исходный запрос плюс одна повторная попытка при сбое разбора ответа модели.
# Исчерпав попытки, скрипт завершается контролируемым кодом: batch_waves трактует ненулевой код
# enqueue_batch как критический этап. Подставлять кандидатов при сбое нельзя.
PARSE_FAILED_EXIT = 3
_PARSE_ATTEMPTS = 2


def _safe_parse_reason(exc):
    """Короткая диагностика сбоя разбора без содержимого ответа: тип, сообщение декодера, позиция."""
    if isinstance(exc, json.JSONDecodeError):
        return f"JSONDecodeError:{exc.msg}@{exc.pos}"
    return type(exc).__name__


def _generate_items(prompt, *, max_output_tokens, stage):
    reason = ""
    for attempt in range(1, _PARSE_ATTEMPTS + 1):
        res = generate_content(prompt, temperature=0.3, max_output_tokens=max_output_tokens,
                               system_instruction="Return valid JSON array only.")
        text = res["text"] or ""
        try:
            return _parse_items(text)
        except ValueError as exc:  # JSONDecodeError — подкласс ValueError
            reason = _safe_parse_reason(exc)
            if attempt < _PARSE_ATTEMPTS:
                print(f"ENQUEUE_PARSE_RETRY: stage={stage} reason={reason} chars={len(text)}")
    print(f"ENQUEUE_PARSE_FAILED: stage={stage} attempts={_PARSE_ATTEMPTS} reason={reason}", file=sys.stderr)
    raise SystemExit(PARSE_FAILED_EXIT)


def _suggest_prompt(count, exclusions):
    return (
        f"Suggest {max(count * 3, count + 4)} real, distinct tools for: {topic_text}. "
        f"Exclude all of these: {sorted(exclusions)}. "
        "Prefer products that are currently sold and have an open official help center or "
        "technical specifications (put that official https URL in help_or_specs_url). "
        "Mark a product discontinued ONLY with a direct official statement: set discontinued=true "
        "and give that statement's https URL in discontinuation_source_url. A missing price or "
        "catalog listing is NOT a discontinuation. "
        'Return JSON array only: [{"name":"...","slug":"lowercase-hyphen","url":"https://...",'
        '"help_or_specs_url":"https://... or null","discontinued":false,"discontinuation_source_url":null}]'
    )


# --- Шаг 1a: прямой поворот legacy-записей с готовым url (проба без вызова модели).
need_gemini = []
for _m in _lt_pick:
    _slug = canon_slug(_m.get("slug"))
    _name = str(_m.get("name") or "").strip()
    _url = str(_m.get("url") or "").strip()
    if _url.startswith("http"):
        probed = probe_candidate_url(_url)
        if http_candidate_kept(*probed) and _slug and _name:
            # Кандидат проходит ту же классификацию, что и ответы модели.
            _consider({"name": _name, "slug": _slug, "url": _url}, probed=probed)
            continue
    need_gemini.append(_m)

# --- Шаг 1b: один основной запрос. Исключения: очередь, блок-лист и рассмотренные кандидаты.
if need_gemini or not _lt_pick:
    exclusions = existing | seen
    if need_gemini:
        prompt = (
            f"Provide the official homepage URL for these exact tools: {json.dumps(need_gemini, ensure_ascii=False)}. "
            'Keep each exact name and slug. Return JSON array only: [{"name":"...","slug":"lowercase-hyphen","url":"https://..."}]'
        )
    else:
        # Fallback: legacy-queue опустошён — бросаем модели подбирать новые сервисы по теме.
        prompt = _suggest_prompt(n, exclusions)
    first_items = _generate_items(prompt, max_output_tokens=2048, stage="first")
    for it in first_items:
        if isinstance(it, dict):
            _s = canon_slug(it.get("slug"))
            _n = canon_slug(it.get("name"))
            step_names.update(x for x in (_s, _n) if x)
    # Stable sort: действующие продукты с открытой справкой/спецификациями — первыми.
    for it in sorted(first_items, key=dt.priority_key):
        _consider(it)
        if added >= n:
            break

# --- Шаг 2: ровно один добор, если после первого шага добавлено меньше count.
if added < n:
    refill_attempted = 1
    refill_requested = n - added
    exclusions = existing | seen | step_names
    for it in _generate_items(_suggest_prompt(refill_requested, exclusions), max_output_tokens=2048, stage="refill"):
        _consider(it, from_refill=True)
        if added >= n:
            break

# --- Продвигаем очередь legacy-targets: каждая запись из среза завершается (queued или
# failed-with-reason) и уходит из missing в attempted. Без этого failing-записи
# сидели в头部 missing бесконечно, и прогоны завершались вхолостую.
if _lt_path.exists() and _lt_pick:
    _lt_cur = json.loads(_lt_path.read_text(encoding="utf-8"))
    _att = _lt_cur.setdefault("attempted", [])
    _queued_now = ({canon_slug(x.get("slug")) for x in xs if isinstance(x, dict)}
                   | {canon_slug(x.get("name")) for x in xs if isinstance(x, dict)}) - {""}
    _pick_keys = set()
    for _m in _lt_pick:
        _pick_keys.add(canon_slug(_m.get("slug")))
        _pick_keys.add(canon_slug(_m.get("name")))
    _pick_keys -= {""}
    _keep = []
    for _m in _lt_cur.get("missing") or []:
        _sk = canon_slug(_m.get("slug"))
        _nm = canon_slug(_m.get("name"))
        if _sk in _pick_keys or _nm in _pick_keys:
            if _sk in _queued_now or _nm in _queued_now:
                _att.append(_m)
            elif _sk in probe_failed or _nm in probe_failed:
                _att.append({**_m, "attempt_reason": "url_probe_failed"})
            elif _sk in returned or _nm in returned:
                _att.append({**_m, "attempt_reason": "candidate_not_queued"})
            else:
                _att.append({**_m, "attempt_reason": "no_valid_url"})
        else:
            _keep.append(_m)
    _lt_cur["missing"] = _keep
    _lt_path.write_text(json.dumps(_lt_cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

qp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
print("BATCH QUEUED:", added)
# --- Обновление пула подтем по итогам запуска и не более одного расширения.
if _topic_idx is not None:
    _item = topic_pool["items"][_topic_idx]
    _status = dt.record_run(_item, stats["generated"], stats["added"])
    print("DISCOVERY_TOPIC:", json.dumps({"topic": _item["topic"], "status": _status,
          "runs": _item["runs"], "added": stats["added"], "generated": stats["generated"]}, ensure_ascii=False))
if dt.active_count(topic_pool["items"]) < dt.MIN_ACTIVE:
    try:
        _res = generate_content(dt.expansion_prompt([it["topic"] for it in topic_pool["items"]], dt.EXPAND_MAX),
                                temperature=0.5, max_output_tokens=1024, system_instruction="Return valid JSON array only.")
        _cands = dt.extract_candidates(parse_json_resilient(_res["text"]))
        _room = dt.TOPICS_CAP - dt.active_count(topic_pool["items"])
        _new = dt.filter_expansion(topic_pool["items"], _cands, _room)
        topic_pool["items"].extend(dt.new_item(t) for t in _new)
        print("DISCOVERY_TOPICS_EXPANDED:", len(_new))
    except Exception as _exc:
        print("DISCOVERY_TOPICS_EXPAND_FAILED:", type(_exc).__name__)
dt.save_pool(topics_path, topic_pool)

_enqueue_stats = {
    "requested": n,
    "generated": stats["generated"],
    "added": stats["added"],
    "skipped_existing": stats["skipped_existing"],
    "skipped_blocked": stats["skipped_blocked"],
    "skipped_duplicate": stats["skipped_duplicate"],
    "skipped_invalid": stats["skipped_invalid"],
    "refill_attempted": refill_attempted,
    "refill_requested": refill_requested,
    "refill_added": stats["refill_added"],
}
print("ENQUEUE_STATS: " + json.dumps(_enqueue_stats, ensure_ascii=False, separators=(", ", ": ")))
