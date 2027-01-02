// Сквозной контракт partial (JS-сторона). Без сети: production-функции scripts/semantic-state.mjs
// и src/lib/fact-checker.mjs. Парная Python-сторона: tests/test_semantic_partial_contract.py.
import test from "node:test";
import assert from "node:assert/strict";
import { verifyClaim } from "../src/lib/fact-checker.mjs";
import {
  semanticStatusFor,
  summarizeSemanticAssessments,
  buildSemanticFields,
  SEMANTIC_STATUS,
} from "../scripts/semantic-state.mjs";

const TODAY = "2026-12-18";
const src = {
  id: "src-ip-1",
  url: "https://vendor-docs.org",
  publisher: "Vendor Docs",
  type: "docs",
  publishedAt: "2026-12-01",
  fetchedAt: "2026-12-18T10:00:00Z",
  checkedAt: "2026-12-18T10:00:00Z",
  context: "Official docs",
};
const ev = {
  id: "ev-ip-1",
  sourceId: "src-ip-1",
  excerpt: "Interface supports dark theme and keyboard shortcuts.",
  locator: "section#appearance",
  capturedAt: "2026-12-18T10:00:00Z",
};

// Infinite Painter: 25 уникальных claim = 14 entailed + 1 inconclusive + 10 assessment_failed.
const ipIds = Array.from({ length: 25 }, (_, i) => `ip-${String(i + 1).padStart(2, "0")}`);
const ipClaims = ipIds.map((id, i) => ({
  id,
  itemId: "item-infinite-painter",
  category: "capability",
  statement: `Утверждение ${i + 1}`,
  volatile: false,
  reviewAfter: "2027-01-18",
  status: "pending",
  evidenceIds: ["ev-ip-1"],
  contradictingEvidenceIds: [],
}));
function ipFile() {
  const assessments = {};
  const diagnostics = {};
  ipIds.forEach((id, i) => {
    if (i < 14) assessments[id] = { verdict: "entailed", reason: "ок" };
    else if (i === 14) assessments[id] = { verdict: "inconclusive", reason: "нет" };
    else diagnostics[id] = { status: "assessment_failed", reason: "model_unparsed" };
  });
  return {
    run_id: "20261229-120000-000001",
    model: "test",
    counts: { entailed: 14, inconclusive: 1 },
    assessments,
    diagnostics,
    claim_count: 25,
    unassessed_count: 10,
    assessment_failed_count: 10,
  };
}
function verdictOf(file, id) {
  const rec = file.assessments[id];
  return rec ? rec.verdict : "not_provided";
}

test("все claims entailed → verified", () => {
  assert.equal(
    semanticStatusFor({ claimCount: 25, structurallyEligibleCount: 25, verifierFailed: false, entailedCount: 25 }),
    SEMANTIC_STATUS.VERIFIED,
  );
});

test("Infinite Painter 14/1/10 → partial (не verified)", () => {
  const status = semanticStatusFor({
    claimCount: 25, structurallyEligibleCount: 25, verifierFailed: false, entailedCount: 14, unassessedCount: 10,
  });
  assert.equal(status, SEMANTIC_STATUS.PARTIAL);
  assert.equal(status, "partial");
});

test("summarize Infinite Painter совпадает с Python-сводкой", () => {
  const s = summarizeSemanticAssessments({ claimIds: ipIds, file: ipFile() });
  assert.equal(s.claimCount, 25);
  assert.equal(s.entailedCount, 14);
  assert.equal(s.unassessedCount, 10);
  assert.equal(s.assessmentFailedCount, 10);
  assert.equal(s.inconsistent, false);
  assert.deepEqual(s.verdictCounts, { contradicted: 0, entailed: 14, inconclusive: 1 });
});

test("экспорт: только итоговые entailed попадают в supported", () => {
  const file = ipFile();
  const checked = ipClaims.map((c) => verifyClaim(c, [ev], [src], TODAY, verdictOf(file, c.id)));
  const supported = checked.filter((r) => r.claim.status === "supported");
  assert.equal(supported.length, 14);
  assert.ok(supported.every((r) => file.assessments[r.claim.id]?.verdict === "entailed"));
  // inconclusive и отсутствующие вердикты не supported
  assert.notEqual(checked[14].claim.status, "supported");
  assert.notEqual(checked[20].claim.status, "supported");
});

