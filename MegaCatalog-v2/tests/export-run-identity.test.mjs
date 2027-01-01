// Идентичность запуска в экспорте: rep.runId и bundle не должны расходиться с именем каталога запуска.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { checkRunIdentity } from "../scripts/run-identity.mjs";

const PROJECT_ROOT = path.resolve(import.meta.dirname, "..");
const SCRIPT = path.join(PROJECT_ROOT, "scripts", "export-approved-dataset.mjs");
const RUN = "run-A";

// --- чистая функция ---

test("checkRunIdentity: совпадение rep.runId и каталога запуска допускается", () => {
  const out = checkRunIdentity({ rep: { runId: RUN }, bundle: { evidence: [] }, runDirName: RUN });
  assert.deepEqual(out, { ok: true, reasons: [] });
});

test("checkRunIdentity: несовпадение rep.runId с каталогом запуска — конфликт с диагностикой", () => {
  const out = checkRunIdentity({ rep: { runId: "run-B" }, bundle: {}, runDirName: RUN });
  assert.equal(out.ok, false);
  assert.deepEqual(out.reasons, [`run_id_mismatch:report=run-B|dir=${RUN}`]);
});

test("checkRunIdentity: старый артефакт без runId не получает новых обязательных полей", () => {
  assert.deepEqual(checkRunIdentity({ rep: {}, bundle: {}, runDirName: RUN }), { ok: true, reasons: [] });
  assert.deepEqual(checkRunIdentity({ rep: { runId: null }, bundle: {}, runDirName: RUN }), { ok: true, reasons: [] });
});

test("checkRunIdentity: конфликт run_id во фрагментах провенанса bundle", () => {
  const bundle = { evidence: [{ id: "e1", material_fragments: [{ run_id: "run-Z" }, { run_id: RUN }] }] };
  const out = checkRunIdentity({ rep: { runId: RUN }, bundle, runDirName: RUN });
  assert.equal(out.ok, false);
  assert.deepEqual(out.reasons, [`bundle_run_id_conflict:fragment=run-Z|dir=${RUN}`]);
});

test("checkRunIdentity: фрагменты без run_id не считаются конфликтом", () => {
  const bundle = { evidence: [{ id: "e1", material_fragments: [{ url_id: "u1" }] }] };
  assert.equal(checkRunIdentity({ rep: { runId: RUN }, bundle, runDirName: RUN }).ok, true);
});

test("checkRunIdentity: верхнеуровневый run_id в bundle проверяется, если присутствует", () => {
  const out = checkRunIdentity({ rep: {}, bundle: { run_id: "run-Q" }, runDirName: RUN });
  assert.equal(out.ok, false);
  assert.match(out.reasons[0], /^bundle_run_id_conflict:run_id=run-Q/);
});

// --- сквозной экспорт на временной фикстуре ---

function makeCtx(label) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), `export-identity-${label}-`));
  const data = path.join(root, "data");
  const outDir = path.join(root, "exports");
  fs.mkdirSync(path.join(data, "research"), { recursive: true });
  fs.mkdirSync(outDir, { recursive: true });
  return { data, outDir, dataset: path.join(outDir, "auto-approved-dataset.json") };
}

// Один кандидат: slug/gemini-runs/RUN с draft-report.json и evidence-store-bundle.json.
function addRun(ctx, slug, { rep = {}, bundle = { sources: [], evidence: [], claims: [] } } = {}) {
  const dir = path.join(ctx.data, "research", slug, "gemini-runs", RUN);
  fs.mkdirSync(dir, { recursive: true });
  const report = {
    slug, itemName: slug, status: "AUTO_APPROVED", seoReasons: [], qualityGateReasons: [],
    indexabilityIssues: [], evaluatedAt: "2026-12-29T00:00:00Z", cardVersion: { id: `cv-${slug}`, claimIds: [] },
    ...rep,
  };
  fs.writeFileSync(path.join(dir, "draft-report.json"), JSON.stringify(report));
  fs.writeFileSync(path.join(dir, "evidence-store-bundle.json"), JSON.stringify(bundle));
}

function runExport(ctx) {
  const env = { ...process.env, MC_DATA: ctx.data, MC_EXPORTS_DIR: ctx.outDir, MC_ROOT: PROJECT_ROOT };
  delete env.MC_PROFILE;
  delete env.MC_REQUIRE_PUBLICATION_GATE;
  return spawnSync(process.execPath, [SCRIPT], { cwd: PROJECT_ROOT, env, encoding: "utf8" });
}

function readDataset(ctx) {
  return JSON.parse(fs.readFileSync(ctx.dataset, "utf8"));
}

test("экспорт: совпадение rep.runId и каталога — кандидат не уходит в карантин по идентичности", () => {
  const ctx = makeCtx("match");
  addRun(ctx, "s-match", { rep: { runId: RUN } });
  const r = runExport(ctx);
  assert.equal(r.status, 0, r.stderr);
  assert.doesNotMatch(r.stdout, /EXPORT_RUN_IDENTITY_QUARANTINE/);
  assert.match(r.stdout, /EXPORT_OK:/);
});

test("экспорт: несовпадение rep.runId — только этот кандидат в карантине, соседний продолжает обработку", () => {
  const ctx = makeCtx("mismatch");
  addRun(ctx, "s-bad", { rep: { runId: "run-OTHER" } });
  addRun(ctx, "s-good", { rep: { runId: RUN } });
  const r = runExport(ctx);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /EXPORT_RUN_IDENTITY_QUARANTINE: s-bad reasons=run_id_mismatch:report=run-OTHER\|dir=run-A/);
  assert.doesNotMatch(r.stdout, /EXPORT_RUN_IDENTITY_QUARANTINE: s-good/);
  const dataset = readDataset(ctx);
  assert.equal(dataset.quarantinedCount, 2);
  assert.deepEqual(dataset.items, []);
});

test("экспорт: конфликт run_id во фрагментах bundle — карантин с диагностикой", () => {
  const ctx = makeCtx("bundle");
  addRun(ctx, "s-frag", {
    rep: { runId: RUN },
    bundle: { sources: [], claims: [], evidence: [{ id: "e1", material_fragments: [{ run_id: "run-Z" }] }] },
  });
  const r = runExport(ctx);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /EXPORT_RUN_IDENTITY_QUARANTINE: s-frag reasons=bundle_run_id_conflict:fragment=run-Z/);
  assert.equal(readDataset(ctx).quarantinedCount, 1);
});

test("экспорт: старый артефакт без runId — прежнее поведение, без проверки идентичности", () => {
  const ctx = makeCtx("legacy");
  addRun(ctx, "s-legacy");
  const r = runExport(ctx);
  assert.equal(r.status, 0, r.stderr);
  assert.doesNotMatch(r.stdout, /EXPORT_RUN_IDENTITY_QUARANTINE/);
  assert.match(r.stdout, /EXPORT_OK: auto_approved=0 publication_approved=0 quarantined=1/);
});

test("экспорт: ранний выход по статусу раньше проверки идентичности сохраняет собственную причину", () => {
  const ctx = makeCtx("early");
  addRun(ctx, "s-rejected", { rep: { status: "REJECTED", runId: "run-OTHER", seoReasons: ["seo-x"] } });
  const r = runExport(ctx);
  assert.equal(r.status, 0, r.stderr);
  assert.doesNotMatch(r.stdout, /EXPORT_RUN_IDENTITY_QUARANTINE/);
  assert.equal(readDataset(ctx).quarantinedCount, 1);
});
