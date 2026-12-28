// End-to-end test for CHECK-10 Item 6: publication chain consistency on actually written exported JSON.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { computeExportedContentHash, verifyExportedPublicationChain } from "../scripts/verify-publication-chain.mjs";
import { publicationCounts, publicationStatus } from "../scripts/publication-status.mjs";

const makeItem = (slug, versionId, publishedVersionId = null) => ({
  id: slug,
  slug,
  name: slug,
  kind: "tool",
  defaultLocale: "ru",
  publishedVersionId,
});

const makeSource = (id = "src-1") => ({
  id, url: "https://example.org/about", publisher: "example.org", type: "official",
  publishedAt: null, fetchedAt: "2026-12-28T10:00:00Z", checkedAt: "2026-12-28T10:00:00Z", context: "official",
});

const makeClaim = (id = "clm-1") => ({
  id, itemId: "bright-sprouts", category: "capability", statement: "Bright Sprouts supports interactive reading lessons.", volatile: false,
  reviewAfter: null, status: "supported", evidenceIds: ["ev-1"], contradictingEvidenceIds: [], evidenceClass: "fact",
});

const makeCard = (itemId, versionId, claimIds = ["clm-1"]) => ({
  id: versionId, itemId, version: 2, locale: "ru", summary: "Bright Sprouts summary", claimIds,
  editorialNotes: [], unknownFields: [], createdAt: "2026-12-28T10:01:00Z",
});

const baseAutoReviews = (versionId) => [
  { id: "r-seo", versionId, stage: "seo_review", decision: "APPROVE", reviewer: "developer", reasons: ["ok"], createdAt: "2026-12-28T10:02:00Z" },
  { id: "r-qg", versionId, stage: "quality_gate", decision: "APPROVE", reviewer: "developer", reasons: ["ok"], createdAt: "2026-12-28T10:03:00Z" },
];

