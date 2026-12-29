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
// editorial.json. Если после очистки осталось < 2 корректных FAQ, это
// НЕ карантин: editorial-checks.mjs добавляет warning
// insufficient_faq_for_indexability (не блокирует публикацию; влияет
// только на indexability). Поведение фильтра здесь не меняется.

function isQuestion(q) {
  return q.endsWith("?") || q.endsWith("？");
}

/**
 * Прочистка списка FAQ.
 * Поддерживает три входных формата editorial.faq:
 * 1. Массив объектов {q, a};
 * 2. Массив объектов {question, answer};
 * 3. Плоский массив строк [q1, a1, q2, a2, ...] — пары
 *    нормализуются к {q, a}.
 * @param {unknown} faq — исходный editorial.faq (может быть не массивом).
 * @returns {{ faq: Array<{q: string, a: string}>, removed: Array<{index: number, reason: string}> }}
 */
export function sanitizeFaqList(faq) {
  const out = [];
  const removed = [];
  if (!Array.isArray(faq)) {
    return { faq: out, removed };
  }
  // Определяем формат входных данных.
  const isObjectStyle = Array.isArray(faq)
    && faq.length > 0
    && faq.every((entry) => entry && typeof entry === "object" && !Array.isArray(entry));
  const isFlatStringStyle = Array.isArray(faq)
    && faq.length > 0
    && faq.every((entry) => typeof entry === "string");
  if (isFlatStringStyle) {
    // Формат плоского массива строк [q1, a1, q2, a2, ...].
    for (let i = 0; i + 1 < faq.length; i += 2) {
      const q = String(faq[i] ?? "").trim();
      const a = String(faq[i + 1] ?? "").trim();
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
    if (faq.length % 2 === 1) {
      // Нечётный последний элемент — без пары (ответа) не формирует
      // валидную запись FAQ.
      removed.push({ index: faq.length - 1, reason: "flat_odd_tail" });
    }
    return { faq: out, removed };
  }
  // Форматы {q, a} и {question, answer}.
  for (let i = 0; i < faq.length; i += 1) {
    const entry = faq[i];
    if (!entry || typeof entry !== "object" || Array.isArray(entry)) {
      removed.push({ index: i, reason: "not_object" });
      continue;
    }
    // Формат {question, answer} — нормализуем к {q, a}.
    const q = String(entry.q ?? entry.question ?? "").trim();
    const a = String(entry.a ?? entry.answer ?? "").trim();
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
