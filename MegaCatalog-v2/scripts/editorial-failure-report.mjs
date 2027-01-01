// Отчёт карточки, у которой Editorial не сгенерирован (сбой разбора/генерации).
// Структурированные поля читает batch_waves.py. Quality Gate и SEO здесь не запускались:
// поля seoDecision/qualityGateDecision намеренно отсутствуют, отсутствующий Editorial не
// трактуется как успех и не даёт approve.

export const EDITORIAL_STATUS = Object.freeze({ OK: "ok", GENERATION_FAILED: "generation_failed" });

export function buildEditorialFailureReport({ slug, itemName, runId, evaluatedAt, editorialFailure, errorCode, semanticFields }) {
  return {
    slug,
    itemName,
    runId,
    evaluatedAt,
    reviewer: "auto_policy",
    status: "QUARANTINED",
    content_quality_status: "missing",
    humanization_status: "missing",
    publishable: false,
    editorial_failure: editorialFailure,
    editorial_status: EDITORIAL_STATUS.GENERATION_FAILED,
    editorial_error_code: errorCode || "EDITORIAL_WRITER_FAILED",
    ...semanticFields,
  };
}
