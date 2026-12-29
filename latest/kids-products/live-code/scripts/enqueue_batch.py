from scripts.paths_cfg import mc_data, mc_root
import hashlib, json, os, pathlib, re
from datetime import datetime, timezone
from research.gemini_dispatcher import generate_content
from scripts.pipeline_guards import (
    blocked_slugs, drop_blocked_items, http_candidate_kept, normalize_slug,
    parse_json_resilient, probe_candidate_url,
)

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
    print("QUEUE_EXCLUDED:", sorted({normalize_slug(x.get("slug")) for x in _dropped_q}))
raw[_xs_key] = xs
existing = {(x.get("slug") or "").lower() for x in xs} | {(x.get("name") or "").strip().lower() for x in xs}
existing |= set(_blocked)  # общий фильтр для legacy, Gemini и fallback-промпта
n = int(os.environ["MC_COUNT"])
_lt_path = mc_data() / "discovery" / "legacy-targets.json"
_lt_pick = []
if _lt_path.exists():
    _lt_raw = json.loads(_lt_path.read_text(encoding="utf-8"))
    _lt_pick = [m for m in (_lt_raw.get("missing") or [])
                if normalize_slug(m.get("slug")) not in _blocked
                and m.get("slug") not in existing and str(m.get("name") or "").strip().lower() not in existing][:max(n * 3, n + 4)]

added = 0
direct_queued = []
need_gemini = []

# --- Прямой поворот entries с готовым url: probe + queue без звонка в Gemini.
# Это убирает из头部 missing записи, у которых уже есть рабочий адрес, и
# не тратит запрос модели на то, что можно проверить напрямую.
for _m in _lt_pick:
    _slug = re.sub(r"[^a-z0-9-]+", "-", str(_m.get("slug") or "").strip().lower()).strip("-")
    _name = str(_m.get("name") or "").strip()
    _url = str(_m.get("url") or "").strip()
    if _url.startswith("http"):
        ok, reason = probe_candidate_url(_url)
        if http_candidate_kept(ok, reason) and _slug and _name and _slug not in existing and _name.lower() not in existing:
            cid = hashlib.sha1(f"{_slug}|{_url}".encode("utf-8")).hexdigest()[:20]
            xs.append({
                "candidate_id": cid,
                "slug": _slug,
                "name": _name,
                "url": _url,
                "status": "queued",
                "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "discovered_data": {"source_record": {"id": _slug, "slug": _slug, "name": _name, "url": _url}},
            })
            existing.update({_slug, _name.lower()})
            added += 1
            direct_queued.append(_m)
            continue
    need_gemini.append(_m)

if need_gemini:
    prompt = (
        f"Provide the official homepage URL for these exact tools: {json.dumps(need_gemini, ensure_ascii=False)}. "
        'Keep each exact name and slug. Return JSON array only: [{"name":"...","slug":"lowercase-hyphen","url":"https://..."}]'
    )
    res = generate_content(prompt, temperature=0.3, max_output_tokens=2048, system_instruction="Return valid JSON array only.")
    parsed = parse_json_resilient(res["text"])
    if isinstance(parsed, dict):
        parsed = parsed.get("items") or parsed.get("tools") or [parsed]
elif not _lt_pick:
    # Fallback: legacy-queue опустошён — бросаем модели подбирать новые сервисы
    # по теме (оригинальная тропа discovery).
    prompt = (
        f"Suggest {max(n * 3, n + 4)} real, distinct tools for: {os.environ['MC_TOPIC']}. "
        f"Exclude all of these: {sorted(existing)}. "
        'Return JSON array only: [{"name":"...","slug":"lowercase-hyphen","url":"https://..."}]'
    )
    res = generate_content(prompt, temperature=0.3, max_output_tokens=2048, system_instruction="Return valid JSON array only.")
    parsed = parse_json_resilient(res["text"])
    if isinstance(parsed, dict):
        parsed = parsed.get("items") or parsed.get("tools") or [parsed]
else:
    parsed = []

# --- Собираем валидные кандидаты от Gemini (probe заранее, чтобы точно
# сопоставить outcome с entry, независимо от лимита n).
candidates = []
probe_failed = set()
returned = set()
for it in parsed:
    if not isinstance(it, dict):
        continue
    name = str(it.get("name", "")).strip()
    slug = re.sub(r"[^a-z0-9-]+", "-", str(it.get("slug", "")).strip().lower()).strip("-")
    url = str(it.get("url", "")).strip()
    if not (name and slug and url.startswith("http")) or slug in existing or name.lower() in existing:
        continue
    ok, reason = probe_candidate_url(url)
    returned.add(slug)
    returned.add(name.lower())
    if not http_candidate_kept(ok, reason):
        print("SKIP_URL:", slug, url, reason)
        probe_failed.add(slug)
        probe_failed.add(name.lower())
        continue
    candidates.append({"slug": slug, "name": name, "url": url, "ok": ok, "reason": reason})

for c in candidates:
    if added >= n:
        break
    cid = hashlib.sha1(f"{c['slug']}|{c['url']}".encode("utf-8")).hexdigest()[:20]
    xs.append({
        "candidate_id": cid,
        "slug": c["slug"],
        "name": c["name"],
        "url": c["url"],
        "status": "queued",
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "discovered_data": {"source_record": {"id": c["slug"], "slug": c["slug"], "name": c["name"], "url": c["url"]}},
    })
    existing.update({c["slug"], c["name"].lower()})
    added += 1

# --- Продвигаем очередь: каждая запись из среза завершается (queued или
# failed-with-reason) и уходит из missing в attempted. Без этого failing-записи
# сидели в头部 missing бесконечно, и прогоны завершались вхолостую.
if _lt_path.exists() and _lt_pick:
    _lt_cur = json.loads(_lt_path.read_text(encoding="utf-8"))
    _att = _lt_cur.setdefault("attempted", [])
    _queued_now = {(x.get("slug") or "").lower() for x in xs} | {(x.get("name") or "").strip().lower() for x in xs}
    _pick_keys = set()
    for _m in _lt_pick:
        _pick_keys.add(str(_m.get("slug") or "").lower())
        _pick_keys.add(str(_m.get("name") or "").strip().lower())
    _keep = []
    for _m in _lt_cur.get("missing") or []:
        _sk = str(_m.get("slug") or "").lower()
        _nm = str(_m.get("name") or "").strip().lower()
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
