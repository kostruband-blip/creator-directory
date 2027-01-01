// Статус смысловой проверки карточки (единственный источник для draft-report.json).
//
// Четыре различимых состояния плюс штатное «проверено»:
//   not_required              — (а) в bundle нет ни одного claim: проверка не нужна,
//                               semanticVerifierFailed НЕ ставится и успешной проверкой не считается.
//   all_rejected_pre_verifier — (б) claims есть, но ни один не имеет валидной структурной
//                               цепочки доказательств; вердикт верификатора не может сделать
//                               claim supported, поэтому верификатор не запускается.
//   verifier_technical_failure— (г) верификатор не выдал вердиктов после всех попыток.
//   verified_zero_entailed    — (в) проверка завершилась, но ни одного entailed-вердикта.
//   verified                  — проверка завершилась, есть хотя бы один entailed-вердикт.
//   partial                   — (д) часть уникальных claim осталась без пригодного вердикта
//                               (assessment_failed или не оценён), но есть хотя бы один пригодный
//                               вердикт. Не превращается в verified; в экспорт идут только entailed.

export const SEMANTIC_STATUS = Object.freeze({
  NOT_REQUIRED: "not_required",
  ALL_REJECTED_PRE_VERIFIER: "all_rejected_pre_verifier",
  VERIFIER_TECHNICAL_FAILURE: "verifier_technical_failure",
  VERIFIED_ZERO_ENTAILED: "verified_zero_entailed",
  VERIFIED: "verified",
  PARTIAL: "partial",
});

const isCount = (n) => Number.isInteger(n) && n >= 0;

// Пригодные итоговые вердикты: парная сторона research/semantic_summary.py (ALLOWED_VERDICTS).
const ALLOWED_VERDICTS = Object.freeze(["entailed", "inconclusive", "contradicted"]);

/**
 * @param {{
 *   claimCount: number,
 *   structurallyEligibleCount: number,
 *   verifierFailed: boolean,
 *   entailedCount: number,
 *   unassessedCount?: number,
 * }} input  claimCount и unassessedCount — по уникальным claim; unassessedCount по умолчанию 0.
 * @returns {string} один из SEMANTIC_STATUS
 */
export function semanticStatusFor({
  claimCount, structurallyEligibleCount, verifierFailed, entailedCount, unassessedCount = 0,
}) {
  if (!isCount(claimCount)) throw new TypeError("claimCount must be a non-negative integer");
  if (!isCount(structurallyEligibleCount)) throw new TypeError("structurallyEligibleCount must be a non-negative integer");
  if (!isCount(entailedCount)) throw new TypeError("entailedCount must be a non-negative integer");
  if (!isCount(unassessedCount)) throw new TypeError("unassessedCount must be a non-negative integer");
  if (structurallyEligibleCount > claimCount) throw new RangeError("structurallyEligibleCount exceeds claimCount");
  if (unassessedCount > claimCount) throw new RangeError("unassessedCount exceeds claimCount");
  if (entailedCount > claimCount - unassessedCount) throw new RangeError("entailedCount exceeds assessed claims");
  if (claimCount === 0) return SEMANTIC_STATUS.NOT_REQUIRED;
  if (structurallyEligibleCount === 0) return SEMANTIC_STATUS.ALL_REJECTED_PRE_VERIFIER;
  if (verifierFailed === true) return SEMANTIC_STATUS.VERIFIER_TECHNICAL_FAILURE;
  // Ни одного пригодного вердикта: не verified, а технический сбой (как и отсутствие вердиктов).
  if (unassessedCount === claimCount) return SEMANTIC_STATUS.VERIFIER_TECHNICAL_FAILURE;
  if (unassessedCount > 0) return SEMANTIC_STATUS.PARTIAL;
  if (entailedCount === 0) return SEMANTIC_STATUS.VERIFIED_ZERO_ENTAILED;
  return SEMANTIC_STATUS.VERIFIED;
}

/**
 * Сводка semantic-assessments.json по уникальным claim (парная реализация research/semantic_summary.py).
 *
 * @param {{ claimIds: string[], file: object | null }} input
 *   claimIds — id claim текущего bundle (повторы не считаются дважды); file — разобранный JSON файла
 *   или null, если файла нет/не читается.
 * @returns {{
 *   claimCount: number, entailedCount: number, verdictCounts: Record<string, number>,
 *   unassessedCount: number, assessmentFailedCount: number,
 *   inconsistent: boolean, inconsistentReason: string | null,
 * }}
 */
