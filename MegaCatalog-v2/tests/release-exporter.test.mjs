import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { runCatalogPipeline } from "../src/lib/pipeline.mjs";
import { buildCatalogRelease } from "../src/lib/release-builder.mjs";
import { exportCatalogRelease, verifyExportedRelease } from "../src/lib/release-exporter.mjs";

function makeSnapshot() {
  const item = Object.freeze({ id: "item-exp-1", slug: "service-exp", name: "Service Exp", kind: "ai_service", defaultLocale: "ru", publishedVersionId: null });
  const src = { id: "src-exp-1", url: "https://vendor-docs.org", publisher: "Vendor Docs", type: "docs", publishedAt: "2026-12-01", fetchedAt: "2026-12-18T10:00:00Z", checkedAt: "2026-12-18T10:00:00Z", context: "Official documentation" };
  const cats = ["capability", "limit", "pricing", "alternative"];
  const claims = cats.map((cat) => ({ id: "clm-exp-" + cat, itemId: item.id, category: cat, statement: "Verified " + cat + " detail for service exp.", volatile: cat === "limit" || cat === "pricing", reviewAfter: cat === "limit" || cat === "pricing" ? "2026-12-18" : null, status: "supported", evidenceIds: ["ev-exp-" + cat], contradictingEvidenceIds: [] }));
  const evidenceList = claims.map((c) => ({ id: c.evidenceIds[0], sourceId: src.id, excerpt: "Verified excerpt for " + c.category + " of service exp.", locator: "section#" + c.category, capturedAt: "2026-12-18T10:00:00Z" }));
  const pipelineResult = runCatalogPipeline({
    versionId: "ver-exp-1", version: 1, locale: "ru", item, claims, evidenceList, sources: [src],
    humanReviews: [{ id: "rev-hum-exp", versionId: "ver-exp-1", stage: "human_review", decision: "APPROVE", reviewer: "human", reasons: ["Human approved release"], createdAt: "2026-12-18T12:25:00Z" }],
    seoReviewId: "rev-seo-exp", qualityGateReviewId: "rev-qg-exp",
    composedAt: "2026-12-18T12:00:00Z", seoReviewedAt: "2026-12-18T12:10:00Z", qualityGateEvaluatedAt: "2026-12-18T12:20:00Z", publicationEvaluatedAt: "2026-12-18T12:30:00Z"
  });
  return buildCatalogRelease({ releaseId: "rel-exp-2026-12-18", builtAt: "2026-12-18T13:00:00Z", entries: [{ pipelineResult, claims, evidenceList, sources: [src] }] });
}

function makeEio(syscall, targetPath) {
  const err = new Error("EIO: injected I/O error in " + syscall + " on " + targetPath);
  err.code = "EIO";
  return err;
}

