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

// Дефект 3 (audit 2026-12-27-kids-6-check-05): три формата входных
// данных editorial.faq. Кейс Khan Academy Kids: плоский массив из
// 6 строк [q1, a1, q2, a2, q3, a3] должен нормализоваться в 3 пары.

test("normalizes {question, answer} format to {q, a}", () => {
  const faq = [
    { question: "Как работает пробный период?", answer: "Первый месяц бесплатен." },
    { question: "Какие есть тарифы?", answer: "Есть бесплатный и платный." },
  ];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 2);
  assert.deepEqual(out.faq[0], {
    q: "Как работает пробный период?",
    a: "Первый месяц бесплатен.",
  });
  assert.deepEqual(out.removed, []);
});

test("normalizes flat string array [q1, a1, q2, a2, ...] into pairs", () => {
  // Khan Academy Kids: 6 строк → 3 пары.
  const faq = [
    "Какие условия доступа?", "Бесплатно для школей.",
    "Какие ограничения?", "Требуется учётная запись.",
    "Как подключить класс?", "Через админ-панель.",
  ];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 3);
  assert.deepEqual(out.faq[0], { q: "Какие условия доступа?", a: "Бесплатно для школей." });
  assert.deepEqual(out.faq[1], { q: "Какие ограничения?", a: "Требуется учётная запись." });
  assert.deepEqual(out.faq[2], { q: "Как подключить класс?", a: "Через админ-панель." });
  assert.deepEqual(out.removed, []);
});

test("flat string array with non-question pair entry is removed", () => {
  const faq = [
    "Не вопрос, утверждение", "ответ",
    "Хороший вопрос?", "Хороший ответ.",
  ];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 1);
  assert.equal(out.faq[0].q, "Хороший вопрос?");
  assert.equal(out.removed.length, 1);
  assert.equal(out.removed[0].reason, "q_not_question");
});

test("flat string array with odd tail is flagged", () => {
  const faq = [
    "Вопрос первый?", "Ответ первый.",
    "Вопрос второй?",
  ];
  const out = sanitizeFaqList(faq);
  assert.equal(out.faq.length, 1);
  assert.equal(out.removed.length, 1);
  assert.equal(out.removed[0].reason, "flat_odd_tail");
});

// Дефект 3 (audit 2026-12-27-kids-6-check-05): в run-draft-pipeline.mjs
// не должно быть затенения faqSanitized (const внутри блока) — иначе
// editorial_faq_sanitized в отчёте всегда [] (кейс Khan Academy Kids).
test("run-draft-pipeline.mjs has no shadowed faqSanitized declaration", async () => {
  const fs = await import("node:fs");
  const path = await import("node:path");
  const src = fs.readFileSync(
    path.join(process.cwd(), "scripts", "run-draft-pipeline.mjs"),
    "utf8",
  );
  const codeOnly = src
    .split("\n")
    .map((line) => line.replace(/\/\/.*$/, ""))
    .join("\n");
  assert.ok(
    !/const\s+faqSanitized\b/.test(codeOnly),
    "faqSanitized must be assigned to the outer let, not shadowed by const",
  );
  // Внешняя переменная declared once as let (без учёта комментариев).
  assert.equal(codeOnly.match(/\blet\s+faqSanitized\b/g).length, 1);
});