test("CHECK-10 Item 6: AUTO_APPROVED and pending Human Review never approve or publish exported JSON", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "check10-pub-"));
  try {
    const item = makeItem("bright-sprouts", "v2", null);
    const card = makeCard("bright-sprouts", "v2");
    const reviews = baseAutoReviews("v2");
    const ps = publicationStatus({
      gateInput: { item, cardVersion: card, claims: [makeClaim()], validEvidenceIds: ["ev-1"], reviews, evaluatedAt: "2026-12-28T10:05:00Z" },
      automaticApproved: true,
      indexabilityPassed: true,
      sourceMaterialsVerified: true,
    });
    const entry = { slug: "bright-sprouts", runId: "run-1", cardVersionId: "v2", publicationStatus: { ...ps, runId: "run-1", reviews, cardVersion: card } };
    const counts = publicationCounts([entry]);
    assert.equal(counts.autoApprovedCount, 1);
    assert.equal(counts.approvedCount, 0);
    assert.equal(counts.publishedCount, 0);
    assert.equal(ps.readyForPublication, false);
    assert.equal(ps.humanReview, "pending");

    const outPath = path.join(dir, "auto-approved-dataset.json");
    fs.writeFileSync(outPath, JSON.stringify({ ...counts, items: [entry] }, null, 2), "utf8");
    const verified = verifyExportedPublicationChain(outPath);
    assert.equal(verified.ok, true, verified.errors.join("; "));
    assert.equal(verified.approvedCount, 0);
    assert.equal(verified.publishedCount, 0);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("CHECK-10 Item 6: REVISE and REJECT preserve previousPublishedVersionId", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "check10-rev-"));
  try {
    for (const dec of ["REVISE", "REJECT"]) {
      const item = makeItem("bright-sprouts", "v2", "v1");
      const card = makeCard("bright-sprouts", "v2");
      const reviews = [
        ...baseAutoReviews("v2"),
        { id: `r-h-${dec}`, versionId: "v2", stage: "human_review", decision: dec, reviewer: "human", reasons: ["checked"], createdAt: "2026-12-28T10:04:00Z" },
      ];
      const ps = publicationStatus({
        gateInput: { item, cardVersion: card, claims: [makeClaim()], validEvidenceIds: ["ev-1"], reviews, evaluatedAt: "2026-12-28T10:05:00Z" },
        automaticApproved: true,
        indexabilityPassed: true,
        sourceMaterialsVerified: true,
      });
      assert.equal(ps.previousPublishedVersionId, "v1");
      assert.equal(ps.nextPublishedVersionId, "v1");
      assert.equal(ps.readyForPublication, false);
      const entry = { slug: "bright-sprouts", runId: "run-1", cardVersionId: "v2", publicationStatus: { ...ps, runId: "run-1", reviews, cardVersion: card } };
      const outPath = path.join(dir, `export-${dec}.json`);
      fs.writeFileSync(outPath, JSON.stringify({ ...publicationCounts([entry]), items: [entry] }, null, 2), "utf8");
      const verified = verifyExportedPublicationChain(outPath);
      assert.equal(verified.ok, true, verified.errors.join("; "));
    }
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("CHECK-10 Item 6: detects version ID mismatch and bogus approvedCount in exported JSON", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "check10-bad-"));
  try {
    const outPath = path.join(dir, "bad-export.json");
    fs.writeFileSync(outPath, JSON.stringify({
      approvedCount: 1,
      publishedCount: 0,
      items: [{
        slug: "demo",
        cardVersionId: "v2",
        publicationStatus: {
          cardVersionId: "v1",
          automaticApproved: true,
          humanReview: "pending",
          readyForPublication: true,
          published: false,
          publicationGate: { decision: "APPROVE", humanApproved: false, nextPublishedVersionId: "v1" },
          reviews: [],
        },
      }],
    }, null, 2), "utf8");
    const verified = verifyExportedPublicationChain(outPath);
    assert.equal(verified.ok, false);
    assert.ok(verified.errors.length >= 3);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("CHECK-10 Item 6: detects tampered editorial or facts even when cardVersionId matches", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "check10-tamper-"));
  try {
    const item = makeItem("bright-sprouts", "v2", null);
    const claims = [
      { id: "clm-1", itemId: "bright-sprouts", category: "capability", statement: "Bright Sprouts supports interactive reading lessons.", volatile: false, reviewAfter: null, status: "supported", evidenceIds: ["ev-1"], contradictingEvidenceIds: [], evidenceClass: "fact" },
      { id: "clm-2", itemId: "bright-sprouts", category: "pricing", statement: "Bright Sprouts costs $9 per month.", volatile: false, reviewAfter: null, status: "supported", evidenceIds: ["ev-2"], contradictingEvidenceIds: [], evidenceClass: "fact" },
      { id: "clm-3", itemId: "bright-sprouts", category: "limit", statement: "Bright Sprouts supports up to 4 child profiles.", volatile: false, reviewAfter: null, status: "supported", evidenceIds: ["ev-3"], contradictingEvidenceIds: [], evidenceClass: "fact" },
    ];
    const approvedFacts = [
      { id: "clm-1", category: "capability", statement: claims[0].statement, quote: "interactive reading lessons", sourceUrl: "https://example.org/about" },
      { id: "clm-2", category: "pricing", statement: claims[1].statement, quote: "$9 per month", sourceUrl: "https://example.org/pricing" },
      { id: "clm-3", category: "limit", statement: claims[2].statement, quote: "up to 4 child profiles", sourceUrl: "https://example.org/faq" },
    ];
    const approvedEditorial = { lead: "Original approved lead." };
    const card = {
      ...makeCard("bright-sprouts", "v2", ["clm-1", "clm-2", "clm-3"]),
      editorial: structuredClone(approvedEditorial),
      facts: structuredClone(approvedFacts),
      category: "education",
      kind: "tool",
    };
    const reviews = [
      ...baseAutoReviews("v2"),
      { id: "r-h", versionId: "v2", stage: "human_review", decision: "APPROVE", reviewer: "human", reasons: ["checked"], createdAt: "2026-12-28T10:04:00Z" },
    ];
    const ps = publicationStatus({
      gateInput: { item, cardVersion: card, claims, validEvidenceIds: ["ev-1", "ev-2", "ev-3"], reviews, evaluatedAt: "2026-12-28T10:05:00Z" },
      automaticApproved: true,
      indexabilityPassed: true,
      sourceMaterialsVerified: true,
    });
    const baseExportItem = {
      slug: "bright-sprouts",
      runId: "run-1",
      cardVersionId: "v2",
      category: "education",
      kind: "tool",
      summary: card.summary,
      editorial: approvedEditorial,
      facts: approvedFacts,
      publicationStatus: { ...ps, runId: "run-1", reviews, cardVersion: card },
    };
    const approvedHash = computeExportedContentHash(baseExportItem);
    baseExportItem.contentHash = approvedHash;
    baseExportItem.publicationStatus.cardVersion.contentHash = approvedHash;

    // 1. Clean export with matching versionId AND matching content/hash passes.
    const cleanPath = path.join(dir, "clean-export.json");
    fs.writeFileSync(cleanPath, JSON.stringify({ ...publicationCounts([baseExportItem]), items: [baseExportItem] }, null, 2), "utf8");
    const cleanRes = verifyExportedPublicationChain(cleanPath);
    assert.equal(cleanRes.ok, true, cleanRes.errors.join("; "));
    assert.equal(cleanRes.approvedCount, 1);

    // 2. Same cardVersionId, tampered editorial -> MUST fail with content_hash_mismatch + content_mismatch:editorial.
    const tamperedEditorial = structuredClone(baseExportItem);
    tamperedEditorial.editorial.lead = "TAMPERED lead injected after approval!";
    const tePath = path.join(dir, "tampered-editorial.json");
    fs.writeFileSync(tePath, JSON.stringify({ ...publicationCounts([tamperedEditorial]), items: [tamperedEditorial] }, null, 2), "utf8");
    const teRes = verifyExportedPublicationChain(tePath);
    assert.equal(teRes.ok, false);
    assert.ok(teRes.errors.some((e) => e.includes("content_hash_mismatch")));
    assert.ok(teRes.errors.some((e) => e.includes("content_mismatch:editorial")));

    // 3. Same cardVersionId, tampered facts -> MUST fail with content_hash_mismatch + content_mismatch:facts.
    const tamperedFacts = structuredClone(baseExportItem);
    tamperedFacts.facts[0].statement = "TAMPERED claim injected after approval!";
    const tfPath = path.join(dir, "tampered-facts.json");
    fs.writeFileSync(tfPath, JSON.stringify({ ...publicationCounts([tamperedFacts]), items: [tamperedFacts] }, null, 2), "utf8");
    const tfRes = verifyExportedPublicationChain(tfPath);
    assert.equal(tfRes.ok, false);
    assert.ok(tfRes.errors.some((e) => e.includes("content_hash_mismatch")));
    assert.ok(tfRes.errors.some((e) => e.includes("content_mismatch:facts")));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
