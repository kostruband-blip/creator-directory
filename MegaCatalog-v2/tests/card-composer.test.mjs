import test from "node:test";
import assert from "node:assert/strict";
import { composeCardDraft } from "../src/lib/card-composer.mjs";

const item = {
  id: "item-ai-1",
  slug: "clip-studio",
  name: "Clip Studio",
  kind: "ai_service",
  defaultLocale: "ru",
  publishedVersionId: null
};
const src = {
  id: "src-cc-1",
  url: "https://vendor-docs.org",
  publisher: "Vendor Docs",
  type: "docs",
  publishedAt: "2026-12-01",
  fetchedAt: "2026-12-18T10:00:00Z",
  checkedAt: "2026-12-18T10:00:00Z",
  context: "Official quota page"
};
const ev = {
  id: "ev-cc-1",
  sourceId: "src-cc-1",
  excerpt: "Free plan includes up to 30 export minutes monthly.",
  locator: "section#free-limits",
  capturedAt: "2026-12-18T10:00:00Z"
};
const supportedClaim = {
  id: "clm-cc-1",
  itemId: "item-ai-1",
  category: "limit",
  statement: "Free plan includes up to 30 export minutes monthly.",
  volatile: true,
  reviewAfter: "2027-01-18",
  status: "supported",
  evidenceIds: ["ev-cc-1"],
  contradictingEvidenceIds: []
};
const insufficientClaim = {
  id: "clm-cc-2",
  itemId: "item-ai-1",
  category: "pricing",
  statement: "Pro plan costs 19 USD per month.",
  volatile: true,
  reviewAfter: "2027-01-18",
  status: "insufficient",
  evidenceIds: ["ev-cc-1"],
  contradictingEvidenceIds: []
};

test("R6-01: validates editorialNotes strictly and defaults when omitted", () => {
  const base = {
    versionId: "ver-cc-1",
    version: 1,
    locale: "ru",
    item,
    claims: [supportedClaim, insufficientClaim],
    evidenceList: [ev],
    sources: [src],
    createdAt: "2026-12-18T12:00:00Z"
  };
  const def = composeCardDraft(base);
  assert.ok(def.cardVersion.editorialNotes.length === 1);
  assert.equal(def.publishable, false);

  const custom = composeCardDraft({ ...base, editorialNotes: ["Note one", "Note two"] });
  assert.deepEqual(custom.cardVersion.editorialNotes, ["Note one", "Note two"]);

  assert.throws(() => composeCardDraft({ ...base, editorialNotes: "string-not-array" }), /editorialNotes/);
  assert.throws(() => composeCardDraft({ ...base, editorialNotes: { note: "x" } }), /editorialNotes/);
  assert.throws(() => composeCardDraft({ ...base, editorialNotes: [null] }), /index 0/);
  assert.throws(() => composeCardDraft({ ...base, editorialNotes: ["ok", 42] }), /index 1/);
  assert.throws(() => composeCardDraft({ ...base, editorialNotes: [""] }), /index 0/);
  assert.throws(() => composeCardDraft({ ...base, editorialNotes: ["   \t\n  "] }), /index 0/);
});

test("R6-02: checks volatile reviewAfter against calendar date(createdAt) without mutating inputs", () => {
  const expiredVolatile = Object.freeze({
    ...supportedClaim,
    id: "clm-exp-1",
    volatile: true,
    reviewAfter: "2026-12-17"
  });
  const boundaryVolatile = Object.freeze({
    ...supportedClaim,
    id: "clm-bnd-1",
    volatile: true,
    reviewAfter: "2026-12-18"
  });
  const nonVolatileOldDate = Object.freeze({
    ...supportedClaim,
    id: "clm-nv-1",
    category: "capability",
    volatile: false,
    reviewAfter: "2020-01-01"
  });

  const res = composeCardDraft({
    versionId: "ver-cc-2",
    version: 1,
    locale: "ru",
    item: Object.freeze({ ...item }),
    claims: [expiredVolatile, boundaryVolatile, nonVolatileOldDate],
    evidenceList: [Object.freeze({ ...ev })],
    sources: [Object.freeze({ ...src })],
    createdAt: "2026-12-18T23:59:59-05:00"
  });
  assert.equal(res.publishable, false);
  assert.deepEqual(res.supportedClaimIds, ["clm-bnd-1", "clm-nv-1"]);
  assert.deepEqual(res.unverifiedClaimIds, ["clm-exp-1"]);
  assert.equal(expiredVolatile.status, "supported");
  assert.ok(res.cardVersion.unknownFields.some((f) => f.field === "limit:clm-exp-1" && f.reason.includes("expired")));
});

test("CardComposer: rejects cross-item claims, duplicate IDs, and invalid metadata", () => {
  assert.throws(
    () =>
      composeCardDraft({
        versionId: "ver-cc-3",
        version: 1,
        locale: "ru",
        item,
        claims: [{ ...supportedClaim, itemId: "item-other" }],
        evidenceList: [ev],
        sources: [src],
        createdAt: "2026-12-18T12:00:00Z"
      }),
    /belongs to item item-other/
  );
  assert.throws(
    () =>
      composeCardDraft({
        versionId: "ver-cc-4",
        version: 1,
        locale: "ru",
        item,
        claims: [supportedClaim, { ...supportedClaim }],
        evidenceList: [ev],
        sources: [src],
        createdAt: "2026-12-18T12:00:00Z"
      }),
    /Duplicate Claim id/
  );
  assert.throws(
    () =>
      composeCardDraft({
        versionId: "ver-cc-5",
        version: 0,
        locale: "ru",
        item,
        claims: [supportedClaim],
        evidenceList: [ev],
        sources: [src],
        createdAt: "2026-12-18T12:00:00Z"
      }),
    /version number/
  );
});
