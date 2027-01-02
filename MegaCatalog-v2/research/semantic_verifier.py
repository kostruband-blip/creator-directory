import json
import os
import re
import sys
from pathlib import Path
from research.gemini_dispatcher import generate_content
from scripts.atomic_io import atomic_replace
from research.semantic_summary import summarize_assessments

ALLOWED = {"entailed", "inconclusive", "contradicted"}

# Файл машинного кода сбоя верификатора (читает run-draft-pipeline.mjs). Без текста исключений.
ERROR_FILE_NAME = "semantic-verifier-error.json"
UNKNOWN_ERROR_CODE = "unknown"
# Точные классы исключений (сравнение `type(exc) is ...`). Реальные сбои gemini_dispatcher
# уходят наружу как RuntimeError("All carousel cells failed") и RuntimeError("No ... keys/models").
SAFE_ERROR_TYPES = frozenset({TimeoutError, OSError, ValueError, RuntimeError, KeyError, json.JSONDecodeError})
SAFE_ERROR_CODES = ("TimeoutError", "OSError", "ValueError", "RuntimeError", "KeyError", "JSONDecodeError", "unknown")


def error_code_for(exc: BaseException) -> str:
    """Код из закрытого списка по точному типу исключения; иначе unknown. Текст не используется."""
    t = type(exc)
    return t.__name__ if t in SAFE_ERROR_TYPES else UNKNOWN_ERROR_CODE


def _clear_error_code(run_dir: Path) -> None:
    try:
        (run_dir / ERROR_FILE_NAME).unlink()
    except FileNotFoundError:
        pass


def _write_error_code(run_dir: Path, code: str) -> None:
    safe = code if code in SAFE_ERROR_CODES else UNKNOWN_ERROR_CODE
    atomic_replace(run_dir / ERROR_FILE_NAME, json.dumps({"code": safe}).encode("utf-8"))


def _write_error_code_quietly(run_dir: Path, code: str) -> None:
    try:
        _write_error_code(run_dir, code)
    except OSError:
        pass  # каталога запуска нет: пайплайн прочитает unknown


def _finalize_error_state(run_dir: Path, assessments: dict, failure_code) -> None:
    """Пригодный вердикт есть — файла ошибки нет. Иначе — код первого сбоя (или unknown)."""
    if assessments:
        _clear_error_code(run_dir)
    else:
        _write_error_code(run_dir, failure_code or UNKNOWN_ERROR_CODE)


def latest_run_dir(runs_root: Path):
    """Тот же выбор, что в run-draft-pipeline.mjs: последний по имени каталог с evidence-store-bundle.json."""
    if not runs_root.is_dir():
        return None
    names = sorted(p.name for p in runs_root.iterdir() if (p / "evidence-store-bundle.json").is_file())
    return runs_root / names[-1] if names else None

# Чанк размер для одного вызова generate_content. 8-10 claim на вызов keeps
# ответ в пределах max_output_tokens и предотвращает обрыв JSON для карточек
# с большим числом утверждений (25-40, как rask-ai).
CHUNK_SIZE = 9


