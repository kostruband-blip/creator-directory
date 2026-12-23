import test from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { EvidenceStore } from "../src/lib/evidence-store.mjs";

const fx = JSON.parse(fs.readFileSync("DATA-CONTRACTS/examples.json", "utf8"));

function withTempStore(fn, hooks) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-s3f-"));
  try { return fn(new EvidenceStore(dir, hooks), dir); }
  finally { fs.rmSync(dir, { recursive: true, force: true }); }
}

test("EvidenceStore: saves Source -> Evidence -> Claim and archives prior revisions", () => {
  withTempStore((store, dir) => {
    assert.equal(store.putSource(fx.source, "2026-12-18T10:00:00Z").revision, 1);
    assert.equal(store.putSource({ ...fx.source, checkedAt: "2026-12-18T11:00:00Z" }, "2026-12-18T11:00:00Z").revision, 2);
    assert.ok(fs.existsSync(path.join(dir, "history", "sources", fx.source.id + ".rev-1.json")));
    store.putEvidence(fx.evidence, "2026-12-18T11:01:00Z");
    const ev2 = { ...fx.evidence, id: "ev-demo-002", excerpt: "Conflicting statement in secondary section.", locator: "section#notes" };
    store.putEvidence(ev2, "2026-12-18T11:02:00Z");
    const clm = { ...fx.claim, status: "contradicted", evidenceIds: [fx.evidence.id], contradictingEvidenceIds: [ev2.id] };
    assert.equal(store.putClaim(clm, "2026-12-18T11:03:00Z").revision, 1);
    assert.deepEqual(store.get("claims", clm.id).data.contradictingEvidenceIds, [ev2.id]);
  });
});