export function summarizeSemanticAssessments({ claimIds, file }) {
  const ids = [...new Set(Array.isArray(claimIds) ? claimIds : [])];
  const body = file && typeof file === "object" && !Array.isArray(file) ? file : {};
  const assessments = body.assessments && typeof body.assessments === "object" && !Array.isArray(body.assessments)
    ? body.assessments : {};
  const diagnostics = body.diagnostics && typeof body.diagnostics === "object" && !Array.isArray(body.diagnostics)
    ? body.diagnostics : {};
  const verdictCounts = Object.fromEntries(ALLOWED_VERDICTS.map((v) => [v, 0]));
  let unassessed = 0;
  let failed = 0;
  for (const cid of ids) {
    const rec = Object.prototype.hasOwnProperty.call(assessments, cid) ? assessments[cid] : undefined;
    const valid = rec && typeof rec === "object" && ALLOWED_VERDICTS.includes(rec.verdict);
    if (valid) {
      verdictCounts[rec.verdict] += 1;
      continue;
    }
    unassessed += 1;
    const diag = Object.prototype.hasOwnProperty.call(diagnostics, cid) ? diagnostics[cid] : undefined;
    const recFailed = rec && typeof rec === "object" && rec.verdict === "assessment_failed";
    if ((diag && typeof diag === "object" && diag.status === "assessment_failed") || recFailed) failed += 1;
  }
  const claimCount = ids.length;
  let reason = null;
  // Проверка согласованности только для файла нового формата (есть claim_count), как в Python.
  if (Object.prototype.hasOwnProperty.call(body, "claim_count")) {
    const isCountValue = (n) => Number.isInteger(n) && n >= 0;
    if (!isCountValue(body.claim_count)) reason = "claim_count_invalid";
    else if (body.claim_count !== claimCount) reason = "claim_count_mismatch";
    else if (Object.prototype.hasOwnProperty.call(body, "unassessed_count") && body.unassessed_count !== unassessed) reason = "unassessed_count_mismatch";
    else if (Object.prototype.hasOwnProperty.call(body, "assessment_failed_count") && body.assessment_failed_count !== failed) reason = "assessment_failed_count_mismatch";
    else if (body.counts && typeof body.counts === "object" && !Array.isArray(body.counts)) {
      for (const key of new Set([...Object.keys(body.counts), ...ALLOWED_VERDICTS])) {
        const stored = Object.prototype.hasOwnProperty.call(body.counts, key) ? body.counts[key] : 0;
        if (!isCountValue(stored) || stored !== (verdictCounts[key] ?? 0)) { reason = "verdict_counts_mismatch"; break; }
      }
    } else if (Object.prototype.hasOwnProperty.call(body, "counts")) reason = "verdict_counts_mismatch";
  }
  return {
    claimCount,
    entailedCount: verdictCounts.entailed,
    verdictCounts,
    unassessedCount: unassessed,
    assessmentFailedCount: failed,
    inconsistent: reason !== null,
    inconsistentReason: reason,
  };
}

/**
 * Поля отчёта о смысловой проверке (пишутся в draft-report.json и читаются batch_waves).
 *
 * Для технического сбоя semantic_entailed_count = null (результата нет, а не ноль подтверждённых).
 * Для all_rejected_pre_verifier верификатор не запускается: semantic_verifier_ran = false,
 * а фактические причины отклонения сохраняются в semantic_pre_verifier_rejections.
 *
 * @param {{
 *   claimCount: number,
 *   structurallyEligibleCount: number,
 *   preVerifierRejections?: Array<{id: string, reasons: string[]}>,
 *   verifierRan: boolean,
 *   verifierFailed: boolean,
 *   verifierReason?: string | null,
 *   entailedCount: number,
 * }} input
 */
export function buildSemanticFields({
  claimCount, structurallyEligibleCount, preVerifierRejections = [], verifierRan,
  verifierFailed = false, verifierReason = null, entailedCount, unassessedCount = 0,
}) {
  const semantic_status = semanticStatusFor({
    claimCount, structurallyEligibleCount, verifierFailed, entailedCount, unassessedCount,
  });
  const technical = semantic_status === SEMANTIC_STATUS.VERIFIER_TECHNICAL_FAILURE;
  const allRejected = semantic_status === SEMANTIC_STATUS.ALL_REJECTED_PRE_VERIFIER;
  return {
    semantic_status,
    semantic_claim_count: claimCount,
    semantic_verifier_ran: Boolean(verifierRan) && !allRejected && semantic_status !== SEMANTIC_STATUS.NOT_REQUIRED,
    semantic_entailed_count: technical ? null : entailedCount,
    semantic_unassessed_count: technical ? null : unassessedCount,
    semantic_pre_verifier_rejections: allRejected ? preVerifierRejections.map((r) => ({ id: r.id, reasons: [...r.reasons] })) : [],
    semanticVerifierFailed: technical,
    semanticVerifierReason: technical ? (verifierReason || "verifier_technical_failure") : null,
  };
}