test("ReleaseExporter: exports exclusively, verifies SHA-256 and manifest rules, and preserves existing files", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-s12-ok-"));
  try {
    const snap = makeSnapshot();
    const out = exportCatalogRelease(dir, snap);
    assert.equal(verifyExportedRelease(dir).manifest.sha256, out.manifest.sha256);
    const relBefore = fs.readFileSync(path.join(dir, "release.json"), "utf8");
    assert.throws(() => exportCatalogRelease(dir, snap), /already contains exported artifacts/);
    assert.equal(fs.readFileSync(path.join(dir, "release.json"), "utf8"), relBefore);
    const manPath = path.join(dir, "manifest.json");
    fs.writeFileSync(manPath, JSON.stringify({ ...out.manifest, sha256: "bad" }), "utf8");
    assert.throws(() => verifyExportedRelease(dir), /sha256 format/);
    fs.writeFileSync(manPath, JSON.stringify({ ...out.manifest, byteLength: -1 }), "utf8");
    assert.throws(() => verifyExportedRelease(dir), /byteLength/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
test("R12-05: real FS faults on second linkSync, temp unlinks, rollback failure, and EEXIST race", () => {
  const origLink = fs.linkSync;
  const origUnlink = fs.unlinkSync;
  const cases = [
    ["link2", () => { fs.linkSync = (s, d) => { if (path.basename(String(d)) === "manifest.json") throw makeEio("linkSync", d); return origLink(s, d); }; }],
    ["unlink-man", () => { let once = false; fs.unlinkSync = (p) => { const n = path.basename(String(p)); if (!once && n.startsWith(".manifest.json.") && n.endsWith(".tmp")) { once = true; throw makeEio("unlinkSync", p); } return origUnlink(p); }; }],
    ["unlink-rel", () => { let once = false; fs.unlinkSync = (p) => { const n = path.basename(String(p)); if (!once && n.startsWith(".release.json.") && n.endsWith(".tmp")) { once = true; throw makeEio("unlinkSync", p); } return origUnlink(p); }; }]
  ];
  for (const [label, inject] of cases) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-r1205-" + label + "-"));
    try {
      fs.writeFileSync(path.join(dir, "keep-me.txt"), "foreign-bytes", "utf8");
      inject();
      assert.throws(() => exportCatalogRelease(dir, makeSnapshot()), /EIO: injected I\/O error/);
      assert.deepEqual(fs.readdirSync(dir), ["keep-me.txt"]);
      assert.equal(fs.readFileSync(path.join(dir, "keep-me.txt"), "utf8"), "foreign-bytes");
    } finally {
      fs.linkSync = origLink; fs.unlinkSync = origUnlink;
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }
  const rbDir = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-r1205-rbfail-"));
  try {
    fs.linkSync = (s, d) => { if (path.basename(String(d)) === "manifest.json") throw makeEio("linkSync", d); return origLink(s, d); };
    fs.unlinkSync = (p) => { if (path.basename(String(p)) === "release.json") throw makeEio("unlinkSync", p); return origUnlink(p); };
    assert.throws(() => exportCatalogRelease(rbDir, makeSnapshot()), (e) => /Rollback\/cleanup errors/.test(e.message) && e.cause instanceof Error);
  } finally {
    fs.linkSync = origLink; fs.unlinkSync = origUnlink;
    fs.rmSync(rbDir, { recursive: true, force: true });
  }
  const raceDir = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-r1205-race-"));
  try {
    const snap = makeSnapshot();
    const bytes = JSON.stringify(snap, null, 2) + "\n";
    fs.linkSync = (s, d) => { if (path.basename(String(d)) === "release.json") { fs.writeFileSync(d, bytes, "utf8"); const er = new Error("EEXIST"); er.code = "EEXIST"; throw er; } return origLink(s, d); };
    assert.throws(() => exportCatalogRelease(raceDir, snap), /EEXIST/);
    assert.equal(fs.readFileSync(path.join(raceDir, "release.json"), "utf8"), bytes);
  } finally {
    fs.linkSync = origLink;
    fs.rmSync(raceDir, { recursive: true, force: true });
  }
});
test("R12-06: verifies directory state on rollback EIO, stageTempFile double EIO, and EEXIST cleanup", () => {
  const origWrite = fs.writeFileSync;
  const origLink = fs.linkSync;
  const origUnlink = fs.unlinkSync;
  const dRb = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-r1206-rb-"));
  try {
    fs.writeFileSync(path.join(dRb, "keep-me.txt"), "foreign-bytes", "utf8");
    fs.linkSync = (s, d) => { if (path.basename(String(d)) === "manifest.json") throw makeEio("linkSync", d); return origLink(s, d); };
    fs.unlinkSync = (p) => { if (path.basename(String(p)) === "release.json") throw makeEio("unlinkSync", p); return origUnlink(p); };
    assert.throws(() => exportCatalogRelease(dRb, makeSnapshot()), (e) => /Rollback\/cleanup errors/.test(e.message) && e.cause instanceof Error);
    assert.equal(fs.existsSync(path.join(dRb, "release.json")), true);
    assert.equal(fs.existsSync(path.join(dRb, "manifest.json")), false);
    assert.equal(fs.readdirSync(dRb).filter((n) => n.endsWith(".tmp")).length, 0);
    assert.equal(fs.readFileSync(path.join(dRb, "keep-me.txt"), "utf8"), "foreign-bytes");
  } finally {
    fs.linkSync = origLink; fs.unlinkSync = origUnlink;
    fs.rmSync(dRb, { recursive: true, force: true });
  }
  const dStage = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-r1206-stage-"));
  try {
    fs.writeFileSync(path.join(dStage, "keep-me.txt"), "foreign-bytes", "utf8");
    let stagedTmp = "";
    fs.writeFileSync = (fd, data, enc) => { throw makeEio("writeFileSync", "staged.tmp"); };
    fs.unlinkSync = (p) => { stagedTmp = String(p); throw makeEio("unlinkSync", stagedTmp); };
    assert.throws(() => exportCatalogRelease(dStage, makeSnapshot()), (e) => e.cause instanceof Error && /writeFileSync/.test(e.cause.message) && e.message.includes(stagedTmp));
    assert.equal(fs.existsSync(path.join(dStage, "release.json")), false);
    assert.equal(fs.existsSync(path.join(dStage, "manifest.json")), false);
    assert.equal(fs.readdirSync(dStage).filter((n) => n.endsWith(".tmp")).length, 1);
    assert.equal(fs.readFileSync(path.join(dStage, "keep-me.txt"), "utf8"), "foreign-bytes");
  } finally {
    fs.writeFileSync = origWrite;
    fs.unlinkSync = origUnlink;
    fs.linkSync = origLink;
    fs.rmSync(dStage, { recursive: true, force: true });
    assert.equal(fs.writeFileSync, origWrite);
    assert.equal(fs.unlinkSync, origUnlink);
    assert.equal(fs.linkSync, origLink);
  }
  const dRace = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-r1206-race-"));
  try {
    const snap = makeSnapshot();
    const bytes = JSON.stringify(snap, null, 2) + "\n";
    fs.writeFileSync(path.join(dRace, "keep-me.txt"), "foreign-bytes", "utf8");
    fs.linkSync = (s, d) => { if (path.basename(String(d)) === "release.json") { origWrite(d, bytes, "utf8"); const er = new Error("EEXIST"); er.code = "EEXIST"; throw er; } return origLink(s, d); };
    assert.throws(() => exportCatalogRelease(dRace, snap), /EEXIST/);
    assert.equal(fs.readFileSync(path.join(dRace, "release.json"), "utf8"), bytes);
    assert.equal(fs.existsSync(path.join(dRace, "manifest.json")), false);
    assert.equal(fs.readdirSync(dRace).filter((n) => n.endsWith(".tmp")).length, 0);
    assert.equal(fs.readFileSync(path.join(dRace, "keep-me.txt"), "utf8"), "foreign-bytes");
  } finally {
    fs.linkSync = origLink;
    fs.rmSync(dRace, { recursive: true, force: true });
  }
});
test("R12-07: does not delete pre-existing foreign temp file when openSync(wx) fails with EEXIST", () => {
  const origOpen = fs.openSync;
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-r1207-"));
  try {
    let foreignTmp = "";
    fs.openSync = (p, flags) => {
      if (flags === "wx" && path.basename(String(p)).startsWith(".release.json.")) {
        foreignTmp = String(p);
        fs.writeFileSync(foreignTmp, "foreign-tmp-content", "utf8");
        const err = new Error("EEXIST: file already exists, open '" + foreignTmp + "'");
        err.code = "EEXIST";
        throw err;
      }
      return origOpen(p, flags);
    };
    assert.throws(() => exportCatalogRelease(dir, makeSnapshot()), /EEXIST/);
    assert.ok(foreignTmp.length > 0);
    assert.equal(fs.existsSync(foreignTmp), true);
    assert.equal(fs.readFileSync(foreignTmp, "utf8"), "foreign-tmp-content");
    assert.equal(fs.existsSync(path.join(dir, "release.json")), false);
    assert.equal(fs.existsSync(path.join(dir, "manifest.json")), false);
    assert.deepEqual(fs.readdirSync(dir), [path.basename(foreignTmp)]);
  } finally {
    fs.openSync = origOpen;
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
