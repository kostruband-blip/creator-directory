import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import * as c from "../src/lib/contracts.mjs";
const fx = JSON.parse(fs.readFileSync("DATA-CONTRACTS/examples.json", "utf8"));
const sample = () => ({
  sources: [{ id: "src-101", url: "https://vendor-docs.org", publisher: "Vendor Docs", type: "docs", publishedAt: "2026-12-01", fetchedAt: "2026-12-18T09:00:00Z", checkedAt: "2026-12-18T09:00:00Z", context: "Official quota page" }],
  evidence: [
    { id: "ev-101", sourceId: "src-101", excerpt: "Free workspace provides 60 minutes per month.", locator: "section#quotas", capturedAt: "2026-12-18T09:00:00Z" },
    { id: "ev-102", sourceId: "src-101", excerpt: "Legacy FAQ mentions 45 minutes per month.", locator: "section#faq", capturedAt: "2026-12-18T09:01:00Z" }
  ],
  claims: [{ id: "clm-101", itemId: "item-101", category: "limit", statement: "Free workspace includes 60 minutes.", volatile: true, reviewAfter: "2027-01-18", status: "supported", evidenceIds: ["ev-101"], contradictingEvidenceIds: [] }],
  items: [{ id: "item-101", slug: "vendor-clipper", name: "Vendor Clipper", kind: "ai_service", defaultLocale: "ru", publishedVersionId: "ver-101" }],
  cardVersions: [{ id: "ver-101", itemId: "item-101", version: 1, locale: "ru", summary: "Summary grounded in verified quota claims.", claimIds: ["clm-101"], editorialNotes: ["Editorial note."], unknownFields: [{ field: "api_rate", reason: "Not documented" }], createdAt: "2026-12-18T09:05:00Z" }],
  reviews: [{ id: "rev-101", versionId: "ver-101", stage: "human_review", decision: "APPROVE", reviewer: "human", reasons: ["Verified against docs"], createdAt: "2026-12-18T09:10:00Z" }]
});
test("Source and Evidence validators", () => {
  const ds = sample();
  assert.deepEqual(c.validateSource(ds.sources[0]), []);
  assert.ok(c.validateSource({ ...ds.sources[0], url: "ftp://bad.org", publishedAt: "2026-02-30" }).length >= 2);
  assert.deepEqual(c.validateEvidence(ds.evidence[0], new Set(["src-101"])), []);
  assert.ok(c.validateEvidence({ ...ds.evidence[0], sourceId: "missing", excerpt: "short", locator: "", capturedAt: "bad" }, new Set(["src-101"])).length >= 4);
});
test("Claim statuses, duplicates, overlaps, and calendar date", () => {
  const ds = sample(); const ev = new Set(["ev-101", "ev-102"]);
  assert.deepEqual(c.validateClaim(ds.claims[0], ev), []);
  assert.ok(c.validateClaim({ ...ds.claims[0], evidenceIds: ["ev-101", "ev-101"] }, ev).length > 0);
  assert.ok(c.validateClaim({ ...ds.claims[0], contradictingEvidenceIds: ["ev-101"] }, ev).length > 0);
  assert.ok(c.validateClaim({ ...ds.claims[0], reviewAfter: "2026-02-30" }, ev).length > 0);
  assert.deepEqual(c.validateClaim({ ...ds.claims[0], status: "contradicted", evidenceIds: ["ev-101"], contradictingEvidenceIds: ["ev-102"] }, ev), []);
  assert.ok(c.validateClaim({ ...ds.claims[0], status: "stale", evidenceIds: [], contradictingEvidenceIds: [] }, ev).length > 0);
  assert.ok(c.validateClaim({ ...ds.claims[0], status: "insufficient", evidenceIds: [], contradictingEvidenceIds: [] }, ev).length > 0);
  assert.deepEqual(c.validateClaim({ ...ds.claims[0], status: "pending", evidenceIds: [], volatile: false, reviewAfter: null }, ev), []);
});
test("CatalogItem, CardVersion, Review, and Dataset integrity", () => {
  const ds = sample();
  assert.deepEqual(c.validateCatalogItem(ds.items[0]), []);
  assert.ok(c.validateCatalogItem({ ...ds.items[0], slug: "Bad Slug" }).length > 0);
  assert.deepEqual(c.validateCardVersion(ds.cardVersions[0]), []);
  assert.ok(c.validateCardVersion({ ...ds.cardVersions[0], version: 0 }).length > 0);
  assert.deepEqual(c.validateReview(ds.reviews[0]), []);
  assert.ok(c.validateReview({ ...ds.reviews[0], reviewer: "developer", reasons: [] }).length >= 2);
  assert.deepEqual(c.validateDataset(ds), []);
  const bad = sample(); bad.claims[0].itemId = "item-other";
  assert.ok(c.validateDataset(bad).length > 0);
  const synDs = { sources: [fx.source], evidence: [fx.evidence], claims: [fx.claim], items: [fx.item], cardVersions: [fx.cardVersion], reviews: [fx.review] };
  assert.deepEqual(c.validateDataset(synDs, { allowSynthetic: true }), []);
  assert.ok(c.validateDataset(synDs).some((x) => x.includes("Synthetic")));
});
test("Audit hardening: nulls, dates, duplicates, broken links, and synthetic publish chain", () => {
  for (const fn of [c.validateSource, c.validateEvidence, c.validateClaim, c.validateCatalogItem, c.validateCardVersion, c.validateReview]) {
    assert.ok(fn(null, new Set()).length > 0);
    assert.ok(fn("bad", new Set()).length > 0);
  }
  const base = sample();
  assert.ok(c.validateSource({ ...base.sources[0], checkedAt: "2026-12-17T00:00:00Z" }).some((x) => x.includes("checkedAt")));
  assert.ok(c.validateClaim({ ...base.claims[0], volatile: false, reviewAfter: "2026-02-30" }, new Set(["ev-101"])).length > 0);
  assert.equal(c.validateCatalogItem({ ...base.items[0], slug: "demo-tool", publishedVersionId: null }).length, 0);
  assert.ok(c.validateCatalogItem({ ...base.items[0], slug: "demo-tool" }).some((x) => x.includes("synthetic fixture")));
  assert.ok(c.isSyntheticRecord({ id: "real-1", slug: "demo-tool" }));

  const d1 = sample();
  d1.sources.push({ ...d1.sources[0] });
  d1.evidence.push({ ...d1.evidence[0] });
  d1.claims.push({ ...d1.claims[0] });
  d1.cardVersions.push({ ...d1.cardVersions[0] });
  d1.reviews.push({ ...d1.reviews[0] });
  d1.items.push({ ...d1.items[0], id: "item-102" });
  const d1Err = c.validateDataset(d1);
  for (const k of ["Duplicate Source id", "Duplicate Evidence id", "Duplicate Claim id", "Duplicate CardVersion id", "Duplicate Review id", "Duplicate CatalogItem slug"]) {
    assert.ok(d1Err.some((x) => x.includes(k)), k);
  }

  const d2 = sample();
  d2.items[0].publishedVersionId = "ver-missing";
  d2.cardVersions[0].claimIds.push("clm-missing");
  d2.reviews[0].versionId = "ver-missing";
  assert.ok(c.validateDataset(d2).length >= 3);

  const d3 = sample();
  d3.reviews[0].decision = "REVISE";
  assert.ok(c.validateDataset(d3).some((x) => x.includes("latest human_review decision is not APPROVE")));

  const d4 = sample();
  d4.sources[0].synthetic = true;
  assert.ok(c.validateDataset(d4, { allowSynthetic: true }).some((x) => x.includes("synthetic record")));

  const synApprove = { sources: [fx.source], evidence: [fx.evidence], claims: [fx.claim], items: [fx.item], cardVersions: [fx.cardVersion], reviews: [{ ...fx.review, stage: "human_review", decision: "APPROVE", reviewer: "human" }] };
  assert.ok(c.validateDataset(synApprove, { allowSynthetic: true }).some((x) => x.includes("human APPROVE")));
});
test("Follow-up audit fixes: latest human_review, cross-item publishedVersionId, and equal Source timestamps", () => {
  const ds1 = sample();
  ds1.reviews.push({ id: "rev-102", versionId: "ver-101", stage: "human_review", decision: "REJECT", reviewer: "human", reasons: ["Revoked after re-check"], createdAt: "2026-12-18T10:00:00Z" });
  assert.ok(c.validateDataset(ds1).some((x) => x.includes("latest human_review decision is not APPROVE")));

  const ds2 = sample();
  ds2.items.push({ id: "item-102", slug: "second-tool", name: "Second Tool", kind: "tool", defaultLocale: "ru", publishedVersionId: "ver-101" });
  assert.ok(c.validateDataset(ds2).some((x) => x.includes("belongs to item item-101")));

  const ds3 = sample();
  assert.deepEqual(c.validateSource({ ...ds3.sources[0], checkedAt: ds3.sources[0].fetchedAt }), []);
});
test("Stage 2 finalization: human_review ordering, tie conflict, invalid review, role, version, cross-item, Source timestamps", () => {
  const s1 = sample();
  s1.reviews.push({ id: "rev-201", versionId: "ver-101", stage: "human_review", decision: "REJECT", reviewer: "human", reasons: ["Rejected on re-check"], createdAt: "2026-12-18T10:00:00Z" });
  assert.ok(c.validateDataset(s1).some((x) => x.includes("latest human_review decision is not APPROVE")));

  const s2 = sample();
  s2.reviews[0].decision = "REJECT";
  s2.reviews.push({ id: "rev-202", versionId: "ver-101", stage: "human_review", decision: "APPROVE", reviewer: "human", reasons: ["Approved after fix"], createdAt: "2026-12-18T11:00:00Z" });
  assert.deepEqual(c.validateDataset(s2), []);

  const s3 = sample();
  s3.reviews.push({ id: "rev-203", versionId: "ver-101", stage: "human_review", decision: "REJECT", reviewer: "human", reasons: ["Same timestamp conflict"], createdAt: s3.reviews[0].createdAt });
  assert.ok(c.validateDataset(s3).some((x) => x.includes("conflicting human_review decisions at identical timestamp")));

  const s4 = sample();
  s4.reviews[0].reasons = [];
  assert.ok(c.validateDataset(s4).some((x) => x.includes("lacks valid human_review APPROVE")));

  const s5 = sample();
  s5.reviews[0].versionId = "ver-other";
  assert.ok(c.validateDataset(s5).some((x) => x.includes("lacks valid human_review APPROVE")));

  for (const role of ["developer", "architect"]) {
    const s6 = sample();
    s6.reviews[0].reviewer = role;
    assert.ok(c.validateDataset(s6).some((x) => x.includes("lacks valid human_review APPROVE")));
  }

  const s7 = sample();
  s7.items.push({ id: "item-102", slug: "second-tool", name: "Second Tool", kind: "tool", defaultLocale: "ru", publishedVersionId: "ver-101" });
  assert.ok(c.validateDataset(s7).some((x) => x.includes("belongs to item item-101")));

  const s8 = sample();
  assert.deepEqual(c.validateSource({ ...s8.sources[0], checkedAt: s8.sources[0].fetchedAt }), []);
});
test("A/B/C evidence classes: fact separated from experience and inference", () => {
  const ev = new Set(["ev-101", "ev-102"]);
  const base = sample().claims[0];
  // valid class values pass
  assert.deepEqual(c.validateClaim({ ...base, evidenceClass: "fact" }, ev), []);
  assert.deepEqual(c.validateClaim({ ...base, evidenceClass: "experience", category: "caveat" }, ev), []);
  assert.deepEqual(c.validateClaim({ ...base, evidenceClass: "inference", category: "audience" }, ev), []);
  // invalid class value rejected
  assert.ok(c.validateClaim({ ...base, evidenceClass: "guess" }, ev).length > 0);
  // developer-confirmed category cannot masquerade as user experience
  assert.ok(c.validateClaim({ ...base, category: "capability", evidenceClass: "experience" }, ev)
    .some((x) => x.includes("developer-confirmed category cannot be class 'experience'")));
  assert.ok(c.validateClaim({ ...base, category: "pricing", evidenceClass: "experience" }, ev).length > 0);
  assert.ok(c.validateClaim({ ...base, category: "limit", evidenceClass: "experience" }, ev).length > 0);
});
test("Synthetic review guard: excludes synthetic reviews regardless of allowSynthetic", () => {
  const t1 = sample();
  assert.deepEqual(c.validateDataset(t1, { allowSynthetic: true }), []);

  const t2 = sample();
  t2.reviews[0].synthetic = true;
  assert.ok(c.validateDataset(t2, { allowSynthetic: true }).some((x) => x.includes("lacks valid human_review APPROVE")));

  const t3 = sample();
  t3.reviews.push({ id: "rev-demo-901", versionId: "ver-101", stage: "human_review", decision: "REJECT", reviewer: "human", reasons: ["Synthetic rejection"], createdAt: "2026-12-18T12:00:00Z", synthetic: true });
  assert.deepEqual(c.validateDataset(t3, { allowSynthetic: true }), []);

  const t4 = sample();
  t4.reviews[0].decision = "REJECT";
  t4.reviews.push({ id: "rev-demo-902", versionId: "ver-101", stage: "human_review", decision: "APPROVE", reviewer: "human", reasons: ["Synthetic approval"], createdAt: "2026-12-18T12:00:00Z", synthetic: true });
  assert.ok(c.validateDataset(t4, { allowSynthetic: true }).some((x) => x.includes("latest human_review decision is not APPROVE")));
});