test("EvidenceStore final: archive rollback on crash and safe retry", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-s3f-retry-"));
  try {
    let failOnce = true;
    const store = new EvidenceStore(dir, {
      beforeActiveWrite: (_b, _id, rev) => { if (rev === 2 && failOnce) { failOnce = false; throw new Error("Simulated crash before active write"); } }
    });
    store.putSource(fx.source, "2026-12-18T10:00:00Z");
    const updated = { ...fx.source, checkedAt: "2026-12-18T11:00:00Z" };
    assert.throws(() => store.putSource(updated, "2026-12-18T11:00:00Z"), /Simulated crash/);
    assert.equal(store.get("sources", fx.source.id).revision, 1);
    assert.equal(fs.existsSync(path.join(dir, "history", "sources", fx.source.id + ".rev-1.json")), false);
    const retried = store.putSource(updated, "2026-12-18T11:00:00Z");
    assert.equal(retried.revision, 2);
    assert.equal(fs.existsSync(path.join(dir, "history", "sources", fx.source.id + ".rev-1.json")), true);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("EvidenceStore final: lock ownership, lock write failure, operation failure, and foreign lock preservation", () => {
  withTempStore((store, dir) => {
    const lockPath = path.join(dir, ".writer.lock");
    fs.writeFileSync(lockPath, JSON.stringify({ ownerId: "foreign-owner", pid: 88888 }), "utf8");
    assert.throws(() => store.putSource(fx.source, "2026-12-18T10:00:00Z"), /locked/);
    assert.equal(JSON.parse(fs.readFileSync(lockPath, "utf8")).ownerId, "foreign-owner");
    fs.unlinkSync(lockPath);

    const failingLockStore = new EvidenceStore(dir, {
      onLockWrite: (_fd, lp) => {
        fs.writeFileSync(lp, JSON.stringify({ ownerId: "other-writer" }), "utf8");
        throw new Error("Lock write failure");
      }
    });
    assert.throws(() => failingLockStore.putSource(fx.source, "2026-12-18T10:00:00Z"), /Lock write failure/);
    assert.equal(JSON.parse(fs.readFileSync(lockPath, "utf8")).ownerId, "other-writer");
    fs.unlinkSync(lockPath);

    assert.throws(() => store.putSource({ ...fx.source, url: "ftp://bad" }, "2026-12-18T10:00:00Z"));
    assert.equal(fs.existsSync(lockPath), false);
    assert.equal(store.putSource(fx.source, "2026-12-18T10:00:00Z").revision, 1);
    assert.equal(fs.existsSync(lockPath), false);
  });
});

test("EvidenceStore final: domain contract validation in validIds and filesystem error propagation", () => {
  withTempStore((store, dir) => {
    const badSrc = { ...fx.source, url: "ftp://invalid.org" };
    fs.writeFileSync(path.join(dir, "sources", fx.source.id + ".json"), JSON.stringify({ id: fx.source.id, revision: 1, updatedAt: "2026-12-18T10:00:00Z", data: badSrc }), "utf8");
    assert.throws(() => store.putEvidence(fx.evidence, "2026-12-18T10:01:00Z"), /missing Source/);

    fs.writeFileSync(path.join(dir, "sources", fx.source.id + ".json"), JSON.stringify({ id: fx.source.id, revision: 1, updatedAt: "2026-12-18T10:00:00Z", data: fx.source }), "utf8");
    const badEv = { ...fx.evidence, excerpt: "short" };
    fs.writeFileSync(path.join(dir, "evidence", fx.evidence.id + ".json"), JSON.stringify({ id: fx.evidence.id, revision: 1, updatedAt: "2026-12-18T10:01:00Z", data: badEv }), "utf8");
    assert.throws(() => store.putClaim(fx.claim, "2026-12-18T10:02:00Z"), /missing Evidence/);

    fs.unlinkSync(path.join(dir, "sources", fx.source.id + ".json"));
    fs.mkdirSync(path.join(dir, "sources", fx.source.id + ".json"));
    assert.throws(() => store.putEvidence(fx.evidence, "2026-12-18T10:03:00Z"), /EISDIR|illegal operation/i);
  });
});

test("EvidenceStore final: real multi-process lock contention", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-s3f-mp-"));
  try {
    const script = [
      "import { EvidenceStore } from './src/lib/evidence-store.mjs';",
      "const dir = process.argv[1];",
      "const idx = process.argv[2];",
      "const s = new EvidenceStore(dir, { beforeActiveWrite: () => { const end = Date.now() + 250; while (Date.now() < end) {} } });",
      "const src = { id: 'src-mp-1', url: 'https://vendor-docs.org' + idx, publisher: 'Vendor', type: 'docs', publishedAt: null, fetchedAt: '2026-12-18T10:00:00Z', checkedAt: '2026-12-18T10:00:00Z', context: 'Multi-process test' };",
      "s.putSource(src, '2026-12-18T10:00:00Z');"
    ].join(" ");
    const run = (i) => new Promise((resolve) => {
      const p = spawn(process.execPath, ["--input-type=module", "-e", script, dir, String(i)]);
      let err = "";
      p.stderr.on("data", (d) => { err += d.toString(); });
      p.on("close", (code) => resolve({ code, err }));
    });
    const results = await Promise.all([run(1), run(2)]);
    const okCount = results.filter((r) => r.code === 0).length;
    const lockCount = results.filter((r) => r.code !== 0 && /locked/i.test(r.err)).length;
    assert.equal(okCount, 1);
    assert.equal(lockCount, 1);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
test("EvidenceStore crash recovery: resumes rev 2 after hard child process exit", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-s3-crash-"));
  try {
    const crashScript = [
      "import { EvidenceStore } from './src/lib/evidence-store.mjs';",
      "const dir = process.argv[1];",
      "const s = new EvidenceStore(dir, { beforeActiveWrite: (_b, _id, rev) => { if (rev === 2) process.exit(99); } });",
      "const base = { id: 'src-crash-1', url: 'https://vendor-docs.org', publisher: 'Vendor', type: 'docs', publishedAt: null, fetchedAt: '2026-12-18T10:00:00Z', checkedAt: '2026-12-18T10:00:00Z', context: 'Crash recovery test' };",
      "s.putSource(base, '2026-12-18T10:00:00Z');",
      "s.putSource({ ...base, checkedAt: '2026-12-18T11:00:00Z' }, '2026-12-18T11:00:00Z');"
    ].join(" ");
    const exitCode = await new Promise((resolve) => {
      const p = spawn(process.execPath, ["--input-type=module", "-e", crashScript, dir]);
      p.on("close", (code) => resolve(code));
    });
    assert.equal(exitCode, 99);
    fs.unlinkSync(path.join(dir, ".writer.lock"));
    const probe = new EvidenceStore(dir);
    assert.equal(probe.get("sources", "src-crash-1").revision, 1);
    const archPath = path.join(dir, "history", "sources", "src-crash-1.rev-1.json");
    const archBefore = fs.readFileSync(archPath, "utf8");
    const retryScript = [
      "import { EvidenceStore } from './src/lib/evidence-store.mjs';",
      "const dir = process.argv[1];",
      "const s = new EvidenceStore(dir);",
      "const updated = { id: 'src-crash-1', url: 'https://vendor-docs.org', publisher: 'Vendor', type: 'docs', publishedAt: null, fetchedAt: '2026-12-18T10:00:00Z', checkedAt: '2026-12-18T11:00:00Z', context: 'Crash recovery test' };",
      "s.putSource(updated, '2026-12-18T11:00:00Z');"
    ].join(" ");
    const retryCode = await new Promise((resolve) => {
      const p = spawn(process.execPath, ["--input-type=module", "-e", retryScript, dir]);
      p.on("close", (code) => resolve(code));
    });
    assert.equal(retryCode, 0);
    assert.equal(probe.get("sources", "src-crash-1").revision, 2);
    assert.equal(fs.readFileSync(archPath, "utf8"), archBefore);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
test("EvidenceStore lock release safety: preserves .release.* and foreign .writer.lock when restore fails", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-s3-rel-"));
  try {
    const store = new EvidenceStore(dir, {
      beforeLockReleaseRename: (lp) => {
        fs.writeFileSync(lp, JSON.stringify({ ownerId: "foreign-mid-release", pid: 77777 }) + "\n", "utf8");
        const origRename = fs.renameSync;
        fs.renameSync = function patchedRename(src, dst) {
          fs.renameSync = origRename;
          origRename(src, dst);
          fs.writeFileSync(lp, JSON.stringify({ ownerId: "third-active-lock", pid: 66666 }) + "\n", "utf8");
        };
      }
    });
    assert.throws(() => store.putSource(fx.source, "2026-12-18T10:00:00Z"), /preserved for manual recovery/i);
    const activeLock = JSON.parse(fs.readFileSync(path.join(dir, ".writer.lock"), "utf8"));
    assert.equal(activeLock.ownerId, "third-active-lock");
    const relFiles = fs.readdirSync(dir).filter((n) => n.startsWith(".writer.lock.release."));
    assert.equal(relFiles.length, 1);
    const preserved = JSON.parse(fs.readFileSync(path.join(dir, relFiles[0]), "utf8"));
    assert.equal(preserved.ownerId, "foreign-mid-release");
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
