// Проверки редакционного текста карточки (editorial.json).
//
// Разделение по последствиям:
//   blocking  — блокируют indexability (карантин карточки). Только проверка
//               НЕПОДТВЕРЖДЁННЫХ ЧИСЕЛ: число в тексте должно совпадать с числом
//               из источников/claims (защита от выдумки цен и лимитов).
//   warnings  — форматные и стилистические сигналы: попадают в editorial_warnings
//               отчёта, карточку не блокируют: короткий текст, marketing-слова,
//               мало FAQ, шаблонные фразы, вопросы без «?».
//
// Строгая проверка run_id и целостность claims живут в других модулях
// (editorial-run-guard.mjs, quality gate) и здесь не дублируются.

export const SLOP_WORDS = ["инновационн", "революционн", "лучший на рынке", "идеальное решение", "уникальная платформа"];
export const MIN_EDITORIAL_TEXT_LENGTH = 220;
const SOFT_PHRASES = ["позиция каталога", "представляет собой", "обеспечивает", "предназначен"];

function text(ed) {
  return [
    ed.lead || "",
    ...(ed.pros || []),
    ...(ed.tradeoffs || []),
    ed.verdict || "",
    ...((ed.faq || []).map((f) => `${f?.q ?? ""} ${f?.a ?? ""}`)),
  ].join(" ");
}

/**
 * @param {object} ed — editorial после санитизации FAQ.
 * @param {{ supportedClaims: Array<{statement: string}>, sourcesCount: number }} ctx
 * @returns {{ blocking: string[], warnings: string[] }}
 */
export function checkEditorialFields(ed, { supportedClaims, sourcesCount }) {
  const blocking = [];
  const warnings = [];
  const body = text(ed);
  const lower = body.toLowerCase();

  // --- Блокирующая: неподтверждённые числа ---
  const allowed = new Set([
    String(sourcesCount),
    String(supportedClaims.length),
    ...supportedClaims.flatMap((c) => String(c.statement || "").match(/\d+/g) || []),
  ]);
  const extra = (body.match(/\d+/g) || []).filter((n) => !allowed.has(n));
  if (extra.length > 0) blocking.push(`ungrounded_numbers:${[...new Set(extra)].join(",")}`);

  // --- Предупреждения (не блокируют) ---
  if (body.length < MIN_EDITORIAL_TEXT_LENGTH) warnings.push("editorial_too_short");
  const slop = SLOP_WORDS.filter((w) => lower.includes(w));
  if (slop.length > 0) warnings.push(`marketing_slop:${slop.join(",")}`);
  const faqCount = (ed.faq || []).length;
  if (faqCount < 2) warnings.push("insufficient_faq_for_indexability");
  for (const ph of SOFT_PHRASES) {
    if (lower.includes(ph)) warnings.push(`template_phrase:${ph}`);
  }
  for (const [i, f] of (ed.faq || []).entries()) {
    const q = String((f && f.q) || "").trim();
    if (!q) warnings.push(`empty_faq_q:${i}`);
    else if (!q.endsWith("?") && !q.endsWith("？")) warnings.push(`faq_not_question:${i}`);
  }
  return { blocking, warnings };
}
