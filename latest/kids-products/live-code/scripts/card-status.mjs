// Единственный владелец итоговых статусов карточки (см. docs/card-status-contract.md).
//
// editorial_quality_status — полнота редакционных полей: lead, verdict, >= 2 FAQ.
//   complete | partial | missing. Наличие файла editorial.json само по себе не даёт complete.
// workflow_evidence_status — доказанность практических сценариев текущего run_id.
//   complete | partial | missing. Берётся из research.use_case_status (summarize_research);
//   insufficient, not_evaluated, failed и отсутствие данных переводятся в missing.
// humanization_status — полный humanization contract: editorial_quality complete
//   + практическая польза (pros) + явные ограничения (tradeoffs). Workflow сюда
//   не входит: отсутствие сценария не делает текст негуманизированным.
//   complete | partial | missing.
// content_quality_status — общая полнота содержимого в рамках прежнего контракта
//   (SEO, Quality Gate, indexability, наличие lead и supported claims).
//
// Статусы никогда не повышаются при неполных данных. Quality Gate, Human Review и
// Publication Gate этими статусами не обходятся.

const LEVELS = new Set(["complete", "partial", "missing"]);

// Валидный FAQ-элемент: объект с непустыми строками вопроса (question/q) и ответа (answer/a).
// Пустые объекты, строки и числа в FAQ не считаются.
export function isValidFaqItem(item) {
  if (!item || typeof item !== "object") return false;
  const q = item.question ?? item.q;
  const a = item.answer ?? item.a;
  return typeof q === "string" && q.trim() !== "" && typeof a === "string" && a.trim() !== "";
}

export function editorialQualityStatus(editorial) {
  if (!editorial) return "missing";
  const hasLead = Boolean(String(editorial.lead ?? "").trim());
  const hasVerdict = Boolean(String(editorial.verdict ?? "").trim());
  const faqCount = Array.isArray(editorial.faq) ? editorial.faq.filter(isValidFaqItem).length : 0;
  if (!hasLead && !hasVerdict && faqCount === 0) return "missing";
  if (hasLead && hasVerdict && faqCount >= 2) return "complete";
  return "partial";
}

export function workflowEvidenceStatus(research) {
  const s = research?.status;
  if (s === "complete") return "complete";
  if (s === "partial") return "partial";
  return "missing";
}

export function deriveCardStatuses({
  seoDecision, qgDecision, indexabilityPassed, supportedCount, editorial, workflowEvidence,
}) {
  const editorial_quality_status = editorialQualityStatus(editorial);
  const workflow_evidence_status = workflowEvidenceStatus(workflowEvidence);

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

  const hasPros = Array.isArray(editorial?.pros) && editorial.pros.some((x) => String(x ?? "").trim());
  const hasTradeoffs = Array.isArray(editorial?.tradeoffs) && editorial.tradeoffs.some((x) => String(x ?? "").trim());
  let humanization_status;
  if (editorial_quality_status === "missing") {
    humanization_status = "missing";
  } else if (editorial_quality_status === "complete" && hasPros && hasTradeoffs) {
    humanization_status = "complete";
  } else {
    humanization_status = "partial";
  }

  for (const v of [editorial_quality_status, workflow_evidence_status, humanization_status, content_quality_status]) {
    if (!LEVELS.has(v)) throw new Error(`invalid status value: ${v}`);
  }
  return { content_quality_status, humanization_status, editorial_quality_status, workflow_evidence_status };
}
