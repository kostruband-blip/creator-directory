import test from "node:test";
import assert from "node:assert/strict";
import { SEMANTIC_STATUS, buildSemanticFields } from "../scripts/semantic-state.mjs";
import { buildEditorialFailureReport, EDITORIAL_STATUS } from "../scripts/editorial-failure-report.mjs";

// ---- четыре состояния Semantic Verifier: поля данных и отчёта ----

test("нет исходных claims -> semantic_status not_required (не ошибка, не успех)", () => {
  const f = buildSemanticFields({ claimCount: 0, structurallyEligibleCount: 0, verifierRan: false, entailedCount: 0 });
  assert.equal(f.semantic_status, "not_required");
  assert.equal(f.semanticVerifierFailed, false);
  assert.equal(f.semantic_verifier_ran, false);
  assert.notEqual(f.semantic_status, SEMANTIC_STATUS.VERIFIED);
});

test("все claims отклонены до верификатора -> отдельное состояние с фактическими причинами", () => {
  const rejections = [
    { id: "c1", reasons: ["Insufficient valid Evidence to substantiate Claim"] },
    { id: "c2", reasons: ["Volatile Claim expired after reviewAfter=2026-01-01"] },
  ];
  const f = buildSemanticFields({
    claimCount: 2, structurallyEligibleCount: 0, preVerifierRejections: rejections,
    verifierRan: true, verifierFailed: false, entailedCount: 0,
  });
  assert.equal(f.semantic_status, "all_rejected_pre_verifier");
  assert.notEqual(f.semantic_status, "not_required");
  // Верификатор не имитируется: запуска не было, даже если вызов формально был запрошен.
  assert.equal(f.semantic_verifier_ran, false);
  assert.deepEqual(f.semantic_pre_verifier_rejections, rejections);
  assert.equal(f.semanticVerifierFailed, false);
});

test("проверка завершилась с 0 entailed -> выполнена, результат 0 подтверждённых claims", () => {
  const f = buildSemanticFields({ claimCount: 3, structurallyEligibleCount: 2, verifierRan: true, entailedCount: 0 });
  assert.equal(f.semantic_status, "verified_zero_entailed");
  assert.equal(f.semantic_verifier_ran, true);
  assert.equal(f.semantic_entailed_count, 0);
  assert.equal(f.semanticVerifierFailed, false);
});

test("технический сбой -> явный статус ошибки, а не нулевой результат", () => {
  const f = buildSemanticFields({
    claimCount: 3, structurallyEligibleCount: 2, verifierRan: true, verifierFailed: true,
    verifierReason: "no verdicts after 3 attempts", entailedCount: 0,
  });
  assert.equal(f.semantic_status, "verifier_technical_failure");
  assert.equal(f.semanticVerifierFailed, true);
  assert.equal(f.semanticVerifierReason, "no verdicts after 3 attempts");
  assert.equal(f.semantic_entailed_count, null);
  assert.notEqual(f.semantic_status, "verified_zero_entailed");
});

test("штатная проверка с entailed -> verified, семантический сбой не ставится", () => {
  const f = buildSemanticFields({ claimCount: 2, structurallyEligibleCount: 2, verifierRan: true, entailedCount: 1 });
  assert.equal(f.semantic_status, "verified");
  assert.equal(f.semanticVerifierFailed, false);
  assert.equal(f.semantic_entailed_count, 1);
});

// ---- ошибка Editorial: структурированный отчёт ----

test("JSON-ошибка Editorial -> generation_failed, EDITORIAL_JSON_DECODE_ERROR, без approve и без ложного сбоя SV", () => {
  const semanticFields = buildSemanticFields({ claimCount: 2, structurallyEligibleCount: 2, verifierRan: true, entailedCount: 1 });
  const r = buildEditorialFailureReport({
    slug: "x1", itemName: "X", runId: "run-1", evaluatedAt: "2026-12-29T00:00:00Z",
    editorialFailure: "editorial response could not be parsed as JSON object (technical)",
    errorCode: "EDITORIAL_JSON_DECODE_ERROR", semanticFields,
  });
  assert.equal(r.editorial_status, EDITORIAL_STATUS.GENERATION_FAILED);
  assert.equal(r.editorial_error_code, "EDITORIAL_JSON_DECODE_ERROR");
  assert.equal(r.semanticVerifierFailed, false);
  assert.equal(r.publishable, false);
  assert.equal(r.status, "QUARANTINED");
  assert.notEqual(r.status, "AUTO_APPROVED");
  // Решения SEO/QG не переданы: поля не появляются, значения не выдумываются.
  assert.equal(r.qualityGateDecision, undefined);
  assert.equal(r.seoDecision, undefined);
  assert.equal(r.seoReasons, undefined);
  assert.equal(r.qualityGateReasons, undefined);
  assert.equal(r.content_quality_status, "missing");
});

test("свежие решения SEO и QG текущего запуска переносятся, статус остаётся QUARANTINED", () => {
  const semanticFields = buildSemanticFields({ claimCount: 2, structurallyEligibleCount: 2, verifierRan: true, entailedCount: 2 });
  const r = buildEditorialFailureReport({
    slug: "x3", itemName: "Z", runId: "run-3", evaluatedAt: "2026-12-29T00:00:00Z",
    editorialFailure: "editorial response could not be parsed as JSON object (technical)",
    errorCode: "EDITORIAL_JSON_DECODE_ERROR", semanticFields,
    seoDecision: "APPROVE", seoReasons: ["seo-ok"],
    qualityGateDecision: "APPROVE", qualityGateReasons: ["qg-ok"],
  });
  assert.equal(r.seoDecision, "APPROVE");
  assert.deepEqual(r.seoReasons, ["seo-ok"]);
  assert.equal(r.qualityGateDecision, "APPROVE");
  assert.deepEqual(r.qualityGateReasons, ["qg-ok"]);
  // APPROVE от SEO/QG не превращается в публикацию: карточка остаётся в карантине.
  assert.equal(r.status, "QUARANTINED");
  assert.equal(r.publishable, false);
  assert.equal(r.editorial_status, EDITORIAL_STATUS.GENERATION_FAILED);
  assert.equal(r.editorial_error_code, "EDITORIAL_JSON_DECODE_ERROR");
  assert.notEqual(r.status, "AUTO_APPROVED");
});

test("частично переданные решения: непереданные поля не появляются", () => {
  const r = buildEditorialFailureReport({
    slug: "x4", itemName: "W", runId: "run-4", evaluatedAt: "2026-12-29T00:00:00Z",
    editorialFailure: "f", errorCode: "EDITORIAL_WRITER_FAILED", semanticFields: {},
    seoDecision: "REVISE",
  });
  assert.equal(r.seoDecision, "REVISE");
  assert.equal("seoReasons" in r, false);
  assert.equal("qualityGateDecision" in r, false);
  assert.equal("qualityGateReasons" in r, false);
  assert.equal(r.status, "QUARANTINED");
});

test("сбой Editorial не маскирует реальный сбой Semantic Verifier", () => {
  const semanticFields = buildSemanticFields({
    claimCount: 1, structurallyEligibleCount: 1, verifierRan: true, verifierFailed: true, verifierReason: "x", entailedCount: 0,
  });
  const r = buildEditorialFailureReport({
    slug: "x2", itemName: "Y", runId: "run-2", evaluatedAt: "2026-12-29T00:00:00Z",
    editorialFailure: "f", errorCode: "EDITORIAL_JSON_DECODE_ERROR", semanticFields,
  });
  assert.equal(r.semantic_status, "verifier_technical_failure");
  assert.equal(r.semanticVerifierFailed, true);
});
