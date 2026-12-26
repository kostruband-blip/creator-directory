// Блок D (ТЗ §6.6 + доработка PR #162): ограничения editorial.
// Проверка идёт на уровне отдельных редакционных утверждений:
// 1. текст разбивается на assertions;
// 2. каждое утверждение связывается с claims (токенное покрытие);
// 3. проверяется, что все используемые claims прошли необходимые проверки;
// 4. проверяется, что редакционный текст не усиливает исходный факт;
// 5. проверяется, что текст не противоречит диагностике конфликтов.

export const SLOP_WORDS = ["инновационн", "революционн", "лучший на рынке", "идеальное решение", "уникальная платформа"];

// Утверждение о бесплатности продукта (не пробный период).
const FREE_ASSERTION_PAT = /(^|[^a-z])free(?!\s*(?:trial|пробн|test))(?:\s*of\s*charge)?\b|бесплатно(?!\s*(?:пробн|trial))|бесплатный(?!\s*(?:пробн|trial))|бесплатная(?!\s*(?:пробн|trial))/i;
const TRIAL_PAT = /trial|пробный|пробный период|test/i;

// Признаки фактического утверждения (требует подключенного claim).
const FACTUAL_PAT = /(free|бесплатн|цена|price|pricing|tariff|тариф|подписк|возраст|age|\d+\s*(?:лет|years)|функци|feature|поддержк|ограничен|limit)/i;

// Преувеличения (запрещённые обобщения).
const ALL_PLANS_PAT = /все\s+(?:\w+\s+)*(?:тарифы|планы)|каждый\s+(?:\w+\s+)*тариф|all\s+(?:\w+\s+)*plans|every\s+(?:\w+\s+)*plan|all\s+(?:\w+\s+)*tiers/i;
const EVERYWHERE_PAT = /везде|everywhere|на\s+всех\s+платформ|all\s+platforms|на\s+любой\s+платформ/i;
const AGE_HARD_PAT = /только\s+для\s+возраста|строгое\s+возраст|возрастное\s+ограничение|strict\s+age|age\s+restriction|hard\s+age|strictly\s+(?:for|ages)/i;
const AGE_RECOMMEND_PAT = /рекомендован|подходит|recommend|designed\s+for|targeted|предназначен/i;

const _STOP_TOKENS = new Set([
  "что", "это", "такой", "такая", "такое", "таки", "какой", "какая",
  "как", "из", "для", "не", "но", "и", "с", "по", "в", "на", "есть",
  "этом", "этот", "эта", "этого", "этой", "или", "так", "также", "при",
]);

function significantTokens(text) {
  const toks = (String(text || "").toLowerCase().match(/[a-z0-9а-яё]{4,}/g) || []);
  return new Set(toks.filter((t) => !_STOP_TOKENS.has(t)));
}

/** Токенное покрытие: доля значимых токенов claim'а, присутствующих в тексте. */
export function tokenCoverage(claimStatement, text) {
  const claimToks = significantTokens(claimStatement);
  if (claimToks.size === 0) return 0;
  const textToks = significantTokens(text);
  let covered = 0;
  for (const t of claimToks) if (textToks.has(t)) covered += 1;
  return covered / claimToks.size;
}

/** Разбить редакционный текст на отдельные утверждения (по предложениям). */
export function splitAssertions(text) {
  const parts = String(text || "")
    .split(/(?<=[.!?])\s+|\n+/)
    .map((s) => s.trim())
    .filter(Boolean);
  return parts.map((s, i) => ({ assertion_id: `editorial_${i + 1}`, text: s }));
}

/**
 * Разбить составное утверждение на атомарные факты: цена / платформа /
 * возраст / доступность и т.п. Подтверждение одного факта не может
 * автоматически подтверждать остальные (ТЗ D: атомарные утверждения).
 */
export function splitAtomicAssertions(assertionText) {
  const text = String(assertionText || "").trim();
  if (!text) return [];
  // Разделитель по союзам: «и», «а также», «кроме того», «, and», «, и»
  const parts = text.split(/(?:,|;|\band\b|\ba\s+also\b|\balso\b|,\s*и\s+|\s+и\s+)/i)
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
  // Если разбивка не дала больше одного факта — оставляем как есть
  return parts.map((s, i) => ({
    assertion_id: `atomic_${i + 1}`,
    text: s,
  }));
}

/**
 * Связать утверждение с claims по токенному покрытию.
 * Возвращает только те links, у которых есть конкретный claim.id —
 * без идентификатора связь с claim невозможна (ТЗ D: связь по ID).
 */
export function linkClaims(assertionText, claims) {
  const linked = [];
  for (const c of claims || []) {
    if (!c || !c.id || !c.statement) continue;
    const cov = tokenCoverage(c.statement, assertionText);
    if (cov >= 0.3) linked.push({ claim: c, coverage: cov });
  }
  return linked;
}

