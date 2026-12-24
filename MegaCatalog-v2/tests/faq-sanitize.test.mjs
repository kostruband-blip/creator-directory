// Evidence Recovery — Fix #5: санитизация editorial.faq.
//
// pbs-kids-games six-cards-03: editorial.faq состоял из двух голых строк →
// soft-lint ругался empty_faq_q, но структура шла дальше. Фикс: фильтр
// некорректных элементов сразу после чтения editorial.json, до lint /
// indexability. После очистки < 2 корректных FAQ → карантин.
// editorial.json на диске НЕ перезаписывается — sanitize работает только
// с разобранным объектом в памяти и возвращает новую структуру.

import { test } from "node:test";
import assert from "node:assert/strict";
import { sanitizeFaqList } from "../scripts/faq-sanitize.mjs";

test("keeps valid faq entries", () => {
  const faq = [
    { q: "Какие условия доступа и оплаты?", a: "Тариф 1 990 ₽/мес." },
    { q: "Какие ограничения и нюансы?", a: "Без интернета не работает." },
  ];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 2);
  assert.deepEqual(out.removed, []);
  assert.equal(out.faq[0].q, "Какие условия доступа и оплаты?");
});

test("removes non-object and malformed entries", () => {
  // six-cards-03 pbs-kids-games: голые строки
  const faq = ["Какая-то строка", "Еще одна строка", { q: "Хороший вопрос?", a: "Хороший ответ." }];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 1);
  assert.equal(out.faq[0].q, "Хороший вопрос?");
  assert.equal(out.removed.length, 2);
  assert.equal(out.removed[0].reason, "not_object");
  assert.equal(out.removed[1].reason, "not_object");
});

test("removes entries with empty q or a", () => {
  const faq = [
    { q: "", a: "ответ" },
    { q: "вопрос?", a: "" },
    { q: "   ", a: "ответ" },
    { q: "хорош?", a: "хорош" },
  ];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 1);
  const reasons = out.removed.map((r) => r.reason);
  assert.ok(reasons.includes("empty_q"));
  assert.ok(reasons.includes("empty_a"));
});

test("removes non-question q", () => {
  const faq = [
    { q: "Это не вопрос, просто утверждение", a: "ответ" },
    { q: "Какой вопрос？", a: "ответ" },
  ];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 1);
  assert.equal(out.faq[0].q, "Какой вопрос？");
  assert.equal(out.removed[0].reason, "q_not_question");
});

test("does not mutate input array", () => {
  const faq = [{ q: "Плохой", a: "x" }, { q: "Хороший?", a: "y" }];
  const original = JSON.parse(JSON.stringify(faq));
  sanitizeFaqList(faq);
  assert.deepEqual(faq, original);
});

test("handles empty, missing and non-array input", () => {
  assert.deepEqual(sanitizeFaqList([]), { faq: [], removed: [] });
  assert.deepEqual(sanitizeFaqList(undefined), { faq: [], removed: [] });
  assert.deepEqual(sanitizeFaqList(null), { faq: [], removed: [] });
  assert.deepEqual(sanitizeFaqList("not array"), { faq: [], removed: [] });
});

test("two bare strings leave zero valid faq — quarantine condition", () => {
  // Карантин вызван на уровне конвейера: после очистки < 2 корректных FAQ
  const out = sanitizeFaqList(["строка один", "строка два"]);
  assert.equal(out.faq.length, 0);
  assert.ok(out.faq.length < 2);
});

// Evidence Recovery Fix #5 (P1): строгая типизация — String()-коэрсия даёт
// ложный PASS ("[object Object]"), поэтому только настоящие строки принимаются.
test("removes non-string q/a instead of coercing them (P1 regression)", () => {
  // Объект q → String() → "[object Object]" — раньше пропускался как FAQ.
  const faq = [
    { q: { q: "nested" }, a: "ответ" },
    { q: "хороший вопрос?", a: { a: "nested" } },
    { q: 12345, a: "ответ" },
    { q: "хороший вопрос?", a: 999 },
  ];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 0);
  const reasons = out.removed.map((r) => r.reason);
  assert.equal(reasons.filter((r) => r === "not_string_q").length, 2);
  assert.equal(reasons.filter((r) => r === "not_string_a").length, 2);
  for (const entry of out.faq) {
    assert.equal(typeof entry.q, "string");
    assert.equal(typeof entry.a, "string");
  }
});

test("array q/a are removed, not coerced to string", () => {
  const faq = [
    { q: ["первый", "второй"], a: "ответ" },
    { q: "хороший вопрос?", a: ["ответ один", "ответ два"] },
  ];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 0);
  assert.equal(out.removed.length, 2);
  assert.ok(out.removed.every((r) => r.reason === "not_string_q" || r.reason === "not_string_a"));
});

test("null and boolean q/a are removed, not coerced", () => {
  const faq = [
    { q: null, a: "ответ" },
    { q: "хороший вопрос?", a: null },
    { q: true, a: "ответ" },
    { q: "хороший вопрос?", a: false },
  ];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 0);
  assert.equal(out.removed.length, 4);
});

test("valid entry after non-string entries survives", () => {
  const faq = [
    { q: { bad: 1 }, a: "ответ" },
    { q: "Хороший вопрос?", a: "Хороший ответ." },
  ];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 1);
  assert.equal(out.faq[0].q, "Хороший вопрос?");
  assert.equal(out.removed[0].reason, "not_string_q");
});

test("whitespace-only string q is removed (not string coerced)", () => {
  const faq = [{ q: "   ", a: "ответ" }];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 0);
  assert.equal(out.removed[0].reason, "empty_q");
});
