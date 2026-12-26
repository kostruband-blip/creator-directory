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
const ALL_PLANS_PAT = /все\s+тарифы|каждый\s+тариф|все\s+планы|all\s+plans|every\s+plan|all\s+tiers/i;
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
    // 2. фактическое утверждение без подключенного claim — необоснованное.
    //    Если link есть, но ни один claim не прошёл проверки — утверждение
    //    недостаточно обосновано (insufficient, не пропуск).
    if (FACTUAL_PAT.test(a.text) && linked.length === 0) {
      issues.push(`ungrounded_assertion:${a.assertion_id}`);
    } else if (FACTUAL_PAT.test(a.text) && linked.length > 0 && badClaimIds.length === linked.length) {
      issues.push(`unsupported_assertion:${a.assertion_id}`);
    }
    // 3. усиление факта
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
