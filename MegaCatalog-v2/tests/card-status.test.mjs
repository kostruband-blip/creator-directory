import test from "node:test";
import assert from "node:assert/strict";
import { deriveCardStatuses } from "../scripts/card-status.mjs";

const ed = { lead: "Сервис для семьи." };

test("complete only when SEO, quality gate and indexability all pass", () => {
  const s = deriveCardStatuses({ seoDecision: "APPROVE", qgDecision: "APPROVE", indexabilityPassed: true,
    supportedCount: 3, editorial: ed, editorialMeta: { humanization_status: "complete" } });
  assert.deepEqual(s, { content_quality_status: "complete", humanization_status: "complete" });
});

test("partial content when a gate revises, humanization kept separate", () => {
  const s = deriveCardStatuses({ seoDecision: "REVISE", qgDecision: "APPROVE", indexabilityPassed: true,
    supportedCount: 3, editorial: ed, editorialMeta: { humanization_status: "complete" } });
  assert.equal(s.content_quality_status, "partial");
  assert.equal(s.humanization_status, "complete");
});

test("missing content without supported claims or lead", () => {
  assert.equal(deriveCardStatuses({ seoDecision: "APPROVE", qgDecision: "APPROVE", indexabilityPassed: true,
    supportedCount: 0, editorial: ed, editorialMeta: {} }).content_quality_status, "missing");
  assert.equal(deriveCardStatuses({ seoDecision: "APPROVE", qgDecision: "APPROVE", indexabilityPassed: true,
    supportedCount: 2, editorial: null, editorialMeta: null }).humanization_status, "missing");
});

test("editorial without humanization marker is partial, not complete", () => {
  const s = deriveCardStatuses({ seoDecision: "APPROVE", qgDecision: "APPROVE", indexabilityPassed: true,
    supportedCount: 2, editorial: ed, editorialMeta: {} });
  assert.equal(s.humanization_status, "partial");
});
