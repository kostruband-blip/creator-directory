// Evidence Recovery — Fix #5: санитизация editorial.faq.
//
// Фильтр некорректных элементов FAQ до lint / indexability:
// - оставляем только объекты с непустыми строковыми q/a;
// - q должен быть вопросом (заканчиваться на ? или ？);
// - не генерируем отсутствующие вопросы автоматически (фильтр, не достройка);
// - не перезаписываем editorial.json — работаем только с разобранным
//   объектом в памяти и возвращаем новую структуру.
//
// Конвейер (run-draft-pipeline.mjs) вызывает это сразу после чтения
// editorial.json. Если после очистки осталось < 2 корректных FAQ —
// карантин (insufficient_faq_for_indexability).

function isQuestion(q) {
  return q.endsWith("?") || q.endsWith("？");
}

/**
 * Прочистка списка FAQ.
 * @param {unknown} faq — исходный editorial.faq (может быть не массивом).
 * @returns {{ faq: Array<{q: string, a: string}>, removed: Array<{index: number, reason: string}> }}
 */
export function sanitizeFaqList(faq) {
  const out = [];
  const removed = [];
  if (!Array.isArray(faq)) {
    return { faq: out, removed };
  }
  for (let i = 0; i < faq.length; i += 1) {
    const entry = faq[i];
    if (!entry || typeof entry !== "object" || Array.isArray(entry)) {
      removed.push({ index: i, reason: "not_object" });
      continue;
    }
    const q = String(entry.q ?? "").trim();
    const a = String(entry.a ?? "").trim();
    if (!q) {
      removed.push({ index: i, reason: "empty_q" });
      continue;
    }
    if (!a) {
      removed.push({ index: i, reason: "empty_a" });
      continue;
    }
    if (!isQuestion(q)) {
      removed.push({ index: i, reason: "q_not_question" });
      continue;
    }
    out.push({ q, a });
  }
  return { faq: out, removed };
}
