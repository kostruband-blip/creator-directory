// Evidence Recovery Fix #5 (P2): journal удалённых FAQ + счётчики в
// draft-report.json.
//
// run-draft-pipeline.mjs — top-level await, зависит от MC_DATA, не импортируемый
// в тест. Дефект был затенением: внутр. `const faqSanitized = sanitizeFaqList(...)`
// перекрывало внешнюю `let faqSanitized = null`, поэтому в отчёт записывалось
// всегда `null` → журнал потерялся. Регрессия-тест проверяет на источнике:
// assignment во внешнюю переменную (не затенение) и сохранение счётчиков/журнала.

import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(__dirname, "..", "scripts", "run-draft-pipeline.mjs"), "utf8");

test("faqSanitized assigned to outer variable, not shadowed (P2 regression)", () => {
  // Затенение: `const faqSanitized = sanitizeFaqList` — удалено.
  assert.ok(
    !/const\s+faqSanitized\s*=\s*sanitizeFaqList/.test(src),
    "faqSanitized должен assign-иться во внешнюю переменную, не затенять её const"
  );
  // Внешняя переменная присваивается без const.
  assert.match(src, /faqSanitized\s*=\s*sanitizeFaqList/, "assignment во внешнюю faqSanitized");
  assert.match(src, /let\s+faqSanitized\s*=\s*null/, "внешняя let faqSanitized = null");
});

test("report writes faq sanitize journal + original/remaining counts", () => {
  assert.match(
    src,
    /editorial_faq_sanitized:\s*faqSanitized\s*\?\s*faqSanitized\.removed\s*:\s*\[\]/,
    "журнал удалённых FAQ в отчёт"
  );
  assert.match(src, /editorial_faq_original_count/, "исходное количество FAQ в отчёт");
  assert.match(src, /editorial_faq_remaining_count/, "оставшееся количество FAQ в отчёт");
});

test("original/remaining counts computed from sanitize result", () => {
  assert.match(src, /faqOriginalCount\s*=\s*Array\.isArray\(rawFaq\)\s*\?\s*rawFaq\.length\s*:\s*0/);
  assert.match(src, /faqSanitized\s*=\s*sanitizeFaqList\(rawFaq\)/);
  assert.match(src, /faqRemainingCount\s*=\s*faqSanitized\.faq\.length/);
});

test("ed.faq uses sanitized output, not raw", () => {
  assert.match(src, /ed\.faq\s*=\s*faqSanitized\.faq/);
});
