import test from "node:test";
import assert from "node:assert/strict";
import { deriveCardStatuses, isValidFaqItem } from "../scripts/card-status.mjs";

const full = { lead: "Сервис для семьи.", verdict: "Подходит для дома.", faq: [{ q: "Цена?", a: "Бесплатно." }, { q: "Возраст?", a: "С 5 лет." }], pros: ["Простой вход"], tradeoffs: ["Ограничено по времени"] };
const gates = { seoDecision: "APPROVE", qgDecision: "APPROVE", indexabilityPassed: true, supportedCount: 3 };

test("content complete only when SEO, quality gate and indexability all pass", () => {
  assert.equal(deriveCardStatuses({ ...gates, editorial: full }).content_quality_status, "complete");
  assert.equal(deriveCardStatuses({ ...gates, seoDecision: "REVISE", editorial: full }).content_quality_status, "partial");
});

test("humanization complete needs pros and tradeoffs, not only lead/verdict/faq", () => {
  assert.equal(deriveCardStatuses({ ...gates, editorial: full }).humanization_status, "complete");
  const noTrade = { ...full, tradeoffs: [] };
  assert.equal(deriveCardStatuses({ ...gates, editorial: noTrade }).humanization_status, "partial");
});

test("editorial file without required fields is not complete", () => {
  assert.equal(deriveCardStatuses({ ...gates, editorial: { lead: "x" } }).editorial_quality_status, "partial");
  assert.equal(deriveCardStatuses({ ...gates, editorial: null }).editorial_quality_status, "missing");
  assert.equal(deriveCardStatuses({ ...gates, editorial: null }).humanization_status, "missing");
});

test("workflow evidence maps research status, never promotes insufficient or failed", () => {
  const wf = (status) => deriveCardStatuses({ ...gates, editorial: full, workflowEvidence: { status } }).workflow_evidence_status;
  assert.equal(wf("complete"), "complete");
  assert.equal(wf("partial"), "partial");
  assert.equal(wf("insufficient"), "missing");
  assert.equal(wf("failed"), "missing");
  assert.equal(wf("not_evaluated"), "missing");
  assert.equal(deriveCardStatuses({ ...gates, editorial: full }).workflow_evidence_status, "missing");
});

test("missing workflow evidence does not lower humanization", () => {
  const s = deriveCardStatuses({ ...gates, editorial: full, workflowEvidence: { status: "insufficient" } });
  assert.equal(s.humanization_status, "complete");
});

test("two empty FAQ objects are not valid FAQ: editorial is not complete", () => {
  const e = { lead: "Сервис для семьи.", verdict: "Подходит.", faq: [{}, {}], pros: ["a"], tradeoffs: ["b"] };
  const s = deriveCardStatuses({ ...gates, editorial: e });
  assert.equal(s.editorial_quality_status, "partial");
  assert.equal(s.humanization_status, "partial");
});

test("FAQ item needs non-empty question and answer (q/a or question/answer)", () => {
  assert.equal(isValidFaqItem({ q: "Цена?", a: "Бесплатно." }), true);
  assert.equal(isValidFaqItem({ question: "Цена?", answer: "Бесплатно." }), true);
  assert.equal(isValidFaqItem({ q: "Цена?", a: "   " }), false);
  assert.equal(isValidFaqItem({ q: "", a: "x" }), false);
  assert.equal(isValidFaqItem("строка"), false);
  assert.equal(isValidFaqItem(null), false);
});
