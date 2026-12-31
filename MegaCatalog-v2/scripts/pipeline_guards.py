from scripts.paths_cfg import mc_data, mc_root, mc_dataset, mc_site
import json, os, pathlib, re, shutil, sys, urllib.error, urllib.request
from urllib.parse import urlsplit
from datetime import datetime, timedelta, timezone

# Ключи, которые идентифицируют «понятную» запись при fallback-parse.
_RECORD_KEYS = ("quote", "statement", "slug", "lead", "use_case_id", "problem", "id", "name")


def _strip_fences(text: str) -> str:
    """Допустимое удаление внешней Markdown-обёртки (```json ... ```).

    Это единственная допустимая внешняя трансформация: она не меняет
    содержимое JSON. Внутренние преобразования ведутся отдельной функцией.
    """
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())


def _apply_content_mutations(text: str) -> tuple[str, list[str]]:
    """Преобразования содержимого JSON (каждое фиксируется в списке).

    - заменяет raw управляющие символы (U+0000-U+001F) на пробелы: в JSON
      строковые значения не могут содержать неэкранированные переносы строк
      и другие управляющие символы — это частая причина ошибок вида
      "Expecting ',' delimiter";
    - удаляет висячие запятые перед } / ].

    Каждое применённое преобразование записывается в `mutations`, чтобы
    строгий режим и диагностика были согласованы (ISSUE-06).
    """
    mutations: list[str] = []
    out = text
    out2 = re.sub(r"[\x00-\x1f]", " ", out)
    if out2 != out:
        mutations.append("control_chars_replaced")
    out3 = re.sub(r",\s*([}\]])", r"\1", out2)
    if out3 != out2:
        mutations.append("trailing_commas_removed")
    return out3, mutations


def _clean_json_text(text: str) -> str:
    """Нормализация сырого Gemini-ответа перед парсингом.

    - убирает ```json-fences;
    - заменяет raw управляющие символы (U+0000-U+001F) на пробелы: в JSON
      строковые значения не могут содержать неэкранированные переносы строк
      и другие управляющие символы — это частая причина ошибок вида
      "Expecting ',' delimiter";
    - удаляет висячие запятые перед } / ].

    Обратная совместимость для parse_json_resilient.
    """
    cleaned, _ = _apply_content_mutations(_strip_fences(text))
    return cleaned


def _is_record(obj):
    return isinstance(obj, dict) and any(obj.get(k) for k in _RECORD_KEYS)


