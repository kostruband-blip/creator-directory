// Контракт stdin для research/editorial_writer.py (основной путь конвейера).
// Передаёт allowlist подтверждённых claims и авторитетное состояние смысловой проверки:
// semantic_status — из buildSemanticFields (scripts/semantic-state.mjs), claims_total — semantic_claim_count
// (число claims текущего bundle). Python сам не пересчитывает статус.
export function buildWriterPayload({ supportedClaimIds, semanticFields }) {
  if (!Array.isArray(supportedClaimIds) || !supportedClaimIds.every((x) => typeof x === "string")) {
    throw new TypeError("supportedClaimIds must be an array of strings");
  }
  if (!semanticFields || typeof semanticFields.semantic_status !== "string") {
    throw new TypeError("semanticFields.semantic_status must be a string");
  }
  const claimsTotal = semanticFields.semantic_claim_count;
  if (!Number.isInteger(claimsTotal) || claimsTotal < 0) {
    throw new TypeError("semantic_claim_count must be a non-negative integer");
  }
  return JSON.stringify({
    supported_claim_ids: supportedClaimIds,
    semantic_status: semanticFields.semantic_status,
    claims_total: claimsTotal,
  });
}
