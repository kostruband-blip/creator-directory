// ТЗ4, раздел 2: Editorial Retry (scripts/editorial-run-guard.mjs, scripts/run-draft-pipeline.mjs).
// Функции реальные. Редактор заменён заглушкой runWriter; сети и Gemini не вызываются.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import {
  runEditorialRetry, editorialRetryCodeForExit, readEditorialState,
  EDITORIAL_PARSE_FAILURE_CODE, EDITORIAL_WRITER_FAILURE_CODE, EDITORIAL_WRITE_FAILURE_CODE,
  EDITORIAL_VALIDATION_FAILURE_CODE, EDITORIAL_RUN_MISMATCH_CODE,
} from "../scripts/editorial-run-guard.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const RUN = "20261229-100000-abc";
const OLD = JSON.stringify({ run_id: RUN, lead: "Прежний корректный текст." });

function tmpRun() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "edretry-"));
  const edPath = path.join(dir, "editorial.json");
  fs.writeFileSync(edPath, OLD, "utf8");
  return { dir, edPath };
}

test("exit codes map to stable editorial error codes", () => {
  assert.equal(editorialRetryCodeForExit(3), EDITORIAL_PARSE_FAILURE_CODE);
  assert.equal(editorialRetryCodeForExit(3), "EDITORIAL_JSON_DECODE_ERROR");
  assert.equal(editorialRetryCodeForExit(4), EDITORIAL_WRITE_FAILURE_CODE);
  assert.equal(editorialRetryCodeForExit(1), EDITORIAL_WRITER_FAILURE_CODE);
});

test("JSON decode failure of the writer keeps the previous editorial.json untouched", () => {
  const { edPath } = tmpRun();
  const r = runEditorialRetry({ edPath, latest: RUN, runWriter: () => ({ status: 3 }) });
  assert.equal(r.ok, false);
  assert.equal(r.code, "EDITORIAL_JSON_DECODE_ERROR");
  assert.equal(fs.readFileSync(edPath, "utf8"), OLD);
  assert.equal(fs.readdirSync(path.dirname(edPath)).some((n) => n.includes(".stale-")), false);
});

test("write failure and writer crash are reported with their own codes", () => {
  const { edPath } = tmpRun();
  assert.equal(runEditorialRetry({ edPath, latest: RUN, runWriter: () => ({ status: 4 }) }).code, "EDITORIAL_WRITE_FAILED");
  assert.equal(runEditorialRetry({ edPath, latest: RUN, runWriter: () => ({ status: 1 }) }).code, "EDITORIAL_WRITER_FAILED");
  assert.equal(runEditorialRetry({ edPath, latest: RUN, runWriter: () => ({ signal: "SIGKILL" }) }).code, "EDITORIAL_WRITER_FAILED");
  assert.equal(runEditorialRetry({ edPath, latest: RUN, runWriter: () => ({ error: new Error("ENOENT") }) }).code, "EDITORIAL_WRITER_FAILED");
  assert.equal(fs.readFileSync(edPath, "utf8"), OLD);
});

test("successful writer run must produce editorial.json with the explicit run_id", () => {
  const { edPath } = tmpRun();
  const ok = runEditorialRetry({
    edPath, latest: RUN,
    runWriter: () => { fs.writeFileSync(edPath, JSON.stringify({ run_id: RUN, lead: "Новый." })); return { status: 0 }; },
  });
  assert.deepEqual(ok, { ok: true });
});

test("successful exit without a matching run_id is a run mismatch, not success", () => {
  const { edPath } = tmpRun();
  const r = runEditorialRetry({
    edPath, latest: RUN,
    runWriter: () => { fs.writeFileSync(edPath, JSON.stringify({ run_id: "OTHER", lead: "x" })); return { status: 0 }; },
  });
  assert.equal(r.ok, false);
  assert.equal(r.code, EDITORIAL_RUN_MISMATCH_CODE);
});

test("unreadable editorial.json after a successful exit is a validation failure", () => {
  const { edPath } = tmpRun();
  const r = runEditorialRetry({
    edPath, latest: RUN,
    runWriter: () => { fs.writeFileSync(edPath, "{broken"); return { status: 0 }; },
  });
  assert.equal(r.ok, false);
  assert.equal(r.code, EDITORIAL_VALIDATION_FAILURE_CODE);
});

test("readEditorialState distinguishes absent, ok, foreign and invalid", () => {
  const { edPath } = tmpRun();
  assert.equal(readEditorialState(edPath, RUN).state, "ok");
  assert.equal(readEditorialState(edPath, "X").state, "foreign");
  assert.equal(readEditorialState(path.join(path.dirname(edPath), "none.json"), RUN).state, "absent");
});

// --- реальная точка входа run-draft-pipeline.mjs: отказы до любых записей
function runPipeline(args, dataDir) {
  return spawnSync(process.execPath, ["--experimental-strip-types", "scripts/run-draft-pipeline.mjs", ...args], {
    cwd: ROOT,
    env: { ...process.env, MC_DATA: dataDir, MC_PYTHON: process.env.MC_PYTHON || "python3", NODE_OPTIONS: "" },
    encoding: "utf8", timeout: 120000,
  });
}

test("retry entry point requires an explicit run_id", () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "edretry-cli-"));
  const r = runPipeline(["card-a", "--editorial-retry"], data);
  assert.equal(r.status, 2);
  assert.match(r.stderr, /EDITORIAL_RETRY_REJECTED: явный run_id обязателен/);
});

test("retry entry point refuses more than one slug", () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "edretry-cli-"));
  const r = runPipeline(["card-a", "card-b", "--editorial-retry", RUN], data);
  assert.equal(r.status, 2);
  assert.match(r.stderr, /ровно один slug/);
});

test("retry entry point refuses a run whose artifacts are missing, without writing reports", () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "edretry-cli-"));
  const runDir = path.join(data, "research", "card-a", "gemini-runs", RUN);
  fs.mkdirSync(runDir, { recursive: true });
  const r = runPipeline(["card-a", "--editorial-retry", RUN], data);
  assert.equal(r.status, 2);
  assert.match(r.stderr, /EDITORIAL_RETRY_REJECTED card-a/);
  assert.match(r.stderr, /EDITORIAL_RETRY_PREFLIGHT_FAILED ARTIFACT_MISSING/);
  assert.equal(fs.existsSync(path.join(runDir, "draft-report.json")), false);
  assert.equal(fs.existsSync(path.join(runDir, "editorial.json")), false);
});
