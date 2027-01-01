// Чистый отбор кандидата в экспорт. Не мутирует входные объекты и не читает файлы.
//
// requirePublicationGate (по умолчанию: MC_REQUIRE_PUBLICATION_GATE === "1"):
//   - true:  запись допускается только при строгом boolean publication.readyForPublication === true.
//            Строка "true", false и отсутствие publication отклоняются, даже при AUTO_APPROVED.
//   - false: прежний режим; достаточно status === "AUTO_APPROVED" (dataset остаётся
//            automatic_review_candidates_not_publication_release).
// automaticApproved и сам Publication Gate этой функцией не меняются.

// Единая точка проверки автоодобрения. Экспорт (export-approved-dataset.mjs) и
// selectForExport используют одну и ту же функцию: одно условие, одни причины отказа.
export function isAutomaticallyApproved(rep) {
  return Boolean(rep) && rep.status === "AUTO_APPROVED";
}

// Причины отказа автоматического этапа (порядок и состав совпадают с прежним экспортом).
export function automaticRejectReasons(rep) {
  return [
    ...((rep && rep.seoReasons) || []),
    ...((rep && rep.qualityGateReasons) || []),
    ...((rep && rep.indexabilityIssues) || []),
  ];
}

export function selectForExport(
  rep,
  publication,
  { requirePublicationGate = process.env.MC_REQUIRE_PUBLICATION_GATE === "1" } = {},
) {
  const reasons = [];
  if (!isAutomaticallyApproved(rep)) {
    reasons.push(...automaticRejectReasons(rep));
    return { accepted: false, reasons };
  }
  if (requirePublicationGate === true && publication?.readyForPublication !== true) {
    reasons.push("publication_gate_not_ready");
    return { accepted: false, reasons };
  }
  return { accepted: true, reasons };
}
