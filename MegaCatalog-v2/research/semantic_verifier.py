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
            history = data.get("attempt_history")
            return {
                "model": data.get("model"),
                "counts": data.get("counts") or {},
                "assessments": data["assessments"],
                "diagnostics": data.get("diagnostics") or {},
                "attempt_history": history if isinstance(history, dict) else {},
            }
    except (json.JSONDecodeError, OSError):
        pass
    return {
        "model": None, "counts": {}, "assessments": {},
        "diagnostics": {},
    }


def _save(out_path: Path, model, counts, assessments, diagnostics=None, attempt_history=None):
    out_path.write_text(
        json.dumps(
            {
                "model": model,
                "counts": counts,
                "assessments": assessments,
                # FIX-EVIDENCE-01 (Блок C): диагностические статусы и их
                # счётчики — отдельно от контракта ClaimStatus.
                "diagnostics": diagnostics or {},
                # История прежних assessment_failed (после успешного дозапроса
                # они больше не находятся в diagnostics).
                "attempt_history": attempt_history or {},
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


def _valid_verdict(rec) -> bool:
    """Вердикт валиден, если это dict с verdict из ALLOWED (иначе claim переоценивается)."""
    return isinstance(rec, dict) and rec.get("verdict") in ALLOWED


def _archive_failure(history: dict, cid, diag) -> None:
    """Прежний assessment_failed переносится в историю попыток, а не остаётся в diagnostics."""
    if isinstance(diag, dict) and diag.get("status") == "assessment_failed":
        history.setdefault(cid, []).append(diag)


def _unique_claims(claims: list) -> tuple[list, int]:
    """Оставляет первое вхождение каждого claim_id; повторы не учитываются дважды."""
    seen: set = set()
    out: list = []
    dropped = 0
    for c in claims:
        if c["id"] in seen:
            dropped += 1
            continue
        seen.add(c["id"])
        out.append(c)
    return out, dropped


def _counts_of(assessments: dict, ids: list) -> dict:
    """counts пересчитываются из валидных вердиктов текущих claim (без накопления между запусками)."""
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


def _retry_missing_verdicts(missing: list, ev_map: dict) -> tuple[dict, str | None, dict]:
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
    bundle = json.loads((run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    # AUD-09: schema gate до использования содержимого.
    from scripts.schema_version import validate_artifact_version
    validate_artifact_version(bundle, "evidence-store")
    # Повторные claim_id в bundle не учитываются дважды (первое вхождение побеждает).
    claims, dup_dropped = _unique_claims(bundle.get("claims") or [])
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
        # diagnostics ключ обязателен (BLOCKER-04: ранее force=True
        # падал на отсутствующем ключе state["diagnostics"]).
        state = {"model": None, "counts": {}, "assessments": {}, "diagnostics": {}}
    else:
        state = _read_existing(run_dir)

    # Повторный запуск: сохраняются только валидные вердикты claim текущего bundle;
    # чужие claim_id (нет в bundle) отбрасываются и в assessments, и в diagnostics.
    ids = [c["id"] for c in claims]
    claim_ids = set(ids)
    raw_assessments = state["assessments"]
    assessments = {cid: raw_assessments[cid] for cid in ids if cid in raw_assessments and _valid_verdict(raw_assessments[cid])}
    foreign_dropped = len([k for k in raw_assessments if k not in claim_ids])
    diagnostics = {k: v for k, v in state["diagnostics"].items() if k in claim_ids}
    history = {k: list(v) for k, v in (state.get("attempt_history") or {}).items() if k in claim_ids}
    # Claim, получившие валидный вердикт, больше не числятся assessment_failed:
    # прежняя запись переносится в историю попыток.
    for cid in ids:
        if cid in assessments and cid in diagnostics:
            _archive_failure(history, cid, diagnostics.pop(cid))
    counts = _counts_of(assessments, ids)
    pending = [c for c in claims if c["id"] not in assessments]
    model_used = state["model"]
    normalized = bool(
        foreign_dropped or dup_dropped or set(state["diagnostics"]) != set(diagnostics)
        or state["counts"] != counts
    )

    if not pending:
        if normalized:
            _save(out_path, model_used, counts, assessments, diagnostics, history)
        print(
            f"{run_dir.parent.parent.name} ({run_dir.name}): all claims already assessed "
            f"({len(assessments)}) dropped_foreign={foreign_dropped} duplicate_claims={dup_dropped} "
            f"-> {out_path.name}",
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
                _archive_failure(history, c["id"], diagnostics.get(c["id"]))
                diagnostics[c["id"]] = {
                    "status": "assessment_failed",
                    "reason": f"chunk_error:{type(exc).__name__}:{str(exc)[:200]}",
                }
            _save(out_path, model_used, _counts_of(assessments, ids), assessments, diagnostics, history)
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
            retry_by_id, retry_model, retry_causes = _retry_missing_verdicts(missing, ev_map)
            by_id = {**by_id, **retry_by_id}
            model_used = retry_model or model_used

        chunk_ok = 0
        for c in chunk:
            rec = by_id.get(c["id"])
            if rec is None:
                # Не ставим fabricated verdict; первопричина сохраняется отдельно.
                # Прежняя запись assessment_failed уходит в историю попыток.
                _archive_failure(history, c["id"], diagnostics.get(c["id"]))
                diag = {
                    "status": "assessment_failed",
                    "reason": "no_verdict_in_chunk",
                    "initial_cause": "missing_id_in_chunk" if batch_json_ok else "json_decode_error",
                }
                if c["id"] in retry_causes:
                    diag["retry_cause"] = retry_causes[c["id"]]
                diagnostics[c["id"]] = diag
                continue
            assessments[c["id"]] = _assess_one(c, rec, ev_map)
            # Успешный дозапрос: прежний assessment_failed переносится в историю попыток.
            _archive_failure(history, c["id"], diagnostics.pop(c["id"], None))
            chunk_ok += 1

        # Сохраняем после каждого успешного чанка (добор при повторе).
        _save(out_path, model_used, _counts_of(assessments, ids), assessments, diagnostics, history)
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
    _save(out_path, model_used, counts, assessments, diagnostics, history)
    print(
        f"{run_dir.parent.parent.name} ({run_dir.name}): model={model_used} "
        f"counts={counts} assessed={len(assessments)} diagnostics={diag_counts} "
        f"dropped_foreign={foreign_dropped} duplicate_claims={dup_dropped} "
        f"-> {out_path.name}",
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
