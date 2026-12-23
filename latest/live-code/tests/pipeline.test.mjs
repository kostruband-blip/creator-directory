import test from "node:test";
import assert from "node:assert/strict";
import { runCatalogPipeline } from "../src/lib/pipeline.mjs";

const item = Object.freeze({
  id: "item-ai-1",
  slug: "clip-studio",
  name: "Clip Studio",
  kind: "ai_service",
  defaultLocale: "ru",
  publishedVersionId: "ver-prev-1"
});

const src = {
  id: "src-pl-1",
  url: "https://vendor-docs.org",
  publisher: "Vendor Docs",
  type: "docs",
  publishedAt: "2026-12-01",
  fetchedAt: "2026-12-18T10:00:00Z",
  checkedAt: "2026-12-18T10:00:00Z",
  context: "Official quota page"
};

const makeClaim = (id, category) => ({
  id,
  itemId: "item-ai-1",
  category,
  statement: "Verified statement for " + category + " section.",
  volatile: category === "limit" || category === "pricing",
  reviewAfter: category === "limit" || category === "pricing" ? "2026-12-18" : null,
  status: "supported",
  evidenceIds: ["ev-" + id],
  contradictingEvidenceIds: []
});

const claims = [
  makeClaim("clm-cap", "capability"),
  makeClaim("clm-lim", "limit"),
  makeClaim("clm-prc", "pricing"),
  makeClaim("clm-alt", "alternative")
];

const evidenceList = claims.map((c) => ({
  id: "ev-" + c.id,
  sourceId: "src-pl-1",
  excerpt: "Verified source excerpt for " + c.category + " details.",
  locator: "section#" + c.category,
  capturedAt: "2026-12-18T10:00:00Z"
}));

test("Pipeline: keeps prior publishedVersionId without Human Review and publishes only with ordered human_review APPROVE", () => {
  const withoutHuman = runCatalogPipeline({
    versionId: "ver-pl-2",
    version: 2,
    locale: "ru",
    item,
    claims,
    evidenceList,
    sources: [src],
    seoReviewId: "rev-pl-seo-1",
    qualityGateReviewId: "rev-pl-qg-1",
    composedAt: "2026-12-18T12:00:00Z",
    seoReviewedAt: "2026-12-18T12:10:00Z",
    qualityGateEvaluatedAt: "2026-12-18T12:20:00Z",
    publicationEvaluatedAt: "2026-12-18T12:30:00Z"
  });
  assert.equal(withoutHuman.draft.publishable, false);
  assert.equal(withoutHuman.seo.decision, "APPROVE");
  assert.equal(withoutHuman.qualityGate.decision, "APPROVE");
  assert.equal(withoutHuman.qualityGate.readyForPublication, false);
  assert.equal(withoutHuman.publication.decision, "REVISE");
  assert.equal(withoutHuman.publication.readyForPublication, false);
  assert.equal(withoutHuman.publication.updatedItem.publishedVersionId, "ver-prev-1");
  assert.equal(item.publishedVersionId, "ver-prev-1");

  const withHuman = runCatalogPipeline({
    versionId: "ver-pl-2",
    version: 2,
    locale: "ru",
    item,
    claims,
    evidenceList,
    sources: [src],
    humanReviews: [
      {
        id: "rev-pl-hum-1",
        versionId: "ver-pl-2",
        stage: "human_review",
        decision: "APPROVE",
        reviewer: "human",
        reasons: ["Human approved release"],
        createdAt: "2026-12-18T12:25:00Z"
      }
    ],
    seoReviewId: "rev-pl-seo-2",
    qualityGateReviewId: "rev-pl-qg-2",
    composedAt: "2026-12-18T12:00:00Z",
    seoReviewedAt: "2026-12-18T12:10:00Z",
    qualityGateEvaluatedAt: "2026-12-18T12:20:00Z",
    publicationEvaluatedAt: "2026-12-18T12:30:00Z"
  });
  assert.equal(withHuman.publication.decision, "APPROVE");
  assert.equal(withHuman.publication.readyForPublication, true);
  assert.equal(withHuman.publication.updatedItem.publishedVersionId, "ver-pl-2");
  assert.equal(item.publishedVersionId, "ver-prev-1");
});

