import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {
  selectRevalidatedFacts,
  selectTrustedSupportedClaims,
  loadTrustedClaimIds,
} from "../scripts/claim-selection.mjs";

const claim = (id, status = "supported") => ({ id, status, statement: `s-${id}`, category: "c", evidenceIds: [] });

// ---------- Пункт 1: экспорт берёт только повторно проверенные supported ----------

test("export facts: only claims in revalidatedIds are kept", () => {
  const claimMap = new Map([["a", claim("a")], ["b", claim("b")], ["c", claim("c")]]);
  const facts = selectRevalidatedFacts({
    supportedIds: new Set(["a", "b", "c"]),
    claimMap,
    revalidatedIds: new Set(["a", "c"]),
  });
  assert.deepEqual(facts.map((c) => c.id), ["a", "c"]);
});

test("export facts: claim without a revalidation record is dropped (no fail-open)", () => {
  // Раньше `if (!chk) return true` пропускал такие claims.
  const claimMap = new Map([["x", claim("x")]]);
  const facts = selectRevalidatedFacts({
    supportedIds: new Set(["x"]),
    claimMap,
    revalidatedIds: new Set(),
  });
  assert.deepEqual(facts, []);
});

test("export facts: missing claim object and unknown ids are skipped", () => {
  const claimMap = new Map([["a", claim("a")]]);
  const facts = selectRevalidatedFacts({
    supportedIds: new Set(["a", "ghost"]),
    claimMap,
    revalidatedIds: new Set(["a", "ghost"]),
  });
  assert.deepEqual(facts.map((c) => c.id), ["a"]);
});

test("export facts: usable=false / soft_404 no longer decide inclusion (only revalidation does)", async () => {
  // Условия chk.usable / chk.content_status удалены из отбора. Проверяем статически,
  // что они не вернулись в export-approved-dataset.mjs.
  const src = fs.readFileSync(path.join(process.cwd(), "scripts", "export-approved-dataset.mjs"), "utf8");
  const code = src.split("\n").map((l) => l.replace(/\/\/.*$/, "")).join("\n");
  assert.ok(!/chk\.usable/.test(code), "chk.usable must not gate facts");
  assert.ok(!/soft_404/.test(code), "soft_404 must not gate facts");
  assert.ok(!/if \(!chk\) return true/.test(code), "missing revalidation record must not pass");
  assert.ok(/selectRevalidatedFacts\(/.test(code), "export must use selectRevalidatedFacts");
});

// ---------- Пункт 2: AUTO_APPROVED строится по доверенному набору ----------

test("draft: untrusted supported claims are not selected", () => {
  const checked = [
    { claim: claim("t1") },
    { claim: claim("u1") },
    { claim: claim("t2", "rejected") },
  ];
  const picked = selectTrustedSupportedClaims(checked, new Set(["t1", "t2"]));
  assert.deepEqual(picked.map((c) => c.id), ["t1"]);
});

test("draft: empty trusted set selects nothing", () => {
  const checked = [{ claim: claim("a") }, { claim: claim("b") }];
  assert.deepEqual(selectTrustedSupportedClaims(checked, []), []);
});

test("draft: accepts an array as trusted set", () => {
  const checked = [{ claim: claim("a") }, { claim: claim("b") }];
  assert.deepEqual(selectTrustedSupportedClaims(checked, ["b"]).map((c) => c.id), ["b"]);
});

test("trusted loader: parses trusted_claim_ids from the CLI output", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "cs-"));
  const py = path.join(dir, "fakepy");
  fs.writeFileSync(py, "#!/bin/sh\necho '{\"trusted_claim_ids\": [\"t1\", \"t2\"], \"diagnostics\": {}}'\n");
  fs.chmodSync(py, 0o755);
  assert.deepEqual(loadTrustedClaimIds("/any/run", { python: py }), ["t1", "t2"]);
});

test("trusted loader: non-zero exit is fail-closed (empty set)", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "cs-"));
  const py = path.join(dir, "fakepy");
  fs.writeFileSync(py, "#!/bin/sh\necho '{\"trusted_claim_ids\": [\"t1\"]}'\nexit 3\n");
  fs.chmodSync(py, 0o755);
  assert.deepEqual(loadTrustedClaimIds("/any/run", { python: py }), []);
});

test("trusted loader: invalid JSON is fail-closed (empty set)", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "cs-"));
  const py = path.join(dir, "fakepy");
  fs.writeFileSync(py, "#!/bin/sh\necho 'not json'\n");
  fs.chmodSync(py, 0o755);
  assert.deepEqual(loadTrustedClaimIds("/any/run", { python: py }), []);
});

test("trusted loader: real CLI on a missing run dir is fail-closed", () => {
  const missing = path.join(os.tmpdir(), "no-such-run-" + process.pid);
  assert.deepEqual(loadTrustedClaimIds(missing), []);
});

test("draft pipeline and export use the same trusted loader", () => {
  const draft = fs.readFileSync(path.join(process.cwd(), "scripts", "run-draft-pipeline.mjs"), "utf8");
  const pub = fs.readFileSync(path.join(process.cwd(), "scripts", "review-saved-publication.mjs"), "utf8");
  assert.ok(/loadTrustedClaimIds\(runDir\)/.test(draft), "draft must load trusted ids");
  assert.ok(/selectTrustedSupportedClaims\(checked, trustedIds\)/.test(draft), "draft must select by trusted ids");
  assert.ok(/\"research\.source_materials\"/.test(pub), "publication uses the same CLI");
  assert.ok(/\"research\.source_materials\"/.test(fs.readFileSync(path.join(process.cwd(), "scripts", "claim-selection.mjs"), "utf8")));
});

test("export quarantines a card with zero revalidated facts, after the classifier", () => {
  const src = fs.readFileSync(path.join(process.cwd(), "scripts", "export-approved-dataset.mjs"), "utf8");
  assert.ok(/facts\.length === 0[\s\S]{0,200}no_revalidated_facts/.test(src));
  // Классификатор отрабатывает раньше: его собственный отказ не должен маскироваться.
  assert.ok(src.indexOf("runProductClassifier(\n") < src.indexOf("no_revalidated_facts"));
});
