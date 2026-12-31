// ТЗ4 / P1-C: Editorial Retry (scripts/editorial-run-guard.mjs, scripts/run-draft-pipeline.mjs).
// Функции и точка входа реальные. Редактор заменён заглушкой runWriter; сети и Gemini нет.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import {
  runEditorialRetry, editorialRetryCodeForExit, readEditorialState, parseRetryDecision, writeJsonAtomic,
  EDITORIAL_PARSE_FAILURE_CODE, EDITORIAL_WRITER_FAILURE_CODE, EDITORIAL_WRITE_FAILURE_CODE,
  EDITORIAL_VALIDATION_FAILURE_CODE, EDITORIAL_RUN_MISMATCH_CODE,
} from "../scripts/editorial-run-guard.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const RUN = "20261229-100000-abc";
const CID = "cand-001";
const OLD = JSON.stringify({ run_id: RUN, lead: "Прежний корректный текст." });
const ok = (decision) => ({ status: 0, stdout: `EDITORIAL_RETRY_DECISION=${decision}\n` });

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

test("decision line is parsed strictly", () => {
  assert.equal(parseRetryDecision("x\nEDITORIAL_RETRY_DECISION=finalize\n"), "finalize");
  assert.equal(parseRetryDecision("EDITORIAL_RETRY_DECISION=bogus"), null);
  assert.equal(parseRetryDecision(""), null);
});

test("writer failure keeps the previous editorial.json untouched and creates no stale copy", () => {
  const { dir, edPath } = tmpRun();
  for (const status of [3, 4, 1]) {
    const r = runEditorialRetry({ edPath, latest: RUN, runWriter: () => ({ status, stdout: "" }) });
    assert.equal(r.ok, false);
  }
  assert.equal(runEditorialRetry({ edPath, latest: RUN, runWriter: () => ({ status: 3, stdout: "" }) }).code, "EDITORIAL_JSON_DECODE_ERROR");
  assert.equal(runEditorialRetry({ edPath, latest: RUN, runWriter: () => ({ status: 4, stdout: "" }) }).code, "EDITORIAL_WRITE_FAILED");
  assert.equal(runEditorialRetry({ edPath, latest: RUN, runWriter: () => ({ signal: "SIGKILL" }) }).code, "EDITORIAL_WRITER_FAILED");
  assert.equal(runEditorialRetry({ edPath, latest: RUN, runWriter: () => ({ error: new Error("ENOENT") }) }).code, "EDITORIAL_WRITER_FAILED");
  assert.equal(fs.readFileSync(edPath, "utf8"), OLD);
  assert.equal(fs.readdirSync(dir).some((n) => n.includes(".stale-")), false);
});

test("successful regeneration must produce editorial.json with the explicit run_id", () => {
  const { edPath } = tmpRun();
  const r = runEditorialRetry({
    edPath, latest: RUN,
    runWriter: () => { fs.writeFileSync(edPath, JSON.stringify({ run_id: RUN, lead: "Новый." })); return ok("regenerate"); },
  });
  assert.deepEqual(r, { ok: true, decision: "regenerate" });
});

test("success without a matching run_id is a run mismatch, not success", () => {
  const { edPath } = tmpRun();
  const r = runEditorialRetry({
    edPath, latest: RUN,
    runWriter: () => { fs.writeFileSync(edPath, JSON.stringify({ run_id: "OTHER", lead: "x" })); return ok("regenerate"); },
  });
  assert.equal(r.code, EDITORIAL_RUN_MISMATCH_CODE);
});

test("unreadable editorial.json after a successful exit is a validation failure", () => {
  const { edPath } = tmpRun();
  const r = runEditorialRetry({
    edPath, latest: RUN,
    runWriter: () => { fs.writeFileSync(edPath, "{broken"); return ok("regenerate"); },
  });
  assert.equal(r.code, EDITORIAL_VALIDATION_FAILURE_CODE);
});

test("not_required is success and must not touch editorial.json", () => {
  const { edPath } = tmpRun();
  const r = runEditorialRetry({ edPath, latest: RUN, runWriter: () => ok("not_required") });
  assert.deepEqual(r, { ok: true, decision: "not_required" });
  assert.equal(fs.readFileSync(edPath, "utf8"), OLD);
});

test("missing decision line is a writer failure", () => {
  const { edPath } = tmpRun();
  assert.equal(runEditorialRetry({ edPath, latest: RUN, runWriter: () => ({ status: 0, stdout: "" }) }).code, EDITORIAL_WRITER_FAILURE_CODE);
});

test("readEditorialState distinguishes absent, ok, foreign and invalid", () => {
  const { edPath } = tmpRun();
  assert.equal(readEditorialState(edPath, RUN).state, "ok");
  assert.equal(readEditorialState(edPath, "X").state, "foreign");
  assert.equal(readEditorialState(path.join(path.dirname(edPath), "none.json"), RUN).state, "absent");
});

