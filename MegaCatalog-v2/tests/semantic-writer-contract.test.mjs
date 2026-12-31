// Интеграция JS pipeline <-> Python editorial_writer без сети и API.
// Реальные: buildWriterPayload, ensureCurrentEditorial, decideApproval, Python main (чтение контракта).
// Подменено только в процессе Python: генерация текста (write_editorial) и доверие материалам.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { buildWriterPayload } from "../scripts/writer-contract.mjs";
import { ensureCurrentEditorial, EDITORIAL_WRITER_FAILURE_CODE } from "../scripts/editorial-run-guard.mjs";
import { decideApproval } from "../scripts/approval-decision.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PY = process.env.PYTHON || "python3";
const SLUG = "card-a";
const RUN = "20261229-114504-793934";

const HARNESS = `
import sys, json
from pathlib import Path
import research.editorial_writer as ew
import research.source_materials as sm
sm.trusted_claim_ids = lambda bundle, run_dir: ({c["id"] for c in bundle["claims"]}, [])
def fake_write(run_dir, supported, item_name, sources_count, checked_date, use_cases_payload=None):
    Path(run_dir, "writer-called.json").write_text(json.dumps({"ids": [c["id"] for c in supported]}), encoding="utf-8")
    Path(run_dir, "editorial.json").write_text(json.dumps({"run_id": run_dir.name, "lead": "x"}), encoding="utf-8")
    return {}
ew.write_editorial = fake_write
raise SystemExit(ew.main([sys.argv[1], sys.argv[2]]))
`;

function setup(claims, { draftRunId = RUN } = {}) {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "sem-contract-"));
  const runDir = path.join(data, "research", SLUG, "gemini-runs", RUN);
  fs.mkdirSync(runDir, { recursive: true });
  fs.writeFileSync(path.join(runDir, "draft-report.json"),
    JSON.stringify({ itemName: "Тест", evaluatedAt: "2026-12-29T10:00:00Z", runId: draftRunId }));
  fs.writeFileSync(path.join(runDir, "evidence-store-bundle.json"),
    JSON.stringify({ schema_version: 1, claims, sources: [{ id: "s1", url: "https://example.com/a" }], evidence: [] }));
  return { data, runDir, edPath: path.join(runDir, "editorial.json") };
}

function writeAssessments(runDir, assessments) {
  fs.writeFileSync(path.join(runDir, "semantic-assessments.json"),
    JSON.stringify({ run_id: RUN, assessments }));
}

// Реальный путь: JS строит stdin, guard вызывает реальный Python writer.
function runEditorial(ctx, semanticFields, supportedClaimIds, { payloadOverride } = {}) {
  const payload = payloadOverride ?? buildWriterPayload({ supportedClaimIds, semanticFields });
  return ensureCurrentEditorial({
    edPath: ctx.edPath, runDir: ctx.runDir, latest: RUN,
    runWriter: () => spawnSync(PY, ["-u", "-c", HARNESS, SLUG, RUN], {
      cwd: ROOT, input: payload, encoding: "utf8",
      env: { ...process.env, MC_DATA: ctx.data, PYTHONPATH: ROOT },
    }),
  });
}

const writerCalled = (ctx) => {
  const p = path.join(ctx.runDir, "writer-called.json");
  return fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, "utf8")).ids : null;
};

const C1 = { id: "c1", category: "pricing", statement: "Цена 5" };
const C2 = { id: "c2", category: "limit", statement: "Лимит" };

test("buildWriterPayload: точный контракт и отказ при неверных входах", () => {
  const p = JSON.parse(buildWriterPayload({
    supportedClaimIds: ["c1"], semanticFields: { semantic_status: "verified", semantic_claim_count: 2 },
  }));
  assert.deepEqual(p, { supported_claim_ids: ["c1"], semantic_status: "verified", claims_total: 2 });
  assert.throws(() => buildWriterPayload({ supportedClaimIds: [1], semanticFields: { semantic_status: "verified", semantic_claim_count: 1 } }), TypeError);
  assert.throws(() => buildWriterPayload({ supportedClaimIds: [], semanticFields: { semantic_status: "verified", semantic_claim_count: "2" } }), TypeError);
  assert.throws(() => buildWriterPayload({ supportedClaimIds: [], semanticFields: { semantic_claim_count: 0 } }), TypeError);
});

