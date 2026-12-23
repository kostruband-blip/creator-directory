import test from "node:test";
import assert from "node:assert/strict";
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
  volatile: category === "limit" || category === "pricing",
  reviewAfter: category === "limit" || category === "pricing" ? "2026-12-18" : null,
  status,
  evidenceIds: ["ev-" + id],
  contradictingEvidenceIds: [],
  ...extra
});

const allClaims = () => [
  makeClaim("clm-cap", "capability"),
  makeClaim("clm-lim", "limit"),
  makeClaim("clm-prc", "pricing"),
  makeClaim("clm-alt", "alternative")
];

const evSet = (claims) => new Set(claims.flatMap((c) => [...c.evidenceIds, ...c.contradictingEvidenceIds]));

const makeCard = (claimIds, overrides = {}) => ({
  id: "ver-pg-1",
  itemId: "item-ai-1",
  version: 1,
  locale: "ru",
  summary: "Clip Studio: verified overview of capabilities, free limits, pricing, and alternatives.",
  claimIds,
  editorialNotes: ["Editorial note separated from factual claims."],
  unknownFields: [],
  createdAt: "2026-12-18T12:00:00Z",
  ...overrides
});

const fullApprovalChain = () => [
  {
    id: "rev-seo-1",
    versionId: "ver-pg-1",
    stage: "seo_review",
    decision: "APPROVE",
    reviewer: "developer",
    reasons: ["SEO review passed"],
    createdAt: "2026-12-18T12:10:00Z"
  },
  {
    id: "rev-qg-1",
    versionId: "ver-pg-1",
    stage: "quality_gate",
    decision: "APPROVE",
    reviewer: "architect",
    reasons: ["Quality gate passed"],
    createdAt: "2026-12-18T12:20:00Z"
  },
  {
    id: "rev-hum-1",
    versionId: "ver-pg-1",
    stage: "human_review",
    decision: "APPROVE",
    reviewer: "human",
    reasons: ["Human reviewer approved"],
    createdAt: "2026-12-18T12:30:00Z"
  }
];

test("PublicationGate: authorizes publication only when seo_review, quality_gate, and human_review APPROVE without mutating input item", () => {
  const frozenItem = Object.freeze({ ...item });
  const claims = allClaims();
  const card = makeCard(claims.map((c) => c.id));
  const res = evaluatePublicationGate({
    item: frozenItem,
    cardVersion: card,
    claims,
    validEvidenceIds: evSet(claims),
    reviews: fullApprovalChain(),
    evaluatedAt: "2026-12-18T12:30:00Z"
  });
  assert.equal(res.decision, "APPROVE");
  assert.equal(res.seoApproved, true);
  assert.equal(res.qualityGateApproved, true);
  assert.equal(res.humanApproved, true);
  assert.equal(res.readyForPublication, true);
  assert.equal(res.nextPublishedVersionId, "ver-pg-1");
  assert.equal(res.updatedItem.publishedVersionId, "ver-pg-1");
  assert.equal(frozenItem.publishedVersionId, null);
  assert.deepEqual(res.blockingReasons, []);
});

