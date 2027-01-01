import test from "node:test";
import assert from "node:assert/strict";
import { evaluateQualityGate } from "../src/lib/quality-gate.mjs";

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
  id: "ver-qg-1",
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

const seoApprove = (createdAt = "2026-12-18T12:10:00Z", overrides = {}) => ({
  id: "rev-seo-1",
  versionId: "ver-qg-1",
  stage: "seo_review",
  decision: "APPROVE",
  reviewer: "developer",
  reasons: ["SEO review passed"],
  createdAt,
  ...overrides
});

test("R8-01, R8-02 & R8-04: approves without Human Review at exact evaluatedAt, ignores future reviews, keeps humanApproved=false and readyForPublication=false", () => {
  const claims = allClaims();
  const card = makeCard(claims.map((c) => c.id));
  const res = evaluateQualityGate({
    reviewId: "rev-qg-ok",
    item,
    cardVersion: card,
    claims,
    validEvidenceIds: evSet(claims),
    reviews: [
      seoApprove("2026-12-18T13:00:00Z"),
      {
        id: "rev-seo-future-reject",
        versionId: "ver-qg-1",
        stage: "seo_review",
        decision: "REJECT",
        reviewer: "developer",
        reasons: ["Future review after evaluatedAt"],
        createdAt: "2026-12-18T13:00:01Z"
      }
    ],
    evaluatedAt: "2026-12-18T13:00:00Z"
  });
  assert.equal(res.decision, "APPROVE");
  assert.equal(res.qualityGateApproved, true);
  assert.equal(res.humanApproved, false);
  assert.equal(res.readyForPublication, false);
  assert.deepEqual(res.blockingReasons, []);

  const onlyFutureApprove = evaluateQualityGate({
    reviewId: "rev-qg-future-only",
    item,
    cardVersion: card,
    claims,
    validEvidenceIds: evSet(claims),
    reviews: [seoApprove("2026-12-18T14:00:00Z")],
    evaluatedAt: "2026-12-18T13:00:00Z"
  });
  assert.equal(onlyFutureApprove.decision, "REVISE");
  assert.equal(onlyFutureApprove.qualityGateApproved, false);
  assert.equal(onlyFutureApprove.humanApproved, false);
  assert.equal(onlyFutureApprove.readyForPublication, false);
});

test("R8-03: SEO review states, synthetic exclusion, wrong version, and invalid human_review role", () => {
  const claims = allClaims();
  const card = makeCard(claims.map((c) => c.id));
  const run = (reviews) =>
    evaluateQualityGate({
      reviewId: "rev-qg-case",
      item,
      cardVersion: card,
      claims,
      validEvidenceIds: evSet(claims),
      reviews,
      evaluatedAt: "2026-12-18T13:00:00Z"
    });

  for (const list of [
    [],
    [seoApprove("2026-12-18T12:10:00Z", { decision: "REJECT" })],
    [
      seoApprove("2026-12-18T12:10:00Z"),
      seoApprove("2026-12-18T12:20:00Z", { id: "rev-seo-2", decision: "REJECT" })
    ],
    [seoApprove("2026-12-18T12:10:00Z", { synthetic: true })],
    [seoApprove("2026-12-18T12:10:00Z", { versionId: "ver-other" })]
  ]) {
    const r = run(list);
    assert.notEqual(r.decision, "APPROVE");
    assert.equal(r.qualityGateApproved, false);
    assert.equal(r.humanApproved, false);
    assert.equal(r.readyForPublication, false);
  }

  assert.throws(
    () =>
      run([
        seoApprove(),
        {
          id: "rev-hum-bad-role",
          versionId: "ver-qg-1",
          stage: "human_review",
          decision: "APPROVE",
          reviewer: "developer",
          reasons: ["Invalid role"],
          createdAt: "2026-12-18T12:30:00Z"
        }
      ]),
    /human_review requires reviewer=human/
  );
});

