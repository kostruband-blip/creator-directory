import json
import os
import re
import sys
from pathlib import Path
from research.gemini_dispatcher import generate_content

ALLOWED = {"entailed", "inconclusive", "contradicted"}

# Чанк размер для одного вызова generate_content. 8-10 claim на вызов keeps
# ответ в пределах max_output_tokens и предотвращает обрыв JSON для карточек
# с большим числом утверждений (25-40, как rask-ai).
CHUNK_SIZE = 9


# ISSUE-08: поля provenance, которые _row_for передаёт верификатору
# вместе с текстом фрагмента.
_PROVENANCE_KEYS = (
    "source_url", "final_url", "raw_response_id",
    "start_offset", "end_offset", "heading", "match_type",
)


def _row_for(c, ev_map):
    """FIX-EVIDENCE-01 (Блок C): row для семантической оценки.

    Все найденные фрагменты evidence_spans[] передаются на оценку (каждый
    фрагмент как отдельный элемент). ISSUE-08: для каждого фрагмента
    передается ПОЛНАЯ provenance (source_url, final_url, raw_response_id,
    offsets, heading, match_type) — а не только текст; model-верификатор
    видит, откуда и где взят фрагмент. Обратная совместимость: при наличии
    одного excerpt по старому контракту строка ведёт себя как раньше.
    """
    excerpts = []
    row_spans = []
    spans = c.get("evidence_spans")
    if isinstance(spans, list) and spans:
        for _sp in spans:
            if isinstance(_sp, dict):
                _q = _sp.get("normalized_quote") or _sp.get("original_quote")
                if _q and str(_q) not in excerpts:
                    excerpts.append(str(_q))
                if _q:
                    entry = {"quote": str(_q)}
                    for _k in _PROVENANCE_KEYS:
                        if _sp.get(_k) is not None:
                            entry[_k] = _sp.get(_k)
                    row_spans.append(entry)
            else:
                _q = _sp
                if _q and str(_q) not in excerpts:
                    excerpts.append(str(_q))
                    row_spans.append({"quote": str(_q)})
    for i in c.get("evidenceIds") or []:
        _ex = ev_map.get(i, "")
        if _ex and _ex not in excerpts:
            excerpts.append(_ex)
            row_spans.append({"quote": _ex})
    return {
        "id": c["id"],
        "cat": c["category"],
        "statement": c["statement"],
        "excerpt": " | ".join(excerpts),
        # FIX-EVIDENCE-01 (Блок C) + ISSUE-08: все найденные фрагменты с
        # полной provenance — для оценки model-верификатором.
        "evidence_spans": row_spans,
    }


def _parse_results(raw_text):
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw_text or "").strip())
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    items = parsed if isinstance(parsed, list) else (parsed.get("results") or [] if isinstance(parsed, dict) else [])
    by_id = {r["id"]: r for r in items if isinstance(r, dict) and r.get("id")}
    return by_id


# --- Evidence Recovery Fix #1: симметричная нормализация чисел ---
# Раньше statement «13 000» (пробел-разделитель) и excerpt «13,000»
# (запятая-разделитель) сравнивались как разные числа: regex ловил из
# «13 000» два токена {"13", "000"}, а из «13,000» один {"13000"} -> ложное
# missing_numbers_in_excerpt (abcmouse / qustodio, six-cards-03).
# `_strip_thousands` нормализует один числовой токен симметрично для обеих
# сторон. Разделитель + группа из 3 цифр — разделитель тысяч (удаляется);
# любое другое разделение — десятичная точка (не склеиваются цифры,
# «1,5» не становится «15»). Неизвестные/неоднозначные форматы —
# детерминированное значение (пробел + 3 цифры = тысячи по правилу RU).
_THOUSANDS_SEPS = (",", " ", "\u00a0")


def _strip_thousands(token: str) -> str:
    """Нормализовать числовой токен: разделители тысяч убраны, десятичные
    разделители приведены к точке. Пример: 13 000 / 13,000 / 13\u00a0000 ->
    13000; 1,5 / 1.5 / 1 5 -> 1.5; 13 000,50 -> 13000.50."""
    m = re.match(r"^(\d+)((?:[.,\s\u00a0]\d+)+)$", token)
    if not m:
        return token
    out = m.group(1)
    decimal = None
    for sep, grp in re.findall(r"([.,\s\u00a0])(\d+)", m.group(2)):
        if decimal is None and len(grp) == 3 and sep in _THOUSANDS_SEPS:
            # Разделитель тысяч: цифры идут к integer-части
            out += grp
        else:
            if decimal is None:
                decimal = "." + grp
            else:
                decimal += grp
    return out + (decimal or "")


def _normalize_numbers(text: str) -> set[str]:
    """Набор нормализованных числовых токены текста (statement/excerpt)."""
    return {_strip_thousands(t) for t in re.findall(r"\d+(?:[.,\s\u00a0]\d+)*", text or "")}


