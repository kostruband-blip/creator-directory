// Единое решение об автоодобрении карточки (используется run-draft-pipeline.mjs).
// Если semantic verifier не отработал (semanticVerifierFailed === true), карточка
// не может быть AUTO_APPROVED и publishable, даже когда SEO, quality gate и
// indexability прошли.
export function decideApproval({ seoDecision, qgDecision, indexabilityPassed, semanticVerifierFailed }) {
  const autoApproved = semanticVerifierFailed !== true
    && seoDecision === "APPROVE"
    && qgDecision === "APPROVE"
    && Boolean(indexabilityPassed);
  return {
    autoApproved,
    status: autoApproved ? "AUTO_APPROVED" : "QUARANTINED",
    publishable: autoApproved,
  };
}