/**
 * Детерминированная проверка, что claim действительно подтверждает
 * утверждение: предмет, числовое значение, валюта/период/тариф,
 * платформа/регион, обобщения. Токенное совпадение само по себе не
 * является доказательством (ТЗ D: частичное совпадение не означает
 * поддержку).
 *
 * Возвращает { status: "supported" | "insufficient" | "contradicted",
 * reasons: [] }.
 */
export function validateAssertionClaimLink(assertionText, claim) {
  const reasons = [];
  const aText = String(assertionText || "").toLowerCase();
  const cText = String((claim && claim.statement) || "").toLowerCase();

  // 1. Обобщения в утверждении: claim должен поддерживать их полноту
  if (ALL_PLANS_PAT.test(aText) && !ALL_PLANS_PAT.test(cText)) {
    reasons.push("assertion_generalizes_all_plans");
  }
  if (EVERYWHERE_PAT.test(aText) && !EVERYWHERE_PAT.test(cText)) {
    reasons.push("assertion_generalizes_everywhere");
  }
  // 2. Жёсткое возрастное ограничение из рекомендации
  if (AGE_HARD_PAT.test(aText) && !AGE_HARD_PAT.test(cText)) {
    reasons.push("assertion_hardens_age_recommendation");
  }
  // 3. Ценовые значения: каждое число в утверждении должно присутствовать
  //    в claim, и наоборот для ценовых утверждений
  const aNums = new Set((aText.match(/\d+(?:[.,]\d+)?/g) || []));
  const cNums = new Set((cText.match(/\d+(?:[.,]\d+)?/g) || []));
  if (FACTUAL_PAT.test(aText) && /price|прицена|тариф|price|cost/i.test(aText)
      && aNums.size > 0) {
    const missing = [...aNums].filter((n) => !cNums.has(n));
    if (missing.length > 0) {
      reasons.push("assertion_value_not_in_claim:" + missing.join(","));
    }
  }
  // 4. Платформы: утверждение не должно распространять claim на другие
  //    платформы
  const PLATFORM_RE = /ios|android|web|windows|macos|linux/gi;
  const aPlats = new Set((aText.match(PLATFORM_RE) || []).map((x) => x.toLowerCase()));
  const cPlats = new Set((cText.match(PLATFORM_RE) || []).map((x) => x.toLowerCase()));
  if (aPlats.size > 0 && EVERYWHERE_PAT.test(aText) && cPlats.size < 2) {
    reasons.push("assertion_platform_generalization");
  }
  if (aPlats.size > 0 && cPlats.size > 0) {
    for (const p of aPlats) {
      if (!cPlats.has(p)) reasons.push("assertion_platform_not_in_claim:" + p);
    }
  }
  // 5. Возрастные диапазоны: утверждение не должен распространять claim
  const aAges = aText.match(/(?:от|ages?\s*)\s*(\d+(?:\s*[-–]\s*\d+)?)\s*(?:лет|years)?/gi) || [];
  const cAges = cText.match(/(?:от|ages?\s*)\s*(\d+(?:\s*[-–]\s*\d+)?)\s*(?:лет|years)?/gi) || [];
  if (aAges.length > 0 && cAges.length === 0) {
    reasons.push("assertion_age_not_in_claim");
  }
  // 6. Бесплатность: утверждение free требует free в claim (не trial)
  if (FREE_ASSERTION_PAT.test(aText) && !FREE_ASSERTION_PAT.test(cText)) {
    reasons.push("assertion_free_not_in_claim");
  }
  if (reasons.length > 0) {
    return { status: "insufficient", reasons };
  }
  return { status: "supported", reasons: [] };
}

/**
 * Допустимые статусы: строгий allowlist положительных значений.
 * Unknown/отсутствующий статус НЕ пропускает проверку (ТЗ D: отсутствие
 * статуса — недостаток доказательств).
 */
const _USABLE_CLAIM_STATUSES = new Set([
  "passed", "verified", "supported", "confirmed", "accepted",
]);

/**
 * Принимать quote_validation / semantic_verification: строго "passed".
 * semantic_verification может приходить как строка (Python
 * semantic_verifier: entailed/contradicted/insufficient/not_checked) или
 * как объект с полем status — форматы согласованы явно.
 */
function _validationPassed(value) {
  if (value == null || value === "") return false; // отсутствие — недостаток
  if (typeof value === "string") {
    return value.toLowerCase() === "passed" || value.toLowerCase() === "entailed";
  }
  const status = String((value && value.status) || "").toLowerCase();
  if (!status) return false; // отсутствие status в объекте — недостаток
  return status === "passed" || status === "entailed";
}

/**
 * Статус claim приемлем для использования как подтверждение published
 * assertion: строго допустимый статус, прошедшие проверки, без конфликтов.
 * Unknown/отсутствующий статус или проверка — недостаток доказательств.
 */