test("atomic JSON report write replaces content and leaves no temporary files", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "edretry-json-"));
  const file = path.join(dir, "draft-report.json");
  fs.writeFileSync(file, "{\"old\":true}");
  writeJsonAtomic(file, { runId: RUN, status: "QUARANTINED" });
  assert.deepEqual(JSON.parse(fs.readFileSync(file, "utf8")), { runId: RUN, status: "QUARANTINED" });
  assert.deepEqual(fs.readdirSync(dir), ["draft-report.json"]);
});

// --- реальная точка входа run-draft-pipeline.mjs
function runPipeline(args, dataDir) {
  return spawnSync(process.execPath, ["--experimental-strip-types", "scripts/run-draft-pipeline.mjs", ...args], {
    cwd: ROOT,
    env: { ...process.env, MC_DATA: dataDir, MC_PYTHON: process.env.MC_PYTHON || "python3", NODE_OPTIONS: "" },
    encoding: "utf8", timeout: 120000,
  });
}

test("retry entry point requires an explicit run_id", () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "edretry-cli-"));
  const r = runPipeline(["card-a", "--candidate-id", CID, "--editorial-retry"], data);
  assert.equal(r.status, 2);
  assert.match(r.stderr, /явный run_id обязателен/);
});

test("retry entry point requires an explicit candidate_id", () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "edretry-cli-"));
  const r = runPipeline(["card-a", "--editorial-retry", RUN], data);
  assert.equal(r.status, 2);
  assert.match(r.stderr, /обязательный --candidate-id/);
});

test("retry entry point refuses more than one slug", () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "edretry-cli-"));
  const r = runPipeline(["card-a", "card-b", "--candidate-id", CID, "--editorial-retry", RUN], data);
  assert.equal(r.status, 2);
  assert.match(r.stderr, /ровно один slug/);
});

test("retry entry point refuses a run without a confirmed candidate pair, without writing reports", () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "edretry-cli-"));
  const runDir = path.join(data, "research", "card-a", "gemini-runs", RUN);
  fs.mkdirSync(runDir, { recursive: true });
  const r = runPipeline(["card-a", "--candidate-id", CID, "--editorial-retry", RUN], data);
  assert.equal(r.status, 2);
  assert.match(r.stderr, /EDITORIAL_RETRY_REJECTED card-a/);
  assert.match(r.stderr, /IDENTITY_UNVERIFIED/);
  assert.equal(fs.existsSync(path.join(runDir, "draft-report.json")), false);
  assert.equal(fs.existsSync(path.join(runDir, "editorial.json")), false);
});

test("retry entry point with a wrong candidate_id is refused and changes nothing", () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "edretry-cli-"));
  const runDir = path.join(data, "research", "card-a", "gemini-runs", RUN);
  fs.mkdirSync(runDir, { recursive: true });
  fs.writeFileSync(path.join(runDir, "report.json"), JSON.stringify({ candidate_id: "other", run_id: RUN }));
  fs.writeFileSync(path.join(runDir, "draft-report.json"), JSON.stringify({ runId: RUN, editorial_status: "generation_failed", editorial_error_code: "EDITORIAL_JSON_DECODE_ERROR" }));
  const before = fs.readFileSync(path.join(runDir, "draft-report.json"), "utf8");
  const r = runPipeline(["card-a", "--candidate-id", CID, "--editorial-retry", RUN], data);
  assert.equal(r.status, 2);
  assert.match(r.stderr, /IDENTITY_MISMATCH/);
  assert.equal(fs.readFileSync(path.join(runDir, "draft-report.json"), "utf8"), before);
});

test("repeat retry after success returns 'not required' with exit 0 and writes nothing", () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "edretry-cli-"));
  const runDir = path.join(data, "research", "card-a", "gemini-runs", RUN);
  fs.mkdirSync(runDir, { recursive: true });
  fs.writeFileSync(path.join(runDir, "report.json"), JSON.stringify({ candidate_id: CID, run_id: RUN }));
  fs.writeFileSync(path.join(runDir, "editorial.json"), JSON.stringify({ run_id: RUN, lead: "Готово." }));
  fs.writeFileSync(path.join(runDir, "draft-report.json"), JSON.stringify({ runId: RUN, editorial_status: "ok", seoDecision: "APPROVE" }));
  const before = fs.readdirSync(runDir).sort().map((n) => [n, fs.readFileSync(path.join(runDir, n), "utf8")]);
  const r = runPipeline(["card-a", "--candidate-id", CID, "--editorial-retry", RUN], data);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /EDITORIAL_RETRY_NOT_REQUIRED card-a/);
  assert.deepEqual(fs.readdirSync(runDir).sort().map((n) => [n, fs.readFileSync(path.join(runDir, n), "utf8")]), before);
});