def _assess_one(c, rec, ev_map):
    cid = c["id"]
    verdict = rec.get("verdict") if rec.get("verdict") in ALLOWED else "inconclusive"
    reason = str(rec.get("reason") or "")
    ex_text = " ".join(ev_map.get(i, "") for i in c["evidenceIds"])
    ex_norm = _normalize_numbers(ex_text)
    st_norm = _normalize_numbers(c["statement"])
    missing_nums = sorted(st_norm - ex_norm)
    if verdict == "entailed" and missing_nums:
        verdict = "inconclusive"
        reason = f"missing_numbers_in_excerpt:{','.join(missing_nums)}"
    return {"verdict": verdict, "reason": reason}


def _read_existing(run_dir: Path) -> dict:
    out_path = run_dir / "semantic-assessments.json"
    if not out_path.exists():
        return {
            "model": None, "counts": {}, "assessments": {},
            # FIX-EVIDENCE-01 (Блок C): диагностические статусы
            # (not_assessed / assessment_failed) — не часть контракта
            # ClaimStatus, записываются отдельно.
            "diagnostics": {},
        }
    try:
        data = json.loads(out_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("assessments"), dict):
            return {
                "model": data.get("model"),
                "counts": data.get("counts") or {},
                "assessments": data["assessments"],
                "diagnostics": data.get("diagnostics") or {},
            }
    except (json.JSONDecodeError, OSError):
        pass
    return {
        "model": None, "counts": {}, "assessments": {},
        "diagnostics": {},
    }


