// Разбор аргументов run-draft-pipeline.mjs (scripts/draft-args.mjs) и реальная точка входа.
// Конвейер на slug не запускается: отказы проверяются до обработки, полный проход — только на
// пустом research/ (без slug и без сети).
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { parseDraftArgs } from "../scripts/draft-args.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function runEntry(args, dataDir) {
  return spawnSync(process.execPath, ["--experimental-strip-types", "scripts/run-draft-pipeline.mjs", ...args], {
    cwd: ROOT,
    env: { ...process.env, MC_DATA: dataDir, NODE_OPTIONS: "" },
    encoding: "utf8",
    timeout: 120000,
  });
}

function listTree(dir) {
  const out = [];
  const walk = (d) => {
    for (const name of fs.readdirSync(d).sort()) {
      const p = path.join(d, name);
      out.push(path.relative(dir, p));
      if (fs.statSync(p).isDirectory()) walk(p);
    }
  };
  walk(dir);
  return out;
}

// --- разбор: все формы аргументов ---

test("single slug is kept (not dropped, no sweep)", () => {
  const r = parseDraftArgs(["carcassonne-junior"]);
  assert.equal(r.ok, true);
  assert.deepEqual(r.requested, ["carcassonne-junior"]);
  assert.equal(r.all, false);
});

test("three slugs are all kept, including the first one", () => {
  const r = parseDraftArgs(["choremonster", "cozi", "ourfamilywizard"]);
  assert.equal(r.ok, true);
  assert.deepEqual(r.requested, ["choremonster", "cozi", "ourfamilywizard"]);
});

test("slug followed by --candidate-id=VALUE keeps the slug", () => {
  const r = parseDraftArgs(["step", "--candidate-id=C1"]);
  assert.equal(r.ok, true);
  assert.deepEqual(r.requested, ["step"]);
  assert.equal(r.candidateIdArg, "C1");
});

test("slug followed by boolean flag keeps the slug", () => {
  const r = parseDraftArgs(["carcassonne-junior", "--refresh-editorial"]);
  assert.equal(r.ok, true);
  assert.deepEqual(r.requested, ["carcassonne-junior"]);
});

test("boolean flag before slug keeps the slug", () => {
  const r = parseDraftArgs(["--refresh-editorial", "carcassonne-junior"]);
  assert.deepEqual(r.requested, ["carcassonne-junior"]);
});

test("--candidate-id with separate value does not consume the slug", () => {
  const r = parseDraftArgs(["--candidate-id", "C1", "step"]);
  assert.equal(r.ok, true);
  assert.deepEqual(r.requested, ["step"]);
  assert.equal(r.candidateIdArg, "C1");
});

test("retry form with separate values keeps exactly the slug", () => {
  const r = parseDraftArgs(["step", "--editorial-retry", "R1", "--candidate-id", "C1"]);
  assert.equal(r.ok, true);
  assert.deepEqual(r.requested, ["step"]);
  assert.equal(r.retryRunId, "R1");
  assert.equal(r.candidateIdArg, "C1");
});

test("retry inline form --editorial-retry=VALUE is parsed", () => {
  const r = parseDraftArgs(["--editorial-retry=R1", "--candidate-id=C1", "step"]);
  assert.equal(r.ok, true);
  assert.deepEqual(r.requested, ["step"]);
  assert.equal(r.retryRunId, "R1");
  assert.equal(r.candidateIdArg, "C1");
});

test("empty list without --all is rejected", () => {
  const r = parseDraftArgs([]);
  assert.equal(r.ok, false);
  assert.match(r.error, /пустой список slug/);
});

test("empty positional argument is rejected", () => {
  assert.equal(parseDraftArgs([""]).ok, false);
  assert.equal(parseDraftArgs(["", "step"]).ok, false);
});

test("explicit --all is the only way to request a full pass", () => {
  const r = parseDraftArgs(["--all"]);
  assert.equal(r.ok, true);
  assert.equal(r.all, true);
  assert.deepEqual(r.requested, []);
});

test("--all combined with slugs or retry is rejected", () => {
  assert.equal(parseDraftArgs(["--all", "step"]).ok, false);
  assert.equal(parseDraftArgs(["--all", "--editorial-retry", "R1", "--candidate-id", "C1"]).ok, false);
});

test("unknown flags are rejected, not silently ignored", () => {
  assert.equal(parseDraftArgs(["step", "--bogus"]).ok, false);
  assert.equal(parseDraftArgs(["step", "--all=1"]).ok, false);
});

test("slug with path characters is rejected", () => {
  assert.equal(parseDraftArgs(["../etc"]).ok, false);
  assert.equal(parseDraftArgs(["a/b"]).ok, false);
});

test("repeated value flag is rejected", () => {
  assert.equal(parseDraftArgs(["--candidate-id", "C1", "--candidate-id", "C2", "step"]).ok, false);
});

// --- реальная точка входа ---

test("entry point: no slugs and no --all exits 2 before any processing", () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "draftargs-"));
  const decoy = path.join(data, "research", "decoy-slug", "gemini-runs", "r1");
  fs.mkdirSync(decoy, { recursive: true });
  fs.writeFileSync(path.join(decoy, "draft-report.json"), "{}\n");
  const before = listTree(data);
  const r = runEntry([], data);
  assert.equal(r.status, 2, r.stderr);
  assert.match(r.stderr, /DRAFT_ARGS_REJECTED/);
  assert.equal(r.stdout, "");
  assert.deepEqual(listTree(data), before, "decoy run must not be touched");
});

test("entry point: empty positional argument exits 2 before any processing", () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "draftargs-"));
  const before = listTree(data);
  const r = runEntry([""], data);
  assert.equal(r.status, 2, r.stderr);
  assert.match(r.stderr, /DRAFT_ARGS_REJECTED/);
  assert.deepEqual(listTree(data), before);
});

test("entry point: explicit --all on empty research runs the full pass and exits 0", () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "draftargs-"));
  const r = runEntry(["--all"], data);
  assert.equal(r.status, 0, r.stderr);
  assert.doesNotMatch(r.stderr, /DRAFT_ARGS_REJECTED/);
});
