"""Сводка semantic-assessments.json по уникальным логическим claim (без сети и без модели).

Парная реализация: scripts/semantic-state.mjs (summarizeSemanticAssessments). Обе стороны
читают один и тот же файл и должны давать одинаковые числа (см. tests/fixtures/semantic-partial).

Правила:
- claim идентифицируется только по id; повторы одного id в bundle считаются один раз;
- пригодный вердикт: verdict из {entailed, inconclusive, contradicted} и строковый reason;
- всё остальное (assessment_failed, not_assessed, конфликт повторов, отсутствие записи) —
  неоценённый claim (unassessed);
- повторная успешная оценка уже заменила прежнюю запись, поэтому попытки не суммируются.

Новые счётчики (claim_count, unassessed_count, assessment_failed_count) пишет верификатор.
Файл без них (старый формат) читается по тем же правилам без проверки согласованности.
"""

ALLOWED_VERDICTS = frozenset({"entailed", "inconclusive", "contradicted"})


def is_valid_verdict(rec) -> bool:
    """Пригодный итоговый вердикт: verdict из ALLOWED_VERDICTS (как в verdictForVerifyClaim)."""
    return isinstance(rec, dict) and rec.get("verdict") in ALLOWED_VERDICTS


def _is_count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def summarize_assessments(claim_ids, data) -> dict:
    """Сводка по уникальным claim_ids. data — разобранный semantic-assessments.json (или None)."""
    ids = list(dict.fromkeys(claim_ids))
    body = data if isinstance(data, dict) else {}
    assessments = body.get("assessments") if isinstance(body.get("assessments"), dict) else {}
    diagnostics = body.get("diagnostics") if isinstance(body.get("diagnostics"), dict) else {}

    verdict_counts = {v: 0 for v in sorted(ALLOWED_VERDICTS)}
    unassessed = 0
    failed = 0
    for cid in ids:
        rec = assessments.get(cid)
        if is_valid_verdict(rec):
            verdict_counts[rec["verdict"]] += 1
            continue
        unassessed += 1
        diag = diagnostics.get(cid)
        if (isinstance(diag, dict) and diag.get("status") == "assessment_failed") or (
                isinstance(rec, dict) and rec.get("verdict") == "assessment_failed"):
            failed += 1

    claim_count = len(ids)
    reason = None
    # Проверка согласованности только для файла нового формата (есть claim_count).
    if "claim_count" in body:
        if not _is_count(body.get("claim_count")):
            reason = "claim_count_invalid"
        elif body["claim_count"] != claim_count:
            reason = "claim_count_mismatch"
        elif "unassessed_count" in body and body["unassessed_count"] != unassessed:
            reason = "unassessed_count_mismatch"
        elif "assessment_failed_count" in body and body["assessment_failed_count"] != failed:
            reason = "assessment_failed_count_mismatch"
        elif isinstance(body.get("counts"), dict):
            stored = body["counts"]
            for key in set(stored) | set(verdict_counts):
                value = stored.get(key, 0)
                if not _is_count(value) or value != verdict_counts.get(key, 0):
                    reason = "verdict_counts_mismatch"
                    break
        elif "counts" in body:
            reason = "verdict_counts_mismatch"

    return {
        "claim_count": claim_count,
        "entailed_count": verdict_counts["entailed"],
        "verdict_counts": verdict_counts,
        "unassessed_count": unassessed,
        "assessment_failed_count": failed,
        "inconsistent": reason is not None,
        "inconsistent_reason": reason,
    }


# Зеркало scripts/semantic-state.mjs semanticStatusFor (тот же порядок правил, те же значения).
NOT_REQUIRED = "not_required"
VERIFIED = "verified"
VERIFIED_ZERO_ENTAILED = "verified_zero_entailed"
PARTIAL = "partial"
VERIFIER_TECHNICAL_FAILURE = "verifier_technical_failure"
ALL_REJECTED_PRE_VERIFIER = "all_rejected_pre_verifier"


def semantic_status_for(*, claim_count, structurally_eligible_count, verifier_failed, entailed_count,
                        unassessed_count=0) -> str:
    """Итоговый semantic_status. Совпадает с JS semanticStatusFor для тех же входов."""
    for name, value in (("claim_count", claim_count), ("structurally_eligible_count", structurally_eligible_count),
                        ("entailed_count", entailed_count), ("unassessed_count", unassessed_count)):
        if not _is_count(value):
            raise TypeError(f"{name} must be a non-negative integer")
    if structurally_eligible_count > claim_count:
        raise ValueError("structurally_eligible_count exceeds claim_count")
    if unassessed_count > claim_count:
        raise ValueError("unassessed_count exceeds claim_count")
    if entailed_count > claim_count - unassessed_count:
        raise ValueError("entailed_count exceeds assessed claims")
    if claim_count == 0:
        return NOT_REQUIRED
    if structurally_eligible_count == 0:
        return ALL_REJECTED_PRE_VERIFIER
    if verifier_failed is True:
        return VERIFIER_TECHNICAL_FAILURE
    if unassessed_count == claim_count:
        return VERIFIER_TECHNICAL_FAILURE
    if unassessed_count > 0:
        return PARTIAL
    if entailed_count == 0:
        return VERIFIED_ZERO_ENTAILED
    return VERIFIED
