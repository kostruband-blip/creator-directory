const VALID_SNAPSHOT_MODES = new Set(["external_freeze", "readonly_snapshot", "mandatory_exclusive_lock"]);
const WIN_BYPASS_PRIVS = ["SeBackupPrivilege", "SeRestorePrivilege", "SeTakeOwnershipPrivilege"];
const WIN_SAFE_PRIV_STATES = new Set(["absent", "disabled"]);
const POSIX_BYPASS_CAPS = ["CAP_DAC_OVERRIDE", "CAP_DAC_READ_SEARCH", "CAP_FOWNER"];
const EFFECTIVE_PERM_KEYS = [
  "canWrite", "canCreate", "canDelete", "canRename", "canChangeAclOrMode", "canChangeOwner"
];
const REQUIRED_FIELDS = [
  "platform", "processIdentity", "principals", "privileges",
  "protectedObjects", "parentChains", "owners", "effectivePermissions", "evidence", "unknowns"
];
const isRecord = (v) => typeof v === "object" && v !== null && !Array.isArray(v);
const isNonEmptyCollection = (v) =>
  (Array.isArray(v) && v.length > 0) || (isRecord(v) && Object.keys(v).length > 0);

export function evaluateOsPreflight(input) {
  if (!isRecord(input)) return { decision: "FAIL_CLOSED", reason: "missing_input" };
  for (const f of REQUIRED_FIELDS) {
    if (!Object.hasOwn(input, f) || input[f] === undefined || input[f] === null) {
      return { decision: "FAIL_CLOSED", reason: "missing_" + f };
    }
  }
  if (!Array.isArray(input.unknowns) || input.unknowns.length > 0) {
    return { decision: "FAIL_CLOSED", reason: "unresolved_unknowns" };
  }
  if (!isRecord(input.privileges) || !isRecord(input.effectivePermissions)) {
    return { decision: "FAIL_CLOSED", reason: "invalid_security_structure" };
  }
  if (!isNonEmptyCollection(input.evidence)) {
    return { decision: "FAIL_CLOSED", reason: "empty_evidence" };
  }
  if (input.platform === "win32") {
    for (const p of WIN_BYPASS_PRIVS) {
      if (!Object.hasOwn(input.privileges, p) || !WIN_SAFE_PRIV_STATES.has(input.privileges[p])) {
        return { decision: "FAIL_CLOSED", reason: "win_privilege_" + p };
      }
    }
  } else if (input.platform === "posix") {
    for (const c of POSIX_BYPASS_CAPS) {
      if (!Object.hasOwn(input.privileges, c) || input.privileges[c] !== false) {
        return { decision: "FAIL_CLOSED", reason: "posix_cap_" + c };
      }
    }
  } else {
    return { decision: "FAIL_CLOSED", reason: "unsupported_platform" };
  }
  const ep = input.effectivePermissions;
  for (const k of EFFECTIVE_PERM_KEYS) {
    if (!Object.hasOwn(ep, k) || ep[k] !== false) {
      return { decision: "FAIL_CLOSED", reason: "forbidden_effective_permission" };
    }
  }
  return { decision: "PASS", platform: input.platform };
}

export function verifySourceSnapshotAtomicity(snapshot) {
  if (!isRecord(snapshot) || !VALID_SNAPSHOT_MODES.has(snapshot.mechanism) || snapshot.nonBypassable !== true) {
    return { ok: false, reason: "invalid_snapshot_mechanism" };
  }
  if (!Array.isArray(snapshot.before) || !Array.isArray(snapshot.after)) {
    return { ok: false, reason: "invalid_snapshot_arrays" };
  }
  const { before, after } = snapshot;
  if (before.length === 0 || before.length !== after.length) {
    return { ok: false, reason: "count_mismatch" };
  }
  const seen = new Set();
  for (let i = 0; i < before.length; i++) {
    const b = before[i], a = after[i];
    if (
      !isRecord(b) || !isRecord(a) ||
      typeof b.relPath !== "string" || b.relPath.length === 0 ||
      typeof b.fileId !== "string" || b.fileId.length === 0 ||
      typeof b.sha256 !== "string" || b.sha256.length === 0 ||
      !Number.isInteger(b.byteLength) || b.byteLength < 0
    ) {
      return { ok: false, reason: "invalid_snapshot_entry" };
    }
    const norm = b.relPath.toLowerCase();
    if (seen.has(norm)) return { ok: false, reason: "duplicate_snapshot_path" };
    seen.add(norm);
    if (b.relPath !== a.relPath || b.fileId !== a.fileId || b.byteLength !== a.byteLength || b.sha256 !== a.sha256) {
      return { ok: false, reason: "snapshot_entry_changed" };
    }
  }
  return { ok: true, mechanism: snapshot.mechanism, fileCount: before.length };
}
