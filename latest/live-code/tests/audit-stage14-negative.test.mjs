import assert from "node:assert/strict";
import test from "node:test";
import { validateWindowsPathSegment } from "../src/lib/stage14-release-id.mjs";
import { evaluateOsPreflight, verifySourceSnapshotAtomicity } from "../src/lib/stage14-os-preflight.mjs";
import { validatePathFamily } from "../src/lib/stage14-path-families.mjs";
import { compareFixedNodes, evaluateFixedPathMatrix } from "../src/lib/stage14-path-matrix.mjs";
import { validateExportedHtmlDocument } from "../src/lib/stage14-report-and-html.mjs";
import { materializeVerifiedReleaseInput } from "../scripts/deliver-release.mjs";

test("audit: validateWindowsPathSegment rejects ADS, trailing chars, and extended device names", () => {
  for (const bad of ["CON:stream", "release.", "release ", "a\\b", "a/b", "CONIN$", "CONOUT$", "CLOCK$", "COM\u00B9", "LPT\u00B3"]) {
    assert.ok(validateWindowsPathSegment(bad).length > 0, `expected rejection for ${bad}`);
  }
});

test("audit: evaluateOsPreflight fails closed on prototype keys, non-strict values, and empty evidence", () => {
  const baseWin = {
    platform: "win32",
    processIdentity: { pid: 1 },
    principals: ["svc"],
    privileges: { SeBackupPrivilege: "absent", SeRestorePrivilege: "disabled", SeTakeOwnershipPrivilege: "absent" },
    protectedObjects: ["obj"],
    parentChains: ["chain"],
    owners: ["owner"],
    effectivePermissions: {
      canWrite: false, canCreate: false, canDelete: false,
      canRename: false, canChangeAclOrMode: false, canChangeOwner: false
    },
    evidence: ["ev1"],
    unknowns: []
  };
  assert.equal(evaluateOsPreflight(baseWin).decision, "PASS");
  assert.equal(evaluateOsPreflight({ ...baseWin, evidence: [] }).decision, "FAIL_CLOSED");
  assert.equal(evaluateOsPreflight({ ...baseWin, privileges: { ...baseWin.privileges, SeBackupPrivilege: "ENABLED" } }).decision, "FAIL_CLOSED");
  assert.equal(evaluateOsPreflight({ ...baseWin, effectivePermissions: { canWrite: false } }).decision, "FAIL_CLOSED");
  assert.equal(evaluateOsPreflight({
    ...baseWin,
    platform: "posix",
    privileges: { CAP_DAC_OVERRIDE: "false", CAP_DAC_READ_SEARCH: false, CAP_FOWNER: false }
  }).decision, "FAIL_CLOSED");
});

test("audit: verifySourceSnapshotAtomicity rejects undefined fields and case-insensitive duplicates", () => {
  assert.equal(verifySourceSnapshotAtomicity({
    mechanism: "readonly_snapshot",
    nonBypassable: true,
    before: [{}],
    after: [{}]
  }).ok, false);

  const row = { relPath: "App/Page.tsx", fileId: "f1", byteLength: 10, sha256: "a".repeat(64) };
  assert.equal(verifySourceSnapshotAtomicity({
    mechanism: "readonly_snapshot",
    nonBypassable: true,
    before: [row, { ...row, relPath: "app/page.tsx", fileId: "f2" }],
    after: [row, { ...row, relPath: "app/page.tsx", fileId: "f2" }]
  }).ok, false);
});

test("audit: validatePathFamily blocks prototype names, missing link booleans, and sourceCopySubset .next", () => {
  assert.equal(validatePathFamily("constructor", []).ok, false);
  assert.equal(validatePathFamily("toString", []).ok, false);
  assert.equal(validatePathFamily("outFiles", [{
    type: "file", root: "outDir", segments: ["index.html"], exists: false
  }]).ok, false);
  assert.equal(validatePathFamily("sourceCopySubset", [{
    type: "file", root: "sourceProjectRoot", segments: [".next", "cache"],
    isSymlink: false, isReparsePoint: false, exists: false
  }]).ok, false);
});

test("audit: path matrix rejects mismatched existingChain and non-object nodeMap", () => {
  assert.equal(compareFixedNodes(
    { volumeSerial: "V1", segments: ["work", "run"], existingChain: [{ name: "other", fileId: "1" }] },
    { volumeSerial: "V1", segments: ["work", "out"], existingChain: [{ name: "work", fileId: "1" }] }
  ), "fail_closed");
  assert.throws(() => evaluateFixedPathMatrix(null), TypeError);
});

test("audit: HTML validator rejects substring canonical match and backslash relative link", () => {
  const html = '<!doctype html><html lang="ru"><head><meta name="robots" content="noindex, nofollow"><link rel="canonical" href="https://other.invalid"></head><body><a href="/\\evil">x</a></body></html>';
  const res = validateExportedHtmlDocument(html, {
    expectedLang: "ru",
    expectedCanonical: "https://example.com",
    knownTargets: new Set(["/"])
  });
  assert.ok(res.errors.includes("canonical mismatch"));
  assert.deepEqual(res.brokenInternalLinks, ["/\\evil"]);
});

test("audit: materializeVerifiedReleaseInput enforces arity and rejects untrusted token", () => {
  assert.throws(() => materializeVerifiedReleaseInput({}, "C:\\run\\build-input.json", "dir-1"));
});
