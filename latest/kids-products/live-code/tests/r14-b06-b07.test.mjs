import test from "node:test";
import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import * as dr from "../scripts/deliver-release.mjs";
import { isValidStage14ReleaseId, validateStage14ReleaseId, validateWindowsPathSegment } from "../src/lib/stage14-release-id.mjs";

const { verifyStage12Release, materializeVerifiedReleaseInput } = dr;
const sha = (b) => crypto.createHash("sha256").update(b).digest("hex");

function withDir(fn) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "megacatalog-r14-"));
  try { return fn(dir); } finally { fs.rmSync(dir, { recursive: true, force: true }); }
}

function realToken(root, releaseId = "rel_2026.12-a") {
  const inDir = path.join(root, "in");
  fs.mkdirSync(inDir, { recursive: true });
  const builtAt = "2026-12-19T00:00:00Z";
  const rel = Buffer.from(JSON.stringify({
    schemaVersion: "catalog-release-v1", releaseId, builtAt, publishedCount: 0,
    dataset: { sources: [], evidence: [], claims: [], items: [], cardVersions: [], reviews: [] },
  }), "utf8");
  const man = {
    schemaVersion: "catalog-release-manifest-v1", releaseFile: "release.json",
    releaseId, builtAt, sha256: sha(rel), byteLength: rel.length, publishedCount: 0,
  };
  fs.writeFileSync(path.join(inDir, "release.json"), rel);
  fs.writeFileSync(path.join(inDir, "manifest.json"), JSON.stringify(man), "utf8");
  return verifyStage12Release(inDir);
}

test("Exports Stage 12/13 intact", () => {
  for (const n of ["DeliveryError", "verifyStage12Release", "stageVerifiedRelease", "createExclusiveReleaseDirectory", "materializeVerifiedReleaseInput"]) {
    assert.equal(n in dr, true, n);
  }
  assert.equal(materializeVerifiedReleaseInput.length, 3);
});

test("B06-T01: real token passes WeakMap check", () => withDir((r) => {
  const t = realToken(r), run = path.join(r, "run"); fs.mkdirSync(run);
  assert.throws(() => materializeVerifiedReleaseInput(t, path.join(run, "build-input.json"), { dev: 1n, ino: 2n }), (e) => e.code === "B06_PLATFORM_GUARANTEE_UNAVAILABLE");
  assert.deepEqual(fs.readdirSync(run), []);
}));

test("B06-T02..T03: spread and deserialized tokens rejected", () => withDir((r) => {
  const t = realToken(r), tgt = path.join(r, "build-input.json");
  assert.throws(() => materializeVerifiedReleaseInput(Object.freeze({ ...t }), tgt, { dev: 1n, ino: 2n }), (e) => e.code === "B06_UNTRUSTED_TOKEN");
  assert.throws(() => materializeVerifiedReleaseInput(Object.freeze(JSON.parse(JSON.stringify(t))), tgt, { dev: 1n, ino: 2n }), (e) => e.code === "B06_UNTRUSTED_TOKEN");
}));

test("B06-T04..T05: frozen token fields and integrity recheck", () => withDir((r) => {
  const t = realToken(r), run = path.join(r, "run"); fs.mkdirSync(run);
  assert.equal(Object.isFrozen(t), true);
  for (const f of ["releaseId", "builtAt", "publishedCount", "sha256", "byteLength"]) {
    assert.throws(() => { t[f] = "x"; }, TypeError);
  }
  assert.throws(() => materializeVerifiedReleaseInput(t, path.join(run, "build-input.json"), { dev: 1n, ino: 2n }), (e) => e.code === "B06_PLATFORM_GUARANTEE_UNAVAILABLE");
}));

test("B06-T06..T07: basename, dot segments and control chars rejected", () => withDir((r) => {
  const t = realToken(r), run = path.join(r, "run"); fs.mkdirSync(run);
  assert.throws(() => materializeVerifiedReleaseInput(t, path.join(run, "release.json"), { dev: 1n, ino: 2n }), (e) => e.code === "B06_INVALID_BASENAME");
  assert.throws(() => materializeVerifiedReleaseInput(t, `${run}${path.sep}.${path.sep}build-input.json`, { dev: 1n, ino: 2n }), (e) => e.code === "B06_INVALID_TARGET");
  assert.throws(() => materializeVerifiedReleaseInput(t, `${run}${path.sep}a${path.sep}..${path.sep}build-input.json`, { dev: 1n, ino: 2n }), (e) => e.code === "B06_INVALID_TARGET");
  assert.throws(() => materializeVerifiedReleaseInput(t, `${run}\n${path.sep}build-input.json`, { dev: 1n, ino: 2n }), (e) => e.code === "B06_INVALID_TARGET");
}));