test("PublicationGate: blocks missing stages, synthetic human_review, future approval, tie conflict, and synthetic records", () => {
  const claims = allClaims();
  const card = makeCard(claims.map((c) => c.id));
  const validEv = evSet(claims);
  const chain = fullApprovalChain();

  for (const reviews of [
    chain.slice(0, 2),
    [chain[0], chain[1], { ...chain[2], synthetic: true }],
    [chain[0], chain[1], { ...chain[2], createdAt: "2026-12-18T12:30:01Z" }],
    [
      ...chain,
      {
        id: "rev-hum-tie",
        versionId: "ver-pg-1",
        stage: "human_review",
        decision: "REJECT",
        reviewer: "human",
        reasons: ["Tie conflict"],
        createdAt: "2026-12-18T12:30:00Z"
      }
    ]
  ]) {
    const blocked = evaluatePublicationGate({
      item,
      cardVersion: card,
      claims,
      validEvidenceIds: validEv,
      reviews,
      evaluatedAt: "2026-12-18T12:30:00Z"
    });
    assert.notEqual(blocked.decision, "APPROVE");
    assert.equal(blocked.readyForPublication, false);
    assert.equal(blocked.nextPublishedVersionId, null);
    assert.equal(blocked.updatedItem.publishedVersionId, null);
  }

  const syn = evaluatePublicationGate({
    item,
    cardVersion: makeCard(claims.map((c) => c.id), { id: "ver-demo-1", synthetic: true }),
    claims,
    validEvidenceIds: validEv,
    reviews: chain,
    evaluatedAt: "2026-12-18T12:30:00Z"
  });
  assert.equal(syn.decision, "REJECT");
  assert.equal(syn.readyForPublication, false);
  assert.equal(syn.nextPublishedVersionId, null);
});

test("R9-01..R9-03: preserves prior publishedVersionId on REVISE/REJECT and updates on APPROVE", () => {
  const prevItem = Object.freeze({ ...item, publishedVersionId: "ver-old-1" });
  const claims = allClaims();
  const card = makeCard(claims.map((c) => c.id));
  const ev = evSet(claims);
  const ok = evaluatePublicationGate({ item: prevItem, cardVersion: card, claims, validEvidenceIds: ev, reviews: fullApprovalChain(), evaluatedAt: "2026-12-18T12:30:00Z" });
  assert.equal(ok.decision, "APPROVE");
  assert.equal(ok.updatedItem.publishedVersionId, "ver-pg-1");
  assert.equal(prevItem.publishedVersionId, "ver-old-1");
  const rev = evaluatePublicationGate({ item: prevItem, cardVersion: card, claims, validEvidenceIds: ev, reviews: fullApprovalChain().slice(0, 2), evaluatedAt: "2026-12-18T12:30:00Z" });
  assert.equal(rev.decision, "REVISE");
  assert.equal(rev.updatedItem.publishedVersionId, "ver-old-1");
  const rej = evaluatePublicationGate({ item: prevItem, cardVersion: makeCard(claims.map((c) => c.id), { id: "ver-demo-2", synthetic: true }), claims, validEvidenceIds: ev, reviews: fullApprovalChain(), evaluatedAt: "2026-12-18T12:30:00Z" });
  assert.equal(rej.decision, "REJECT");
  assert.equal(rej.updatedItem.publishedVersionId, "ver-old-1");
});

test("R9-02..R9-03: enforces strict approval order and ignores earlier APPROVE after later REJECT", () => {
  const prevItem = Object.freeze({ ...item, publishedVersionId: "ver-old-1" });
  const claims = allClaims();
  const card = makeCard(claims.map((c) => c.id));
  const ev = evSet(claims);
  const [seo, qg, hum] = fullApprovalChain();
  for (const badReviews of [
    [seo, { ...qg, createdAt: "2026-12-18T12:25:00Z" }, { ...hum, createdAt: "2026-12-18T12:20:00Z" }],
    [{ ...seo, createdAt: "2026-12-18T12:25:00Z" }, { ...qg, createdAt: "2026-12-18T12:15:00Z" }, hum],
    [seo, { ...qg, createdAt: "2026-12-18T12:10:00Z" }, hum],
    [seo, qg, { ...hum, createdAt: "2026-12-18T12:20:00Z" }],
    [seo, qg, hum, { ...hum, id: "rev-hum-late-rej", decision: "REJECT", createdAt: "2026-12-18T12:35:00Z" }]
  ]) {
    const r = evaluatePublicationGate({ item: prevItem, cardVersion: card, claims, validEvidenceIds: ev, reviews: badReviews, evaluatedAt: "2026-12-18T12:40:00Z" });
    assert.notEqual(r.decision, "APPROVE");
    assert.equal(r.readyForPublication, false);
    assert.equal(r.updatedItem.publishedVersionId, "ver-old-1");
  }
});