def parse_json_resilient(raw_text: str, *, allow_partial_recovery: bool = True):
    """Разбор JSON с отказом от опасного repair.

    Параметр `allow_partial_recovery=True` (обратная совместимость для
    существующих вызовов) позволяет частичному восстановлению через
    raw_decode-скан «понятных» записей. Строгий режим
    `allow_partial_recovery=False` используется при разборе ответов модели:
    при ошибке декодирования разбор прерывается без извлечения обрывков,
    и ошибка пробрасывается — данные не превращаются в неподтверждённые.
    """
    cleaned = _clean_json_text(raw_text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        if not allow_partial_recovery:
            raise
        dec = json.JSONDecoder()
        items = []
        idx, n = 0, len(cleaned)
        # Fallback: поиск сбалансированного объекта {...} или массива [...]
        # и extraction «понятных» записей.
        while idx < n:
            open_pos = -1
            open_char = None
            # Ищем следующую открывающую скобку: объект или массив.
            for ch in ("{", "["):
                p = cleaned.find(ch, idx)
                if p != -1 and (open_pos == -1 or p < open_pos):
                    open_pos = p
                    open_char = ch
            if open_pos == -1:
                break
            try:
                obj, end = dec.raw_decode(cleaned, open_pos)
            except json.JSONDecodeError:
                idx = open_pos + 1
                continue
            if open_char == "{" and _is_record(obj):
                items.append(obj)
            elif open_char == "[":
                arr = obj
                if isinstance(arr, list):
                    for el in arr:
                        if _is_record(el):
                            items.append(el)
            idx = end
        if items:
            return items
        raise


def parse_json_diagnosed(raw_text: str) -> dict:
    """FIX-EVIDENCE-01 (Блок A): диагностический разбор JSON-ответа модели.

    Возвращает dict с полями: raw_text (точное содержимое ответа), cleaned
    (очищенное представление), data (разобранные данные или None), error
    (описание ошибки декодирования или None), recovered (True, если JSON
    разобрался только после внутреннего преобразования содержимого),
    fence_stripped (был ли удалён внешний Markdown-fence), mutations
    (список применённых преобразований содержимого).

    Разделение допустимого и внутреннего (ISSUE-06): внешняя Markdown-
    обёртка удаляется без всякого изменения содержимого; внутренние
    преобразования (управляющие символы, висячие запятые) применяются
    только если строгий разбор без них не удался, и каждый факт
    преобразования фиксируется в `mutations`. Если разбор не удался,
    data=None, ошибка сохраняется, а не «ремонтируется» в неподтверждённые
    данные.
    """
    raw = raw_text or ""
    fence_stripped = bool(re.match(r"^```", raw.strip()) or re.search(r"```$", raw.strip()))
    stripped = _strip_fences(raw)
    # Строгий разбор: только удаление внешней обёртки, без мутации содержимого.
    try:
        data = json.loads(stripped)
        return {"raw_text": raw, "cleaned": stripped, "data": data, "error": None,
                "recovered": False, "fence_stripped": fence_stripped, "mutations": []}
    except json.JSONDecodeError:
        pass
    cleaned, mutations = _apply_content_mutations(stripped)
    try:
        data = json.loads(cleaned)
        return {"raw_text": raw, "cleaned": cleaned, "data": data, "error": None,
                "recovered": bool(mutations), "fence_stripped": fence_stripped,
                "mutations": mutations}
    except json.JSONDecodeError as exc:
        return {"raw_text": raw, "cleaned": cleaned, "data": None, "error": str(exc),
                "recovered": bool(mutations), "fence_stripped": fence_stripped,
                "mutations": mutations}


# Блок 2: допустимые категории и статусы claims для структурной валидации.
# Категории совпадают с ALLOWED_CATEGORIES конвейера
# (research/gemini_pipeline.py). Статусы claims в ответе модели не
# формируются (внутренний статус dossier — pending).
VALID_CLAIM_CATEGORIES = frozenset({
    "capability", "limit", "pricing", "audience", "alternative", "caveat",
})
VALID_CLAIM_STATUSES = frozenset({
    "supported", "unsupported", "partially_supported", "contradicted",
    "unverified", "unclear", "pending",
})

# Обязательные секции JSON-ответа модели (корень).
REQUIRED_ROOT_SECTIONS = ("claims",)
# Обязательные поля claim.
REQUIRED_CLAIM_FIELDS = ("statement", "category", "source_url", "quote")


class InputStructureError(ValueError):
    """Входные данные не соответствуют ожидаемой структуре."""

    def __init__(self, message: str, path: str = "", payload=None):
        self.path = path
        self.payload = payload if payload is not None else {}
        super().__init__(message)


def require_dict(value, path: str = "input") -> dict:
    """Строгая проверка входа как dict. Не допускает молчаливое {}.

    Некорректный вход (list, str, None, повреждённый объект) —
    InputStructureError с диагностикой, а не пустой словарь.
    """
    if isinstance(value, dict):
        return value
    raise InputStructureError(
        f"expected dict at {path}, got {type(value).__name__}",
        path=path,
        payload={"actual_type": type(value).__name__},
    )


class ValidationResult:
    """Результат структурной валидации (AUD-02).

    .errors — список диагностических записей; пустой = валидно.
    .ok — явный признак валидности. Ошибки не теряются при
    преобразовании результата — это единственный структурный вход для
    parse_json_diagnosed_strict и caller'ов.
    """

    __slots__ = ("errors",)

    def __init__(self, errors: list):
        self.errors = errors

    @property
    def ok(self) -> bool:
        return not self.errors

    def __bool__(self) -> bool:
        return self.ok


def validate_structure_result(data) -> ValidationResult:
    """Строгая структурная валидация — единственный структурный вход.

    Результат ValidationResult сохраняет ALL ошибки (не скрывает
    первую): корень, обязательные секции, claims, вложенные evidence
    (source_url/quote), evidence_spans (source_url/original_quote),
    категории/статусы, типы полей.
    """
    return ValidationResult(validate_response_structure(data))


def validate_response_structure(data) -> list:
    """Блок 2: явный структурный валидатор JSON-ответа модели.

    Проверяет все уровни: корень (обязательные секции), элементы
    массивов claims (тип, обязательные поля claim), вложенные
    metadata/source/evidence, допустимые категории/статусы.

    Возвращает список диагностических записей (schema_version +
    path + reason). Пустой список = структура валидна. Не мутируёт
    входные данные.
    """
    from scripts.schema_version import make_diagnostic

    errors = []

    def add(path, reason, **extra):
        errors.append(make_diagnostic("structure-error", path=path,
                                      reason=reason, **extra))

    if not isinstance(data, dict):
        add("$", "root_not_object", actual_type=type(data).__name__)
        return errors

    for section in REQUIRED_ROOT_SECTIONS:
        if section not in data:
            add("$", "missing_required_section", section=section)

    claims = data.get("claims")
    if "claims" in data and not isinstance(claims, list):
        add("$.claims", "claims_not_list",
            actual_type=type(claims).__name__)
    elif isinstance(claims, list):
        for i, claim in enumerate(claims):
            _validate_claim(claim, f"$.claims[{i}]", errors)
    return errors


def _validate_claim(claim, path: str, errors: list) -> None:
    """Валидация одного claim: тип, обязательные поля, категории/статусы,
    вложенные metadata/source/evidence."""
    from scripts.schema_version import make_diagnostic

    def add(p, reason, **extra):
        errors.append(make_diagnostic("structure-error", path=p,
                                      reason=reason, **extra))

    if not isinstance(claim, dict):
        add(path, "claim_not_object", actual_type=type(claim).__name__)
        return

    for field in REQUIRED_CLAIM_FIELDS:
        if field not in claim:
            add(f"{path}.{field}", "missing_required_field", field=field)

    category = claim.get("category")
    # Неhashable значения (list/dict) — диагностика, не TypeError.
    if category is not None and (not isinstance(category, str)
                                 or category not in VALID_CLAIM_CATEGORIES):
        add(f"{path}.category", "invalid_category",
            category=category if isinstance(category, (str, int)) else repr(category))

    status = claim.get("status")
    if status is not None and (not isinstance(status, str)
                               or status not in VALID_CLAIM_STATUSES):
        add(f"{path}.status", "invalid_status",
            status=status if isinstance(status, str) else repr(status))

    metadata = claim.get("metadata")
    if "metadata" in claim and metadata is not None and not isinstance(metadata, dict):
        add(f"{path}.metadata", "metadata_not_object",
            actual_type=type(metadata).__name__)

    source = claim.get("source")
    if "source" in claim and source is not None and not isinstance(source, dict):
        add(f"{path}.source", "source_not_object",
            actual_type=type(source).__name__)

    evidence = claim.get("evidence")
    if "evidence" in claim and evidence is not None:
        if not isinstance(evidence, list):
            add(f"{path}.evidence", "evidence_not_list",
                actual_type=type(evidence).__name__)
        else:
            for j, ev in enumerate(evidence):
                _validate_evidence(ev, f"{path}.evidence[{j}]", errors)

    # AUD-02: evidence_spans — обязательные source_url/original_quote.
    evidence_spans = claim.get("evidence_spans")
    if "evidence_spans" in claim and evidence_spans is not None:
        _validate_evidence_spans(evidence_spans, f"{path}.evidence_spans",
                                 errors)


def _validate_evidence(ev, path: str, errors: list) -> None:
    from scripts.schema_version import make_diagnostic

    if not isinstance(ev, dict):
        errors.append(make_diagnostic("structure-error", path=path,
                                      reason="evidence_not_object",
                                      actual_type=type(ev).__name__))
        return
    for field in ("source_url", "quote"):
        if field not in ev:
            errors.append(make_diagnostic("structure-error", path=path,
                                          reason="missing_required_field",
                                          field=field))
        elif not isinstance(ev[field], str) or not ev[field].strip():
            errors.append(make_diagnostic(
                "structure-error", path=f"{path}.{field}",
                reason="invalid_field_type", field=field,
                expected="non-empty str",
                actual_type=type(ev[field]).__name__))


def _validate_evidence_spans(spans, path: str, errors: list) -> None:
    """evidence_spans: обязательные source_url + original_quote со типами."""
    from scripts.schema_version import make_diagnostic

    if not isinstance(spans, list):
        errors.append(make_diagnostic("structure-error", path=path,
                                      reason="evidence_spans_not_list",
                                      actual_type=type(spans).__name__))
        return
    for j, span in enumerate(spans):
        sp = f"{path}[{j}]"
        if not isinstance(span, dict):
            errors.append(make_diagnostic("structure-error", path=sp,
                                          reason="evidence_span_not_object",
                                          actual_type=type(span).__name__))
            continue
        # source_url обязательна; текст фрагмента — original_quote
        # (итоговый формат) или quote/text (вход model-JSON).
        if "source_url" not in span:
            errors.append(make_diagnostic("structure-error", path=sp,
                                          reason="missing_required_field",
                                          field="source_url"))
        elif not isinstance(span["source_url"], str) or not span["source_url"].strip():
            errors.append(make_diagnostic(
                "structure-error", path=f"{sp}.source_url",
                reason="invalid_field_type", field="source_url",
                expected="non-empty str",
                actual_type=type(span["source_url"]).__name__))
        quote_val = span.get("original_quote", span.get("quote", span.get("text")))
        if quote_val is None:
            errors.append(make_diagnostic(
                "structure-error", path=sp,
                reason="missing_required_field",
                field="original_quote"))
        elif not isinstance(quote_val, str) or not quote_val.strip():
            errors.append(make_diagnostic(
                "structure-error", path=f"{sp}.original_quote",
                reason="invalid_field_type", field="original_quote",
                expected="non-empty str",
                actual_type=type(quote_val).__name__))


def parse_json_diagnosed_strict(raw_text: str) -> dict:
    """Блок 2: parse_json_diagnosed + явная структурная валидация.

    Добавляет ключи: structure_errors (список диагностических записей
    с schema_version). Пустой список = структура валидна. Если
    structure_errors не пусто, data всё равно возвращается (для
    диагностики), но caller должен изоляцию сбоя, не возвращать
    пустой результат.
    """
    diag = parse_json_diagnosed(raw_text)
    data = diag.get("data")
    # AUD-02: единственный структурный вход — validate_structure_result;
    # .errors сохраняются в diagnostic-объект без потерь.
    if isinstance(data, (dict, list)):
        result = validate_structure_result(data)
        diag["structure_errors"] = result.errors
    else:
        diag["structure_errors"] = []
    return diag

def probe_candidate_url(url: str, min_chars: int = 1200, timeout: int = 12) -> tuple[bool, str]:
    """Проверка адреса кандидата: (ok, reason).

    Адрес разбирается через urlsplit: схема http/https и непустой хост.
    HTTP-статус берётся из HTTPError.code (urlopen бросает исключение на >=400),
    поэтому причина имеет вид http_<код>. Короткая страница → thin_page_<n>.
    Сетевые ошибки → fetch_err_<тип>.
    """
    raw = (url or "").strip()
    parts = urlsplit(raw)
    if parts.scheme.lower() not in ("http", "https"):
        return (False, "invalid_scheme")
    if not parts.hostname:
        return (False, "invalid_host")
    try:
        req = urllib.request.Request(raw, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None) or 200
            if status >= 400:
                return (False, f"http_{status}")
            body = resp.read(250_000).decode(resp.headers.get_content_charset() or "utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return (False, f"http_{exc.code}")
    except Exception as exc:
        return (False, f"fetch_err_{type(exc).__name__}")
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).strip()
    if len(text) < min_chars:
        return (False, f"thin_page_{len(text)}")
    return (True, f"ok_{len(text)}")

def http_candidate_kept(ok: bool, reason: str) -> bool:
    """Оставить HTTP-кандидата в очереди.

    Короткий ответ (thin_page_*), 403, 429 и 5xx не отсеивают кандидата: сайт
    отвечает по HTTP, а качество контента проверяет пайплайн позже. Отсеиваются
    невалидный адрес и сетевые ошибки (fetch_err_*).
    """
    if ok:
        return True
    if reason.startswith("thin_page_") or reason in ("http_403", "http_429"):
        return True
    m = re.fullmatch(r"http_(\d{3})", reason or "")
    return bool(m and 500 <= int(m.group(1)) <= 599)


# --- Исключение кандидатов из очереди (enqueue_batch) ---
# Постоянный набор: сайты, которые не проходят сбор (см. rejected-runs).
DEFAULT_EXCLUDED_SLUGS = frozenset({"khan-academy-kids", "scratchjr"})
DEFAULT_REJECTED_COOLDOWN_DAYS = 90
_REJECTED_RUN_DIR_RE = re.compile(r"^\d{8}-\d{6}Z$")


def normalize_slug(value) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", str(value or "").strip().lower()).strip("-")


def excluded_slugs(env=None) -> frozenset:
    """Постоянный набор исключений + MC_EXCLUDED_SLUGS (через запятую)."""
    env = os.environ if env is None else env
    extra = {normalize_slug(x) for x in str(env.get("MC_EXCLUDED_SLUGS") or "").split(",")}
    return frozenset((DEFAULT_EXCLUDED_SLUGS | extra) - {""})


def rejected_cooldown_days(env=None) -> int:
    env = os.environ if env is None else env
    raw = str(env.get("MC_REJECTED_COOLDOWN_DAYS") or "").strip()
    if not raw:
        return DEFAULT_REJECTED_COOLDOWN_DAYS
    days = int(raw)  # некорректное значение должно упасть явно
    if days < 0:
        raise ValueError("MC_REJECTED_COOLDOWN_DAYS must be >= 0")
    return days


def _rejected_run_age(name, now):
    """Возраст каталога отказа по имени <YYYYMMDD-HHMMSSZ> (UTC) или None, если имя или дата некорректны."""
    if not _REJECTED_RUN_DIR_RE.fullmatch(name or ""):
        return None
    try:
        failed_at = datetime.strptime(name, "%Y%m%d-%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return now - failed_at


def rejected_cooldown_slugs(data_dir, now=None, cooldown_days=None) -> set:
    """Slug'и из rejected-runs/<YYYYMMDD-HHMMSSZ>/<slug>, отказанные не дальше cooldown назад.

    Граница включительна: отказ ровно cooldown_days назад ещё блокирует.
    Каталоги с нераспознанной датой и старые отказы не блокируют.
    """
    if cooldown_days is None:
        cooldown_days = rejected_cooldown_days()
    now = now or datetime.now(timezone.utc)
    rej_root = pathlib.Path(data_dir) / "rejected-runs"
    blocked = set()
    if not rej_root.is_dir():
        return blocked
    window = timedelta(days=cooldown_days)
    if window <= timedelta(0):
        return blocked
    for run_dir in rej_root.iterdir():
        if not run_dir.is_dir():
            continue
        age = _rejected_run_age(run_dir.name, now)
        if age is None or age > window:
            continue
        for slug_dir in run_dir.iterdir():
            if slug_dir.is_dir():
                slug = normalize_slug(slug_dir.name)
                if slug:
                    blocked.add(slug)
    return blocked


def blocked_slugs(data_dir, env=None, now=None) -> frozenset:
    env = os.environ if env is None else env
    return frozenset(excluded_slugs(env) | rejected_cooldown_slugs(
        data_dir, now=now, cooldown_days=rejected_cooldown_days(env)))


def drop_blocked_items(items, blocked) -> tuple:
    """Вернуть (оставшиеся, удалённые) элементы очереди/legacy-списка по slug."""
    kept, dropped = [], []
    for x in items:
        (dropped if isinstance(x, dict) and normalize_slug(x.get("slug")) in blocked else kept).append(x)
    return kept, dropped


def _split_queue(raw):
    if isinstance(raw, list):
        return raw, None
    key = next((k for k in ("items", "queue", "candidates") if isinstance(raw.get(k), list)), None)
    return (raw[key] if key else []), key

def prepare_clean_start(now=None) -> dict:
    """Очистка перед стартом: удаляет отказы старше cooldown, сохраняет остальные.

    Возраст считается в UTC от имени каталога <YYYYMMDD-HHMMSSZ>. Каталоги с возрастом
    <= MC_REJECTED_COOLDOWN_DAYS сохраняются; старше — удаляются. Имена и даты, которые
    не распознаны, не удаляются: пишется диагностика. archive_wiped считает только
    фактически удалённые каталоги.
    """
    local = mc_data()
    rej_root = local / "rejected-runs"
    now = now or datetime.now(timezone.utc)
    window = timedelta(days=rejected_cooldown_days())
    wiped = 0
    kept = 0
    if rej_root.exists():
        for child in sorted(rej_root.iterdir()):
            if not child.is_dir():
                print(f"REJECTED_RUN_KEPT: not_directory {child.name}")
                continue
            if not _REJECTED_RUN_DIR_RE.fullmatch(child.name):
                print(f"REJECTED_RUN_KEPT: invalid_name {child.name}")
                kept += 1
                continue
            age = _rejected_run_age(child.name, now)
            if age is None:
                print(f"REJECTED_RUN_KEPT: invalid_date {child.name}")
                kept += 1
                continue
            if age <= window:
                kept += 1
                continue
            try:
                shutil.rmtree(child)
            except OSError as exc:
                print(f"REJECTED_RUN_KEPT: delete_failed {child.name} ({type(exc).__name__})")
                kept += 1
                continue
            wiped += 1
    rej_root.mkdir(parents=True, exist_ok=True)

    qp = local / "discovery" / "queue.json"
    removed_stale = 0
    if qp.exists():
        shutil.copy2(qp, qp.with_suffix(".json.bak"))
        raw = json.loads(qp.read_text(encoding="utf-8"))
        xs, key = _split_queue(raw)
        queue_kept = [x for x in xs if x.get("status") not in {"failed", "processing"}]
        removed_stale = len(xs) - len(queue_kept)
        if key is None:
            raw = queue_kept
        else:
            raw[key] = queue_kept
        qp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        queue_kept = []

    # archive_kept — число сохранённых каталогов rejected-runs (int); queue_kept — оставшиеся записи очереди.
    res = {"archive_wiped": wiped, "archive_kept": kept, "queue_kept": queue_kept,
           "stale_queue_removed": removed_stale}
    summary = {k: (len(v) if k == "queue_kept" else v) for k, v in res.items()}
    print("CLEAN_START_OK:", json.dumps(summary, ensure_ascii=False))
    return res

def archive_rejected_after_run() -> dict:
    local = mc_data()
    qp = local / "discovery" / "queue.json"
    research_dir = local / "research"
    root = mc_root()
    ds_path = mc_dataset()
    site_items = mc_site() / "ru" / "items"

    ds = json.loads(ds_path.read_text(encoding="utf-8")) if ds_path.exists() else {"items": [], "quarantined": []}
    approved = {str(x.get("slug") or "").strip().lower() for x in (ds.get("items") or []) if x.get("slug")}
    q_entries = {str(x.get("slug") or "").strip().lower(): x for x in (ds.get("quarantined") or []) if x.get("slug")}
    drop = set(q_entries.keys())

    shutil.copy2(qp, qp.with_suffix(".json.bak"))
    raw = json.loads(qp.read_text(encoding="utf-8"))
    xs, key = _split_queue(raw)
    failed_entries = {
        str(x.get("slug") or "").strip().lower(): x
        for x in xs
        if x.get("status") == "failed" and x.get("slug")
    }
    drop = (drop | set(failed_entries.keys())) - approved

    archive_dir = None
    if drop:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
        archive_dir = local / "rejected-runs" / ts
        archive_dir.mkdir(parents=True, exist_ok=True)
        report = []
        for sl in sorted(drop):
            fe = failed_entries.get(sl) or {}
            qe = q_entries.get(sl) or {}
            src_dir = research_dir / sl
            if src_dir.exists():
                shutil.move(str(src_dir), str(archive_dir / sl))
            report.append({
                "slug": sl,
                "stage": "collect" if sl in failed_entries else "quality_gate",
                "error": fe.get("error") or fe.get("last_error") or fe.get("failure_reason"),
                "reasons": qe.get("reasons") or [],
            })
        (archive_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    kept = [x for x in xs if str(x.get("slug") or "").strip().lower() not in drop and x.get("status") != "failed"]
    if key is None:
        raw = kept
    else:
        raw[key] = kept
    qp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

    if site_items.exists() and approved:
        for child in list(site_items.iterdir()):
            if child.is_dir() and child.name.lower() not in approved:
                shutil.rmtree(child)

    if ds_path.exists():
        ds["quarantined"] = []
        ds["quarantinedCount"] = 0
        ds_path.write_text(json.dumps(ds, ensure_ascii=False, indent=2), encoding="utf-8")

    res = {
        "approved": len(approved),
        "archived": sorted(drop),
        "archive_dir": str(archive_dir) if archive_dir else None,
        "queue_kept": len(kept),
    }
    print("ARCHIVE_OK:", json.dumps(res, ensure_ascii=False))
    return res

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "archive"
    if mode == "clean":
        prepare_clean_start()
    else:
        archive_rejected_after_run()
