import test from "node:test";
import assert from "node:assert/strict";
import { reviewCardSeo } from "../src/lib/seo-reviewer.mjs";

const item = {
  id: "item-ai-1",
  slug: "clip-studio",
  name: "Clip Studio",
  kind: "ai_service",
  defaultLocale: "ru",
  publishedVersionId: null
};

const makeClaim = (id, category, status = "supported", itemId = "item-ai-1", extra = {}) => ({
  id,
  itemId,
  category,
  statement: "Verified statement for " + category + " section.",
  volatile: category === "limit" || category === "pricing",
  reviewAfter: category === "limit" || category === "pricing" ? "2026-12-18" : null,
  status,
  evidenceIds: ["ev-" + id],
  contradictingEvidenceIds: [],
  ...extra
});

const allFourClaims = () => [
  makeClaim("clm-cap", "capability"),
  makeClaim("clm-lim", "limit"),
  makeClaim("clm-prc", "pricing"),
  makeClaim("clm-alt", "alternative")
];

const validEvSet = (claims) => {
  const ids = new Set();
  for (const c of claims) {
    for (const e of c.evidenceIds) ids.add(e);
    for (const e of c.contradictingEvidenceIds) ids.add(e);
  }
  return ids;
};

const makeCard = (claimIds, overrides = {}) => ({
  id: "ver-seo-1",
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

test("R7-01..R7-04: boundary reviewAfter === date(reviewedAt) and non-volatile claims pass while publishable=false", () => {
  const claims = [
    makeClaim("clm-cap", "capability", "supported", "item-ai-1", { volatile: false, reviewAfter: "2020-01-01" }),
    makeClaim("clm-lim", "limit", "supported", "item-ai-1", { volatile: true, reviewAfter: "2026-12-18" }),
    makeClaim("clm-prc", "pricing", "supported", "item-ai-1", { volatile: true, reviewAfter: "2026-12-18" }),
    makeClaim("clm-alt", "alternative", "supported", "item-ai-1", { volatile: false, reviewAfter: null })
  ];
  const res = reviewCardSeo({
    reviewId: "rev-seo-all",
    item,
    cardVersion: makeCard(claims.map((c) => c.id)),
    claims,
    validEvidenceIds: validEvSet(claims),
    reviewedAt: "2026-12-18T23:59:59-05:00"
  });
  assert.equal(res.decision, "APPROVE");
  assert.equal(res.review.stage, "seo_review");
  assert.equal(res.indexable, true);
  assert.equal(res.canonicalPath, "/ru/catalog/clip-studio");
  assert.deepEqual(res.missingSections, []);
  assert.equal(res.publishable, false);
});

test("R7-04 & R7-05: expired or synthetic optional sections do not block; expired or synthetic capability does", () => {
  // Просроченный volatile limit: секция необязательна (не в missingSections), но сама просрочка
  // по-прежнему блокирует (REVISE), как и раньше.
  const expiredLimit = Object.freeze(
    makeClaim("clm-lim", "limit", "supported", "item-ai-1", { volatile: true, reviewAfter: "2026-12-17" })
  );
  const claimsOpt = [
    makeClaim("clm-cap", "capability"),
    expiredLimit,
    makeClaim("clm-prc", "pricing"),
    makeClaim("clm-alt", "alternative")
  ];
  const rOpt = reviewCardSeo({
    reviewId: "rev-seo-exp-opt",
    item,
    cardVersion: makeCard(claimsOpt.map((c) => c.id)),
    claims: claimsOpt,
    validEvidenceIds: validEvSet(claimsOpt),
    reviewedAt: "2026-12-18T12:30:00Z"
  });
  assert.equal(rOpt.decision, "REVISE");
  assert.deepEqual(rOpt.missingSections, []);
  assert.ok(rOpt.review.reasons.some((r) => r.includes("Expired volatile Claim(s)") && r.includes("clm-lim")));
  assert.equal(expiredLimit.status, "supported");

  // Просроченный volatile capability — обязательная секция: REVISE.
  const claimsExp = [
    makeClaim("clm-cap", "capability", "supported", "item-ai-1", { volatile: true, reviewAfter: "2026-12-17" }),
    makeClaim("clm-lim", "limit"),
    makeClaim("clm-prc", "pricing"),
    makeClaim("clm-alt", "alternative")
  ];
  const rExp = reviewCardSeo({
    reviewId: "rev-seo-exp",
    item,
    cardVersion: makeCard(claimsExp.map((c) => c.id)),
    claims: claimsExp,
    validEvidenceIds: validEvSet(claimsExp),
    reviewedAt: "2026-12-18T12:30:00Z"
  });
  assert.equal(rExp.decision, "REVISE");
  assert.deepEqual(rExp.missingSections, ["capability"]);
  assert.equal(rExp.publishable, false);

  // Синтетическое capability не покрывает секцию: REVISE.
  const claimsSyn = [
    makeClaim("clm-cap", "capability", "supported", "item-ai-1", { synthetic: true }),
    makeClaim("clm-lim", "limit"),
    makeClaim("clm-prc", "pricing"),
    makeClaim("clm-alt", "alternative")
  ];
  const rSyn = reviewCardSeo({
    reviewId: "rev-seo-syn-clm",
    item,
    cardVersion: makeCard(claimsSyn.map((c) => c.id)),
    claims: claimsSyn,
    validEvidenceIds: validEvSet(claimsSyn),
    reviewedAt: "2026-12-18T12:30:00Z"
  });
  assert.equal(rSyn.decision, "REVISE");
  assert.deepEqual(rSyn.missingSections, ["capability"]);
  assert.equal(rSyn.publishable, false);

  // Синтетическое pricing: секция необязательна (не в missingSections), но наличие синтетического
  // утверждения по-прежнему фиксируется как причина REVISE.
  const claimsSynOpt = [makeClaim("clm-cap", "capability"), makeClaim("clm-prc", "pricing", "supported", "item-ai-1", { synthetic: true })];
  const rSynOpt = reviewCardSeo({
    reviewId: "rev-seo-syn-opt",
    item,
    cardVersion: makeCard(claimsSynOpt.map((c) => c.id)),
    claims: claimsSynOpt,
    validEvidenceIds: validEvSet(claimsSynOpt),
    reviewedAt: "2026-12-18T12:30:00Z"
  });
  assert.equal(rSynOpt.decision, "REVISE");
  assert.deepEqual(rSynOpt.missingSections, []);
  assert.ok(rSynOpt.review.reasons.some((r) => r.includes("Synthetic Claim(s) excluded")));
});

test("R7-06 & R7-02: validates independent validEvidenceIds (support + contradicting), Claim consistency, and synthetic card REJECT", () => {
  const claims = allFourClaims();
  assert.throws(
    () =>
      reviewCardSeo({
        reviewId: "rev-missing-ev",
        item,
        cardVersion: makeCard(claims.map((c) => c.id)),
        claims,
        validEvidenceIds: new Set(["ev-clm-cap", "ev-clm-prc", "ev-clm-alt"]),
        reviewedAt: "2026-12-18T12:34:00Z"
      }),
    /missing Evidence ev-clm-lim\b/
  );

  const contraClaim = makeClaim("clm-cap", "capability", "contradicted", "item-ai-1", {
    evidenceIds: ["ev-clm-cap"],
    contradictingEvidenceIds: ["ev-contra-missing"]
  });
  assert.throws(
    () =>
      reviewCardSeo({
        reviewId: "rev-missing-contra-ev",
        item,
        cardVersion: makeCard(["clm-cap"]),
        claims: [contraClaim],
        validEvidenceIds: new Set(["ev-clm-cap"]),
        reviewedAt: "2026-12-18T12:35:00Z"
      }),
    /missing contradicting Evidence ev-contra-missing\b/
  );

  const synCard = reviewCardSeo({
    reviewId: "rev-syn-card",
    item,
    cardVersion: makeCard(claims.map((c) => c.id), { id: "ver-demo-1", synthetic: true }),
    claims,
    validEvidenceIds: validEvSet(claims),
    reviewedAt: "2026-12-18T12:38:00Z"
  });
  assert.equal(synCard.decision, "REJECT");
  assert.equal(synCard.indexable, false);
  assert.equal(synCard.publishable, false);
});

test("R7-08 (R7-02): enforces all Claim reference integrity and malformed element checks", () => {
  const claims = allFourClaims();

  assert.throws(
    () =>
      reviewCardSeo({
        reviewId: "rev-r708-dup-card",
        item,
        cardVersion: makeCard(["clm-cap", "clm-cap"]),
        claims: [claims[0]],
        validEvidenceIds: validEvSet([claims[0]]),
        reviewedAt: "2026-12-18T12:40:00Z"
      }),
    /duplicate claimId/
  );

  assert.throws(
    () =>
      reviewCardSeo({
        reviewId: "rev-r708-dup-arr",
        item,
        cardVersion: makeCard(claims.map((c) => c.id)),
        claims: [...claims, claims[0]],
        validEvidenceIds: validEvSet(claims),
        reviewedAt: "2026-12-18T12:41:00Z"
      }),
    /Duplicate Claim id/
  );

  assert.throws(
    () =>
      reviewCardSeo({
        reviewId: "rev-r708-missing-claim",
        item,
        cardVersion: makeCard(["clm-cap", "clm-missing"]),
        claims: [claims[0]],
        validEvidenceIds: validEvSet([claims[0]]),
        reviewedAt: "2026-12-18T12:42:00Z"
      }),
    /missing Claim id/
  );

  assert.throws(
    () =>
      reviewCardSeo({
        reviewId: "rev-r708-extra-claim",
        item,
        cardVersion: makeCard(["clm-cap"]),
        claims,
        validEvidenceIds: validEvSet(claims),
        reviewedAt: "2026-12-18T12:43:00Z"
      }),
    /Extra Claim not referenced/
  );

  assert.throws(
    () =>
      reviewCardSeo({
        reviewId: "rev-r708-cross-item",
        item,
        cardVersion: makeCard(["clm-other"]),
        claims: [makeClaim("clm-other", "capability", "supported", "item-other")],
        validEvidenceIds: new Set(["ev-clm-other"]),
        reviewedAt: "2026-12-18T12:44:00Z"
      }),
    /belongs to item item-other/
  );

  const emptyRes = reviewCardSeo({
    reviewId: "rev-r708-empty",
    item,
    cardVersion: makeCard([]),
    claims: [],
    validEvidenceIds: new Set(),
    reviewedAt: "2026-12-18T12:45:00Z"
  });
  assert.equal(emptyRes.decision, "REVISE");
  assert.equal(emptyRes.indexable, false);
  assert.deepEqual(emptyRes.missingSections, ["capability"]);
  assert.equal(emptyRes.publishable, false);

  for (const badEntry of [null, "not-an-object", { id: "clm-bad", category: "capability" }]) {
    assert.throws(
      () =>
        reviewCardSeo({
          reviewId: "rev-r708-malformed",
          item,
          cardVersion: makeCard(["clm-bad"]),
          claims: [badEntry],
          validEvidenceIds: new Set(["ev-clm-bad"]),
          reviewedAt: "2026-12-18T12:46:00Z"
        }),
      /Invalid Claim at index 0/
    );
  }
});

test("R7-08: does not mutate deeply frozen item, cardVersion, or claims", () => {
  const frozenItem = Object.freeze({ ...item });
  const frozenClaims = Object.freeze(
    allFourClaims().map((c) =>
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
    editorialNotes: Object.freeze(["Immutable editorial note."]),
    unknownFields: Object.freeze([])
  });
  const res = reviewCardSeo({
    reviewId: "rev-r708-frozen",
    item: frozenItem,
    cardVersion: frozenCard,
    claims: frozenClaims,
    validEvidenceIds: validEvSet(frozenClaims),
    reviewedAt: "2026-12-18T12:47:00Z"
  });
  assert.equal(res.decision, "APPROVE");
  assert.equal(res.indexable, true);
  assert.equal(res.publishable, false);
});
