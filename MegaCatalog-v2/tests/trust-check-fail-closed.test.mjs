// Технический сбой проверки доверия (null) -> fail-closed карантин trust_check_failed.
// Без сети: MC_PYTHON указывает на fake-скрипт; сквозной экспорт — на временной фикстуре.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { reviewSavedPublication } from "../scripts/review-saved-publication.mjs";
import { trustRejection, TRUST_CHECK_FAILED } from "../scripts/publication-selection.mjs";

const PROJECT_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const EXPORT = path.join(PROJECT_ROOT, "scripts", "export-approved-dataset.mjs");
const PIPELINE = path.join(PROJECT_ROOT, "scripts", "run-draft-pipeline.mjs");
const RUN = "run-T";

function fakePython(body) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "tcf-py-"));
  const py = path.join(dir, "fakepy");
  fs.writeFileSync(py, "#!/bin/sh\n" + body + "\n");
  fs.chmodSync(py, 0o755);
  return py;
}

const FAILING = {
  exit: fakePython("exit 3"),
  badJson: fakePython("echo 'not json'"),
  notArray: fakePython("echo '{\"trusted_claim_ids\": \"t1\"}'"),
  nonStringItem: fakePython("echo '{\"trusted_claim_ids\": [\"t1\", 7]}'"),
};
const EMPTY_OK = fakePython("echo '{\"trusted_claim_ids\": []}'");

function withPython(py, fn) {
  const saved = process.env.MC_PYTHON;
  process.env.MC_PYTHON = py;
  try { return fn(); } finally {
    if (saved === undefined) delete process.env.MC_PYTHON; else process.env.MC_PYTHON = saved;
  }
}

function emptyRunDir() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "tcf-run-"));
  return dir;
}

// ---- reviewSavedPublication ----

for (const [label, py] of Object.entries(FAILING)) {
  test(`reviewSavedPublication: ${label} -> trust_check_failed, без автоодобрения и публикации`, () => {
    const out = withPython(py, () => reviewSavedPublication(emptyRunDir()));
    assert.equal(out.reason, TRUST_CHECK_FAILED);
    assert.equal(out.automaticApproved, false);
    assert.equal(out.readyForPublication, false);
    assert.equal(out.published, false);
    assert.equal(out.humanReview, "not_verified");
    assert.equal("seo" in out, false, "SEO/QG не запускаются при сбое доверия");
  });
}

test("reviewSavedPublication: успешный пустой набор [] не даёт trust_check_failed", () => {
  const out = withPython(EMPTY_OK, () => reviewSavedPublication(emptyRunDir()));
  assert.notEqual(out.reason, TRUST_CHECK_FAILED);
});

// ---- trustRejection (независимо от gate) ----

test("trustRejection: причина из черновика или из пересчёта -> отказ, иначе null", () => {
  assert.deepEqual(trustRejection({ status: "QUARANTINED", reason: TRUST_CHECK_FAILED }, null),
    { accepted: false, reasons: [TRUST_CHECK_FAILED] });
  assert.deepEqual(trustRejection({ status: "AUTO_APPROVED" }, { reason: TRUST_CHECK_FAILED }),
    { accepted: false, reasons: [TRUST_CHECK_FAILED] });
  assert.equal(trustRejection({ status: "AUTO_APPROVED" }, { readyForPublication: false }), null);
  assert.equal(trustRejection({ status: "AUTO_APPROVED" }, null), null);
});

// ---- сквозной экспорт ----

function makeCtx(label) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), `tcf-export-${label}-`));
  const data = path.join(root, "data");
  const outDir = path.join(root, "exports");
  fs.mkdirSync(path.join(data, "research"), { recursive: true });
  fs.mkdirSync(outDir, { recursive: true });
  return { data, outDir, dataset: path.join(outDir, "auto-approved-dataset.json") };
}

function addRun(ctx, slug, report) {
  const dir = path.join(ctx.data, "research", slug, "gemini-runs", RUN);
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, "draft-report.json"), JSON.stringify({
    slug, itemName: slug, status: "AUTO_APPROVED", seoReasons: [], qualityGateReasons: [],
    indexabilityIssues: [], evaluatedAt: "2026-12-29T00:00:00Z", cardVersion: { id: `cv-${slug}`, claimIds: [] },
    ...report,
  }));
  fs.writeFileSync(path.join(dir, "evidence-store-bundle.json"),
    JSON.stringify({ sources: [], evidence: [], claims: [] }));
}

