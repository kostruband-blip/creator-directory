import test from "node:test";
import assert from "node:assert/strict";
import { validatePathFamily } from "../src/lib/stage14-path-families.mjs";
const okEntries = [
  { type: "dir", root: "sourceProjectRoot", segments: ["src"], exists: true, fileId: "0x1", isSymlink: false, isReparsePoint: false },
  { type: "file", root: "sourceProjectRoot", segments: ["src", "app", "page.tsx"], exists: true, fileId: "0x2", isSymlink: false, isReparsePoint: false }
];
test("R14-B02: valid family passes all 9 checks", () => {
  const r = validatePathFamily("sourceCopySubset", okEntries, new Set(["src", "src/app/page.tsx"]));
  assert.deepEqual(r, { ok: true, count: 2, familyName: "sourceCopySubset", expectedRoot: "sourceProjectRoot" });
});
test("R14-B02: rejects case-insensitive duplicate, file-as-ancestor, symlink and .next overlap", () => {
  assert.equal(validatePathFamily("sourceCopySubset", [okEntries[1], { ...okEntries[1], segments: ["SRC", "app", "page.tsx"] }]).reason, "duplicate_path");
  assert.equal(validatePathFamily("sourceCopySubset", [okEntries[1], { ...okEntries[1], segments: ["src", "app", "page.tsx", "child.ts"] }]).reason, "file_as_ancestor");
  assert.equal(validatePathFamily("outFiles", [{ ...okEntries[1], root: "outDir", isReparsePoint: true }]).reason, "link_rejected");
  assert.equal(validatePathFamily("buildCopiedFiles", [{ ...okEntries[1], root: "buildProjectRoot", segments: [".next", "trace"] }]).reason, "build_output_overlap");
});
