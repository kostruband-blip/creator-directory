import test from "node:test";
import assert from "node:assert/strict";
import { runCatalogPipeline } from "../src/lib/pipeline.mjs";
import { buildCatalogRelease } from "../src/lib/release-builder.mjs";

function makeApprovedEntry(suffix) {
  const item = Object.freeze({
    id: "item-rel-" + suffix,
    slug: "service-" + suffix.toLowerCase().replace(/[^a-z0-9]+/g, "-"),
    name: "Service " + suffix,
    kind: "ai_service",
    defaultLocale: "ru",
    publishedVersionId: null
  });
  const src = {
    id: "src-rel-" + suffix,
    url: "https://vendor-docs.org" + suffix,
    publisher: "Vendor Docs",
    type: "docs",
    publishedAt: "2026-12-01",
    fetchedAt: "2026-12-18T10:00:00Z",
    checkedAt: "2026-12-18T10:00:00Z",
    context: "Official documentation"
  };
  const cats = ["capability", "limit", "pricing", "alternative"];
  const claims = cats.map((cat) => ({
    id: "clm-rel-" + suffix + "-" + cat,
    itemId: item.id,
    category: cat,
    statement: "Verified " + cat + " detail for service " + suffix + ".",
    volatile: cat === "limit" || cat === "pricing",
    reviewAfter: cat === "limit" || cat === "pricing" ? "2026-12-18" : null,
    status: "supported",
    evidenceIds: ["ev-rel-" + suffix + "-" + cat],
    contradictingEvidenceIds: []
  }));
  const evidenceList = claims.map((c) => ({
    id: c.evidenceIds[0],
    sourceId: src.id,
    excerpt: "Verified excerpt for " + c.category + " of service " + suffix + ".",
    locator: "section#" + c.category,
    capturedAt: "2026-12-18T10:00:00Z"
  }));
  const pipelineResult = runCatalogPipeline({
    versionId: "ver-rel-" + suffix,
    version: 1,
    locale: "ru",
    item,
    claims,
    evidenceList,
    sources: [src],
    humanReviews: [
      {
        id: "rev-hum-" + suffix,
        versionId: "ver-rel-" + suffix,
        stage: "human_review",
        decision: "APPROVE",
        reviewer: "human",
        reasons: ["Human approved release"],
        createdAt: "2026-12-18T12:25:00Z"
      }
    ],
    seoReviewId: "rev-seo-" + suffix,
    qualityGateReviewId: "rev-qg-" + suffix,
    composedAt: "2026-12-18T12:00:00Z",
    seoReviewedAt: "2026-12-18T12:10:00Z",
    qualityGateEvaluatedAt: "2026-12-18T12:20:00Z",
    publicationEvaluatedAt: "2026-12-18T12:30:00Z"
  });
  return { pipelineResult, claims, evidenceList, sources: [src] };
}

test("ReleaseBuilder: builds validated CatalogReleaseSnapshot from approved pipeline results", () => {
  const e1 = makeApprovedEntry("alpha");
  const e2 = makeApprovedEntry("beta");
  const snap = buildCatalogRelease({
    releaseId: "rel-2026-12-18-v1",
    builtAt: "2026-12-18T13:00:00Z",
    entries: [e1, e2]
  });
  assert.equal(snap.schemaVersion, "catalog-release-v1");
  assert.equal(snap.publishedCount, 2);
  assert.equal(snap.dataset.items.length, 2);
  assert.equal(snap.dataset.cardVersions.length, 2);
});

test("ReleaseBuilder: rejects unapproved entries, duplicate slugs, and synthetic records", () => {
  const e1 = makeApprovedEntry("gamma");
  assert.throws(
    () =>
      buildCatalogRelease({
        releaseId: "rel-bad-1",
        builtAt: "2026-12-18T13:00:00Z",
        entries: [
          {
            ...e1,
            pipelineResult: {
              ...e1.pipelineResult,
              publication: { ...e1.pipelineResult.publication, readyForPublication: false, decision: "REVISE" }
            }
          }
        ]
      }),
    /publication approval flags are not all approved/
  );

  const dupSlug = makeApprovedEntry("delta");
  dupSlug.pipelineResult.publication.updatedItem = {
    ...dupSlug.pipelineResult.publication.updatedItem,
    slug: e1.pipelineResult.publication.updatedItem.slug
  };
  assert.throws(
    () =>
      buildCatalogRelease({
        releaseId: "rel-bad-2",
        builtAt: "2026-12-18T13:00:00Z",
        entries: [e1, dupSlug]
      }),
    /duplicate CatalogItem slug/
  );

  const syn = makeApprovedEntry("epsilon");
  syn.sources = [{ ...syn.sources[0], synthetic: true }];
  assert.throws(
    () =>
      buildCatalogRelease({
        releaseId: "rel-bad-3",
        builtAt: "2026-12-18T13:00:00Z",
        entries: [syn]
      }),
    /synthetic Source/
  );
});