def _save(out_path: Path, model, counts, assessments, diagnostics=None, coverage=None, evidence_records=None, claim_verification=None):
    out_path.write_text(
        json.dumps(
            {
                "model": model,
                "counts": counts,
                "assessments": assessments,
                # FIX-EVIDENCE-01 (Блок C): диагностические статусы и их
                # счётчики — отдельно от контракта ClaimStatus.
                "diagnostics": diagnostics or {},
                # Блок D: диагностика покрытия (ТЗ §6.3).
                "coverage": coverage or {},
                # Блок D: независимая проверка каждого доказательства.
                "evidence_verification": evidence_records or [],
                # Блок A: агрегированная проверка Claim по Evidence records
                # (адаптер между Evidence и editorial-lint).
                "claim_verification": claim_verification or {},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def build_verify_prompt(rows: list) -> str:
    """Промпт семантического верификатора (Evidence Recovery Fix #6).

    Уточнённое правило чисел: совпадение числового значения НЕ является
    подтверждением — проверяется весь смысл Claim (валюта, период, условия,
    ограничения). Жёсткая кодовая проверка чисел (`_assess_one`) сохраняется.
    Доказательная часть — excerpt (anchor), контекст в строку не попадает."""
    return (
        "For each item, check if statement is strictly entailed by the excerpt alone. "
        "Verify the FULL MEANING of the statement - currency, period, conditions and "
        "limitations - not just its numbers. A matching number alone is NOT confirmation: "
        "if the excerpt confirms the number but does not confirm the condition, period, "
        "currency or limitation that the statement claims, mark it inconclusive. "
        "Mark as inconclusive if statement adds any number, currency amount, UI menu path, "
        "or condition absent from excerpt, or if a single user review complaint is "
        "generalized as a universal fact about the product without attribution to a reviewer. "
        'Return JSON only: {"results":[{"id":"...","verdict":"entailed|inconclusive|contradicted","reason":"short Russian note"}]}\n'
        + json.dumps(rows, ensure_ascii=False)
    )


# Блок D: строгий подсчёт exact quote — присутствие полей evidence_spans
# само по себе НЕ доказывает прохождение точной проверки цитаты.
# Реальный результат проверки — match_type в evidence_spans:
# exact / normalized_exact = цитата прошла точную проверку.
_EXACT_MATCH_TYPES = ("exact", "normalized_exact")


def _norm_text(x: str) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip().lower()


def _content_fingerprint(text: str) -> str:
    """Хеш нормализованного содержимого — для dedup по содержимому,
    а не только по URL (§6.3: 10 одинаковых страниц ≠ 10 источников)."""
    import hashlib
    return hashlib.sha256(_norm_text(text).encode("utf-8")).hexdigest()


def _normalize_quote_text(x: str) -> str:
    """Техническая нормализация для проверки цитаты: пробелы, переносы
    строк, HTML-сущности, несущественные различия форматирования.
    Значение смысла не меняется, слова не дописываются."""
    import html as _html
    x = _html.unescape(str(x or ""))
    x = re.sub(r"\s+", " ", x)
    return x.strip().lower()


def _validate_quote(quote: str, source_text: str) -> str:
    """Проверка точности цитаты: цитата должна присутствовать в тексте
    источника после технической нормализации.

    Возвращает: passed / failed / not_checked (нет текста источника).
    Нормализация применяется к обеим сторонам: HTML-сущности, пробелы,
    переносы строк. Сравнение идёт и со сжатыми пробелами, и без
    пробелов (технические различия форматирования не считаются
    различием смысла).
    """
    if not quote:
        return "not_checked"
    if not source_text:
        return "not_checked"
    q_norm = _normalize_quote_text(quote)
    s_norm = _normalize_quote_text(source_text)
    if q_norm and q_norm in s_norm:
        return "passed"
    # технические различия форматирования (пробелы вокруг знаков)
    q_nospace = re.sub(r"\s+", "", q_norm)
    s_nospace = re.sub(r"\s+", "", s_norm)
    if q_nospace and q_nospace in s_nospace:
        return "passed"
    return "failed"


def _claim_exact_quote_verified(c: dict) -> bool:
    """Результат фактической проверки цитаты (match_type), не наличие поля."""
    for sp in c.get("evidence_spans") or []:
        if isinstance(sp, dict):
            if sp.get("match_type") in _EXACT_MATCH_TYPES:
                return True
        elif isinstance(sp, str) and sp:
            # старый контракт без match_type — строгая проверка невозможна
            continue
    return False


# --- Блок A: нормализация Evidence records в агрегированную проверку Claim --
# Адаптер между результатами проверки Eviddence (quote_validation /
# semantic_verification на записях доказательств) и редакционным
# контролем: claims не носят этих полей в production pipeline, они
# живут в Evidence records. Правила агрегирования (ТЗ A.4):Claim
# подтверждён только если ВСЕ его Evidence records прошли цитату
# (passed) и семантика entailed; любое failed/not_checked/
# contradicted/insufficient/неизвестное значение — безопасный отказ
# от подтверждения. Противоречивые вердикты не сводятся к первой
# или последней записи.
_QUOTE_OK_STATES = ("passed", "failed", "not_checked")
_SEMANTIC_OK_STATES = ("entailed", "contradicted", "insufficient", "not_checked")


def normalize_claim_verification(evidence_records: list[dict]) -> dict[str, dict]:
    """Агрегированная проверка Claim по Evidence records (Блок A).

    Возвращает claim_id -> {quote_validation, semantic_verification,
    evidence_count, confirmed, rejection_reason}. Записи без claim_id
    не привязываются к Claim (игнорируются). Неизвестные значения
    статусов трактуются как недостаточность подтверждения.
    """
    by_claim: dict[str, list[dict]] = {}
    for rec in evidence_records or []:
        if not isinstance(rec, dict):
            continue
        cid = rec.get("claim_id")
        if not cid:
            continue  # A12: без claim_id — не может быть привязана
        by_claim.setdefault(str(cid), []).append(rec)
    out: dict[str, dict] = {}
    for cid, recs in by_claim.items():
        q_states = [str(r.get("quote_validation") or "") for r in recs]
        s_states = [str(r.get("semantic_verification") or "") for r in recs]
        # Цитата: любой failed → failed; любой не-passed (включая
        # неизвестное) → not_checked; все passed → passed.
        if any(s == "failed" for s in q_states):
            q = "failed"
        elif all(s == "passed" for s in q_states):
            q = "passed"
        else:
            q = "not_checked"
        # Семантика: любой contradicted → contradicted; любой
        # insufficient → insufficient; любой не-entailed (включая
        # неизвестное) → not_checked; все entailed → entailed.
        if any(x == "contradicted" for x in s_states):
            s = "contradicted"
        elif any(x == "insufficient" for x in s_states):
            s = "insufficient"
        elif all(x == "entailed" for x in s_states):
            s = "entailed"
        else:
            s = "not_checked"
        confirmed = q == "passed" and s == "entailed"
        reason = None
        if not confirmed:
            if q == "failed":
                reason = "quote_validation_failed"
            elif q == "not_checked":
                reason = "quote_not_checked"
            elif s == "contradicted":
                reason = "semantic_contradicted"
            elif s == "insufficient":
                reason = "semantic_insufficient"
            else:
                reason = "semantic_not_checked"
        out[cid] = {
            "quote_validation": q,
            "semantic_verification": s,
            "evidence_count": len(recs),
            "confirmed": confirmed,
            "rejection_reason": reason,
        }
    return out


def claim_verification_for_claims(claims: list[dict],
                                 evidence_records: list[dict]) -> dict[str, dict]:
    """Нормализация для всех claims: без Evidence records → insufficient."""
    norm = normalize_claim_verification(evidence_records)
    out = dict(norm)
    for c in claims or []:
        cid = c.get("id")
        if cid and str(cid) not in out:
            out[str(cid)] = {
                "quote_validation": "not_checked",
                "semantic_verification": "not_checked",
                "evidence_count": 0,
                "confirmed": False,
                "rejection_reason": "no_evidence_records",
            }
    return out


# --- Блок B: восстановление текста источника по sourceVersionId --
def _resolve_source_version_text(versions: list[dict],
                                source_version_id: str):
    """Разрешить полный текст версии по sourceVersionId.

    Возвращает (full_text, status, reason, version). status:
    "ok" — версия найдена, текст доступен и хеш совпадает; иначе
    "not_checked" с причиной: source_version_id_missing /
    source_version_not_found / source_version_full_text_missing /
    source_version_integrity_error:duplicate_version_id /
    source_version_hash_mismatch. Отсутствующую версию НЕ подменяет
    текущим full_text источника и НЕ выбирает последнюю автоматически.
    """
    if not source_version_id:
        return "", "not_checked", "source_version_id_missing", None
    matches = [
        v for v in versions or []
        if isinstance(v, dict) and v.get("source_version_id") == source_version_id
    ]
    if not matches:
        return "", "not_checked", "source_version_not_found", None
    if len(matches) > 1:
        # Ошибка целостности: дублирующийся ID — не выбирать произвольно.
        return "", "not_checked",             "source_version_integrity_error:duplicate_version_id", None
    v = matches[0]
    text = str(v.get("full_text") or "")
    if not text:
        return "", "not_checked", "source_version_full_text_missing", v
    stored = str(v.get("content_hash") or "")
    if stored:
        # Блок B.5.4: хеш версии должен соответствовать её тексту.
        from research.research_engine import _content_sha256
        if stored != _content_sha256(text):
            return "", "not_checked", "source_version_hash_mismatch", v
    return text, "ok", None, v


def _span_source_version_id(claim: dict, span, src_id: str,
                            ev_by_id: dict) -> str:
    """Определить sourceVersionId для evidence-span (Блок B).

    Приоритет: явное поле span.source_version_id → связь span с
    Evidence record по sourceId + совпадению цитаты с excerpt.
    Нет однозначной связи — пустой ID (проверка not_checked, без
    угадывания версии).
    """
    if isinstance(span, dict) and span.get("source_version_id"):
        return str(span.get("source_version_id"))
    if isinstance(span, dict):
        quote = str(span.get("quote") or span.get("normalized_quote")
                    or span.get("original_quote") or "")
    else:
        quote = str(span or "")
    q_norm = _normalize_quote_text(quote)
    if not q_norm or not src_id:
        return ""
    matched: set[str] = set()
    for eid in claim.get("evidenceIds") or []:
        ev = ev_by_id.get(eid)
        if not isinstance(ev, dict):
            continue
        if ev.get("sourceId") != src_id:
            continue
        e_norm = _normalize_quote_text(str(ev.get("excerpt") or ""))
        if not e_norm:
            continue
        if q_norm in e_norm or e_norm in q_norm:
            svid = ev.get("sourceVersionId")
            if svid:
                matched.add(str(svid))
    if len(matched) == 1:
        return next(iter(matched))
    return ""


def _verify_evidence_records(bundle: dict, assessments: dict) -> list[dict]:
    """Блок D: независимая проверка каждого доказательства.

    Для каждого claim/evidence-span сохраняется: claim_id, source_id,
    quote, quote_validation (passed/failed/not_checked),
    semantic_verification (entailed/contradicted/insufficient/not_checked),
    content_hash (SHA-256 нормализованного полного доступного текста
    ИСТОЧНИКА — дедупликация по содержимому, а не по цитатам),
    quote_hash (SHA-256 нормализованной цитаты, для отслеживания
    совпадений цитат в разных источниках),
    source_urls (все исходные URL с таким содержимым),
    source_independence (unique/duplicate_content/unknown),
    rejection_reason.

    Дедупликация: (1) по URL — разные страницы одного домена с разным
    содержимым не объединяются, все URL сохраняются (история); (2) по
    содержимому — одинаковое содержимое с разных URL не считается
    независимым доказательством (duplicate_content).
    """
    import hashlib
    claims = bundle.get("claims") or []
    evidence = bundle.get("evidence") or []
    sources = bundle.get("sources") or []
    # Индекс Evidence records по id (Блок B: связь span → версия).
    ev_by_id = {e.get("id"): e for e in evidence if isinstance(e, dict) and e.get("id")}
    # Полный доступный текст источника теперь хешируется на уровне
    # source record (content_hash в dossier.sources, ТЗ блока C).
    # Совокупность excerpt НЕ используется как хеш источника: одна
    # страница с разными наборами цитат даёт один хеш, разные страницы
    # с одинаковым фрагментом — разные хеши.
    text_by_source: dict[str, str] = {}
    content_hash_by_source: dict[str, str] = {}
    content_hash_status_by_source: dict[str, str] = {}
    content_hash_version_by_source: dict[str, str] = {}
    # Блок B: индекс версий источника по source_version_id.
    versions_by_source: dict[str, list[dict]] = {}
    for s in sources:
        sid = s.get("id")
        if sid:
            ch = str(s.get("content_hash") or "")
            status = str(s.get("content_hash_status") or "unknown")
            content_hash_by_source[sid] = ch if status == "verified" else ""
            content_hash_status_by_source[sid] = status
            content_hash_version_by_source[sid] = str(
                s.get("content_hash_version") or "v1"
            )
            versions_by_source[sid] = list(s.get("versions") or [])
            if ch and status == "verified":
                text_by_source[sid] = str(s.get("full_text") or "")
    # sourceId по URL
    src_id_by_url = {s.get("url"): s.get("id") for s in sources}
    url_of_source = {s.get("id"): s.get("url") for s in sources if s.get("id")}

    # --- Дедупликация по содержимому на уровне source record ---
    # content_hash: SHA-256 от нормализованного полного доступного текста
    # источника, вычисленный на уровне source record (build_dossier).
    # Content count > 1 → duplicate_content: одинаковое содержимое с
    # разных URL не независимое доказательство. Если полного текста
    # нет — явный статус unknown (не хеш фрагментов выдавать за хеш
    # полного источника).
    source_content: dict[str, str] = dict(content_hash_by_source)
    content_counts: dict[str, int] = {}
    for h in source_content.values():
        if h:
            content_counts[h] = content_counts.get(h, 0) + 1
    # URL по content_hash (история источников сохраняется полностью)
    urls_by_content: dict[str, list[str]] = {}
    for sid, h in source_content.items():
        if h:
            urls_by_content.setdefault(h, []).append(url_of_source.get(sid) or sid)

    records: list[dict] = []
    for c in claims:
        cid = c.get("id")
        sem = assessments.get(cid) or {}
        verdict = sem.get("verdict")
        if verdict in ("entailed", "contradicted"):
            sem_status = verdict
        elif verdict == "inconclusive":
            sem_status = "insufficient"
        else:
            sem_status = "not_checked"
        spans = c.get("evidence_spans") or []
        if not spans and c.get("evidenceIds"):
            spans = [{"quote": evidence_id} for evidence_id in c["evidenceIds"]]
        for sp in spans:
            if isinstance(sp, dict):
                quote = sp.get("quote") or sp.get("normalized_quote") or sp.get("original_quote") or ""
                source_url = sp.get("source_url") or ""
            else:
                quote = str(sp or "")
                source_url = ""
            if not quote:
                continue
            quote_hash = hashlib.sha256(_normalize_quote_text(quote).encode("utf-8")).hexdigest()
            src_id = src_id_by_url.get(source_url) or ""
            # Блок B: восстановление текста по sourceVersionId. Не используем
            # актуальный full_text источника, если версия указывает на другую.
            versions = versions_by_source.get(src_id, [])
            svid = _span_source_version_id(c, sp, src_id, ev_by_id)
            version_text, v_status, v_reason, version = _resolve_source_version_text(
                versions, svid)
            version_resolution = "legacy_full_text"
            if versions or svid:
                # Источник с версиейми (production pipeline) — строго по
                # sourceVersionId. Исключение: источник без versions[]
                # (legacy single-version record) — текущий full_text.
                if v_status == "ok":
                    source_text = version_text
                    quote_validation = _validate_quote(quote, source_text)
                    content_hash = str(version.get("content_hash") or "") or source_content.get(src_id, "")
                    content_hash_status = str(version.get("content_hash_status") or "verified")
                    content_hash_version = str(version.get("content_hash_version") or "v1")
                    version_resolution = "source_version_id"
                    rejection_reason = None
                    if quote_validation == "failed":
                        rejection_reason = "quote_not_found_in_source"
                    elif sem_status in ("contradicted", "insufficient"):
                        rejection_reason = f"semantic_{sem_status}"
                else:
                    # Безопасный отказ: версия не найдена / ID отсутствует /
                    # хеш не совпадает — не подменяем текущим текстом.
                    source_text = ""
                    quote_validation = "not_checked"
                    content_hash = content_hash_by_source.get(src_id, "")
                    content_hash_status = content_hash_status_by_source.get(src_id, "unknown")
                    content_hash_version = content_hash_version_by_source.get(src_id, "v1")
                    version_resolution = f"not_checked:{v_reason}"
                    rejection_reason = v_reason
            elif src_id and text_by_source.get(src_id):
                # Legacy: источник без versions[] — один текущий текст.
                source_text = text_by_source.get(src_id, "")
                quote_validation = _validate_quote(quote, source_text)
                content_hash = source_content.get(src_id) or ""
                content_hash_status = content_hash_status_by_source.get(src_id, "unknown")
                content_hash_version = content_hash_version_by_source.get(src_id, "v1")
                rejection_reason = None
                if quote_validation == "failed":
                    rejection_reason = "quote_not_found_in_source"
                elif quote_validation == "not_checked":
                    rejection_reason = "source_text_unavailable"
                elif sem_status in ("contradicted", "insufficient"):
                    rejection_reason = f"semantic_{sem_status}"
            else:
                source_text = ""
                quote_validation = "not_checked"
                content_hash = source_content.get(src_id) or ""
                content_hash_status = content_hash_status_by_source.get(src_id, "unknown")
                content_hash_version = content_hash_version_by_source.get(src_id, "v1")
                rejection_reason = "source_text_unavailable"
            if content_hash and content_counts.get(content_hash, 0) > 1:
                independence = "duplicate_content"
            elif source_text:
                independence = "unique"
            else:
                independence = "unknown"
            records.append({
                "claim_id": cid,
                "source_id": src_id or source_url,
                "quote": quote,
                "quote_validation": quote_validation,
                "semantic_verification": sem_status,
                "source_version_id": svid or "",
                "version_resolution": version_resolution,
                "content_hash": content_hash,
                "content_hash_status": content_hash_status,
                "content_hash_version": content_hash_version,
                "quote_hash": quote_hash,
                "source_urls": sorted(set(urls_by_content.get(content_hash, [])) - {""}) or ([source_url] if source_url else []),
                "source_independence": independence,
                "rejection_reason": rejection_reason,
            })
    return records


def _coverage_diagnostics(bundle: dict, assessments: dict, diagnostics: dict) -> dict:
    """Блок D: диагностика покрытия (ТЗ §6.3, §6.2, доработка PR #162).

    Фиксирует по каждой секции: requested_pages, successful_pages,
    unique_usable_pages, rejected_pages, extracted_claims, quote_passed,
    semantic_entailed, semantic_contradicted, insufficient_claims,
    insufficient_reasons, status. Разделяет состояния §6.2 и категории
    причин недостаточности: source_unavailable, sparse_sources,
    section_unsupported, conflicting_sources, partially_supported.
    Дedup по уникальным пригодным источникам и по уникальному
    содержимому (хеш), а не только по URL.
    """
    claims = bundle.get("claims") or []
    sources = bundle.get("sources") or []
    evidence = bundle.get("evidence") or []
    fetch_results = bundle.get("fetchResults") or bundle.get("fetch_results") or []
    requested_urls = {s.get("url") for s in sources if s.get("url")}
    usable_urls = set()
    for c in claims:
        for u in (c.get("sourceUrls") or []):
            if u:
                usable_urls.add(u)

    # Счётчики страниц: от запрошенных к пригодным.
    if fetch_results:
        requested_pages = len(fetch_results)
        rejected_pages = sum(
            1 for fr in fetch_results
            if isinstance(fr, dict) and fr.get("content_status") not in (None, "valid_content")
        )
        successful_pages = len(usable_urls)
    else:
        requested_pages = len(requested_urls)
        rejected_pages = 0
        successful_pages = len(usable_urls)

    # Уникальное содержимое: проверенные content_hash источников с
    # валидным полным текстом (ТЗ §3). Не используем объединённые
    # excerpt: одинаковые excerpt не доказывают одинаковое содержимое,
    # разные excerpt не доказывают разные страницы. Разделяем
    # уникальные URL и уникальное содержимое (хеш).
    content_hashes = {
        str(s.get("content_hash"))
        for s in sources
        if s.get("content_hash") and s.get("content_hash_status") == "verified"
        and s.get("full_text")
    }

    sections: dict[str, dict] = {}
    for c in claims:
        cat = c.get("category") or "unknown"
        sec = sections.setdefault(cat, {
            "claims": 0, "exact_quote_passed": 0,
            "evidence_present": 0,
            "semantic_verified": 0, "semantic_insufficient": 0,
            "contradicted": 0, "reasons": [],
        })
        sec["claims"] += 1
        has_evidence = bool(c.get("evidence_spans")) or bool(c.get("evidenceIds"))
        if has_evidence:
            sec["evidence_present"] += 1
        exact_ok = _claim_exact_quote_verified(c)
        if exact_ok:
            sec["exact_quote_passed"] += 1
        rec = assessments.get(c.get("id"))
        if rec:
            verdict = rec.get("verdict")
            if verdict == "entailed":
                sec["semantic_verified"] += 1
            elif verdict == "contradicted":
                sec["contradicted"] += 1
                sec["semantic_insufficient"] += 1
            else:
                sec["semantic_insufficient"] += 1
        diag = diagnostics.get(c.get("id"))
        if diag and diag.get("status") in ("not_assessed", "assessment_failed"):
            sec["semantic_insufficient"] += 1
            reason = diag.get("reason", diag.get("status"))
            if reason not in sec["reasons"]:
                sec["reasons"].append(f"{diag.get('status')}:{reason}")
        elif rec and rec.get("reason") and len(rec.get("reason", "")) > 0:
            if rec.get("reason") not in sec["reasons"]:
                sec["reasons"].append(str(rec["reason"])[:120])
        if not exact_ok:
            if not has_evidence:
                if "no_exact_quote_evidence" not in sec["reasons"]:
                    sec["reasons"].append("no_exact_quote_evidence")
            elif "exact_quote_not_verified" not in sec["reasons"]:
                sec["reasons"].append("exact_quote_not_verified")

    # section_diagnostics с категориями причин недостаточности.
    section_diagnostics: dict[str, dict] = {}
    for cat in sorted(sections):
        sec = sections[cat]
        if sec["claims"] == 0:
            status = "unsupported"
        elif sec["semantic_verified"] == 0:
            status = "unsupported"
        elif sec["semantic_insufficient"] > 0:
            status = "partially_supported"
        else:
            status = "supported"
        reasons = list(sec["reasons"])
        if status == "unsupported" and sec["claims"] == 0:
            reasons.append("section_unsupported")
        elif status == "partially_supported":
            reasons.append("partially_supported")
        section_diagnostics[cat] = {
            "section": cat,
            "requested_pages": requested_pages,
            "successful_pages": successful_pages,
            "unique_usable_pages": len(usable_urls),
            "rejected_pages": rejected_pages,
            "extracted_claims": sec["claims"],
            "quote_passed": sec["exact_quote_passed"],
            "semantic_entailed": sec["semantic_verified"],
            "semantic_contradicted": sec["contradicted"],
            "insufficient_claims": sec["semantic_insufficient"],
            "insufficient_reasons": reasons,
            "status": status,
        }

    insufficient_sections = []
    for cat in sorted(sections):
        sec = sections[cat]
        if sec["claims"] == 0:
            insufficient_sections.append({
                "section": cat,
                "status": "insufficient_evidence",
                "reason": f"No confirmed claims for section '{cat}'",
            })
        elif sec["semantic_verified"] == 0:
            insufficient_sections.append({
                "section": cat,
                "status": "insufficient_evidence",
                "reason": f"Claims exist for '{cat}' but none passed semantic verification",
            })

    # Состояние §6.2: разделение причин недостаточности.
    conflict_claims = sum(1 for c in claims if c.get("conflictingClaimIds"))
    if not requested_urls:
        overall_state = "sources_not_found"
    elif not usable_urls:
        overall_state = "sources_unavailable"
    elif len(usable_urls) <= 1:
        overall_state = "sources_fetched_low_info"
    elif conflict_claims > 0:
        overall_state = "sources_conflicting"
    elif insufficient_sections:
        overall_state = "sources_partially_confirm"
    else:
        overall_state = "sources_confirm"

    # Категории причин недостаточности (§6.2, доработка PR #162).
    insufficient_reasons: list[str] = []
    if overall_state in ("sources_not_found", "sources_unavailable"):
        insufficient_reasons.append("source_unavailable")
    if overall_state == "sources_fetched_low_info":
        insufficient_reasons.append("sparse_sources")
    if overall_state == "sources_conflicting":
        insufficient_reasons.append("conflicting_sources")
    if overall_state == "sources_partially_confirm":
        insufficient_reasons.append("partially_supported")
    if insufficient_sections:
        insufficient_reasons.append("section_unsupported")

    return {
        "state": overall_state,
        "requested_urls": len(requested_urls),
        "usable_unique_urls": len(usable_urls),
        "usable_unique_content_hashes": len(content_hashes),
        "sections": sections,
        "section_diagnostics": section_diagnostics,
        "insufficient_sections": insufficient_sections,
        "insufficient_reasons": insufficient_reasons,
        "conflicting_claims": conflict_claims,
        "note": "Не используйте общее количество URL как показатель качества. "
                "Учитываются уникальные пригодные источники и уникальное "
                "содержимое (хеш).",
    }


def _finalize_diagnostics(pending: list, assessments: dict, diagnostics: dict) -> tuple[dict, dict]:
    """FIX-EVIDENCE-01 (Блок C): финальная разметка диагностических статусов.

    Claim, которые не дошли до оценки в этом прогоне, получают статус
    not_assessed; claimed с оценкой остаются в assessments (контракт
    ClaimStatus не меняется). Возвращает (diagnostics, diag_counts).
    """
    for c in pending:
        if c["id"] not in assessments and c["id"] not in diagnostics:
            diagnostics[c["id"]] = {"status": "not_assessed", "reason": "not_attempted"}
    diag_counts = {}
    for d in diagnostics.values():
        diag_counts[d["status"]] = diag_counts.get(d["status"], 0) + 1
    return diagnostics, diag_counts


def verify_run_dir(run_dir: Path, force: bool = False) -> Path:
    bundle = json.loads((run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    claims = bundle.get("claims") or []
    ev_map = {e["id"]: e["excerpt"] for e in bundle["evidence"]}

    out_path = run_dir / "semantic-assessments.json"
    if force:
        # Принудительный пересчёт: не читать старые вердикты.
        # diagnostics ключ обязателен (BLOCKER-04: ранее force=True
        # падал на отсутствующем ключе state["diagnostics"]).
        state = {"model": None, "counts": {}, "assessments": {}, "diagnostics": {}}
    else:
        state = _read_existing(run_dir)

    assessments = state["assessments"]
    counts = dict(state["counts"])
    diagnostics = dict(state["diagnostics"])
    pending = [c for c in claims if c["id"] not in assessments]
    model_used = state["model"]

    if not pending:
        # Блок D: даже при полной оценке покрываем диагностику покрытия
        # и проверку доказательств.
        coverage = _coverage_diagnostics(bundle, assessments, diagnostics)
        evidence_records = _verify_evidence_records(bundle, assessments)
        claim_verification = claim_verification_for_claims(claims, evidence_records)
        _save(out_path, model_used, counts, assessments, diagnostics, coverage,
              evidence_records, claim_verification)
        print(
            f"{run_dir.parent.parent.name} ({run_dir.name}): all claims already assessed "
            f"({len(assessments)}) coverage_state={coverage['state']} -> {out_path.name}",
            flush=True,
        )
        return out_path

    # Разбиваем на чанки, вызываем generate_content и сохраняем после
    # каждого успешного чанка. Частичный сбой чанка не роняет весь прогон:
    # уже оцененные claim остаются, добираются только отсутствующие.
    for start in range(0, len(pending), CHUNK_SIZE):
        chunk = pending[start : start + CHUNK_SIZE]
        rows = [_row_for(c, ev_map) for c in chunk]
        prompt = build_verify_prompt(rows)
        try:
            res = generate_content(
                prompt,
                temperature=0.0,
                max_output_tokens=4096,
                system_instruction="Return valid JSON only.",
            )
        except Exception as exc:
            # FIX-EVIDENCE-01 (Блок C): сбой чанка не роняет прогон —
            # claim чанка отмечены assessment_failed (диагностика, не
            # ClaimStatus), остальные чанки продолжаются.
            for c in chunk:
                diagnostics[c["id"]] = {
                    "status": "assessment_failed",
                    "reason": f"chunk_error:{type(exc).__name__}:{str(exc)[:200]}",
                }
            _save(out_path, model_used, counts, assessments, diagnostics)
            print(
                f"{run_dir.parent.parent.name} ({run_dir.name}): chunk "
                f"{start // CHUNK_SIZE + 1} error {type(exc).__name__} — "
                f"claims чанка отмечены assessment_failed",
                flush=True,
            )
            continue
        model_used = res.get("model") or model_used
        by_id = _parse_results(res.get("text", ""))

        chunk_ok = 0
        for c in chunk:
            rec = by_id.get(c["id"])
            if rec is None:
                # В этом чанке этот claim не вернулся — пропускаем (остаётся pending
                # для следующего запуска / попытки). Не ставим fabricated verdict.
                diagnostics[c["id"]] = {
                    "status": "assessment_failed",
                    "reason": "no_verdict_in_chunk",
                }
                continue
            assessments[c["id"]] = _assess_one(c, rec, ev_map)
            verdict = assessments[c["id"]]["verdict"]
            counts[verdict] = counts.get(verdict, 0) + 1
            chunk_ok += 1

        # Сохраняем после каждого успешного чанка (добор при повторе).
        _save(out_path, model_used, counts, assessments, diagnostics)
        print(
            f"{run_dir.parent.parent.name} ({run_dir.name}): chunk "
            f"{start // CHUNK_SIZE + 1} ({len(chunk)} claims, {chunk_ok} assessed) "
            f"-> {out_path.name}",
            flush=True,
        )

    # FIX-EVIDENCE-01 (Блок C): claim, которые не дошли до оценки в этом
    # прогоне, получают диагностический статус not_assessed.
    diagnostics, diag_counts = _finalize_diagnostics(pending, assessments, diagnostics)
    # Блок D: диагностика покрытия (ТЗ §6.3) и проверка доказательств.
    coverage = _coverage_diagnostics(bundle, assessments, diagnostics)
    evidence_records = _verify_evidence_records(bundle, assessments)
    claim_verification = claim_verification_for_claims(claims, evidence_records)
    _save(out_path, model_used, counts, assessments, diagnostics, coverage,
          evidence_records, claim_verification)
    print(
        f"{run_dir.parent.parent.name} ({run_dir.name}): model={model_used} "
        f"counts={counts} assessed={len(assessments)} diagnostics={diag_counts} "
        f"coverage_state={coverage['state']} -> {out_path.name}",
        flush=True,
    )
    return out_path


def main() -> None:
    argv = sys.argv[1:]
    force = "--reverify" in argv
    slugs = [a for a in argv if a != "--reverify"] or ["rev", "shotcut", "veed-io"]
    base = Path(os.environ.get("MC_DATA") or (Path(os.environ["LOCALAPPDATA"]) / "MegaCatalog-v2")) / "research"
    for slug in slugs:
        runs = sorted((base / slug / "gemini-runs").iterdir())
        if runs:
            verify_run_dir(runs[-1], force=force)


if __name__ == "__main__":
    main()
