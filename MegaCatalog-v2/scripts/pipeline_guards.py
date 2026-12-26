from scripts.paths_cfg import mc_data, mc_root, mc_dataset, mc_site
import json, os, pathlib, re, shutil, sys, urllib.request
from datetime import datetime, timezone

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


def normalize_product_name(x: str) -> str:
    """Нормализация названия продукта: нижний регистр, без разделителей."""
    return re.sub(r"[^a-z0-9а-яё]+", "", str(x or "").lower())


def domain_of(url: str) -> str:
    """Домен URL (lowercase, без www). Пустой для некорректных URL."""
    from urllib.parse import urlsplit
    try:
        netloc = urlsplit(str(url or "")).netloc.lower()
    except ValueError:
        return ""
    if "@" in netloc:
        netloc = netloc.split("@", 1)[1]
    host = netloc.split(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    return host


def is_independent_source(cand_url: str, product_url: str) -> bool:
    """Блок B: источник альтернативы не должен быть официальным источником
    самого продукта (иначе кандидат — функция/раздел продукта, не
    отдельный продукт).

    Неопределённость (нет URL) → False — недостаток данных не даёт
    права автоматически принимать альтернативу.
    """
    cand_dom = domain_of(cand_url)
    prod_dom = domain_of(product_url)
    if not cand_dom or not prod_dom:
        return False
    return cand_dom != prod_dom


def is_separate_product(
    name: str,
    item_name: str,
    cand_url: str = "",
    product_url: str = "",
) -> bool:
    """Блок B: name должен быть ОТДЕЛЬНЫМ продуктом.

    Проверка самостоятельности опирается на:
    1. идентичность названия — name не совпадает с item_name и не
       содержит его как подстроку (отсечка функций/разделов самого
       продукта, напр. «Roblox Studio» для «Roblox»);
    2. идентичность разработчика/источника — источник кандидата должен
       быть независимым от официального источника продукта
       (cand_url ≠ product_url по домену).

    При неопределённости (нет источника кандидата) — False
    (insufficient), а не автоматическое принятие: строковое совпадение
    недостаточно для подтверждения самостоятельности продукта.
    """
    n = normalize_product_name(name)
    p = normalize_product_name(item_name)
    if not n or not p:
        return False
    if n == p:
        return False
    if p in n:
        return False
    # Необходима идентичность источника: без URL кандидата и продукта
    # самостоятельность не доказана — insufficient, не автоматическое
    # принятие.
    if not cand_url or not product_url:
        return False
    if not is_independent_source(cand_url, product_url):
        return False
    return True


# Блок B: структурированная идентичность альтернативы.
# Поля заполняются только на основании источников; неизвестные значения
# нельзя придумывать.
_PRODUCT_TYPE_STANDALONE = "standalone_product"
# Типы, которые НЕ являются отдельным продуктом.
_NON_STANDALONE_TYPES = {
    "plan", "version", "tier", "subscription",
    "course", "library", "section", "feature", "tool_module",
}
# Значения relationship, допускающие принятие (при доказательствах).
_ACCEPTED_RELATIONSHIPS = {"independent", "same_vendor_independent"}


def validate_alternative_identity(
    alt: dict,
    item_name: str,
    product_vendor: str = "",
    product_url: str = "",
) -> tuple[str, str]:
    """Блок B: проверка идентичности альтернативы.

    Вход — структурированная альтернатива:
    {name, vendor, canonical_url, product_type, user_task,
     evidence: {source_url, quote}, relationship}.

    Возвращает (status, reason):
    - "accepted" — самостоятельный продукт с доказательствами;
    - "rejected" — функция/тариф/раздел основного продукта;
    - "insufficient" — недостаток данных (неизвестно, самостоятельный
      продукт или нет; название есть, доказательств нет).

    Правила (ТЗ доработки PR #162):
    - самостоятельный продукт другого разработчика — допустить при
      наличии доказательств;
    - самостоятельный продукт того же разработчика — допустить
      (один разработчик ≠ один продукт);
    - функция/тариф/версия/курс/библиотека/раздел сайта — отклонить;
    - неизвестно — insufficient; название без доказательств — insufficient.
    """
    if not isinstance(alt, dict):
        return "insufficient", "invalid_object"

    name = str(alt.get("name") or "").strip()
    if not name:
        return "insufficient", "missing_name"

    # 1. идентичность названия: точное совпадение — тот же продукт
    n = normalize_product_name(name)
    p = normalize_product_name(item_name)
    if p and n == p:
        return "rejected", "name_matches_product"

    # 2. тип: план/тариф/раздел — не отдельный продукт
    product_type = str(alt.get("product_type") or "").strip().lower()
    if product_type in _NON_STANDALONE_TYPES:
        return "rejected", f"non_standalone_type:{product_type}"

    # 3. неизвестный тип — недостаток данных, не автоматическое принятие
    if product_type != _PRODUCT_TYPE_STANDALONE:
        return "insufficient", f"product_type_unknown:{product_type or 'missing'}"

    # 3b. подстрока названия продукта: при явном standalone_product это
    #     допустимо (линия продуктов того же разработчика, напр.
    #     «Duolingo ABC» для «Duolingo») — самостоятельность подтверждается
    #     типом и доказательствами, а не только названием.

    # 4. доказательства: цитата из источника обязательна
    evidence = alt.get("evidence") or {}
    if not isinstance(evidence, dict):
        return "insufficient", "invalid_evidence"
    quote = str(evidence.get("quote") or "").strip()
    source_url = str(evidence.get("source_url") or "").strip()
    if not quote or len(quote) < 10:
        return "insufficient", "missing_evidence_quote"
    if not source_url:
        return "insufficient", "missing_evidence_source"

    # 5. источник должен подтверждать, что это отдельный продукт:
    #    если источник — официальный сайт основного продукта, а тип
    #    не явно standalone — недостаток доказательств.
    if product_url and is_independent_source(source_url, product_url) is False:
        # официальный источник продукта: допустимо только для явно
        # отдельного продукта того же разработчика с явным evidence
        relationship = str(alt.get("relationship") or "").strip().lower()
        if relationship and relationship not in _ACCEPTED_RELATIONSHIPS:
            return "insufficient", "official_source_no_independent_relationship"

    # 6. relationship: unknown — insufficient (не придумывать)
    relationship = str(alt.get("relationship") or "").strip().lower()
    if not relationship:
        return "insufficient", "relationship_unknown"

    return "accepted", "standalone_product_with_evidence"


def build_alternative_identity(
    *,
    name: str,
    vendor: str = "",
    canonical_url: str = "",
    product_type: str = "",
    user_task: str = "",
    evidence_source_url: str = "",
    evidence_quote: str = "",
    relationship: str = "",
) -> dict:
    """Собрать структурированную идентичность альтернативы.

    Значения берутся только из источников; пустые значения остаются
    пустыми — не придумывать.
    """
    return {
        "name": str(name or "").strip(),
        "vendor": str(vendor or "").strip(),
        "canonical_url": str(canonical_url or "").strip(),
        "product_type": str(product_type or "").strip(),
        "user_task": str(user_task or "").strip(),
        "evidence": {
            "source_url": str(evidence_source_url or "").strip(),
            "quote": str(evidence_quote or "").strip(),
        },
        "relationship": str(relationship or "").strip(),
    }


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

def probe_candidate_url(url: str, min_chars: int = 1200, timeout: int = 12) -> tuple[bool, str]:
    if not re.match(r"^https?://", (url or "").strip(), re.I):
        return (False, "invalid_scheme")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status >= 400:
                return (False, f"http_{resp.status}")
            body = resp.read(250_000).decode(resp.headers.get_content_charset() or "utf-8", errors="replace")
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).strip()
        if len(text) < min_chars:
            return (False, f"thin_page_{len(text)}")
        return (True, f"ok_{len(text)}")
    except Exception as exc:
        return (False, f"fetch_err_{type(exc).__name__}")

def _split_queue(raw):
    if isinstance(raw, list):
        return raw, None
    key = next((k for k in ("items", "queue", "candidates") if isinstance(raw.get(k), list)), None)
    return (raw[key] if key else []), key

def prepare_clean_start() -> dict:
    local = mc_data()
    rej_root = local / "rejected-runs"
    wiped = 0
    if rej_root.exists():
        for child in list(rej_root.iterdir()):
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
            wiped += 1
    rej_root.mkdir(parents=True, exist_ok=True)

    qp = local / "discovery" / "queue.json"
    removed_stale = 0
    if qp.exists():
        shutil.copy2(qp, qp.with_suffix(".json.bak"))
        raw = json.loads(qp.read_text(encoding="utf-8"))
        xs, key = _split_queue(raw)
        kept = [x for x in xs if x.get("status") not in {"failed", "processing"}]
        removed_stale = len(xs) - len(kept)
        if key is None:
            raw = kept
        else:
            raw[key] = kept
        qp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

    res = {"archive_wiped": wiped, "stale_queue_removed": removed_stale}
    print("CLEAN_START_OK:", json.dumps(res, ensure_ascii=False))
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
