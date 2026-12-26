// Блок C/D: gate на стороне publication.
// Неразрешённый конфликт блокирует только соответствующее утверждение —
// conflicted claim не становится supported, остальные claims продолжают
// обработку. Конфликтные claims сохраняются в dossier (conflictingClaimIds)
// и попадают в rejectedClaims с явной причиной.

/**
 * Разделяет результаты verifyClaim ({claim, reasons}) на supported/rejected
 * с учётом неразрешённых конфликтов.
 *
 * @param {Array<{claim: object, reasons: string[]}>} checked
 * @param {object} [semAssessments] — semantic-assessments для причин отказа
 * @returns {{supported: Array, rejected: Array}}
 */
export function splitSupportedClaims(checked, semAssessments = {}) {
  const supported = [];
  const rejected = [];
  for (const r of checked) {
    const claim = r.claim || {};
    const semReason = semAssessments?.[claim.id]?.reason;
    const hasConflict = (claim.conflictingClaimIds || []).length > 0;
    if (claim.status === "supported") {
      if (hasConflict) {
        // Неразрешённый конфликт — блокируем только это утверждение
        rejected.push({
          id: claim.id,
          category: claim.category,
          status: "conflicted",
          statement: claim.statement,
          reason: `unresolved_source_conflict:${(claim.conflictingClaimIds || []).join(",")}`,
        });
        continue;
      }
      supported.push(claim);
      continue;
    }
    rejected.push({
      id: claim.id,
      category: claim.category,
      status: claim.status,
      statement: claim.statement,
      reason: semReason || (r.reasons || []).join("; "),
    });
  }
  return { supported, rejected };
}
