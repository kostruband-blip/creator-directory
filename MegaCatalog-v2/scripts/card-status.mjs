// Вариант B: раздельные статусы карточки.
// content_quality_status — проверки содержания (SEO, quality gate, индексируемость).
// humanization_status — качество редакторского текста, отдельно от содержания.
// Значения: "complete" | "partial" | "missing".

export function deriveCardStatuses({ seoDecision, qgDecision, indexabilityPassed, supportedCount, editorial, editorialMeta }) {
  const hasLead = Boolean(String(editorial?.lead ?? "").trim());
  const hasSupport = Number(supportedCount) > 0;

  let content_quality_status;
  if (!hasLead || !hasSupport) {
    content_quality_status = "missing";
  } else if (seoDecision === "APPROVE" && qgDecision === "APPROVE" && indexabilityPassed === true) {
    content_quality_status = "complete";
  } else {
    content_quality_status = "partial";
  }

  let humanization_status;
  if (!editorial) {
    humanization_status = "missing";
  } else if (editorialMeta?.humanization_status === "complete") {
    humanization_status = "complete";
  } else {
    humanization_status = "partial";
  }

  return { content_quality_status, humanization_status };
}
