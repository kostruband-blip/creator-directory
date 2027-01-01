// Единая точка проверки AUTO_APPROVED: экспорт и selectForExport используют один и тот же отбор.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  isAutomaticallyApproved,
  automaticRejectReasons,
  selectForExport,
} from "../scripts/publication-selection.mjs";

const rep = (over) => ({ status: "AUTO_APPROVED", seoReasons: [], qualityGateReasons: [], indexabilityIssues: [], ...over });

test("isAutomaticallyApproved: только статус AUTO_APPROVED", () => {
  assert.equal(isAutomaticallyApproved(rep()), true);
  for (const status of ["REJECTED", "REVISE", "QUARANTINED", "auto_approved", "", undefined]) {
    assert.equal(isAutomaticallyApproved(rep({ status })), false, String(status));
  }
  assert.equal(isAutomaticallyApproved(null), false);
  assert.equal(isAutomaticallyApproved(undefined), false);
});

test("automaticRejectReasons: порядок seo, quality gate, indexability", () => {
  const r = rep({ status: "REJECTED", seoReasons: ["a"], qualityGateReasons: ["b"], indexabilityIssues: ["c"] });
  assert.deepEqual(automaticRejectReasons(r), ["a", "b", "c"]);
  assert.deepEqual(automaticRejectReasons(null), []);
});

test("selectForExport отклоняет ровно то же, что даёт automaticRejectReasons", () => {
  const r = rep({ status: "REJECTED", seoReasons: ["s1"], qualityGateReasons: ["q1"], indexabilityIssues: ["i1"] });
  const out = selectForExport(r, { readyForPublication: true }, { requirePublicationGate: false });
  assert.equal(out.accepted, false);
  assert.deepEqual(out.reasons, automaticRejectReasons(r));
});

test("selectForExport принимает AUTO_APPROVED без изменения режима gate", () => {
  assert.equal(selectForExport(rep(), null, { requirePublicationGate: false }).accepted, true);
});

test("export-approved-dataset.mjs не дублирует строковое сравнение AUTO_APPROVED", () => {
  const src = readFileSync(new URL("../scripts/export-approved-dataset.mjs", import.meta.url), "utf8");
  assert.doesNotMatch(src, /status\s*!==?\s*"AUTO_APPROVED"/);
  // Решение принимает только selectForExport: прямой вызов isAutomaticallyApproved в экспорте — дубль.
  assert.doesNotMatch(src, /isAutomaticallyApproved\(/);
  assert.match(src, /selectForExport\(/);
});
