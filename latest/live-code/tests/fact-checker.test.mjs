import test from "node:test";
import assert from "node:assert/strict";
import { verifyClaim } from "../src/lib/fact-checker.mjs";

const baseSrc = {
  id: "src-fc-1",
  url: "https://vendor-docs.org",
  publisher: "Vendor Docs",
  type: "docs",
  publishedAt: "2026-12-01",
  fetchedAt: "2026-12-18T10:00:00Z",
  checkedAt: "2026-12-18T10:00:00Z",
  context: "Official quota documentation"
};
const ev1 = {
  id: "ev-fc-1",
  sourceId: "src-fc-1",
  excerpt: "Interface supports dark theme and keyboard shortcuts.",
  locator: "section#appearance",
  capturedAt: "2026-12-18T10:00:00Z"
};
const ev2 = {
  id: "ev-fc-2",
  sourceId: "src-fc-1",
  excerpt: "Legacy FAQ mentions 15 export minutes monthly.",
  locator: "section#faq",
  capturedAt: "2026-12-18T10:01:00Z"
};
const pendingClaim = {
  id: "clm-fc-1",
  itemId: "item-ai-1",
  category: "limit",
  statement: "Free plan includes up to 30 export minutes monthly.",
  volatile: true,
  reviewAfter: "2027-01-18",
  status: "pending",
  evidenceIds: ["ev-fc-1"],
  contradictingEvidenceIds: []
};

test("R5-01 & R5-04: without semantic assessment, neither supported nor contradicted is assigned", () => {
  const res = verifyClaim(pendingClaim, [ev1], [baseSrc], "2026-12-18");
  assert.equal(res.structuralChainValid, true);
  assert.equal(res.semanticAssessment, "not_provided");
  assert.equal(res.previousStatus, "pending");
  assert.equal(res.nextStatus, "insufficient");
  assert.notEqual(res.claim.status, "supported");
  assert.notEqual(res.claim.status, "contradicted");
  assert.equal(res.claim.statement, pendingClaim.statement);
  assert.deepEqual(res.claim.evidenceIds, ["ev-fc-1"]);
  assert.equal(res.publishable, false);

  const contra = verifyClaim(
    { ...pendingClaim, contradictingEvidenceIds: ["ev-fc-2"] },
    [ev1, ev2],
    [baseSrc],
    "2026-12-18"
  );
  assert.equal(contra.structuralChainValid, true);
  assert.equal(contra.semanticAssessment, "not_provided");
  assert.equal(contra.nextStatus, "insufficient");
  assert.notEqual(contra.claim.status, "contradicted");
  assert.deepEqual(contra.claim.evidenceIds, ["ev-fc-1"]);
  assert.deepEqual(contra.claim.contradictingEvidenceIds, ["ev-fc-2"]);
  assert.deepEqual(contra.validContradictingEvidenceIds, ["ev-fc-2"]);
  assert.ok(contra.reasons.some((r) => r.includes("does not prove semantic contradiction")));
  assert.equal(contra.publishable, false);
});

test("R5-02: rejects duplicate Source and Evidence IDs including valid+invalid pairs", () => {
  assert.throws(
    () => verifyClaim(pendingClaim, [ev1], [baseSrc, { ...baseSrc }], "2026-12-18"),
    /Duplicate Source id: src-fc-1/
  );
  assert.throws(
    () => verifyClaim(pendingClaim, [ev1], [baseSrc, { ...baseSrc, url: "ftp://bad" }], "2026-12-18"),
    /Duplicate Source id: src-fc-1/
  );
  assert.throws(
    () => verifyClaim(pendingClaim, [ev1, { ...ev1 }], [baseSrc], "2026-12-18"),
    /Duplicate Evidence id: ev-fc-1/
  );
  assert.throws(
    () => verifyClaim(pendingClaim, [{ ...ev1, excerpt: "bad" }, ev1], [baseSrc], "2026-12-18"),
    /Duplicate Evidence id: ev-fc-1/
  );
});

test("R5-03 & R5-05: rejects invalid entries with entity type, index, and reasons; keeps stale transition", () => {
  assert.throws(() => verifyClaim(null, [ev1], [baseSrc], "2026-12-18"), /claim/);
  assert.throws(() => verifyClaim(pendingClaim, "not-array", [baseSrc], "2026-12-18"), /evidenceList/);
  assert.throws(() => verifyClaim(pendingClaim, [ev1], "not-array", "2026-12-18"), /sources/);
  assert.throws(() => verifyClaim(pendingClaim, [null], [baseSrc], "2026-12-18"), /Invalid Evidence at index 0/);
  assert.throws(() => verifyClaim(pendingClaim, [ev1], [123], "2026-12-18"), /Invalid Source at index 0/);
  assert.throws(() => verifyClaim(pendingClaim, [ev1], [{ ...baseSrc, url: "ftp://invalid.org" }], "2026-12-18"), /Invalid Source at index 0:.*url/);
  assert.throws(() => verifyClaim(pendingClaim, [{ ...ev1, excerpt: "short" }], [baseSrc], "2026-12-18"), /Invalid Evidence at index 0:.*excerpt/);
  assert.throws(() => verifyClaim(pendingClaim, [{ ...ev1, sourceId: "src-missing" }], [baseSrc], "2026-12-18"), /Invalid Evidence at index 0:.*src-missing/);
  assert.throws(() => verifyClaim(pendingClaim, [ev1], [baseSrc], "2026-02-30"), /asOfDate/);

  const stale = verifyClaim(pendingClaim, [ev1], [baseSrc], "2027-02-01");
  assert.equal(stale.nextStatus, "stale");
  assert.equal(stale.publishable, false);
});
