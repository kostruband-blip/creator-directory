// Сквозная цепочка: канонический semantic-assessments.json → экспорт (semanticFactFields)
// → факт → _claim_is_admissible() в scripts/price_classifier.py.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import {
  loadCanonicalVerdicts,
  semanticFactFields,
  INVALID_MARKER,
} from "../scripts/semantic-verdict.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const STATEMENT = "Тариф стоит 29 долларов в месяц.";
const QUOTE = "The starter plan costs $29 per month.";

function makeRun(assessments) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "semantic-verdict-"));
  if (assessments !== undefined) {
    fs.writeFileSync(path.join(dir, "semantic-assessments.json"),
      JSON.stringify({ model: null, counts: {}, assessments, diagnostics: {} }));
  }
  return dir;
}

// Факт в той же форме, что строит export-approved-dataset.mjs (поля, которые читает классификатор).
function exportedFact(id, canonical, factField, warn) {
  const fields = semanticFactFields(id, canonical, factField, { warn });
  return {
    id, category: "pricing", statement: STATEMENT, evidenceClass: "fact",
    excerpt: QUOTE, url: "https://example.com/pricing", quote: QUOTE,
    sourceUrl: "https://example.com/pricing", evidence: [], ...fields,
  };
}

// Настоящий _claim_is_admissible() из price_classifier.py.
function admissible(fact) {
  const code = [
    "import json, sys",
    "from scripts.price_classifier import _claim_is_admissible",
    "print(json.dumps(bool(_claim_is_admissible(json.loads(sys.stdin.read())))))",
  ].join("\n");
  const proc = spawnSync(process.env.MC_PYTHON || "python3", ["-c", code], {
    cwd: ROOT, input: JSON.stringify(fact), encoding: "utf8",
    env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1" },
  });
  assert.equal(proc.status, 0, proc.stderr);
  return JSON.parse(proc.stdout.trim());
}

function collectWarnings() {
  const lines = [];
  return { lines, warn: (msg) => lines.push(String(msg)) };
}

test("совпадение по id: entailed пропускает факт в классификатор", () => {
  const run = makeRun({ "clm-1": { verdict: "entailed", reason: "ok" } });
  const { warn, lines } = collectWarnings();
  const canon = loadCanonicalVerdicts(run, { warn });
  assert.equal(admissible(exportedFact("clm-1", canon, undefined, warn)), true);
  assert.deepEqual(lines, []);
});

test("совпадение по id: contradicted не допускает факт", () => {
  const run = makeRun({ "clm-1": { verdict: "contradicted", reason: "x" } });
  const { warn } = collectWarnings();
  const canon = loadCanonicalVerdicts(run, { warn });
  assert.equal(admissible(exportedFact("clm-1", canon, undefined, warn)), false);
});

test("совпадение по id: insufficient не допускает факт", () => {
  const run = makeRun({ "clm-1": { verdict: "insufficient", reason: "x" } });
  const { warn } = collectWarnings();
  const canon = loadCanonicalVerdicts(run, { warn });
  assert.equal(admissible(exportedFact("clm-1", canon, undefined, warn)), false);
});

test("сопоставление по id, а не по тексту: вердикт другого id не переносится", () => {
  const run = makeRun({ "clm-other": { verdict: "entailed", reason: "x" } });
  const { warn } = collectWarnings();
  const canon = loadCanonicalVerdicts(run, { warn });
  const fact = exportedFact("clm-1", canon, undefined, warn);
  assert.equal(Object.prototype.hasOwnProperty.call(fact, "semanticAssessment"), false);
});

test("конфликт: канонический побеждает, stderr содержит id и оба значения без текста утверждения", () => {
  const run = makeRun({ "clm-1": { verdict: "entailed", reason: "x" } });
  const { warn, lines } = collectWarnings();
  const canon = loadCanonicalVerdicts(run, { warn });
  const fact = exportedFact("clm-1", canon, "contradicted", warn);
  assert.equal(fact.semanticAssessment, "entailed");
  assert.equal(admissible(fact), true);
  assert.equal(lines.length, 1);
  assert.match(lines[0], /clm-1/);
  assert.match(lines[0], /entailed/);
  assert.match(lines[0], /contradicted/);
  assert.equal(lines[0].includes(STATEMENT), false);
  assert.equal(lines[0].includes(QUOTE), false);
});

test("недопустимое значение в каноническом файле: диагностика и отказ, без подмены значением с факта", () => {
  const run = makeRun({ "clm-1": { verdict: "maybe", reason: "x" } });
  const { warn, lines } = collectWarnings();
  const canon = loadCanonicalVerdicts(run, { warn });
  const fact = exportedFact("clm-1", canon, "entailed", warn);
  assert.equal(fact.semanticAssessment, INVALID_MARKER);
  assert.equal(admissible(fact), false);
  assert.equal(lines.length, 1);
  assert.match(lines[0], /SEMANTIC_VERDICT_INVALID claim=clm-1/);
  assert.match(lines[0], /maybe/);
  assert.equal(lines[0].includes(STATEMENT), false);
});

test("отсутствующий вердикт: поле не ставится, insufficient не создаётся, работает штатный fallback", () => {
  const run = makeRun({ "clm-other": { verdict: "entailed", reason: "x" } });
  const { warn, lines } = collectWarnings();
  const canon = loadCanonicalVerdicts(run, { warn });
  const fact = exportedFact("clm-1", canon, undefined, warn);
  assert.equal(Object.prototype.hasOwnProperty.call(fact, "semanticAssessment"), false);
  assert.notEqual(fact.semanticAssessment, "insufficient");
  assert.deepEqual(lines, []);
  // Fallback — штатный путь _claim_is_admissible без сохранённого вердикта; результат не пустой.
  const direct = admissible(fact);
  assert.equal(typeof direct, "boolean");
});

test("отсутствующий файл semantic-assessments.json: все факты на штатном fallback", () => {
  const run = makeRun(undefined);
  const { warn, lines } = collectWarnings();
  const canon = loadCanonicalVerdicts(run, { warn });
  const fact = exportedFact("clm-1", canon, undefined, warn);
  assert.equal(Object.prototype.hasOwnProperty.call(fact, "semanticAssessment"), false);
  assert.deepEqual(lines, []);
});

test("повреждённый файл: диагностика без имени утверждения, факты на fallback", () => {
  const run = makeRun(undefined);
  fs.writeFileSync(path.join(run, "semantic-assessments.json"), "{ not json");
  const { warn, lines } = collectWarnings();
  const canon = loadCanonicalVerdicts(run, { warn });
  const fact = exportedFact("clm-1", canon, undefined, warn);
  assert.equal(Object.prototype.hasOwnProperty.call(fact, "semanticAssessment"), false);
  assert.equal(lines.length, 1);
  assert.match(lines[0], /SEMANTIC_VERDICT_FILE_UNREADABLE/);
});