# ISSUE-08: поля provenance, которые _row_for передаёт верификатору
# вместе с текстом фрагмента.
_PROVENANCE_KEYS = (
    "source_url", "final_url", "raw_response_id",
    "start_offset", "end_offset", "heading", "match_type",
    "request_id", "run_id", "material_id", "body_sha256", "raw_http",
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
    by_id: dict = {}
    ambiguous: set = set()
    for r in items:
        if not isinstance(r, dict) or not r.get("id"):
            continue
        rid = r["id"]
        if rid in by_id:
            if _canon(by_id[rid]) != _canon(r):
                ambiguous.add(rid)
            continue
        by_id[rid] = r
    # Неоднозначный ответ (разные результаты для одного id) не выбирается ни первым,
    # ни последним: id остаётся без вердикта и уходит в дозапрос (fail-closed).
    for rid in ambiguous:
        by_id.pop(rid, None)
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


def _save(out_path: Path, model, counts, assessments, diagnostics=None, claim_ids=None):
    """Атомарная запись штатным scripts.atomic_io.atomic_replace (tmp -> fsync -> os.replace).

    При ошибке записи исключение поднимается до os.replace: на диске остаётся прежний
    файл целиком (старые вердикты и история), частичного JSON не возникает.

    claim_ids — уникальные id claim текущего bundle. Если переданы, пишутся согласованные
    счётчики claim_count / unassessed_count / assessment_failed_count (см. semantic_summary).
    """
    payload = {
        "model": model,
        "counts": counts,
        "assessments": assessments,
        # FIX-EVIDENCE-01 (Блок C): диагностические статусы и их
        # счётчики — отдельно от контракта ClaimStatus.
        "diagnostics": diagnostics or {},
    }
    if claim_ids is not None:
        summary = summarize_assessments(claim_ids, payload)
        payload["claim_count"] = summary["claim_count"]
        payload["unassessed_count"] = summary["unassessed_count"]
        payload["assessment_failed_count"] = summary["assessment_failed_count"]
    data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    if not atomic_replace(out_path, data):
        print(f"SEMANTIC_SAVE_DURABILITY_UNCONFIRMED file={out_path.name}", flush=True)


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


# Поле записи claim, в котором хранятся предыдущие неуспешные попытки (формат записи Discovery attempts).
ATTEMPT_KEY = "attempts"
# Причина для claim, у которого конфликтуют повторы в bundle и нет валидного вердикта.
CONFLICT_REASON = "conflicting_duplicate_claim"


def _canon(rec) -> str:
    return json.dumps(rec, ensure_ascii=False, sort_keys=True)


def _valid_verdict(rec) -> bool:
    """Итоговый вердикт по контракту: dict, verdict из ALLOWED и строковый reason.

    assessment_failed и прочие диагностические статусы валидным итогом не считаются.
    """
    return isinstance(rec, dict) and rec.get("verdict") in ALLOWED and isinstance(rec.get("reason"), str)


def _history_from(prior) -> list:
    """Попытки, переносимые из записи prior: её прежняя история и сама неуспешная запись."""
    if not isinstance(prior, dict):
        return []
    history = list(prior.get(ATTEMPT_KEY) or [])
    if prior.get("status") == "assessment_failed":
        history.append({k: v for k, v in prior.items() if k != ATTEMPT_KEY})
    return history


def _attach(rec: dict, prior) -> dict:
    """Добавляет историю попыток в запись claim; актуальные поля rec не меняются."""
    history = list(rec.get(ATTEMPT_KEY) or []) + _history_from(prior)
    return {**rec, ATTEMPT_KEY: history} if history else rec


def _unique_claims(claims: list) -> tuple[list, int, set]:
    """Один claim на claim_id. Возвращает (claim, число повторов, id с конфликтом).

    Одинаковые повторы не создают новых записей и не учитываются дважды. Повторы с
    различающимся содержимым не выбираются произвольно: их id помечаются конфликтом.
    """
    by_id: dict = {}
    order: list = []
    conflicts: set = set()
    repeats = 0
    for c in claims:
        cid = c["id"]
        if cid not in by_id:
            by_id[cid] = c
            order.append(cid)
            continue
        repeats += 1
        if _canon(by_id[cid]) != _canon(c):
            conflicts.add(cid)
    return [by_id[i] for i in order], repeats, conflicts


def _counts_of(assessments: dict, ids: list) -> dict:
    """counts пересчитываются из валидных вердиктов текущих уникальных claim (без накопления)."""
    counts: dict = {}
    for cid in ids:
        rec = assessments.get(cid)
        if _valid_verdict(rec):
            counts[rec["verdict"]] = counts.get(rec["verdict"], 0) + 1
    return counts


# Размер группы одного дозапроса для утверждений, по которым батч не вернул вердикт.
RETRY_GROUP_SIZE = 5


def _json_parses(raw_text) -> bool:
    """Диагностика первопричины: парсится ли ответ модели как JSON (после снятия ```).

    Разбор ответа не меняется: _parse_results по-прежнему возвращает {} при ошибке.
    """
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw_text or "").strip())
    if not raw:
        return False
    try:
        json.loads(raw)
    except json.JSONDecodeError:
        return False
    return True


def _retry_missing_verdicts(missing: list, ev_map: dict, errors: list | None = None) -> tuple[dict, str | None, dict]:
    """Ровно один уровень дозапроса для пропущенных в батче claim.

    Пропущенные claim отправляются группами по <= RETRY_GROUP_SIZE; в промпт
    явно вписан список требуемых claim_id. Возвращаются: вердикты только по
    запрошенным id, модель и retry_causes для id без вердикта
    (retry_exception:<Тип> | retry_json_decode_error | retry_missing_id).
    Сбой или неполный ответ дозапроса не запускает второй уровень: claim
    остаются без вердикта (fail-closed, фиктивных entailed нет).
    """
    got: dict = {}
    causes: dict = {}
    model = None
    for start in range(0, len(missing), RETRY_GROUP_SIZE):
        group = missing[start : start + RETRY_GROUP_SIZE]
        ids = [c["id"] for c in group]
        rows = [_row_for(c, ev_map) for c in group]
        prompt = (
            build_verify_prompt(rows)
            + "\nRequired claim ids: return exactly one result for each of these ids: "
            + json.dumps(ids, ensure_ascii=False)
        )
        try:
            res = generate_content(
                prompt,
                temperature=0.0,
                max_output_tokens=4096,
                system_instruction="Return valid JSON only.",
            )
        except Exception as exc:
            if errors is not None:
                errors.append(error_code_for(exc))
            for cid in ids:
                causes[cid] = f"retry_exception:{type(exc).__name__}"
            continue
        model = res.get("model") or model
        raw = res.get("text", "")
        parsed = _parse_results(raw)
        fallback_cause = "retry_missing_id" if _json_parses(raw) else "retry_json_decode_error"
        for cid in ids:
            if cid in parsed:
                got[cid] = parsed[cid]
            else:
                causes[cid] = fallback_cause
    return got, model, causes


