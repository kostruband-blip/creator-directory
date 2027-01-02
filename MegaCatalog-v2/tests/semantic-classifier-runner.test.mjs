import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  buildContextText,
  withClassifierContext,
  exportStateFile,
  failureOf,
  runClassifierWithFallback,
  writeFallbackDiagnostic,
  PRIMARY_TIMEOUT_MS,
  FALLBACK_TIMEOUT_MS,
  FALLBACK_DIAGNOSTIC,
} from "../scripts/semantic-classifier-runner.mjs";

const MEGA = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function okProc(stdout) {
  return { status: 0, signal: null, stdout, stderr: "", error: undefined };
}

test("buildContextText joins every evidence excerpt in evidenceIds order", () => {
  const evMap = new Map([
    ["e1", { excerpt: "Free to download" }],
    ["e2", { excerpt: "  " }],
    ["e3", { excerpt: "Premium from 5 USD per month" }],
  ]);
  assert.equal(buildContextText(["e1", "e2", "e3"], evMap), "Free to download | Premium from 5 USD per month");
  assert.equal(buildContextText(["missing"], evMap), "");
  assert.equal(buildContextText(undefined, evMap), "");
});

test("withClassifierContext copies facts and leaves dataset objects untouched", () => {
  const evMap = new Map([["e1", { excerpt: "Free to download" }], ["e2", { excerpt: "Premium 5 USD per month" }]]);
  const claimMap = new Map([["c1", { evidenceIds: ["e1", "e2"] }]]);
  const original = [{ id: "c1", category: "pricing", excerpt: "Free to download", quote: "Free to download" }];
  const copy = withClassifierContext(original, claimMap, evMap);
  assert.equal(copy[0].contextText, "Free to download | Premium 5 USD per month");
  assert.equal(copy[0].excerpt, "Free to download");
  assert.equal(Object.prototype.hasOwnProperty.call(original[0], "contextText"), false);
  assert.deepEqual(Object.keys(original[0]).sort(), ["category", "excerpt", "id", "quote"]);
});

test("successful primary run: one spawn, default timeout, no fallback", () => {
  const calls = [];
  const spawnFn = (payload, opts) => {
    calls.push({ payload, opts });
    return okProc("{}\n");
  };
  const res = runClassifierWithFallback({ raw: {}, facts: [] }, { cwd: MEGA, spawnFn, writeDiagnostic: () => true });
  assert.equal(res.failure, null);
  assert.equal(res.fallback, null);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].opts.timeout, PRIMARY_TIMEOUT_MS);
  assert.equal(PRIMARY_TIMEOUT_MS, 30000);
  assert.equal(calls[0].opts.extraEnv, undefined);
});

test("timeout of the primary spawn runs off fallback and does not quarantine", () => {
  const calls = [];
  const spawnFn = (payload, opts) => {
    calls.push(opts);
    if (calls.length === 1) {
      return { status: null, signal: "SIGTERM", stdout: "", stderr: "", error: Object.assign(new Error("spawnSync timed out"), { code: "ETIMEDOUT" }) };
    }
    return okProc('{"ok": true}\n');
  };
  let diag = null;
  const res = runClassifierWithFallback({ raw: {}, facts: [] }, {
    cwd: MEGA,
    spawnFn,
    writeDiagnostic: (dir, d) => { diag = d; return true; },
    runDir: "/tmp/x",
  });
  assert.equal(res.failure, null, "fallback success must not quarantine");
  assert.equal(calls.length, 2);
  assert.equal(calls[1].timeout, FALLBACK_TIMEOUT_MS);
  assert.equal(FALLBACK_TIMEOUT_MS, 10000);
  assert.deepEqual(calls[1].extraEnv, { MC_SEMANTIC_ATTRIBUTES: "off" });
  assert.equal(diag.primary_reason, "timeout");
  assert.equal(diag.fallback_mode, "off");
  assert.equal(diag.fallback_ok, true);
});

test("non-zero exit of primary also triggers the off fallback", () => {
  const calls = [];
  const spawnFn = (payload, opts) => {
    calls.push(opts);
    return calls.length === 1
      ? { status: 1, signal: null, stdout: "", stderr: "Traceback", error: undefined }
      : okProc("{}\n");
  };
  const res = runClassifierWithFallback({ raw: {}, facts: [] }, { cwd: MEGA, spawnFn, writeDiagnostic: () => true });
  assert.equal(res.failure, null);
  assert.equal(calls.length, 2);
  assert.equal(res.fallback.primary_reason, "exit_1");
});

test("quarantine only when the fallback also fails", () => {
  const spawnFn = () => ({ status: null, signal: "SIGTERM", stdout: "", stderr: "", error: Object.assign(new Error("t"), { code: "ETIMEDOUT" }) });
  let diag = null;
  const res = runClassifierWithFallback({ raw: {}, facts: [] }, {
    cwd: MEGA,
    spawnFn,
    writeDiagnostic: (dir, d) => { diag = d; return true; },
  });
  assert.equal(res.proc, null);
  assert.equal(res.failure.ok, false);
  assert.equal(res.failure.error, "classifier_execution_failed");
  assert.equal(diag.fallback_ok, false);
  assert.equal(diag.fallback_reason, "timeout");
});

test("failureOf distinguishes timeout, spawn error, exit code and success", () => {
  assert.equal(failureOf(okProc("")), null);
  assert.equal(failureOf({ status: null, error: Object.assign(new Error("x"), { code: "ETIMEDOUT" }) }).reason, "timeout");
  assert.equal(failureOf({ status: null, error: new Error("ENOENT") }).reason, "spawn_error");
  assert.equal(failureOf({ status: 2, signal: null, stdout: "", stderr: "boom" }).reason, "exit_2");
});

test("export state file is separate from the batch state and overridable", () => {
  const defaultPath = exportStateFile({});
  assert.equal(path.dirname(defaultPath), os.tmpdir());
  assert.match(path.basename(defaultPath), /export/);
  assert.equal(exportStateFile({ MC_EXPORT_GEMINI_STATE_FILE: "/var/lib/mc/export-state.json" }), "/var/lib/mc/export-state.json");
});

test("real classifier run in off mode returns a JSON result without semantic fields", () => {
  const res = runClassifierWithFallback(
    { raw: { name: "Reader" }, facts: [], profile_tabs: null, category: null, run_dir: null },
    { cwd: MEGA, env: { ...process.env, MC_SEMANTIC_ATTRIBUTES: "off" } },
  );
  assert.equal(res.failure, null, JSON.stringify(res.failure));
  const last = res.proc.stdout.trim().split("\n").at(-1);
  const parsed = JSON.parse(last);
  assert.equal(typeof parsed.product_type, "string");
  assert.equal(parsed.semantic, undefined);
});

test("writeFallbackDiagnostic writes a sidecar into the run directory", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "runner-diag-"));
  try {
    assert.equal(writeFallbackDiagnostic(dir, { version: 1, primary_reason: "timeout" }), true);
    const data = JSON.parse(fs.readFileSync(path.join(dir, FALLBACK_DIAGNOSTIC), "utf8"));
    assert.equal(data.primary_reason, "timeout");
    assert.equal(writeFallbackDiagnostic(null, {}), false);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