export function claimStatusUsable(claim) {
  if (!claim || !claim.id) return false;
  const status = String(claim.status || "").toLowerCase();
  if (!_USABLE_CLAIM_STATUSES.has(status)) {
    // Unknown/отсутствующий статус — недостаток доказательств
    return false;
  }
  if (!_validationPassed(claim.quote_validation)) return false;
  if (!_validationPassed(claim.semantic_verification)) return false;
  if ((claim.conflictingClaimIds || []).length > 0) return false;
  return true;
}

/** Проверка усиления факта: узкое подтверждённое утверждение не должно
 *  превращаться в более широкое неподтверждённое. */
function checkStrengthening(assertionText, linkedClaims) {
  const issues = [];
  const claims = linkedClaims.map((l) => l.claim);
  const pricingClaims = claims.filter((c) => c.category === "pricing");
  const platformMentions = new Set();
  for (const c of claims) {
    for (const m of (c.statement || "").match(/ios|android|web|windows|macos|linux/gi) || []) {
      platformMentions.add(m.toLowerCase());
    }
  }
  if (ALL_PLANS_PAT.test(assertionText) && pricingClaims.length <= 1) {
    issues.push("all_plans_generalization");
  }
  if (EVERYWHERE_PAT.test(assertionText) && platformMentions.size <= 1) {
    issues.push("everywhere_generalization");
  }
  if (AGE_HARD_PAT.test(assertionText)) {
    const ageClaims = claims.filter((c) => c.category === "audience");
    const recommending = ageClaims.some((c) => AGE_RECOMMEND_PAT.test(c.statement || ""));
    if (recommending) {
      issues.push("age_recommendation_hardening");
    }
  }
  return issues;
}

/**
 * Проверка редакционных утверждений.
 *
 * @param {string} text — текст editorial
 * @param {Array} allClaims — все claims (включая conflicted, для диагностики)
 * @param {Array} supportedClaims — подтверждённые claims (для corroboration)
 */
export function checkEditorialLimits(text, allClaims = [], supportedClaims = []) {
  const issues = [];
  const assertions = splitAssertions(text);

  for (const a of assertions) {
    const linked = linkClaims(a.text, allClaims);
    // 1. связь с claims и проверка их статуса/проверок/конфликтов
    const badClaimIds = [];
    for (const l of linked) {
      const c = l.claim;
      if ((c.conflictingClaimIds || []).length > 0) {
        issues.push(`conflict_claim_in_editorial:${c.id}`);
      }
      if (!claimStatusUsable(c)) {
        // Недостаток доказательств: неизвестный/отсутствующий статус или
        // непройденная проверка — claim нельзя использовать как подтверждение
        issues.push(`insufficient_claim_in_editorial:${c.id}`);
        badClaimIds.push(c.id);
      }
    }
    // 2. Проверка, что связанные claims действительно подтверждают
    //    утверждение: token-link — предварительный поиск, смысловое
    //    соответствие проверяется отдельно (validateAssertionClaimLink).
    //    Атомарные утверждения: подтверждение одного факта не
    //    автоматически подтверждает другие.
    const supportedLinks = [];
    for (const l of linked) {
      // Подтверждение requires и статус claim (allowlist) и смысловое
      // соответствие: без одного из двух — недостаток доказательств.
      if (!claimStatusUsable(l.claim)) {
        continue;
      }
      const v = validateAssertionClaimLink(a.text, l.claim);
      if (v.status === "supported") {
        supportedLinks.push(l);
      } else if (v.status === "contradicted") {
        issues.push(`contradicted_claim_in_editorial:${l.claim.id}`);
      } else {
        issues.push(`unsupported_assertion_link:${l.claim.id}:${v.reasons.join("|")}`);
      }
    }
    // 3. Фактуальное утверждение: если нет ни одного supported link —
    //    недостаточно обосновано (insufficient, не пропуск).
    const factual = FACTUAL_PAT.test(a.text);
    if (factual && linked.length === 0) {
      issues.push(`ungrounded_assertion:${a.assertion_id}`);
    } else if (factual && supportedLinks.length === 0) {
      issues.push(`unsupported_assertion:${a.assertion_id}`);
    }
    // 4. усиление факта (проверка по всем связанным claims: claim
    //    рассматривается как предмет обобщения, независимо от
    //    поддерживающей силы link)
    issues.push(...checkStrengthening(a.text, linked));
  }

  // 4. бесплатность: editorial не должен заявлять продукт как free, если
  //    подтверждён только бесплатный пробный период. Упоминание trial в
  //    другом месте текста editorial не разрешает утверждение о бесплатности
  //    всего продукта (ТЗ D): проверка корректности делается только по
  //    подтверждённым claims, не по слову «trial» в тексте.
  const corroboratedFree = (supportedClaims || []).some(
    (c) => c.category === "pricing"
      && claimStatusUsable(c)
      && FREE_ASSERTION_PAT.test(c.statement || "")
      && !TRIAL_PAT.test(c.statement || "")
  );
  if (FREE_ASSERTION_PAT.test(text || "") && !corroboratedFree) {
    issues.push("free_claim_without_proof");
  }
  return issues;
}
