import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { semanticStatusFor, SEMANTIC_STATUS } from "../scripts/semantic-state.mjs";
import {
  ensureCurrentEditorial,
  EDITORIAL_PARSE_FAILED_EXIT,
  EDITORIAL_PARSE_FAILURE_CODE,
  EDITORIAL_WRITER_FAILURE_CODE,
} from "../scripts/editorial-run-guard.mjs";

const LATEST = "20261229-114504-793934";

// (а) ноль исходных claims: not_required, без сбоя и без успеха проверки
test("(а) ноль claims → not_required", () => {
  const s = semanticStatusFor({ claimCount: 0, structurallyEligibleCount: 0, verifierFailed: false, entailedCount: 0 });
  assert.equal(s, SEMANTIC_STATUS.NOT_REQUIRED);
  assert.notEqual(s, SEMANTIC_STATUS.VERIFIER_TECHNICAL_FAILURE);
  assert.notEqual(s, SEMANTIC_STATUS.VERIFIED);
});

// (б) все claims отклонены до верификатора
test("(б) все claims отклонены до верификатора → all_rejected_pre_verifier", () => {
  const s = semanticStatusFor({ claimCount: 4, structurallyEligibleCount: 0, verifierFailed: false, entailedCount: 0 });
  assert.equal(s, SEMANTIC_STATUS.ALL_REJECTED_PRE_VERIFIER);
});

test("(б) даже при ложном флаге сбоя состояние остаётся all_rejected_pre_verifier", () => {
  const s = semanticStatusFor({ claimCount: 2, structurallyEligibleCount: 0, verifierFailed: true, entailedCount: 0 });
  assert.equal(s, SEMANTIC_STATUS.ALL_REJECTED_PRE_VERIFIER);
});

// (в) проверка завершилась с 0 entailed
test("(в) проверка без entailed → verified_zero_entailed", () => {
  const s = semanticStatusFor({ claimCount: 3, structurallyEligibleCount: 2, verifierFailed: false, entailedCount: 0 });
  assert.equal(s, SEMANTIC_STATUS.VERIFIED_ZERO_ENTAILED);
});

// (г) технический сбой верификатора
test("(г) технический сбой верификатора → verifier_technical_failure", () => {
  const s = semanticStatusFor({ claimCount: 3, structurallyEligibleCount: 2, verifierFailed: true, entailedCount: 0 });
  assert.equal(s, SEMANTIC_STATUS.VERIFIER_TECHNICAL_FAILURE);
});

test("штатная проверка с entailed → verified", () => {
  const s = semanticStatusFor({ claimCount: 3, structurallyEligibleCount: 2, verifierFailed: false, entailedCount: 1 });
  assert.equal(s, SEMANTIC_STATUS.VERIFIED);
});

test("некорректные входы отвергаются", () => {
  assert.throws(() => semanticStatusFor({ claimCount: -1, structurallyEligibleCount: 0, verifierFailed: false, entailedCount: 0 }), TypeError);
  assert.throws(() => semanticStatusFor({ claimCount: "3", structurallyEligibleCount: 0, verifierFailed: false, entailedCount: 0 }), TypeError);
  assert.throws(() => semanticStatusFor({ claimCount: 1, structurallyEligibleCount: 2, verifierFailed: false, entailedCount: 0 }), RangeError);
});

function setup() {
  const runDir = fs.mkdtempSync(path.join(os.tmpdir(), "edexit-"));
  return { runDir, edPath: path.join(runDir, "editorial.json") };
}

test("код выхода 3 редактора → EDITORIAL_JSON_DECODE_ERROR", () => {
  assert.equal(EDITORIAL_PARSE_FAILED_EXIT, 3);
  const { runDir, edPath } = setup();
  const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: () => ({ status: 3, error: undefined, signal: null }) });
  assert.equal(r.ok, false);
  assert.equal(r.code, "EDITORIAL_JSON_DECODE_ERROR");
  assert.equal(r.code, EDITORIAL_PARSE_FAILURE_CODE);
});

test("код выхода 1 (транспорт) → EDITORIAL_WRITER_FAILED, не JSON-ошибка", () => {
  const { runDir, edPath } = setup();
  const r = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: () => ({ status: 1, error: undefined, signal: null }) });
  assert.equal(r.ok, false);
  assert.equal(r.code, EDITORIAL_WRITER_FAILURE_CODE);
  assert.notEqual(r.code, "EDITORIAL_JSON_DECODE_ERROR");
});

test("сигнал или ошибка запуска → EDITORIAL_WRITER_FAILED", () => {
  const { runDir, edPath } = setup();
  const sig = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: () => ({ status: null, error: undefined, signal: "SIGKILL" }) });
  assert.equal(sig.code, "EDITORIAL_WRITER_FAILED");
  const err = ensureCurrentEditorial({ edPath, runDir, latest: LATEST, runWriter: () => ({ status: null, error: new Error("ENOENT"), signal: null }) });
  assert.equal(err.code, "EDITORIAL_WRITER_FAILED");
});
