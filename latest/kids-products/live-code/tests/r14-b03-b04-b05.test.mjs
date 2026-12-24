import test from "node:test";
import assert from "node:assert/strict";
import { evaluateOsPreflight, verifySourceSnapshotAtomicity } from "../src/lib/stage14-os-preflight.mjs";
const base = (platform, privileges) => ({
  platform, processIdentity: "restricted", principals: ["user"], privileges,
  protectedObjects: ["sourceProjectRoot"], parentChains: [["root"]], owners: ["trusted"],
  effectivePermissions: { canWrite: false, canCreate: false, canDelete: false, canRename: false, canChangeAclOrMode: false, canChangeOwner: false },
  evidence: ["ev-1"], unknowns: []
});
test("R14-B03: rejects advisory lock and accepts verified readonly snapshot", () => {
  const entry = { relPath: "src/app/page.tsx", fileId: "0x2", byteLength: 10, sha256: "a".repeat(64) };
  assert.equal(verifySourceSnapshotAtomicity({ mechanism: "advisory_lock", nonBypassable: true, before: [entry], after: [entry] }).ok, false);
  assert.equal(verifySourceSnapshotAtomicity({ mechanism: "readonly_snapshot", nonBypassable: true, before: [entry], after: [entry] }).ok, true);
});
test("R14-B04/B05: enforces FAIL_CLOSED on elevated Windows privileges, POSIX caps and unknowns", () => {
  assert.equal(evaluateOsPreflight(base("win32", { SeBackupPrivilege: "present_elevated" })).decision, "FAIL_CLOSED");
  assert.equal(evaluateOsPreflight(base("win32", { SeBackupPrivilege: "absent", SeRestorePrivilege: "absent", SeTakeOwnershipPrivilege: "absent" })).decision, "PASS");
  assert.equal(evaluateOsPreflight(base("posix", { CAP_DAC_OVERRIDE: true })).decision, "FAIL_CLOSED");
  assert.equal(evaluateOsPreflight({ ...base("posix", { CAP_DAC_OVERRIDE: false }), unknowns: ["acl"] }).decision, "FAIL_CLOSED");
});
