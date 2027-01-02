import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { checkEditorialFields, MIN_EDITORIAL_TEXT_LENGTH } from "../scripts/editorial-checks.mjs";
import { sanitizeFaqList } from "../scripts/faq-sanitize.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const LONG = "Игра помогает ребёнку тренировать счёт и логику без экрана, а родитель видит прогресс в простой таблице. ".repeat(3);
const claims = [{ statement: "Игра рассчитана на детей от 3 лет." }];
const ctx = { supportedClaims: claims, sourcesCount: 2 };
const goodEd = () => ({
  lead: LONG,
  verdict: "Подойдёт семьям с детьми от трёх лет.",
  pros: ["Работает офлайн"],
  tradeoffs: ["Нужны карточки"],
  faq: [{ q: "Для кого игра?", a: "Для детей от 3 лет." }, { q: "Нужен ли интернет?", a: "Нет." }],
});

test("clean editorial: no blocking, no warnings", () => {
  const r = checkEditorialFields(goodEd(), ctx);
  assert.deepEqual(r.blocking, []);
  assert.deepEqual(r.warnings, []);
});

test("short text is a warning, not a blocker", () => {
  const ed = { ...goodEd(), lead: "Коротко.", verdict: "Ок.", tradeoffs: [], pros: [] };
  const r = checkEditorialFields(ed, ctx);
  assert.deepEqual(r.blocking, []);
  assert.ok(r.warnings.includes("editorial_too_short"));
  assert.ok(MIN_EDITORIAL_TEXT_LENGTH === 220);
});

test("marketing slop is a warning, not a blocker", () => {
  const ed = goodEd();
  ed.lead = LONG + " Это инновационный и революционный подход.";
  const r = checkEditorialFields(ed, ctx);
  assert.deepEqual(r.blocking, []);
  assert.ok(r.warnings.some((w) => w.startsWith("marketing_slop:") && w.includes("инновационн")));
});

test("fewer than two FAQ is a warning, not a blocker", () => {
  const ed = { ...goodEd(), faq: [{ q: "Для кого?", a: "Для детей." }] };
  const r = checkEditorialFields(ed, ctx);
  assert.deepEqual(r.blocking, []);
  assert.ok(r.warnings.includes("insufficient_faq_for_indexability"));
});

test("ungrounded number is still blocking", () => {
  const ed = goodEd();
  ed.verdict = "Подойдёт за 990 рублей в месяц.";
  const r = checkEditorialFields(ed, ctx);
  assert.equal(r.blocking.length, 1);
  assert.match(r.blocking[0], /^ungrounded_numbers:.*990/);
});

test("numbers grounded in claims or source count are allowed", () => {
  const ed = goodEd();
  ed.verdict = "Подойдёт детям от 3 лет, данные из 2 источников.";
  const r = checkEditorialFields(ed, ctx);
  assert.deepEqual(r.blocking, []);
});

test("all format issues together: only numbers block", () => {
  const ed = { lead: "Коротко, инновационно.", verdict: "Подойдёт за 555.", pros: [], tradeoffs: [], faq: [{ q: "Нет вопроса", a: "да" }] };
  const r = checkEditorialFields(ed, ctx);
  assert.deepEqual(r.blocking, ["ungrounded_numbers:555"]);
  assert.ok(r.warnings.includes("editorial_too_short"));
  assert.ok(r.warnings.some((w) => w.startsWith("marketing_slop:")));
  assert.ok(r.warnings.includes("insufficient_faq_for_indexability"));
  // Вопрос без «?» проверяет санитизация FAQ (faq-sanitize.mjs), а не editorial-checks.
  assert.equal(r.warnings.some((w) => w.startsWith("faq_not_question") || w.startsWith("empty_faq_q")), false);
});

test("FAQ structure is enforced by sanitizeFaqList before checks; no faq_* warnings on the pipeline path", () => {
  const raw = [{ q: "Нет вопроса", a: "да" }, { q: "Сколько стоит?", a: "Есть бесплатный старт." }, { q: "", a: "пусто" }];
  const { faq, removed } = sanitizeFaqList(raw);
  assert.deepEqual(faq, [{ q: "Сколько стоит?", a: "Есть бесплатный старт." }]);
  assert.deepEqual(removed.map((r) => r.reason).sort(), ["empty_q", "q_not_question"]);
  const ed = { ...goodEd(), faq };
  const r = checkEditorialFields(ed, ctx);
  assert.equal(r.warnings.some((w) => w.startsWith("faq_not_question") || w.startsWith("empty_faq_q")), false);
  assert.deepEqual(r.blocking, []);
});

test("template phrase is a warning", () => {
  const ed = goodEd();
  ed.lead = LONG + " Продукт представляет собой игру.";
  const r = checkEditorialFields(ed, ctx);
  assert.deepEqual(r.blocking, []);
  assert.ok(r.warnings.includes("template_phrase:представляет собой"));
});

test("run-draft-pipeline no longer has the dead deterministic path and uses the shared checks", () => {
  const src = fs.readFileSync(path.join(here, "..", "scripts", "run-draft-pipeline.mjs"), "utf8");
  assert.equal(src.includes("buildEditorialAndCheck"), false);
  assert.equal(src.includes("const SLOP_WORDS"), false);
  assert.match(src, /checkEditorialFields\(ed, \{ supportedClaims, sourcesCount: sources\.length \}\)/);
  assert.match(src, /indexabilityPassed: checks\.blocking\.length === 0/);
});
