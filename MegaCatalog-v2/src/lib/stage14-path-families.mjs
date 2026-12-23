const HEX_FILE_ID_RE = /^0x[0-9a-fA-F]{1,32}$/; const isValidFileId = (v) => typeof v === "string" && HEX_FILE_ID_RE.test(v) && BigInt(v) > 0n;
import { validateWindowsSegments } from "./stage14-path-matrix.mjs";

const ROOT_BY_FAMILY = {
  sourceCopySubset: "sourceProjectRoot",
  buildCopiedFiles: "buildProjectRoot",
  outFiles: "outDir"
};

export function validatePathFamily(familyName, entries, allowedSet) {
  if (typeof familyName !== "string" || !Object.hasOwn(ROOT_BY_FAMILY, familyName) || !Array.isArray(entries)) {
    return { ok: false, reason: "invalid_family" };
  }
  if (allowedSet !== undefined && !(allowedSet instanceof Set)) {
    return { ok: false, reason: "invalid_allowed_set" };
  }
  const normalizedAllowed = allowedSet
    ? new Set([...allowedSet].filter((v) => typeof v === "string").map((v) => v.toLowerCase()))
    : null;
  const expectedRoot = ROOT_BY_FAMILY[familyName];
  const seenKeys = new Set();
  const filePrefixes = [];
  const normalized = [];
  for (const e of entries) {
    if (!e || typeof e !== "object" || (e.type !== "file" && e.type !== "dir")) {
      return { ok: false, reason: "bad_type" };
    }
    if (e.root !== expectedRoot) return { ok: false, reason: "wrong_root" };
    if (!validateWindowsSegments(e.segments)) return { ok: false, reason: "bad_segments" };
    if (e.isSymlink !== false || e.isReparsePoint !== false) return { ok: false, reason: "link_rejected" };
    if (typeof e.exists !== "boolean" || (e.exists && !e.fileId)) return { ok: false, reason: "missing_file_id" };
    if (familyName === "buildCopiedFiles" || familyName === "sourceCopySubset") {
      const first = e.segments[0].toLowerCase();
      if (first === ".next" || first === "out") return { ok: false, reason: "build_output_overlap" };
    }
    const key = e.segments.join("/").toLowerCase();
    if (seenKeys.has(key)) return { ok: false, reason: "duplicate_path" };
    seenKeys.add(key);
    if (normalizedAllowed && !normalizedAllowed.has(key)) return { ok: false, reason: "unexpected_entry" };
    if (e.type === "file") filePrefixes.push(key + "/");
    normalized.push({ key, type: e.type });
  }
  for (const item of normalized) {
    for (const fp of filePrefixes) {
      if (item.key.startsWith(fp)) return { ok: false, reason: "file_as_ancestor" };
    }
  }
  return { ok: true, count: normalized.length, familyName, expectedRoot };
}