function runExport(ctx, python) {
  const env = { ...process.env, MC_DATA: ctx.data, MC_EXPORTS_DIR: ctx.outDir, MC_ROOT: PROJECT_ROOT, MC_PYTHON: python };
  delete env.MC_PROFILE;
  delete env.MC_REQUIRE_PUBLICATION_GATE;
  return spawnSync(process.execPath, [EXPORT], { cwd: PROJECT_ROOT, env, encoding: "utf8" });
}

test("экспорт: AUTO_APPROVED + сбой доверия при пересчёте -> quarantined trust_check_failed (без gate)", () => {
  const ctx = makeCtx("late");
  addRun(ctx, "s-trust-late", {});
  const r = runExport(ctx, FAILING.exit);
  assert.equal(r.status, 0, r.stderr);
  const ds = JSON.parse(fs.readFileSync(ctx.dataset, "utf8"));
  assert.ok(!ds.items.some((i) => i.slug === "s-trust-late"), "кандидат не должен попасть в датасет");
  assert.deepEqual(ds.quarantined.find((q) => q.slug === "s-trust-late")?.reasons, [TRUST_CHECK_FAILED]);
});

test("экспорт: draft-report со status QUARANTINED и reason trust_check_failed -> карантин до любой проверки", () => {
  const ctx = makeCtx("early");
  addRun(ctx, "s-trust-early", { status: "QUARANTINED", reason: TRUST_CHECK_FAILED, publishable: false });
  const r = runExport(ctx, EMPTY_OK);
  assert.equal(r.status, 0, r.stderr);
  const ds = JSON.parse(fs.readFileSync(ctx.dataset, "utf8"));
  assert.ok(!ds.items.some((i) => i.slug === "s-trust-early"));
  assert.deepEqual(ds.quarantined.find((q) => q.slug === "s-trust-early")?.reasons, [TRUST_CHECK_FAILED]);
});

test("экспорт: пустой успешный набор [] не даёт trust_check_failed", () => {
  const ctx = makeCtx("ok");
  addRun(ctx, "s-ok-empty", {});
  runExport(ctx, EMPTY_OK);
  const ds = JSON.parse(fs.readFileSync(ctx.dataset, "utf8"));
  const q = ds.quarantined.find((x) => x.slug === "s-ok-empty");
  assert.ok(!q || !q.reasons.includes(TRUST_CHECK_FAILED));
});

test("экспорт: проверка доверия стоит между reviewSavedPublication и selectForExport", () => {
  const src = fs.readFileSync(EXPORT, "utf8");
  const a = src.indexOf("reviewSavedPublication(runDir)");
  const b = src.indexOf("trustRejection(rep, publication)");
  const c = src.indexOf("selectForExport(rep, publication)");
  assert.ok(a > 0 && a < b && b < c, `order ${a} ${b} ${c}`);
});

// ---- пайплайн (статические контракты: сквозной прогон требует модели) ----

test("пайплайн: null -> карантин до редактора; new Set(null) и обход null отсутствуют", () => {
  const src = fs.readFileSync(PIPELINE, "utf8");
  const load = src.indexOf("const trustedList = loadTrustedClaimIds(runDir);");
  const guard = src.indexOf("if (trustedList === null)");
  const trustedIds = src.indexOf("const trustedIds = new Set(trustedList);");
  const writer = src.indexOf("const writerRun = ");
  assert.ok(load > 0 && load < guard && guard < trustedIds && trustedIds < writer, "порядок проверки");
  const block = src.slice(guard, trustedIds);
  assert.ok(block.includes("status: \"QUARANTINED\"") && block.includes("reason: TRUST_CHECK_FAILED"));
  assert.ok(block.includes("publishable: false") && block.includes("continue;"));
  assert.ok(!block.includes("AUTO_APPROVED"));
  assert.ok(!/new Set\(loadTrustedClaimIds/.test(src), "null нельзя передавать в new Set напрямую");
  assert.ok(src.includes("loadTrustedClaimIds(runDir)"), "буквальный вызов для regex-проверок");
  assert.ok(src.includes("selectTrustedSupportedClaims(checked, trustedIds)"));
});

test("пайплайн: [] не порождает no_revalidated_facts (этот код только в экспорте)", () => {
  const src = fs.readFileSync(PIPELINE, "utf8");
  assert.ok(!src.includes("no_revalidated_facts"));
});
