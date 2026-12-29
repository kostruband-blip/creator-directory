import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defaultPython } from "../scripts/python-interpreter.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("MC_PYTHON wins on every platform", () => {
  for (const platform of ["linux", "darwin", "win32"]) {
    assert.equal(defaultPython({ MC_PYTHON: "/opt/py/bin/python" }, platform), "/opt/py/bin/python");
  }
});

test("empty or blank MC_PYTHON falls back to the platform default", () => {
  assert.equal(defaultPython({ MC_PYTHON: "" }, "linux"), "python3");
  assert.equal(defaultPython({ MC_PYTHON: "   " }, "win32"), "py");
});

test("Linux and macOS default to python3 when MC_PYTHON is unset", () => {
  assert.equal(defaultPython({}, "linux"), "python3");
  assert.equal(defaultPython({}, "darwin"), "python3");
});

test("Windows defaults to the py launcher when MC_PYTHON is unset", () => {
  assert.equal(defaultPython({}, "win32"), "py");
});

test("no pipeline script keeps a hard-coded py fallback", () => {
  for (const rel of ["scripts/run-draft-pipeline.mjs", "scripts/claim-selection.mjs"]) {
    const src = fs.readFileSync(path.join(repoRoot, rel), "utf8");
    assert.ok(!/MC_PYTHON\s*\|\|\s*"py"/.test(src), `${rel} still has the py fallback`);
    assert.ok(!/MC_PYTHON\s*\|\|\s*"python3"/.test(src), `${rel} still has an inline python3 fallback`);
    assert.ok(/defaultPython\(/.test(src), `${rel} must use defaultPython()`);
  }
});
