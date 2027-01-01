// Обязательное покрытие SEO Review, Quality Gate и Publication Gate: только подтверждённое capability.
// pricing, limit, caveat и alternative необязательны: их отсутствие или unknownFields по ним не дают REVISE.
// Сохранено: synthetic -> REJECT, неподтверждённые и просроченные volatile утверждения блокируются.
import test from "node:test";
import assert from "node:assert/strict";
import { reviewCardSeo } from "../src/lib/seo-reviewer.mjs";
import { evaluateQualityGate, hasLimitCaveat } from "../src/lib/quality-gate.mjs";
import { evaluatePublicationGate } from "../src/lib/publication-gate.mjs";

const item = {
  id: "item-ai-1",
  slug: "clip-studio",
  name: "Clip Studio",
  kind: "ai_service",
  defaultLocale: "ru",
  publishedVersionId: null
};

const makeClaim = (id, category, status = "supported", extra = {}) => ({
  id,
  itemId: "item-ai-1",
  category,
  statement: "Verified statement for " + category + " section.",
  volatile: false,
  reviewAfter: null,
  status,
  evidenceIds: ["ev-" + id],
  contradictingEvidenceIds: [],
  ...extra
});

const evSet = (claims) => new Set(claims.flatMap((c) => [...c.evidenceIds, ...c.contradictingEvidenceIds]));

const makeCard = (claimIds, overrides = {}) => ({
  id: "ver-cap-1",
  itemId: "item-ai-1",
  version: 1,
  locale: "ru",
  summary: "Clip Studio: verified overview of its editing capabilities for short videos.",
  claimIds,
  editorialNotes: ["Editorial note separated from factual claims."],
  unknownFields: [],
  createdAt: "2026-12-18T12:00:00Z",
  ...overrides
});

const capOnly = () => [makeClaim("clm-cap", "capability")];

const runSeo = (claims, cardOverrides = {}, itemOverride = item) =>
  reviewCardSeo({
    reviewId: "rev-seo-cap",
    item: itemOverride,
    cardVersion: makeCard(claims.map((c) => c.id), cardOverrides),
    claims,
    validEvidenceIds: evSet(claims),
    reviewedAt: "2026-12-18T12:10:00Z"
  });

const runQg = (claims, seoReview, cardOverrides = {}, itemOverride = item) =>
  evaluateQualityGate({
    reviewId: "rev-qg-cap",
    item: itemOverride,
    cardVersion: makeCard(claims.map((c) => c.id), cardOverrides),
    claims,
    validEvidenceIds: evSet(claims),
    reviews: seoReview ? [seoReview] : [],
    evaluatedAt: "2026-12-18T12:20:00Z"
  });

const humanApprove = {
  id: "rev-hum-cap",
  versionId: "ver-cap-1",
  stage: "human_review",
  decision: "APPROVE",
  reviewer: "human",
  reasons: ["Human reviewer approved"],
  createdAt: "2026-12-18T12:30:00Z"
};

test("capability-only card passes SEO Review, Quality Gate and Publication Gate without pricing/limit/caveat/alternative", () => {
  const claims = capOnly();
  const seo = runSeo(claims);
  assert.equal(seo.decision, "APPROVE");
  assert.deepEqual(seo.missingSections, []);
  assert.equal(seo.indexable, true);

  const qg = runQg(claims, seo.review);
  assert.equal(qg.decision, "APPROVE");
  assert.deepEqual(qg.blockingReasons, []);
  assert.equal(qg.qualityGateApproved, true);

  const pg = evaluatePublicationGate({
    item,
    cardVersion: makeCard(["clm-cap"]),
    claims,
    validEvidenceIds: evSet(claims),
    reviews: [seo.review, qg.review, humanApprove],
    evaluatedAt: "2026-12-18T12:30:00Z"
  });
  assert.equal(pg.decision, "APPROVE");
  assert.equal(pg.readyForPublication, true);
  assert.deepEqual(pg.blockingReasons, []);
});

