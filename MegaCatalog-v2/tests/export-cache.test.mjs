import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import {
  EXPORT_CACHE_VERSION, writeFileAtomic, readExportCache, diffExportCache, writeExportCache,
} from "../scripts/export-cache.mjs";

const PROJECT_ROOT = path.resolve(import.meta.dirname, "..");
const SCRIPT = path.join(PROJECT_ROOT, "scripts", "export-approved-dataset.mjs");

function tmpDir(label) {
  return fs.mkdtempSync(path.join(os.tmpdir(), `export-cache-${label}-`));
}

function tempFilesIn(dir) {
  return fs.readdirSync(dir).filter((f) => f.includes(".tmp-"));
}

// --- модуль кэша ---

test("readExportCache: missing file is an empty cache, not an error", () => {
  const dir = tmpDir("missing");
  assert.deepEqual(readExportCache(path.join(dir, ".export-cache.json")), { status: "missing", entries: {} });
});

test("readExportCache: empty and whitespace-only files are ignored", () => {
  const dir = tmpDir("empty");
  const file = path.join(dir, ".export-cache.json");
  for (const text of ["", "  \n\t"]) {
    fs.writeFileSync(file, text);
    assert.deepEqual(readExportCache(file), { status: "empty", entries: {} });
  }
});

test("readExportCache: corrupt JSON is ignored without throwing", () => {
  const dir = tmpDir("corrupt");
  const file = path.join(dir, ".export-cache.json");
  fs.writeFileSync(file, "{not json");
  assert.deepEqual(readExportCache(file), { status: "corrupt", entries: {} });
  fs.writeFileSync(file, "[1,2,3]");
  assert.deepEqual(readExportCache(file), { status: "corrupt", entries: {} });
  fs.writeFileSync(file, JSON.stringify({ version: EXPORT_CACHE_VERSION, entries: ["x"] }));
  assert.deepEqual(readExportCache(file), { status: "corrupt", entries: {} });
});

test("readExportCache: a directory at the cache path is unreadable, not a crash", () => {
  const dir = tmpDir("dir");
  const file = path.join(dir, ".export-cache.json");
  fs.mkdirSync(file);
  assert.deepEqual(readExportCache(file), { status: "unreadable", entries: {} });
});

test("readExportCache: old unversioned format (plain slug map) is incompatible", () => {
  const dir = tmpDir("old");
  const file = path.join(dir, ".export-cache.json");
  fs.writeFileSync(file, JSON.stringify({ "old-slug": "run-1" }));
  assert.deepEqual(readExportCache(file), { status: "incompatible", entries: {} });
});

test("readExportCache: other cache version is incompatible", () => {
  const dir = tmpDir("version");
  const file = path.join(dir, ".export-cache.json");
  fs.writeFileSync(file, JSON.stringify({ version: EXPORT_CACHE_VERSION + 1, entries: { a: "r1" } }));
  assert.deepEqual(readExportCache(file), { status: "incompatible", entries: {} });
});

test("readExportCache: non-string run ids are dropped, valid ones kept", () => {
  const dir = tmpDir("entries");
  const file = path.join(dir, ".export-cache.json");
  fs.writeFileSync(file, JSON.stringify({ version: EXPORT_CACHE_VERSION, entries: { a: "r1", b: 5, c: null } }));
  assert.deepEqual(readExportCache(file), { status: "ok", entries: { a: "r1" } });
});

test("writeExportCache round-trips through readExportCache and leaves no temp file", () => {
  const dir = tmpDir("roundtrip");
  const file = path.join(dir, ".export-cache.json");
  writeExportCache(file, { a: "r1", b: "" });
  assert.deepEqual(readExportCache(file), { status: "ok", entries: { a: "r1", b: "" } });
  assert.deepEqual(tempFilesIn(dir), []);
});

test("writeFileAtomic failure removes the temp file and keeps the previous content", () => {
  const dir = tmpDir("fail");
  const target = path.join(dir, "target.json");
  fs.writeFileSync(target, "previous");
  // Переименование файла поверх существующего каталога завершается ошибкой после записи temp-файла.
  const blocked = path.join(dir, "blocked");
  fs.mkdirSync(blocked);
  assert.throws(() => writeFileAtomic(blocked, "new"));
  assert.deepEqual(tempFilesIn(dir), []);
  assert.equal(fs.readFileSync(target, "utf8"), "previous");
});

test("diffExportCache: counts only matching non-empty run ids as cached", () => {
  const prev = { a: "r1", c: "" };
  const items = [
    { slug: "a", runId: "r1", facts: [1] },
    { slug: "b", runId: "r2", facts: [] },
    { slug: "c", runId: "" },
    { slug: "", runId: "r9" },
    null,
  ];
  const diff = diffExportCache(prev, items);
  assert.equal(diff.cached, 1);
  assert.equal(diff.fresh, 2);
  assert.deepEqual(diff.nextEntries, { a: "r1", b: "r2", c: "" });
});