test("R10-01: enforces strict numeric timestamp chronology and valid calendar dates", () => {
  const base = {
    versionId: "ver-pl-chron",
    version: 2,
    locale: "ru",
    item,
    claims,
    evidenceList,
    sources: [src],
    seoReviewId: "rev-pl-seo-c",
    qualityGateReviewId: "rev-pl-qg-c",
    composedAt: "2026-12-18T12:00:00Z",
    seoReviewedAt: "2026-12-18T12:00:00Z",
    qualityGateEvaluatedAt: "2026-12-18T12:00:01Z",
    publicationEvaluatedAt: "2026-12-18T12:00:01Z"
  };

  const validBoundary = runCatalogPipeline(base);
  assert.equal(validBoundary.seo.decision, "APPROVE");
  assert.equal(validBoundary.qualityGate.decision, "APPROVE");
  assert.equal(item.publishedVersionId, "ver-prev-1");

  assert.throws(
    () => runCatalogPipeline({ ...base, composedAt: "2026-12-18T12:00:02Z", seoReviewedAt: "2026-12-18T12:00:01Z", qualityGateEvaluatedAt: "2026-12-18T12:00:05Z", publicationEvaluatedAt: "2026-12-18T12:00:06Z" }),
    /composedAt <= seoReviewedAt/
  );
  assert.throws(
    () => runCatalogPipeline({ ...base, seoReviewedAt: "2026-12-18T12:00:01Z", qualityGateEvaluatedAt: "2026-12-18T12:00:01Z" }),
    /seoReviewedAt < qualityGateEvaluatedAt/
  );
  assert.throws(
    () => runCatalogPipeline({ ...base, qualityGateEvaluatedAt: "2026-12-18T12:00:10Z", publicationEvaluatedAt: "2026-12-18T12:00:05Z" }),
    /qualityGateEvaluatedAt <= publicationEvaluatedAt/
  );
  for (const badTs of ["not-a-timestamp", "2026-02-30T12:00:00Z"]) {
    assert.throws(() => runCatalogPipeline({ ...base, composedAt: badTs }), /Invalid ISO timestamp or calendar date/);
  }
});

test("R10-02: validates humanReviews strictly and enforces Human Review ordering after Quality Gate", () => {
  const base = {
    versionId: "ver-pl-hr",
    version: 2,
    locale: "ru",
    item,
    claims,
    evidenceList,
    sources: [src],
    seoReviewId: "rev-pl-seo-h",
    qualityGateReviewId: "rev-pl-qg-h",
    composedAt: "2026-12-18T12:00:00Z",
    seoReviewedAt: "2026-12-18T12:10:00Z",
    qualityGateEvaluatedAt: "2026-12-18T12:20:00Z",
    publicationEvaluatedAt: "2026-12-18T12:30:00Z"
  };

  assert.equal(runCatalogPipeline(base).publication.decision, "REVISE");
  assert.equal(runCatalogPipeline({ ...base, humanReviews: [] }).publication.decision, "REVISE");
  assert.throws(() => runCatalogPipeline({ ...base, humanReviews: null }), /Invalid humanReviews/);
  for (const bad of ["reviews", 42, {}]) {
    assert.throws(() => runCatalogPipeline({ ...base, humanReviews: bad }), /Invalid humanReviews/);
  }

  for (const ts of ["2026-12-18T12:19:59Z", "2026-12-18T12:20:00Z"]) {
    const blocked = runCatalogPipeline({
      ...base,
      humanReviews: [
        {
          id: "rev-pl-hum-early",
          versionId: "ver-pl-hr",
          stage: "human_review",
          decision: "APPROVE",
          reviewer: "human",
          reasons: ["Too early"],
          createdAt: ts
        }
      ]
    });
    assert.notEqual(blocked.publication.decision, "APPROVE");
    assert.equal(blocked.publication.readyForPublication, false);
    assert.equal(blocked.publication.updatedItem.publishedVersionId, "ver-prev-1");
  }

  const approved = runCatalogPipeline({
    ...base,
    humanReviews: [
      {
        id: "rev-pl-hum-valid",
        versionId: "ver-pl-hr",
        stage: "human_review",
        decision: "APPROVE",
        reviewer: "human",
        reasons: ["Approved after Quality Gate"],
        createdAt: "2026-12-18T12:25:00Z"
      }
    ]
  });
  assert.equal(approved.publication.decision, "APPROVE");
  assert.equal(approved.publication.readyForPublication, true);
  assert.equal(approved.publication.updatedItem.publishedVersionId, "ver-pl-hr");
  assert.equal(item.publishedVersionId, "ver-prev-1");
});

test("R11-03: PipelineRunResult exposes input publicationEvaluatedAt", () => {
  const res = runCatalogPipeline({
    versionId: "ver-pl-eval",
    version: 2,
    locale: "ru",
    item,
    claims,
    evidenceList,
    sources: [src],
    seoReviewId: "rev-pl-seo-e",
    qualityGateReviewId: "rev-pl-qg-e",
    composedAt: "2026-12-18T12:00:00Z",
    seoReviewedAt: "2026-12-18T12:10:00Z",
    qualityGateEvaluatedAt: "2026-12-18T12:20:00Z",
    publicationEvaluatedAt: "2026-12-18T12:30:00Z"
  });
  assert.equal(res.publicationEvaluatedAt, "2026-12-18T12:30:00Z");
});
