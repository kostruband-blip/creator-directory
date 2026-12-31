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

export const SEMANTIC_STATUS = Object.freeze({
  NOT_REQUIRED: "not_required",
  ALL_REJECTED_PRE_VERIFIER: "all_rejected_pre_verifier",
  VERIFIER_TECHNICAL_FAILURE: "verifier_technical_failure",
  VERIFIED_ZERO_ENTAILED: "verified_zero_entailed",
  VERIFIED: "verified",
});

const isCount = (n) => Number.isInteger(n) && n >= 0;

/**
 * @param {{
 *   claimCount: number,
 *   structurallyEligibleCount: number,
 *   verifierFailed: boolean,
 *   entailedCount: number,
 * }} input
 * @returns {string} один из SEMANTIC_STATUS
 */
export function semanticStatusFor({ claimCount, structurallyEligibleCount, verifierFailed, entailedCount }) {
  if (!isCount(claimCount)) throw new TypeError("claimCount must be a non-negative integer");
  if (!isCount(structurallyEligibleCount)) throw new TypeError("structurallyEligibleCount must be a non-negative integer");
  if (!isCount(entailedCount)) throw new TypeError("entailedCount must be a non-negative integer");
  if (structurallyEligibleCount > claimCount) throw new RangeError("structurallyEligibleCount exceeds claimCount");
  if (claimCount === 0) return SEMANTIC_STATUS.NOT_REQUIRED;
  if (structurallyEligibleCount === 0) return SEMANTIC_STATUS.ALL_REJECTED_PRE_VERIFIER;
  if (verifierFailed === true) return SEMANTIC_STATUS.VERIFIER_TECHNICAL_FAILURE;
  if (entailedCount === 0) return SEMANTIC_STATUS.VERIFIED_ZERO_ENTAILED;
  return SEMANTIC_STATUS.VERIFIED;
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
  verifierFailed = false, verifierReason = null, entailedCount,
}) {
  const semantic_status = semanticStatusFor({ claimCount, structurallyEligibleCount, verifierFailed, entailedCount });
  const technical = semantic_status === SEMANTIC_STATUS.VERIFIER_TECHNICAL_FAILURE;
  const allRejected = semantic_status === SEMANTIC_STATUS.ALL_REJECTED_PRE_VERIFIER;
  return {
    semantic_status,
    semantic_claim_count: claimCount,
    semantic_verifier_ran: Boolean(verifierRan) && !allRejected && semantic_status !== SEMANTIC_STATUS.NOT_REQUIRED,
    semantic_entailed_count: technical ? null : entailedCount,
    semantic_pre_verifier_rejections: allRejected ? preVerifierRejections.map((r) => ({ id: r.id, reasons: [...r.reasons] })) : [],
    semanticVerifierFailed: technical,
    semanticVerifierReason: technical ? (verifierReason || "verifier_technical_failure") : null,
  };
}
