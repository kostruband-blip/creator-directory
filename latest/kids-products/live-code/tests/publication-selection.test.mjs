// Явный контракт режима Publication Gate для экспорта (scripts/publication-selection.mjs).
import { test, beforeEach, afterEach } from "node:test";
import assert from "node:assert/strict";
import { selectForExport } from "../scripts/publication-selection.mjs";

const ENV = "MC_REQUIRE_PUBLICATION_GATE";
let saved;

beforeEach(() => {
  saved = process.env[ENV];
  delete process.env[ENV];
});

afterEach(() => {
  if (saved === undefined) delete process.env[ENV];
  else process.env[ENV] = saved;
});

const approved = () => ({ status: "AUTO_APPROVED", seoReasons: [], qualityGateReasons: [], indexabilityIssues: [] });

test("require=true + readyForPublication === true допускает запись", () => {
  const r = selectForExport(approved(), { readyForPublication: true }, { requirePublicationGate: true });
  assert.equal(r.accepted, true);
});

test("require=true + строка \"true\" отклоняется (строгий boolean)", () => {
  const r = selectForExport(approved(), { readyForPublication: "true" }, { requirePublicationGate: true });
  assert.equal(r.accepted, false);
  assert.deepEqual(r.reasons, ["publication_gate_not_ready"]);
});

test("require=true + readyForPublication false отклоняется", () => {
  const r = selectForExport(approved(), { readyForPublication: false }, { requirePublicationGate: true });
  assert.equal(r.accepted, false);
});

test("require=true + отсутствие publication отклоняется даже при AUTO_APPROVED и пройденных SEO/QG", () => {
  const rep = { ...approved(), seoReasons: [], qualityGateReasons: [] };
  const r = selectForExport(rep, undefined, { requirePublicationGate: true });
  assert.equal(r.accepted, false);
  assert.deepEqual(r.reasons, ["publication_gate_not_ready"]);
  assert.equal(selectForExport(rep, null, { requirePublicationGate: true }).accepted, false);
});

test("require=false: publication не важен, прежний режим (AUTO_APPROVED)", () => {
  assert.equal(selectForExport(approved(), undefined, { requirePublicationGate: false }).accepted, true);
  assert.equal(selectForExport(approved(), { readyForPublication: false }, { requirePublicationGate: false }).accepted, true);
});

test("unset env (по умолчанию) — прежний режим", () => {
  assert.equal(selectForExport(approved(), { readyForPublication: false }).accepted, true);
  assert.equal(selectForExport(approved(), undefined).accepted, true);
});

test("env MC_REQUIRE_PUBLICATION_GATE=\"0\" — прежний режим", () => {
  process.env[ENV] = "0";
  assert.equal(selectForExport(approved(), { readyForPublication: false }).accepted, true);
  assert.equal(selectForExport(approved(), undefined).accepted, true);
});

test("env MC_REQUIRE_PUBLICATION_GATE=\"1\" — строгий режим по умолчанию", () => {
  process.env[ENV] = "1";
  assert.equal(selectForExport(approved(), { readyForPublication: true }).accepted, true);
  assert.equal(selectForExport(approved(), { readyForPublication: "true" }).accepted, false);
  assert.equal(selectForExport(approved(), undefined).accepted, false);
});

test("не AUTO_APPROVED отклоняется в любом режиме с исходными причинами", () => {
  const rep = { status: "NEEDS_REVIEW", seoReasons: ["s1"], qualityGateReasons: ["q1"], indexabilityIssues: ["i1"] };
  for (const requirePublicationGate of [true, false]) {
    const r = selectForExport(rep, { readyForPublication: true }, { requirePublicationGate });
    assert.equal(r.accepted, false);
    assert.deepEqual(r.reasons, ["s1", "q1", "i1"]);
  }
});

test("функция не мутирует входные объекты", () => {
  const rep = Object.freeze({ ...approved(), seoReasons: Object.freeze([]) });
  const publication = Object.freeze({ readyForPublication: "true" });
  const repBefore = JSON.stringify(rep);
  const pubBefore = JSON.stringify(publication);
  selectForExport(rep, publication, { requirePublicationGate: true });
  selectForExport(rep, publication, { requirePublicationGate: false });
  assert.equal(JSON.stringify(rep), repBefore);
  assert.equal(JSON.stringify(publication), pubBefore);
});