test("diffExportCache: a run with a new run id is fresh even if the slug was cached before", () => {
  const diff = diffExportCache({ a: "old-run" }, [{ slug: "a", runId: "new-run" }]);
  assert.equal(diff.cached, 0);
  assert.equal(diff.fresh, 1);
  assert.equal(diff.newSlugs[0].slug, "a");
});

// --- сам скрипт экспорта (пустой research: состав items известен заранее) ---

function setupExport(label) {
  const root = tmpDir(label);
  const data = path.join(root, "data");
  const outDir = path.join(root, "exports");
  fs.mkdirSync(path.join(data, "research"), { recursive: true });
  fs.mkdirSync(outDir, { recursive: true });
  return { root, data, outDir, cache: path.join(outDir, ".export-cache.json"), dataset: path.join(outDir, "auto-approved-dataset.json") };
}

function runExport(ctx) {
  const env = { ...process.env, MC_DATA: ctx.data, MC_EXPORTS_DIR: ctx.outDir, MC_ROOT: ctx.root };
  delete env.MC_PROFILE;
  const r = spawnSync(process.execPath, [SCRIPT], { cwd: PROJECT_ROOT, env, encoding: "utf8" });
  return r;
}

function readDataset(ctx) {
  return JSON.parse(fs.readFileSync(ctx.dataset, "utf8"));
}

test("export: normal write creates a versioned cache and a complete dataset", () => {
  const ctx = setupExport("normal");
  const r = runExport(ctx);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /EXPORT_CACHE_READ: status=missing/);
  assert.match(r.stdout, /EXPORT_OK:/);
  assert.deepEqual(JSON.parse(fs.readFileSync(ctx.cache, "utf8")), { version: EXPORT_CACHE_VERSION, entries: {} });
  assert.deepEqual(readDataset(ctx).items, []);
  assert.deepEqual(tempFilesIn(ctx.outDir), []);
});

test("export: corrupt cache is ignored, the run succeeds and the cache is rewritten", () => {
  const ctx = setupExport("corrupt");
  fs.writeFileSync(ctx.cache, "{broken");
  const r = runExport(ctx);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /EXPORT_CACHE_READ: status=corrupt/);
  assert.equal(readExportCache(ctx.cache).status, "ok");
});

test("export: empty cache is ignored, the run succeeds and the cache is rewritten", () => {
  const ctx = setupExport("emptycache");
  fs.writeFileSync(ctx.cache, "");
  const r = runExport(ctx);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /EXPORT_CACHE_READ: status=empty/);
  assert.equal(readExportCache(ctx.cache).status, "ok");
});

test("export: version mismatch and old unversioned cache are ignored", () => {
  const ctx = setupExport("version");
  fs.writeFileSync(ctx.cache, JSON.stringify({ "old-slug": "run-1" }));
  const r = runExport(ctx);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /EXPORT_CACHE_READ: status=incompatible/);
  assert.deepEqual(JSON.parse(fs.readFileSync(ctx.cache, "utf8")), { version: EXPORT_CACHE_VERSION, entries: {} });
});

test("export: an old run's dataset and cache are replaced by the new complete dataset", () => {
  const ctx = setupExport("oldrun");
  fs.writeFileSync(ctx.dataset, JSON.stringify({ generatedAt: "old", items: [{ slug: "old-slug" }] }));
  writeExportCache(ctx.cache, { "old-slug": "old-run" });
  const r = runExport(ctx);
  assert.equal(r.status, 0, r.stderr);
  const dataset = readDataset(ctx);
  assert.notEqual(dataset.generatedAt, "old");
  assert.deepEqual(dataset.items, []);
  assert.deepEqual(readExportCache(ctx.cache).entries, {});
});

test("export: cache entries never create approved items (no false approval)", () => {
  const ctx = setupExport("noapproval");
  writeExportCache(ctx.cache, { "fake-approved": "run-x", "another": "run-y" });
  const r = runExport(ctx);
  assert.equal(r.status, 0, r.stderr);
  const dataset = readDataset(ctx);
  assert.deepEqual(dataset.items, []);
  assert.equal(dataset.approvedCount, 0);
  assert.equal(dataset.publishedCount, 0);
  assert.doesNotMatch(JSON.stringify(dataset), /fake-approved|another/);
});

test("export: cache write failure leaves the complete dataset intact and exits 0", () => {
  const ctx = setupExport("cachefail");
  // Каталог на месте файла кэша: чтение не даёт данных, запись в файл падает.
  fs.mkdirSync(ctx.cache);
  const r = runExport(ctx);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /EXPORT_CACHE_READ: status=unreadable/);
  assert.match(r.stdout + r.stderr, /EXPORT_CACHE_WRITE_FAILED/);
  assert.match(r.stdout, /EXPORT_OK:/);
  const dataset = readDataset(ctx);
  assert.ok(Array.isArray(dataset.items));
  assert.equal(dataset.datasetStage, "automatic_review_candidates_not_publication_release");
  assert.deepEqual(tempFilesIn(ctx.outDir), []);
});
