// Контракт semantic verdict, JS-сторона (общие случаи: tests/fixtures/semantic-verdict-contract.json).
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import {
  normalizeSemanticVerdict, loadCanonicalVerdicts, semanticFactFields, verdictForVerifyClaim,
  INVALID_MARKER, NOT_PROVIDED, VALID_SEMANTIC_VERDICTS,
} from "../scripts/semantic-verdict.mjs";
import { semanticStatusFor, SEMANTIC_STATUS } from "../scripts/semantic-state.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const FIXTURE = JSON.parse(fs.readFileSync(path.join(ROOT, "tests", "fixtures", "semantic-verdict-contract.json"), "utf8"));
const RUN = "20261229-114504-793934";
const QUOTE = "The starter plan costs $29 per month.";
const STATEMENT = "Тариф стоит 29 долларов в месяц.";

function makeRun(payload) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "svc-"));
  const run = path.join(dir, RUN);
  fs.mkdirSync(run);
  if (payload !== undefined) {
    fs.writeFileSync(path.join(run, "semantic-assessments.json"),
      typeof payload === "string" ? payload : JSON.stringify(payload));
  }
  return run;
}
function collect() {
  const lines = [];
  return { lines, warn: (m) => lines.push(String(m)) };
}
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

test("канонический набор ровно из трёх значений", () => {
  assert.deepEqual([...VALID_SEMANTIC_VERDICTS], ["entailed", "inconclusive", "contradicted"]);
});

test("normalizeSemanticVerdict: фикстура", () => {
  for (const c of FIXTURE.cases) {
    if (c.raw === null) continue;
    const got = normalizeSemanticVerdict(c.raw);
    if (["entailed", "inconclusive", "contradicted"].includes(c.expected)) {
      assert.equal(got, c.expected, c.name);
    } else {
      assert.equal(got, null, c.name);
    }
  }
});

test("loadCanonicalVerdicts: фикстура по всем случаям без внешних побочных эффектов", () => {
  for (const c of FIXTURE.cases) {
    const entry = c.raw === null ? { reason: "без вердикта" } : { verdict: c.raw };
    const run = makeRun({ run_id: RUN, assessments: { c1: entry } });
    const { warn, lines } = collect();
    const canon = loadCanonicalVerdicts(run, { warn });
    if (c.expected === "absent") {
      assert.equal(canon.verdicts.has("c1"), false, c.name);
      assert.equal(canon.invalid.has("c1"), false, c.name);
      assert.deepEqual(lines, [], c.name);
    } else if (c.expected === "invalid") {
      assert.equal(canon.invalid.has("c1"), true, c.name);
      assert.equal(lines.length, 0, "диагностика пишется в semanticFactFields, не на загрузке");
    } else {
      assert.equal(canon.verdicts.get("c1"), c.expected, c.name);
      assert.deepEqual(lines, [], c.name);
    }
  }
});

test("inconclusive допустим, не INVALID и не допускает публикацию", () => {
  const run = makeRun({ run_id: RUN, assessments: { c1: { verdict: "inconclusive" } } });
  const { warn, lines } = collect();
  const canon = loadCanonicalVerdicts(run, { warn });
  const fact = { id: "c1", statement: STATEMENT, evidenceClass: "fact", excerpt: QUOTE, quote: QUOTE,
    ...semanticFactFields("c1", canon, undefined, { warn }) };
  assert.equal(fact.semanticAssessment, "inconclusive");
  assert.deepEqual(lines, []);
  assert.equal(admissible(fact), false);
});

test("устаревший insufficient читается как inconclusive без предупреждения", () => {
  const run = makeRun({ run_id: RUN, assessments: { c1: { verdict: "insufficient" } } });
  const { warn, lines } = collect();
  const canon = loadCanonicalVerdicts(run, { warn });
  assert.deepEqual(semanticFactFields("c1", canon, undefined, { warn }), { semanticAssessment: "inconclusive" });
  assert.deepEqual(lines, []);
});

test("неизвестное значение → INVALID_MARKER с диагностикой", () => {
  const run = makeRun({ run_id: RUN, assessments: { c1: { verdict: "maybe" } } });
  const { warn, lines } = collect();
  const canon = loadCanonicalVerdicts(run, { warn });
  assert.deepEqual(semanticFactFields("c1", canon, undefined, { warn }), { semanticAssessment: INVALID_MARKER });
  assert.match(lines.join("\n"), /SEMANTIC_VERDICT_INVALID claim=c1/);
});

test("отсутствующий вердикт: поле не ставится, без inconclusive и insufficient", () => {
  const run = makeRun({ run_id: RUN, assessments: { c1: { reason: "x" } } });
  const { warn, lines } = collect();
  const canon = loadCanonicalVerdicts(run, { warn });
  assert.deepEqual(semanticFactFields("c1", canon, undefined, { warn }), {});
  assert.deepEqual(lines, []);
});

test("чужой run_id: все факты INVALID, старый вердикт не переносится", () => {
  const run = makeRun({ run_id: "other-run", assessments: { c1: { verdict: "entailed" } } });
  const { warn, lines } = collect();
  const canon = loadCanonicalVerdicts(run, { warn });
  assert.equal(canon.mixedRun, true);
  assert.deepEqual(semanticFactFields("c1", canon, undefined, { warn }), { semanticAssessment: INVALID_MARKER });
  assert.match(lines.join("\n"), /SEMANTIC_VERDICT_MIXED_RUN/);
});

test("старый отчёт без run_id читается по прежней схеме", () => {
  const run = makeRun({ assessments: { c1: { verdict: "entailed" } } });
  const { warn } = collect();
  const canon = loadCanonicalVerdicts(run, { warn });
  assert.equal(canon.mixedRun, false);
  assert.equal(canon.verdicts.get("c1"), "entailed");
});

test("битый JSON: диагностика без текста утверждения, поле не ставится", () => {
  const run = makeRun("{ broken");
  const { warn, lines } = collect();
  const canon = loadCanonicalVerdicts(run, { warn });
  assert.deepEqual(semanticFactFields("c1", canon, undefined, { warn }), {});
  assert.match(lines.join("\n"), /SEMANTIC_VERDICT_FILE_UNREADABLE/);
});

test("verdictForVerifyClaim: нормализация, отсутствие, чужой run", () => {
  const run = makeRun(undefined);
  const data = (v) => ({ run_id: RUN, assessments: { c1: v === undefined ? {} : { verdict: v } } });
  assert.equal(verdictForVerifyClaim(data(" Inconclusive "), run, "c1"), "inconclusive");
  assert.equal(verdictForVerifyClaim(data("insufficient"), run, "c1"), "inconclusive");
  assert.equal(verdictForVerifyClaim(data(undefined), run, "c1"), NOT_PROVIDED);
  assert.equal(verdictForVerifyClaim({ run_id: "other", assessments: { c1: { verdict: "entailed" } } }, run, "c1"), NOT_PROVIDED);
  assert.equal(verdictForVerifyClaim({ assessments: {} }, run, "c1"), NOT_PROVIDED);
});

test("не-вердикты: пустой набор claims даёт not_required", () => {
  assert.equal(semanticStatusFor({ claimCount: 0, structurallyEligibleCount: 0, verifierFailed: false, entailedCount: 0 }),
    SEMANTIC_STATUS.NOT_REQUIRED);
});