test("capability-покрытие: partial не блокирует, если есть entailed capability", () => {
  const file = ipFile();
  const checked = ipClaims.map((c) => verifyClaim(c, [ev], [src], TODAY, verdictOf(file, c.id)));
  const capabilitySupported = checked.filter((r) => r.claim.status === "supported" && r.claim.category === "capability");
  assert.ok(capabilitySupported.length > 0);
  const fields = buildSemanticFields({
    claimCount: 25, structurallyEligibleCount: 25, verifierRan: true, verifierFailed: false, entailedCount: 14, unassessedCount: 10,
  });
  assert.equal(fields.semantic_status, "partial");
  assert.equal(fields.semanticVerifierFailed, false);
  assert.equal(fields.semantic_unassessed_count, 10);
});

test("повтор успешной оценки заменяет assessment_failed без двойного учёта", () => {
  const file = ipFile();
  file.assessments["ip-16"] = { verdict: "entailed", reason: "повтор" };
  delete file.diagnostics["ip-16"];
  // устаревшие счётчики файла после повтора расходятся с содержимым и помечаются
  assert.equal(summarizeSemanticAssessments({ claimIds: ipIds, file }).inconsistent, true);
  // верификатор пересчитывает счётчики при записи
  file.counts = { entailed: 15, inconclusive: 1 };
  file.unassessed_count = 9;
  file.assessment_failed_count = 9;
  const s = summarizeSemanticAssessments({ claimIds: ipIds, file });
  assert.equal(s.claimCount, 25);
  assert.equal(s.entailedCount, 15);
  assert.equal(s.unassessedCount, 9);
  assert.equal(s.assessmentFailedCount, 9);
  assert.equal(s.inconsistent, false);
});

test("повторы одного claim_id в bundle считаются один раз", () => {
  const s = summarizeSemanticAssessments({ claimIds: [...ipIds, ipIds[0], ipIds[1]], file: ipFile() });
  assert.equal(s.claimCount, 25);
  assert.equal(s.entailedCount, 14);
});

test("все assessment_failed → не verified", () => {
  const status = semanticStatusFor({
    claimCount: 25, structurallyEligibleCount: 25, verifierFailed: false, entailedCount: 0, unassessedCount: 25,
  });
  assert.notEqual(status, SEMANTIC_STATUS.VERIFIED);
  assert.notEqual(status, SEMANTIC_STATUS.PARTIAL);
  assert.equal(status, SEMANTIC_STATUS.VERIFIER_TECHNICAL_FAILURE);
});

test("два claims с одинаковым текстом и разными id не сливаются", () => {
  const claims = [
    { id: "same-a", statement: "Один и тот же текст" },
    { id: "same-b", statement: "Один и тот же текст" },
  ];
  const s = summarizeSemanticAssessments({
    claimIds: claims.map((c) => c.id),
    file: { assessments: { "same-a": { verdict: "entailed", reason: "ок" } } },
  });
  assert.equal(s.claimCount, 2);
  assert.equal(s.entailedCount, 1);
  assert.equal(s.unassessedCount, 1);
});

test("старый файл без счётчиков читается без регрессии", () => {
  const legacy = { run_id: "r", model: "old", counts: { entailed: 14, inconclusive: 1 }, assessments: ipFile().assessments };
  const s = summarizeSemanticAssessments({ claimIds: ipIds, file: legacy });
  assert.equal(s.inconsistent, false);
  assert.equal(s.entailedCount, 14);
  assert.equal(s.unassessedCount, 10);
});

test("расходящиеся счётчики файла считаются несогласованными", () => {
  const file = ipFile();
  file.assessment_failed_count = 3;
  const s = summarizeSemanticAssessments({ claimIds: ipIds, file });
  assert.equal(s.inconsistent, true);
  assert.equal(s.inconsistentReason, "assessment_failed_count_mismatch");
});

test("неизвестный статус не считается успехом", () => {
  assert.equal(SEMANTIC_STATUS_KNOWN_CHECK("mostly_fine"), false);
  assert.equal(SEMANTIC_STATUS_KNOWN_CHECK("partial"), true);
  assert.throws(() => semanticStatusFor({
    claimCount: 1, structurallyEligibleCount: 1, verifierFailed: false, entailedCount: 2,
  }), RangeError);
});

function SEMANTIC_STATUS_KNOWN_CHECK(status) {
  return Object.values(SEMANTIC_STATUS).includes(status);
}