test("R8-03: rejects duplicate/malformed entries, blocks empty/unsupported/unknown sections, synthetic records, and keeps inputs immutable", () => {
  const claims = allClaims();
  const card = makeCard(claims.map((c) => c.id));
  const validEv = evSet(claims);

  assert.throws(
    () =>
      evaluateQualityGate({
        reviewId: "rev-qg-dup-rev",
        item,
        cardVersion: card,
        claims,
        validEvidenceIds: validEv,
        reviews: [seoApprove(), seoApprove()],
        evaluatedAt: "2026-12-18T13:00:00Z"
      }),
    /Duplicate Review id/
  );
  assert.throws(
    () =>
      evaluateQualityGate({
        reviewId: "rev-qg-bad-rev",
        item,
        cardVersion: card,
        claims,
        validEvidenceIds: validEv,
        reviews: [null],
        evaluatedAt: "2026-12-18T13:00:00Z"
      }),
    /Invalid Review at index 0/
  );
  assert.throws(
    () =>
      evaluateQualityGate({
        reviewId: "rev-qg-dup-clm",
        item,
        cardVersion: card,
        claims: [...claims, claims[0]],
        validEvidenceIds: validEv,
        reviews: [seoApprove()],
        evaluatedAt: "2026-12-18T13:00:00Z"
      }),
    /Duplicate Claim id/
  );

  const emptyClm = evaluateQualityGate({
    reviewId: "rev-qg-empty-clm",
    item,
    cardVersion: makeCard([]),
    claims: [],
    validEvidenceIds: new Set(),
    reviews: [seoApprove()],
    evaluatedAt: "2026-12-18T13:00:00Z"
  });
  assert.equal(emptyClm.decision, "REVISE");
  assert.equal(emptyClm.readyForPublication, false);

  const unsup = [...claims.slice(0, 3), makeClaim("clm-alt", "alternative", "insufficient")];
  const rUnsup = evaluateQualityGate({
    reviewId: "rev-qg-unsup",
    item,
    cardVersion: card,
    claims: unsup,
    validEvidenceIds: evSet(unsup),
    reviews: [seoApprove()],
    evaluatedAt: "2026-12-18T13:00:00Z"
  });
  assert.equal(rUnsup.decision, "REVISE");

  const rUnknown = evaluateQualityGate({
    reviewId: "rev-qg-unk",
    item,
    cardVersion: makeCard(claims.map((c) => c.id), {
      unknownFields: [{ field: "capability", reason: "Pending confirmation" }]
    }),
    claims,
    validEvidenceIds: validEv,
    reviews: [seoApprove()],
    evaluatedAt: "2026-12-18T13:00:00Z"
  });
  assert.equal(rUnknown.decision, "REVISE");
  // unknownFields по необязательному pricing не блокируют.
  const rUnknownOpt = evaluateQualityGate({
    reviewId: "rev-qg-unk-opt",
    item,
    cardVersion: makeCard(claims.map((c) => c.id), {
      unknownFields: [{ field: "pricing", reason: "Pending confirmation" }]
    }),
    claims,
    validEvidenceIds: validEv,
    reviews: [seoApprove()],
    evaluatedAt: "2026-12-18T13:00:00Z"
  });
  assert.equal(rUnknownOpt.decision, "APPROVE");

  for (const synCase of [
    { item: { ...item, slug: "demo-clip" }, cardVersion: card, claims },
    { item, cardVersion: makeCard(claims.map((c) => c.id), { id: "ver-demo-1", synthetic: true }), claims },
    { item, cardVersion: card, claims: [...claims.slice(0, 3), makeClaim("clm-alt", "alternative", "supported", { synthetic: true })] }
  ]) {
    const rSyn = evaluateQualityGate({
      reviewId: "rev-qg-syn",
      item: synCase.item,
      cardVersion: synCase.cardVersion,
      claims: synCase.claims,
      validEvidenceIds: evSet(synCase.claims),
      reviews: [seoApprove()],
      evaluatedAt: "2026-12-18T13:00:00Z"
    });
    assert.equal(rSyn.decision, "REJECT");
    assert.equal(rSyn.readyForPublication, false);
  }

  const frozenItem = Object.freeze({ ...item });
  const frozenClaims = Object.freeze(
    allClaims().map((c) =>
      Object.freeze({
        ...c,
        evidenceIds: Object.freeze([...c.evidenceIds]),
        contradictingEvidenceIds: Object.freeze([...c.contradictingEvidenceIds])
      })
    )
  );
  const frozenCard = Object.freeze({
    ...makeCard(frozenClaims.map((c) => c.id)),
    claimIds: Object.freeze(frozenClaims.map((c) => c.id)),
    editorialNotes: Object.freeze(["Immutable note."]),
    unknownFields: Object.freeze([])
  });
  const frozenReviews = Object.freeze([Object.freeze({ ...seoApprove(), reasons: Object.freeze(["SEO passed"]) })]);
  const rFrozen = evaluateQualityGate({
    reviewId: "rev-qg-frozen",
    item: frozenItem,
    cardVersion: frozenCard,
    claims: frozenClaims,
    validEvidenceIds: evSet(frozenClaims),
    reviews: frozenReviews,
    evaluatedAt: "2026-12-18T13:00:00Z"
  });
  assert.equal(rFrozen.decision, "APPROVE");
  assert.equal(rFrozen.qualityGateApproved, true);
  assert.equal(rFrozen.humanApproved, false);
  assert.equal(rFrozen.readyForPublication, false);
});

test("R8-05: rejects input.reviewId colliding with any incoming Review regardless of stage or synthetic flag", () => {
  const claims = allClaims();
  const card = makeCard(claims.map((c) => c.id));
  const validEv = evSet(claims);
  for (const incoming of [
    seoApprove("2026-12-18T12:10:00Z", { id: "rev-dup-out" }),
    {
      id: "rev-dup-out",
      versionId: "ver-qg-1",
      stage: "human_review",
      decision: "REJECT",
      reviewer: "human",
      reasons: ["Different stage collision"],
      createdAt: "2026-12-18T12:15:00Z"
    },
    seoApprove("2026-12-18T12:10:00Z", { id: "rev-dup-out", synthetic: true })
  ]) {
    assert.throws(
      () =>
        evaluateQualityGate({
          reviewId: "rev-dup-out",
          item,
          cardVersion: card,
          claims,
          validEvidenceIds: validEv,
          reviews: [incoming],
          evaluatedAt: "2026-12-18T13:00:00Z"
        }),
      /Duplicate output Review id: rev-dup-out/
    );
  }
});

test("R8-05: blocks when two valid non-synthetic seo_review records conflict at the same latest createdAt", () => {
  const claims = allClaims();
  const card = makeCard(claims.map((c) => c.id));
  const res = evaluateQualityGate({
    reviewId: "rev-qg-seo-tie",
    item,
    cardVersion: card,
    claims,
    validEvidenceIds: evSet(claims),
    reviews: [
      seoApprove("2026-12-18T12:25:00Z", { id: "rev-seo-tie-1", decision: "APPROVE" }),
      seoApprove("2026-12-18T12:25:00Z", { id: "rev-seo-tie-2", decision: "REJECT" })
    ],
    evaluatedAt: "2026-12-18T13:00:00Z"
  });
  assert.notEqual(res.decision, "APPROVE");
  assert.equal(res.qualityGateApproved, false);
  assert.equal(res.humanApproved, false);
  assert.equal(res.readyForPublication, false);
  assert.ok(res.blockingReasons.some((r) => r.includes("Conflicting seo_review decisions at identical timestamp")));
});