test("card without confirmed capability gets REVISE from every gate", () => {
  const noCap = [makeClaim("clm-lim", "limit"), makeClaim("clm-prc", "pricing"), makeClaim("clm-alt", "alternative")];
  const seo = runSeo(noCap);
  assert.equal(seo.decision, "REVISE");
  assert.deepEqual(seo.missingSections, ["capability"]);

  const insufficient = [makeClaim("clm-cap", "capability", "insufficient")];
  assert.equal(runSeo(insufficient).decision, "REVISE");

  const qg = runQg(noCap, null);
  assert.equal(qg.decision, "REVISE");
  assert.ok(qg.blockingReasons.includes("Required section lacks current supported coverage: capability"));

  const pg = evaluatePublicationGate({
    item,
    cardVersion: makeCard(noCap.map((c) => c.id)),
    claims: noCap,
    validEvidenceIds: evSet(noCap),
    reviews: [seo.review, qg.review, humanApprove],
    evaluatedAt: "2026-12-18T12:30:00Z"
  });
  assert.equal(pg.decision, "REVISE");
  assert.equal(pg.readyForPublication, false);
});

test("synthetic item, CardVersion or Claim gets REJECT from every gate", () => {
  const claims = capOnly();
  assert.equal(runSeo(claims, {}, { ...item, synthetic: true }).decision, "REJECT");
  assert.equal(runSeo(claims, { synthetic: true }).decision, "REJECT");
  assert.equal(runQg(claims, null, { synthetic: true }).decision, "REJECT");
  assert.equal(runQg([makeClaim("clm-cap", "capability", "supported", { synthetic: true })], null).decision, "REJECT");
  const pg = evaluatePublicationGate({
    item,
    cardVersion: makeCard(["clm-cap"], { synthetic: true }),
    claims,
    validEvidenceIds: evSet(claims),
    reviews: [humanApprove],
    evaluatedAt: "2026-12-18T12:30:00Z"
  });
  assert.equal(pg.decision, "REJECT");
  assert.equal(pg.readyForPublication, false);
});

test("unknownFields block only capability; pricing and limit unknownFields do not block", () => {
  const claims = [makeClaim("clm-cap", "capability"), makeClaim("clm-prc", "pricing")];
  for (const field of ["pricing", "limit", "pricing:clm-x", "limit:clm-y"]) {
    const seo = runSeo(claims, { unknownFields: [{ field, reason: "not covered" }] });
    assert.equal(seo.decision, "APPROVE", field);
    assert.deepEqual(seo.missingSections, [], field);
    assert.equal(runQg(claims, seo.review, { unknownFields: [{ field, reason: "not covered" }] }).decision, "APPROVE", field);
  }
  const capGap = runSeo(claims, { unknownFields: [{ field: "capability:clm-cap", reason: "unverified" }] });
  assert.equal(capGap.decision, "REVISE");
  assert.deepEqual(capGap.missingSections, ["capability"]);
});

test("the three gates share one required-section rule and agree on the same capability-only input", () => {
  const claims = capOnly();
  const seo = runSeo(claims);
  const qg = runQg(claims, seo.review);
  const pg = evaluatePublicationGate({
    item,
    cardVersion: makeCard(["clm-cap"]),
    claims,
    validEvidenceIds: evSet(claims),
    reviews: [seo.review, qg.review, humanApprove],
    evaluatedAt: "2026-12-18T12:30:00Z"
  });
  assert.deepEqual([seo.decision, qg.decision, pg.decision], ["APPROVE", "APPROVE", "APPROVE"]);
});

test("hasLimitCaveat keeps its signature: takes supported categories, returns true only for a supported caveat", () => {
  assert.equal(hasLimitCaveat(new Set(["caveat"])), true);
  assert.equal(hasLimitCaveat(new Set(["capability", "limit"])), false);
  assert.equal(hasLimitCaveat(new Set()), false);
});
