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


def _save(out_path: Path, model, counts, assessments, diagnostics=None, coverage=None):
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


def _coverage_diagnostics(bundle: dict, assessments: dict, diagnostics: dict) -> dict:
    """Блок D: диагностика покрытия (ТЗ §6.3, §6.2).

    Фиксирует по каждой секции: количество claims, прошедших exact quote
    (есть evidence_spans/evidence), семантическую верификацию, insufficient
    и причины недостаточности. Разделяет состояния §6.2: нет источников /
    источники недоступны / мало информации / не подтверждают секцию /
    противоречия / частичное подтверждение.
    """
    claims = bundle.get("claims") or []
    sources = bundle.get("sources") or []
    requested_urls = {s.get("url") for s in sources if s.get("url")}
    usable_urls = set()
    for c in claims:
        for u in (c.get("sourceUrls") or []):
            if u:
                usable_urls.add(u)

    sections: dict[str, dict] = {}
    for c in claims:
        cat = c.get("category") or "unknown"
        sec = sections.setdefault(cat, {
            "claims": 0, "exact_quote_passed": 0,
            "semantic_verified": 0, "semantic_insufficient": 0,
            "contradicted": 0, "reasons": [],
        })
        sec["claims"] += 1
        has_quote = bool(c.get("evidence_spans")) or bool(c.get("evidenceIds"))
        if has_quote:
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
        if not has_quote and sec["claims"] > sec["exact_quote_passed"]:
            sec["reasons"].append("no_exact_quote_evidence")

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

    return {
        "state": overall_state,
        "requested_urls": len(requested_urls),
        "usable_unique_urls": len(usable_urls),
        "sections": sections,
        "insufficient_sections": insufficient_sections,
        "conflicting_claims": conflict_claims,
        "note": "Не используйте общее количество URL как показатель качества. "
                "Учитываются уникальные пригодные источники.",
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
        # Блок D: даже при полной оценке покрываем диагностику покрытия.
        coverage = _coverage_diagnostics(bundle, assessments, diagnostics)
        _save(out_path, model_used, counts, assessments, diagnostics, coverage)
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
    # Блок D: диагностика покрытия (ТЗ §6.3) по секциям.
    coverage = _coverage_diagnostics(bundle, assessments, diagnostics)
    _save(out_path, model_used, counts, assessments, diagnostics, coverage)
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