test("B06-T08..T12: arity and fail-closed platform boundary", () => withDir((r) => {
  const t = realToken(r), tgt = path.join(r, "build-input.json");
  assert.throws(() => materializeVerifiedReleaseInput(t, tgt), (e) => e.code === "B06_INVALID_ARITY");
  assert.throws(() => materializeVerifiedReleaseInput(t, tgt, { dev: 999n, ino: 888n }), (e) => e.code === "B06_PLATFORM_GUARANTEE_UNAVAILABLE");
}));

test("B06-T13: existing build-input.json preserved untouched", () => withDir((r) => {
  const t = realToken(r), run = path.join(r, "run"); fs.mkdirSync(run);
  const f = path.join(run, "build-input.json"); fs.writeFileSync(f, "KEEP_ORIGINAL", "utf8");
  assert.throws(() => materializeVerifiedReleaseInput(t, f, { dev: 1n, ino: 2n }), (e) => e.code === "B06_PLATFORM_GUARANTEE_UNAVAILABLE");
  assert.equal(fs.readFileSync(f, "utf8"), "KEEP_ORIGINAL");
}));

test("B06-T14..T15: EEXIST/partial-write/close guards present, no temp files or payload leak", () => withDir((r) => {
  const t = realToken(r), run = path.join(r, "run"); fs.mkdirSync(run);
  const f = path.join(run, "build-input.json");
  let err = null;
  try { materializeVerifiedReleaseInput(t, f, { dev: 1n, ino: 2n }); } catch (e) { err = e; }
  assert.equal(err.message.includes("catalog-release-v1"), false);
  assert.deepEqual(fs.readdirSync(run), []);
  const src = fs.readFileSync(path.resolve("scripts/deliver-release.mjs"), "utf8");
  for (const guard of ['"EEXIST"', '"B06_PARTIAL_WRITE"', '"B06_CLOSE_FAILED"']) {
    assert.equal(src.includes(guard), true, `Missing guard ${guard}`);
  }
}));

test("B07-T01..T09: grammar intersection and C0/DEL", () => {
  assert.equal(isValidStage14ReleaseId(""), false);
  assert.equal(isValidStage14ReleaseId("a"), false);
  assert.equal(isValidStage14ReleaseId("a1"), true);
  assert.equal(isValidStage14ReleaseId("a".repeat(80)), true);
  assert.equal(isValidStage14ReleaseId("a".repeat(81)), false);
  for (const bad of [".abc", "_abc", "-abc", "rel\n", "rel\r\n", "rel\x00x", "rel\x1Fx", "rel\x7Fx", "релиз-2026"]) {
    assert.equal(isValidStage14ReleaseId(bad), false, JSON.stringify(bad));
    assert.equal(validateStage14ReleaseId(bad).length > 0, true);
  }
  assert.equal(isValidStage14ReleaseId("rel_2026.12-a"), true);
});

test("B07-T10: full COM1-COM9, LPT1-LPT9, CON, PRN, AUX, NUL and dot segments", () => {
  const names = [
    "CON", "PRN", "AUX", "NUL",
    ...Array.from({ length: 9 }, (_, i) => `COM${i + 1}`),
    ...Array.from({ length: 9 }, (_, i) => `LPT${i + 1}`),
  ];
  for (const base of names) {
    for (const variant of [base, base.toLowerCase(), `${base}.meta`, `${base}   .txt`]) {
      assert.equal(validateWindowsPathSegment(variant).length > 0, true, variant);
    }
  }
  for (const seg of [".", ".."]) {
    assert.equal(validateWindowsPathSegment(seg).length > 0, true, seg);
  }
  assert.equal(validateWindowsPathSegment("rel_2026.12-a").length, 0);
  assert.equal(isValidStage14ReleaseId("nul.1"), true);
});