test("R11-01: rejects forged flags, missing/wrong reviews, later REJECT, and equal-timestamp tie conflicts", () => {
  const mk = (id) => makeApprovedEntry(id);
  const run = (entry) =>
    buildCatalogRelease({
      releaseId: "rel-r11-01",
      builtAt: "2026-12-18T13:00:00Z",
      entries: [entry]
    });

  const forgedReady = mk("f1");
  forgedReady.pipelineResult.allReviews = forgedReady.pipelineResult.allReviews.filter((r) => r.stage !== "human_review");
  assert.throws(() => run(forgedReady), /Release entry\[0\]/);

  const forgedDec = mk("f2");
  forgedDec.pipelineResult.allReviews = [];
  assert.throws(() => run(forgedDec), /Release entry\[0\]/);

  for (const flag of ["humanApproved", "seoApproved", "qualityGateApproved"]) {
    const e = mk("flag-" + flag);
    e.pipelineResult.publication[flag] = false;
    assert.throws(() => run(e), /Release entry\[0\]\.pipelineResult\.publication/);
  }

  for (const stage of ["seo_review", "quality_gate", "human_review"]) {
    const e = mk("miss-" + stage);
    e.pipelineResult.allReviews = e.pipelineResult.allReviews.filter((r) => r.stage !== stage);
    assert.throws(() => run(e), /Release entry\[0\]/);
  }

  const wrongRole = mk("wrole");
  wrongRole.pipelineResult.allReviews = wrongRole.pipelineResult.allReviews.map((r) =>
    r.stage === "human_review" ? { ...r, reviewer: "developer" } : r
  );
  assert.throws(() => run(wrongRole), /Release entry\[0\]/);

  const wrongVer = mk("wver");
  wrongVer.pipelineResult.allReviews = wrongVer.pipelineResult.allReviews.map((r) =>
    r.stage === "seo_review" ? { ...r, versionId: "ver-other" } : r
  );
  assert.throws(() => run(wrongVer), /Release entry\[0\]\.pipelineResult\.allReviews\[1\]: review versionId does not match cardVersion\.id/);

  const lateReject = mk("lrej");
  const hum = lateReject.pipelineResult.allReviews.find((r) => r.stage === "human_review");
  lateReject.pipelineResult.allReviews.push({
    ...hum,
    id: "rev-hum-late-reject",
    decision: "REJECT",
    createdAt: "2026-12-18T12:29:00Z"
  });
  assert.throws(() => run(lateReject), /Release entry\[0\]/);

  const tie = mk("tie");
  const humTie = tie.pipelineResult.allReviews.find((r) => r.stage === "human_review");
  tie.pipelineResult.allReviews.push({
    ...humTie,
    id: "rev-hum-tie-reject",
    decision: "REJECT"
  });
  assert.throws(() => run(tie), /Release entry\[0\]/);
});

test("R11-02: rejects malformed structures with entry index, field name, and reason without mutating inputs", () => {
  const run = (entry) =>
    buildCatalogRelease({
      releaseId: "rel-r11-02",
      builtAt: "2026-12-18T13:00:00Z",
      entries: [entry]
    });

  const badAllRev = makeApprovedEntry("m1");
  badAllRev.pipelineResult.allReviews = "not-an-array";
  assert.throws(() => run(badAllRev), /Release entry\[0\]\.pipelineResult\.allReviews/);

  const nullPub = makeApprovedEntry("m2");
  nullPub.pipelineResult.publication = null;
  assert.throws(() => run(nullPub), /Release entry\[0\]\.pipelineResult\.publication/);

  const noCard = makeApprovedEntry("m3");
  delete noCard.pipelineResult.draft.cardVersion;
  assert.throws(() => run(noCard), /Release entry\[0\]\.pipelineResult\.draft\.cardVersion/);

  const badRev = makeApprovedEntry("m4");
  badRev.pipelineResult.allReviews[0] = { id: "bad" };
  assert.throws(() => run(badRev), /Release entry\[0\]\.pipelineResult\.allReviews\[0\]: Review bad/);

  for (const field of ["claims", "sources", "evidenceList"]) {
    const e = makeApprovedEntry("m-" + field);
    e[field] = null;
    assert.throws(() => run(e), new RegExp("Release entry\\[0\\]\\." + field));
  }

  const clean = makeApprovedEntry("imm");
  const snapBefore = JSON.stringify(clean);
  const res = run(clean);
  assert.equal(res.publishedCount, 1);
  assert.equal(JSON.stringify(clean), snapBefore);
});


test("R11-03: rejects late APPROVE created after publicationEvaluatedAt even when builtAt is later", () => {
  const late = makeApprovedEntry("late1245");
  late.pipelineResult.allReviews = late.pipelineResult.allReviews.map((r) =>
    r.stage === "human_review" ? { ...r, createdAt: "2026-12-18T12:45:00Z" } : r
  );
  assert.equal(late.pipelineResult.publicationEvaluatedAt, "2026-12-18T12:30:00Z");
  assert.throws(
    () =>
      buildCatalogRelease({
        releaseId: "rel-r11-03-late",
        builtAt: "2026-12-18T13:00:00Z",
        entries: [late]
      }),
    /Release entry\[0\]\.pipelineResult\.allReviews/
  );
});

test("R11-05: rejects release entry when publicationEvaluatedAt is later than builtAt", () => {
  const futureEval = makeApprovedEntry("futureeval");
  futureEval.pipelineResult.publicationEvaluatedAt = "2026-12-18T13:30:00Z";
  assert.throws(
    () =>
      buildCatalogRelease({
        releaseId: "rel-r11-05-future-eval",
        builtAt: "2026-12-18T13:00:00Z",
        entries: [futureEval]
      }),
    /Release entry\[0\]\.pipelineResult\.publicationEvaluatedAt: must not be later than builtAt/
  );
});
