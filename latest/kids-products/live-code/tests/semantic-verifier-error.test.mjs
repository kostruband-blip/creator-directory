// Файл кода сбоя Semantic Verifier: цикл повторов, удаление перед попыткой, безопасное чтение.
// Без сети: попытки подменяются функциями.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  SEMANTIC_VERIFIER_ERROR_FILE, SAFE_VERIFIER_ERROR_CODES, runSemanticVerifierAttempts,
  readVerifierErrorCode, removeVerifierErrorFile, verifierReasonFor,
} from "../scripts/semantic-verifier-error.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const errFile = (dir) => path.join(dir, SEMANTIC_VERIFIER_ERROR_FILE);
const tmpRun = () => fs.mkdtempSync(path.join(os.tmpdir(), "svu-"));

test("закрытый список кодов совпадает с Python SAFE_ERROR_CODES", () => {
  const src = fs.readFileSync(path.join(root, "research", "semantic_verifier.py"), "utf8");
  const m = src.match(/^SAFE_ERROR_CODES = \(([^)]*)\)/m);
  assert.ok(m, "SAFE_ERROR_CODES literal not found");
  const pyCodes = [...m[1].matchAll(/"([^"]+)"/g)].map((x) => x[1]);
  assert.deepEqual([...SAFE_VERIFIER_ERROR_CODES], pyCodes);
});

test("перед каждой попыткой старый файл удалён; успешная попытка не использует код", () => {
  const dir = tmpRun();
  fs.writeFileSync(errFile(dir), JSON.stringify({ code: "OSError" }));
  const seen = [];
  const res = runSemanticVerifierAttempts({
    runDir: dir,
    runAttempt: (n) => {
      seen.push(fs.existsSync(errFile(dir)));
      if (n === 1) fs.writeFileSync(errFile(dir), JSON.stringify({ code: "TimeoutError" }));
    },
    hasValidSem: () => seen.length === 2,
  });
  assert.deepEqual(seen, [false, false]);
  assert.deepEqual(res, { ok: true, attempts: 2, code: null });
});

test("финальный провал: код из файла, причина semantic_verifier_error:<code>", () => {
  const dir = tmpRun();
  let retries = 0;
  let sleeps = 0;
  const res = runSemanticVerifierAttempts({
    runDir: dir,
    runAttempt: () => fs.writeFileSync(errFile(dir), JSON.stringify({ code: "TimeoutError" })),
    hasValidSem: () => false,
    onRetry: () => { retries++; },
    sleep: () => { sleeps++; },
  });
  assert.deepEqual(res, { ok: false, attempts: 3, code: "TimeoutError" });
  assert.equal(retries, 3);
  assert.equal(sleeps, 3);
  assert.equal(verifierReasonFor(res.code), "semantic_verifier_error:TimeoutError");
});

test("отсутствующий, битый, не-объектный или подменённый файл -> unknown", () => {
  const dir = tmpRun();
  assert.equal(readVerifierErrorCode(dir), "unknown");
  fs.writeFileSync(errFile(dir), "{not json");
  assert.equal(readVerifierErrorCode(dir), "unknown");
  fs.writeFileSync(errFile(dir), JSON.stringify(["TimeoutError"]));
  assert.equal(readVerifierErrorCode(dir), "unknown");
  fs.writeFileSync(errFile(dir), JSON.stringify({ code: "../etc/passwd" }));
  assert.equal(readVerifierErrorCode(dir), "unknown");
  fs.writeFileSync(errFile(dir), JSON.stringify({ code: 42 }));
  assert.equal(readVerifierErrorCode(dir), "unknown");
});

test("лишние поля с текстом ошибки не попадают в причину", () => {
  const dir = tmpRun();
  fs.writeFileSync(errFile(dir), JSON.stringify({ code: "OSError", message: "sk-secret-000" }));
  const code = readVerifierErrorCode(dir);
  assert.equal(code, "OSError");
  assert.ok(!verifierReasonFor(code).includes("sk-secret"));
  assert.equal(verifierReasonFor("не-из-списка"), "semantic_verifier_error:unknown");
});

test("при финальном провале повреждённый файл после последней попытки даёт unknown", () => {
  const dir = tmpRun();
  const res = runSemanticVerifierAttempts({
    runDir: dir,
    runAttempt: () => fs.writeFileSync(errFile(dir), "broken"),
    hasValidSem: () => false,
  });
  assert.equal(res.ok, false);
  assert.equal(res.code, "unknown");
});

test("removeVerifierErrorFile безопасен при отсутствии файла", () => {
  const dir = tmpRun();
  assert.doesNotThrow(() => removeVerifierErrorFile(dir));
});

test("пайплайн использует модуль, а не жёсткую строку probable model timeout", () => {
  const src = fs.readFileSync(path.join(root, "scripts", "run-draft-pipeline.mjs"), "utf8");
  assert.ok(!src.includes("probable model timeout"));
  assert.ok(/runSemanticVerifierAttempts\(/.test(src));
  assert.ok(/verifierReasonFor\(sv\.code\)/.test(src));
  assert.ok(/"--run", latest/.test(src));
});