def verify_run_dir(run_dir: Path, force: bool = False) -> Path:
    _clear_error_code(run_dir)
    bundle = json.loads((run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    # AUD-09: schema gate до использования содержимого.
    from scripts.schema_version import validate_artifact_version
    validate_artifact_version(bundle, "evidence-store")
    claims, repeats, conflicts = _unique_claims(bundle.get("claims") or [])
    ids = [c["id"] for c in claims]
    claim_ids = set(ids)
    from research.source_materials import trusted_claim_ids
    trusted, source_diagnostics = trusted_claim_ids(bundle, run_dir)
    if any(c["id"] not in trusted for c in claims):
        # Before reading cached verdicts or invoking any model. Historical
        # artifacts are not rewritten into apparently verified new artifacts.
        raise ValueError("source_materials_unverified: refetch required before semantic reuse")
    ev_map = {e["id"]: e["excerpt"] for e in bundle["evidence"]}

    out_path = run_dir / "semantic-assessments.json"
    if force:
        # Принудительный пересчёт: не читать старые вердикты.
        state = {"model": None, "counts": {}, "assessments": {}, "diagnostics": {}}
    else:
        state = _read_existing(run_dir)

    # Нормализация состояния: сохраняются только валидные вердикты текущих claim;
    # чужие claim_id (нет в bundle) отбрасываются и в assessments, и в diagnostics.
    raw_assessments = state["assessments"]
    assessments = {cid: raw_assessments[cid] for cid in ids if _valid_verdict(raw_assessments.get(cid))}
    foreign_dropped = len([k for k in raw_assessments if k not in claim_ids])
    diagnostics = {k: v for k, v in state["diagnostics"].items() if k in claim_ids}
    normalized = foreign_dropped > 0 or len(diagnostics) != len(state["diagnostics"])
    for cid in ids:
        if cid in assessments and cid in diagnostics:
            # Неуспешная запись при валидном вердикте переносится в историю попыток.
            assessments[cid] = _attach(assessments[cid], diagnostics.pop(cid))
            normalized = True
    for cid in ids:
        if cid not in conflicts or cid in assessments:
            continue  # валидный вердикт при конфликте повторов остаётся нетронутым
        prior = diagnostics.get(cid)
        if isinstance(prior, dict) and prior.get("reason") == CONFLICT_REASON:
            continue  # та же причина уже записана: новую попытку не добавляем
        diagnostics[cid] = _attach({"status": "assessment_failed", "reason": CONFLICT_REASON}, prior)
        normalized = True

    counts = _counts_of(assessments, ids)
    if counts != state["counts"]:
        normalized = True
    model_used = state["model"]
    # Конфликтующие повторы без валидного вердикта в модель не отправляются.
    pending = [c for c in claims if c["id"] not in assessments and c["id"] not in conflicts]
    failure_code = None  # код первого сбоя чанка/дозапроса в этом прогоне
    summary = (f"dropped_foreign={foreign_dropped} duplicate_claims={repeats} "
               f"conflicting_claims={len(conflicts)}")

    if not pending:
        if normalized:
            _save(out_path, model_used, counts, assessments, diagnostics, claim_ids=ids)
        _finalize_error_state(run_dir, assessments, failure_code)
        print(
            f"{run_dir.parent.parent.name} ({run_dir.name}): all claims already assessed "
            f"({len(assessments)}) {summary} -> {out_path.name}",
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
            failure_code = failure_code or error_code_for(exc)
            # FIX-EVIDENCE-01 (Блок C): сбой чанка не роняет прогон —
            # claim чанка отмечены assessment_failed (диагностика, не
            # ClaimStatus), остальные чанки продолжаются.
            for c in chunk:
                cid = c["id"]
                diagnostics[cid] = _attach(
                    {"status": "assessment_failed",
                     "reason": f"chunk_error:{type(exc).__name__}:{str(exc)[:200]}"},
                    diagnostics.get(cid),
                )
            _save(out_path, model_used, _counts_of(assessments, ids), assessments, diagnostics, claim_ids=ids)
            print(
                f"{run_dir.parent.parent.name} ({run_dir.name}): chunk "
                f"{start // CHUNK_SIZE + 1} error {type(exc).__name__} — "
                f"claims чанка отмечены assessment_failed",
                flush=True,
            )
            continue
        model_used = res.get("model") or model_used
        raw_text = res.get("text", "")
        by_id = _parse_results(raw_text)
        batch_json_ok = _json_parses(raw_text)

        # Батч без вердикта для части claim (включая битый JSON -> {}):
        # ровно один уровень дозапроса только для пропущенных, если в чанке
        # больше одного claim. Ответ дозапроса второго уровня не запускает.
        missing = [c for c in chunk if c["id"] not in by_id]
        retry_causes = {}
        if missing and len(chunk) > 1:
            retry_errors: list = []
            retry_by_id, retry_model, retry_causes = _retry_missing_verdicts(missing, ev_map, errors=retry_errors)
            if retry_errors:
                failure_code = failure_code or retry_errors[0]
            by_id = {**by_id, **retry_by_id}
            model_used = retry_model or model_used

        chunk_ok = 0
        for c in chunk:
            cid = c["id"]
            rec = by_id.get(cid)
            if rec is None:
                # Не ставим fabricated verdict; первопричина сохраняется отдельно.
                # Предыдущие попытки этой записи сохраняются, новая добавляется.
                diag = {
                    "status": "assessment_failed",
                    "reason": "no_verdict_in_chunk",
                    "initial_cause": "missing_id_in_chunk" if batch_json_ok else "json_decode_error",
                }
                if cid in retry_causes:
                    diag["retry_cause"] = retry_causes[cid]
                diagnostics[cid] = _attach(diag, diagnostics.get(cid))
                continue
            # Успешный результат становится актуальным; прежний assessment_failed — в историю.
            assessments[cid] = _attach(_assess_one(c, rec, ev_map), diagnostics.pop(cid, None))
            chunk_ok += 1

        # Сохраняем после каждого успешного чанка (добор при повторе).
        _save(out_path, model_used, _counts_of(assessments, ids), assessments, diagnostics, claim_ids=ids)
        print(
            f"{run_dir.parent.parent.name} ({run_dir.name}): chunk "
            f"{start // CHUNK_SIZE + 1} ({len(chunk)} claims, {chunk_ok} assessed) "
            f"-> {out_path.name}",
            flush=True,
        )

    # FIX-EVIDENCE-01 (Блок C): claim, которые не дошли до оценки в этом
    # прогоне, получают диагностический статус not_assessed.
    diagnostics, diag_counts = _finalize_diagnostics(pending, assessments, diagnostics)
    counts = _counts_of(assessments, ids)
    _save(out_path, model_used, counts, assessments, diagnostics, claim_ids=ids)
    print(
        f"{run_dir.parent.parent.name} ({run_dir.name}): model={model_used} "
        f"counts={counts} assessed={len(assessments)} diagnostics={diag_counts} "
        f"{summary} -> {out_path.name}",
        flush=True,
    )
    _finalize_error_state(run_dir, assessments, failure_code)
    return out_path


def _parse_cli(argv: list) -> tuple:
    force = "--reverify" in argv
    run_id = None
    slugs = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--run":
            if i + 1 >= len(argv):
                raise SystemExit("semantic_verifier: --run requires a run id")
            run_id = argv[i + 1]
            if run_id in ("", ".", "..") or Path(run_id).name != run_id:
                raise SystemExit("semantic_verifier: invalid run id")
            i += 2
            continue
        if a != "--reverify":
            slugs.append(a)
        i += 1
    return force, run_id, slugs or ["rev", "shotcut", "veed-io"]


def main() -> None:
    force, run_id, slugs = _parse_cli(sys.argv[1:])
    base = Path(os.environ.get("MC_DATA") or (Path(os.environ["LOCALAPPDATA"]) / "MegaCatalog-v2")) / "research"
    for slug in slugs:
        runs_root = base / slug / "gemini-runs"
        run_dir = runs_root / run_id if run_id else latest_run_dir(runs_root)
        if run_dir is None:
            continue
        try:
            verify_run_dir(run_dir, force=force)
        except Exception as exc:
            _write_error_code_quietly(run_dir, error_code_for(exc))
            raise


if __name__ == "__main__":
    main()
