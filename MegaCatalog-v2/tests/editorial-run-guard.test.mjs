import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { ensureCurrentEditorial } from "../scripts/editorial-run-guard.mjs";

const LATEST = "20261229-114504-793934";
const OTHER = "20261228-000000-000001";

function setup() {
  const runDir = fs.mkdtempSync(path.join(os.tmpdir(), "edguard-"));
  return { runDir, edPath: path.join(runDir, "editorial.json") };
}
const writeEd = (p, obj) => fs.writeFileSync(p, typeof obj === "string" ? obj : JSON.stringify(obj), "utf8");
const okSpawn = (edPath, runId = LATEST) => () => { writeEd(edPath, { run_id: runId, lead: "new" }); return { status: 0, error: undefined, signal: null }; };
const staleFiles = (runDir) => fs.readdirSync(runDir).filter((f) => f.startsWith("editorial.json.stale-"));
const noCall = () => { throw new Error("runWriter must not be called"); };

test("key absent (legacy) regenerates for current run and passes", () => {
  const { runDir, edPath } = setup();
  writeEd(edPath, { lead: "old without run_id" });
  let calls = 0;
  const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: () => { calls++; return okSpawn(edPath)(); }, now: () => 111 });
  assert.equal(r.ok, true);
  assert.equal(calls, 1);
  assert.deepEqual(staleFiles(runDir), ["editorial.json.stale-111"]);
  assert.equal(JSON.parse(fs.readFileSync(edPath, "utf8")).run_id, LATEST);
});

test("run_id null (legacy) regenerates and passes", () => {
  const { runDir, edPath } = setup();
  writeEd(edPath, { run_id: null, lead: "old" });
  const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: okSpawn(edPath) });
  assert.equal(r.ok, true);
  assert.equal(staleFiles(runDir).length, 1);
});

test("failed regeneration never restores the old file (exit status, signal, start error)", () => {
  const cases = [
    () => ({ status: 1, error: undefined, signal: null }),
    () => ({ status: null, error: undefined, signal: "SIGKILL" }),
    () => ({ status: null, error: new Error("ENOENT python"), signal: null }),
  ];
  for (const failing of cases) {
    const { runDir, edPath } = setup();
    writeEd(edPath, { lead: "old legacy" });
    const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: failing, now: () => 7 });
    assert.equal(r.ok, false);
    assert.equal(fs.existsSync(edPath), false, "old editorial.json must not come back");
    assert.equal(staleFiles(runDir).length, 1, "old file is isolated, not deleted");
  }
});

test("regeneration that writes no file is rejected", () => {
  const { runDir, edPath } = setup();
  writeEd(edPath, { lead: "old" });
  const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: () => ({ status: 0, error: undefined, signal: null }) });
  assert.equal(r.ok, false);
});

test("regeneration that writes another run_id is rejected", () => {
  const { runDir, edPath } = setup();
  writeEd(edPath, { lead: "old" });
  const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: okSpawn(edPath, OTHER) });
  assert.equal(r.ok, false);
  assert.match(r.reason, /mismatch/);
});

test("foreign run_id is isolated and regenerated for the current run; old text never reused", () => {
  const { runDir, edPath } = setup();
  writeEd(edPath, { run_id: OTHER, lead: "OLD_FOREIGN_TEXT" });
  let calls = 0;
  const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, now: () => 42,
    runWriter: () => { calls++; return okSpawn(edPath)(); } });
  assert.equal(r.ok, true);
  assert.equal(calls, 1);
  assert.deepEqual(staleFiles(runDir), ["editorial.json.stale-42"]);
  const fresh = fs.readFileSync(edPath, "utf8");
  assert.equal(JSON.parse(fresh).run_id, LATEST);
  assert.equal(fresh.includes("OLD_FOREIGN_TEXT"), false);
  assert.equal(JSON.stringify(r).includes("OLD_FOREIGN_TEXT"), false);
});

test("foreign run_id: writer failure returns ok false and never the archived text", () => {
  const cases = [
    () => ({ status: 1, error: undefined, signal: null }),
    () => ({ status: null, error: new Error("ENOENT python"), signal: null }),
    () => ({ status: 0, error: undefined, signal: null }), // no file written
  ];
  for (const failing of cases) {
    const { runDir, edPath } = setup();
    writeEd(edPath, { run_id: OTHER, lead: "OLD_FOREIGN_TEXT" });
    const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: failing, now: () => 9 });
    assert.equal(r.ok, false);
    assert.equal(fs.existsSync(edPath), false, "archived foreign file must not come back");
    assert.equal(JSON.stringify(r).includes("OLD_FOREIGN_TEXT"), false);
    assert.equal(staleFiles(runDir).length, 1, "old file is isolated, not deleted");
  }
});

test("foreign run_id: writer leaving corrupt JSON or a foreign run_id is rejected", () => {
  const writers = [
    (edPath) => () => { writeEd(edPath, "{broken"); return { status: 0, error: undefined, signal: null }; },
    (edPath) => () => { writeEd(edPath, { run_id: OTHER, lead: "x" }); return { status: 0, error: undefined, signal: null }; },
  ];
  for (const makeWriter of writers) {
    const { runDir, edPath } = setup();
    writeEd(edPath, { run_id: OTHER, lead: "OLD_FOREIGN_TEXT" });
    const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, now: () => 5, runWriter: makeWriter(edPath) });
    assert.equal(r.ok, false);
    assert.equal(JSON.stringify(r).includes("OLD_FOREIGN_TEXT"), false);
  }
});

test("invalid run_id values are hard refusals without calling the writer", () => {
  for (const bad of [{ run_id: "", lead: "x" }, { run_id: 123, lead: "x" }, { run_id: {}, lead: "x" }, { run_id: [], lead: "x" }]) {
    const { runDir, edPath } = setup();
    writeEd(edPath, bad);
    const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: noCall });
    assert.equal(r.ok, false, JSON.stringify(bad));
    assert.equal(staleFiles(runDir).length, 0);
  }
});

test("corrupt JSON is a hard refusal without calling the writer", () => {
  const { runDir, edPath } = setup();
  writeEd(edPath, "{broken");
  const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: noCall });
  assert.equal(r.ok, false);
});

test("current run_id present: no regeneration, passes", () => {
  const { runDir, edPath } = setup();
  writeEd(edPath, { run_id: LATEST, lead: "current" });
  const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: noCall });
  assert.equal(r.ok, true);
});

test("absent file with successful writer passes", () => {
  const { runDir, edPath } = setup();
  const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: okSpawn(edPath) });
  assert.equal(r.ok, true);
});