test("сценарий samsung: not_required без файла проходит, статус одобрения не выставляется", () => {
  const ctx = setup([]);
  const r = runEditorial(ctx, { semantic_status: "not_required", semantic_claim_count: 0 }, []);
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.deepEqual(writerCalled(ctx), []);
  assert.equal(fs.existsSync(path.join(ctx.runDir, "semantic-assessments.json")), false);
  // Успешный Editorial не равен одобрению: без SEO/QG решений автоодобрения нет.
  assert.equal(decideApproval({ seoDecision: undefined, qgDecision: undefined, indexabilityPassed: true, semanticVerifierFailed: false }).autoApproved, false);
});

test("not_required при наличии файла оценок: контролируемая ошибка, editorial.json не создан", () => {
  const ctx = setup([]);
  writeAssessments(ctx.runDir, {});
  const r = runEditorial(ctx, { semantic_status: "not_required", semantic_claim_count: 0 }, []);
  assert.equal(r.ok, false);
  assert.equal(r.code, EDITORIAL_WRITER_FAILURE_CODE);
  assert.equal(writerCalled(ctx), null);
  assert.equal(fs.existsSync(ctx.edPath), false);
});

test("failed (verifier_technical_failure) останавливает Editorial даже при валидном файле", () => {
  const ctx = setup([C1, C2]);
  writeAssessments(ctx.runDir, { c1: { verdict: "entailed" }, c2: { verdict: "entailed" } });
  const r = runEditorial(ctx, { semantic_status: "verifier_technical_failure", semantic_claim_count: 2 }, ["c1"]);
  assert.equal(r.ok, false);
  assert.equal(r.code, EDITORIAL_WRITER_FAILURE_CODE);
  assert.equal(writerCalled(ctx), null);
  assert.equal(fs.existsSync(ctx.edPath), false);
});

test("ненулевой код дочернего writer не превращается в успех", () => {
  const ctx = setup([C1, C2]);
  // claims_total не совпадает с bundle: writer завершается кодом 7.
  writeAssessments(ctx.runDir, { c1: { verdict: "entailed" } });
  const r = runEditorial(ctx, { semantic_status: "verified", semantic_claim_count: 1 }, ["c1"]);
  assert.equal(r.ok, false);
  assert.equal(r.code, EDITORIAL_WRITER_FAILURE_CODE);
  assert.match(r.reason, /status 7/);
  assert.equal(fs.existsSync(ctx.edPath), false);
});

test("completed с валидным файлом: только entailed и доверенные claims, без автоодобрения", () => {
  const ctx = setup([C1, C2]);
  writeAssessments(ctx.runDir, { c1: { verdict: "entailed" }, c2: { verdict: "inconclusive" } });
  const r = runEditorial(ctx, { semantic_status: "verified", semantic_claim_count: 2 }, ["c1", "c2"]);
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.deepEqual(writerCalled(ctx), ["c1"]);
  assert.equal(decideApproval({ seoDecision: undefined, qgDecision: undefined, indexabilityPassed: true, semanticVerifierFailed: false }).autoApproved, false);
});

test("повторный запуск с теми же валидными артефактами даёт тот же результат", () => {
  const ctx = setup([C1, C2]);
  writeAssessments(ctx.runDir, { c1: { verdict: "entailed" } });
  const first = runEditorial(ctx, { semantic_status: "verified", semantic_claim_count: 2 }, ["c1"]);
  fs.rmSync(ctx.edPath, { force: true });
  const second = runEditorial(ctx, { semantic_status: "verified", semantic_claim_count: 2 }, ["c1"]);
  assert.equal(first.ok, true);
  assert.equal(second.ok, true);
  assert.deepEqual(writerCalled(ctx), ["c1"]);
});

test("старый запуск без контракта (пустой stdin) читается по прежней схеме", () => {
  const ctx = setup([C1, C2]);
  writeAssessments(ctx.runDir, { c1: { verdict: "entailed" } });
  const r = runEditorial(ctx, null, [], { payloadOverride: "" });
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.deepEqual(writerCalled(ctx), ["c1"]);
});
