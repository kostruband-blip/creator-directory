// Отчёт карточки, у которой Editorial не сгенерирован (сбой разбора/генерации).
// Структурированные поля читает batch_waves.py.
// SEO и Quality Gate в этом запуске считаются до проверки Editorial: их свежие решения и причины
// передаются сюда и записываются как есть. Поле передаётся только если оно определено; значение
// никогда не подставляется по умолчанию. Итоговый статус всегда QUARANTINED и publishable: false:
// решение APPROVE от SEO/QG не даёт публикации, потому что отсутствующий Editorial не считается успехом.

export const EDITORIAL_STATUS = Object.freeze({ OK: "ok", GENERATION_FAILED: "generation_failed" });

export function buildEditorialFailureReport({
  slug, itemName, runId, evaluatedAt, editorialFailure, errorCode, semanticFields,
  seoDecision, seoReasons, qualityGateDecision, qualityGateReasons,
}) {
  const report = {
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
  if (seoDecision !== undefined) report.seoDecision = seoDecision;
  if (seoReasons !== undefined) report.seoReasons = seoReasons;
  if (qualityGateDecision !== undefined) report.qualityGateDecision = qualityGateDecision;
  if (qualityGateReasons !== undefined) report.qualityGateReasons = qualityGateReasons;
  return report;
}
