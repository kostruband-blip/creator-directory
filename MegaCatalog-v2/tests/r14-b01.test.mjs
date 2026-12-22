import test from "node:test";
import assert from "node:assert/strict";
import { evaluateFixedPathMatrix } from "../src/lib/stage14-path-matrix.mjs";
const V = "0x8cf50d77";
const rootChain = [{ name: "root", fileId: "0x00000000000000000005000000000005" }];
const mk = (segs, extra = []) => ({ volumeSerial: V, segments: segs, existingChain: [...rootChain, ...extra] });
function validMap() {
  const rt = "0123456789abcdef0123456789abcdef";
  return {
    sourceProjectRoot: mk(["MegaCatalog-v2"], [{ name: "MegaCatalog-v2", fileId: "0x0000000000000000002c00000007c4d7" }]),
    stagingRoot: mk(["MegaCatalog-v2-staging"]),
    stagedReleaseDir: mk(["MegaCatalog-v2-staging", "rel_2026.12-a"]),
    buildWorkDir: mk(["MegaCatalog-v2-build"]),
    runDir: mk(["MegaCatalog-v2-build", "run-" + rt]),
    buildInputPath: mk(["MegaCatalog-v2-build", "run-" + rt, "build-input.json"]),
    buildProjectRoot: mk(["MegaCatalog-v2-build", "project-" + rt]),
    nextBuildDir: mk(["MegaCatalog-v2-build", "project-" + rt, ".next"]),
    outDir: mk(["MegaCatalog-v2-build", "project-" + rt, "out"]),
    logsRoot: mk(["build-logs"]),
    executionLogPath: mk(["build-logs", rt + ".execution-log.json"]),
    reportsRoot: mk(["build-reports"]),
    buildReportPath: mk(["build-reports", "report.json"])
  };
}
test("R14-B01: 13 fixed nodes yield 78 pairs (11 ancestor/descendant, 67 disjoint)", () => {
  const res = evaluateFixedPathMatrix(validMap());
  assert.equal(res.totalPairs, 78);
  assert.equal(res.ancestorCount, 11);
  assert.equal(res.disjointCount, 67);
  assert.equal(res.failClosedCount, 0);
  assert.equal(res.allOk, true);
});
test("R14-B01: stagingRoot inside sourceProjectRoot fails disjoint requirement", () => {
  const m = validMap();
  m.stagingRoot = mk(["MegaCatalog-v2", "staging"]);
  m.stagedReleaseDir = mk(["MegaCatalog-v2", "staging", "rel_2026.12-a"]);
  const res = evaluateFixedPathMatrix(m);
  assert.equal(res.allOk, false);
});
test("R14-B01: Windows reserved segment yields fail_closed", () => {
  const m = validMap();
  m.reportsRoot = mk(["CON.dir"]);
  const res = evaluateFixedPathMatrix(m);
  assert.ok(res.failClosedCount > 0);
  assert.equal(res.allOk, false);
});
