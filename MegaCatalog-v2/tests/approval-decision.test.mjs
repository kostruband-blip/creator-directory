import test from "node:test";
import assert from "node:assert/strict";
import { decideApproval } from "../scripts/approval-decision.mjs";

const passing = { seoDecision: "APPROVE", qgDecision: "APPROVE", indexabilityPassed: true };

test("semantic verifier failure blocks auto-approval, status and publishability", () => {
  const r = decideApproval({ ...passing, semanticVerifierFailed: true });
  assert.equal(r.autoApproved, false);
  assert.equal(r.status, "QUARANTINED");
  assert.equal(r.publishable, false);
});

test("without semantic verifier failure the approval decision is unchanged", () => {
  for (const semanticVerifierFailed of [false, undefined]) {
    const r = decideApproval({ ...passing, semanticVerifierFailed });
    assert.equal(r.autoApproved, true);
    assert.equal(r.status, "AUTO_APPROVED");
    assert.equal(r.publishable, true);
  }
});

test("other gates still block approval regardless of semantic verifier", () => {
  assert.equal(decideApproval({ ...passing, seoDecision: "REVISE", semanticVerifierFailed: false }).autoApproved, false);
  assert.equal(decideApproval({ ...passing, qgDecision: "REVISE", semanticVerifierFailed: false }).autoApproved, false);
  assert.equal(decideApproval({ ...passing, indexabilityPassed: false, semanticVerifierFailed: false }).autoApproved, false);
});
