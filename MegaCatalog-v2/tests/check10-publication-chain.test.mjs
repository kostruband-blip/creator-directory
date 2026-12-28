// End-to-end test for CHECK-10 Item 6: publication chain consistency on actually written exported JSON.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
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

test("CHECK-10 exporter fail-closed: classifier crash, invalid JSON, or ok=false quarantine item without legacy fallback", () => {
  const repoRoot = path.resolve(import.meta.dirname, "..");
  const cuFixture = path.join(repoRoot, "tests", "data", "check10", "curious-universe");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "check10-failclosed-"));
  const runId = "20261228-200713-105291";
  const runDir = path.join(dir, "research", "curious-universe", "gemini-runs", runId);
  const exportsDir = path.join(dir, "exports");
  fs.mkdirSync(runDir, { recursive: true });
  fs.mkdirSync(exportsDir, { recursive: true });
  for (const fname of fs.readdirSync(cuFixture)) {
    fs.copyFileSync(path.join(cuFixture, fname), path.join(runDir, fname));
  }
  try {
    // Helper creating a stub python executable that succeeds for source_materials or fails for classifier.
    const makeStubPython = (name, mode) => {
      const scriptPath = path.join(dir, name);
      const code = [
        "#!/usr/bin/env python3",
        "import json, sys",
        "args = sys.argv[1:]",
        "if len(args) >= 2 and args[0] == '-m' and args[1] == 'research.source_materials':",
        "    print(json.dumps({'trusted_claim_ids': []}))",
        "    sys.exit(0)",
        mode === "crash"
          ? "sys.stderr.write('simulated classifier crash\\n'); sys.exit(2)"
          : mode === "bad_json"
          ? "print('NOT_VALID_JSON')"
          : "print(json.dumps({'ok': False, 'product_type': 'physical_product', 'kind': 'tool', 'price': 'unknown', 'category': '', 'category_check': {'valid': False, 'reason': 'category_not_in_active_profile:'}}))",
      ].join("\n");
      fs.writeFileSync(scriptPath, code, { encoding: "utf8", mode: 0o755 });
      return scriptPath;
    };

    const cases = [
      { name: "crash", stub: makeStubPython("py-crash.py", "crash"), expect: "classifier_execution_failed" },
      { name: "bad_json", stub: makeStubPython("py-badjson.py", "bad_json"), expect: "classifier_invalid_json" },
      { name: "not_ok", stub: makeStubPython("py-notok.py", "not_ok"), expect: "category_not_in_active_profile:" },
    ];

    for (const tc of cases) {
      const proc = spawnSync("node", [path.join(repoRoot, "scripts", "export-approved-dataset.mjs")], {
        cwd: repoRoot,
        encoding: "utf8",
        env: {
          ...process.env,
          MC_ROOT: repoRoot,
          MC_DATA: dir,
          MC_PROFILE: "kids-products",
          MC_EXPORTS_DIR: exportsDir,
          MC_PYTHON: tc.stub,
        },
      });
      assert.equal(proc.status, 0, `${tc.name}: exporter exited ${proc.status}: ${proc.stderr}`);
      const dataset = JSON.parse(fs.readFileSync(path.join(exportsDir, "auto-approved-dataset.json"), "utf8"));
      assert.equal(dataset.items.length, 0, `${tc.name}: item leaked into export instead of quarantine`);
      assert.equal(dataset.quarantined.length, 1, `${tc.name}: expected exactly 1 quarantined item`);
      assert.equal(dataset.quarantined[0].slug, "curious-universe");
      assert.ok(
        dataset.quarantined[0].reasons.some((r) => String(r).includes(tc.expect)),
        `${tc.name}: expected reason containing '${tc.expect}', got ${JSON.stringify(dataset.quarantined[0].reasons)}`,
      );
    }
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
