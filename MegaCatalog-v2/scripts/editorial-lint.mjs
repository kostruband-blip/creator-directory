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
const FACTUAL_PAT = /(free|бесплатн|цена|price|pricing|tariff|тариф|подписк|возраст|age|\d+\s*(?:лет|years)|функци|feature|поддержк|ограничен|limit|ios|android|windows|macos|linux|платформ)/i;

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
// Категории фактов в тексте: цена, платформа, возраст, доступность, лимит.
const _FACT_CATEGORY_PATS = [
  ["pricing", /(free|бесплатн|цена|price|pricing|tariff|тариф|подписк|cost)/i],
  ["platform", /(ios|android|web|windows|macos|linux|платформ)/i],
  ["audience", /(возраст|age|лет|years|детей|kids|children|дошкольн)/i],
  ["limit", /(ограничен|limit|в\s+день|per\s+day|в\s+месяц|per\s+month)/i],
];

function _factCategories(text) {
  const cats = new Set();
  for (const [cat, pat] of _FACT_CATEGORY_PATS) {
    if (pat.test(String(text || ""))) cats.add(cat);
  }
  return cats;
}

/**
 * Разбить составное утверждение на атомарные факты. Разделитель —
 * союзы «и»/«and»/«;» между **разными** категориями фактов:
 * «бесплатный и работает на Android» — два факта. Факт одной категории
 * («поддерживает Android и iOS») остаётся одним атомом: платформы
 * проверяются отдельно внутри validateAssertionClaimLink.
 */
export function splitAtomicAssertions(assertionText) {
  const text = String(assertionText || "").trim();
  if (!text) return [];
  const parts = text.split(/(?:,|;|\band\b|\ba\s+also\b|\balso\b|,\s*и\s+|\s+и\s+)/i)
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
  // Объединяем части одной категории фактов обратно в один атом
  const atoms = [];
  let current = parts[0];
  let currentCats = _factCategories(current);
  for (let i = 1; i < parts.length; i++) {
    const nextCats = _factCategories(parts[i]);
    const overlap = [...currentCats].some((c) => nextCats.has(c));
    if (!overlap) {
      atoms.push({ assertion_id: `atomic_${atoms.length + 1}`, text: current });
      current = parts[i];
      currentCats = nextCats;
    } else {
      current = `${current}, ${parts[i]}`;
      currentCats = new Set([...currentCats, ...nextCats]);
    }
  }
  atoms.push({ assertion_id: `atomic_${atoms.length + 1}`, text: current });
  return atoms;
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
const _CURRENCY_PAT = /\$|€|₽|£|¥|(?:\b| )(usd|eur|rub|gbp|cny|руб|доллар|евро)(?:\b| )/gi;
const _PERIOD_PAT = /(per\s+(?:day|week|month|year)|daily|weekly|monthly|yearly|annually|in\s+a\s+(?:day|week|month|year)|every\s+(?:day|week|month|year)|one-time|одноразово|в\s+день|в\s+неделю|в\s+месяц|в\s+год|каждый\s+день|каждый\s+неделю|каждый\s+месяц|каждый\s+год|день|неделя|неделю|месяц|год|сутки)/gi;
// Признак лимита: число + единица измерения (generations/minutes/actions).
const _LIMIT_PAT = /(limit|ограничен|максимум|maximum|до\s+\d|до\s+скольких|free\s+tier\s+includes)/i;
// Единицы измерения лимита с нормализации синонимов (единый словарь
// с Python research_engine.py): generation/generations — одна единица,
// русские падежные формы (экспорты/экспортов и т.д.) — единые единицы.
const _LIMIT_UNIT_SYNONYMS = [
  ["generation", /(?<![\p{L}])(?:generations?|generation|генерация|генераций|генерации)(?![\p{L}])/iu],
  ["export", /(?<![\p{L}])(?:exports?|export|экспорт|экспорты|экспортов|экспорта|выводы?|вывода|выводов|выводе|вывод)(?![\p{L}])/iu],
  ["action", /(?<![\p{L}])(?:actions?|action|действие|действий|действия|действию|действиях)(?![\p{L}])/iu],
  ["minute", /(?<![\p{L}])(?:minutes?|minute|минута|минут|минуте|минутам|минутах)(?![\p{L}])/iu],
  ["request", /(?<![\p{L}])(?:requests?|request|запрос|запроса|запросов|запросам|запросах)(?![\p{L}])/iu],
  ["result", /(?<![\p{L}])(?:results?|result|результат|результата|результатов|результатом|результатах)(?![\p{L}])/iu],
  ["image", /(?<![\p{L}])(?:images?|image|изображение|изображения|изображений|изображению|изображениях|картинка|картинки|картинок)(?![\p{L}])/iu],
  ["video", /(?<![\p{L}])(?:videos?|video|видео|видеозапись|видеозаписей)(?![\p{L}])/iu],
];

// Нормализация периодов к единым ключам: day/week/month/year/one-time.
// Границы по Unicode: \b ориентирован на ASCII \w и не работает перед
// кириллицей, поэтому используются (?<![\p{L}]) и (?![\p{L}]).
const _PERIOD_SYNONYMS = [
  ["day", /(?<![\p{L}])(?:per\s+day|daily|every\s+day|in\s+a\s+day|день|сутки|в\s+день|каждый\s+день)(?![\p{L}])/iu],
  ["week", /(?<![\p{L}])(?:per\s+week|weekly|every\s+week|in\s+a\s+week|неделя|неделю|в\s+неделю|каждый\s+неделю)(?![\p{L}])/iu],
  ["month", /(?<![\p{L}])(?:per\s+month|monthly|every\s+month|in\s+a\s+month|месяц|месяца|в\s+месяц|каждый\s+месяц)(?![\p{L}])/iu],
  ["year", /(?<![\p{L}])(?:per\s+year|yearly|annually|every\s+year|in\s+a\s+year|год|года|в\s+год|каждый\s+год)(?![\p{L}])/iu],
  ["one-time", /(?<![\p{L}])(?:one-time|одноразово|единоразово)(?![\p{L}])/iu],
];

// Единая функция сравнения нормализованных множеств периодов.
// Возвращает: "match" | "mismatch" | "unknown".
// unknown — один из наборов пуст (неизвестно) — не считается совпадением.
function _comparePeriodSets(aPer, cPer) {
  if (!aPer.size || !cPer.size) return "unknown";
  // Полное совпадение множеств: все известные периоды совпадают
  for (const k of aPer) {
    if (!cPer.has(k)) return "mismatch";
  }
  for (const k of cPer) {
    if (!aPer.has(k)) return "mismatch";
  }
  return "match";
}

export function _currencies(text) {
  return new Set((String(text || "").match(_CURRENCY_PAT) || []).map((x) => x.toLowerCase()));
}
export function _periods(text) {
  const out = new Set();
  for (const [key, pat] of _PERIOD_SYNONYMS) {
    if (pat.test(String(text || ""))) out.add(key);
  }
  return out;
}
export function _limitUnits(text) {
  const out = new Set();
  for (const [key, pat] of _LIMIT_UNIT_SYNONYMS) {
    if (pat.test(String(text || ""))) out.add(key);
  }
  return out;
}
// Синонимы периодов лимита к единым ключам.
// Unicode-aware границы (кириллица): \b не работает перед кириллицей.
const _LIMIT_PERIOD_SYNONYMS = [
  ["day", /(?<![\p{L}])(?:per\s+day|daily|every\s+day|в\s+день|каждый\s+день|сутки|в\s+сутки|каждые\s+сутки)(?![\p{L}])/iu],
  ["week", /(?<![\p{L}])(?:per\s+week|weekly|every\s+week|в\s+неделю|каждый\s+неделю|в\s+неделе|каждые\s+недели)(?![\p{L}])/iu],
  ["month", /(?<![\p{L}])(?:per\s+month|monthly|every\s+month|в\s+месяц|каждый\s+месяц|в\s+месяце|каждые\s+месяцы)(?![\p{L}])/iu],
  ["year", /(?<![\p{L}])(?:per\s+year|yearly|every\s+year|в\s+год|каждый\s+год|в\s+году|каждый\s+год)(?![\p{L}])/iu],
  ["subscription", /(?<![\p{L}])(?:per\s+subscription|for\s+the\s+subscription|за\s+весь\s+срок\s+подписки|на\s+весь\s+срок|subscription\s+(?:term|period)|на\s+срок\s+подписки)(?![\p{L}])/iu],
];

export function _limitPeriods(text) {
  const out = new Set();
  for (const [key, pat] of _LIMIT_PERIOD_SYNONYMS) {
    if (pat.test(String(text || ""))) out.add(key);
  }
  return out;
}
function _hasLimit(text) {
  return _LIMIT_PAT.test(String(text || ""));
}
function _ageRanges(text) {
  const out = [];
  const re = /(?:ages?\s*|от\s*)?(\d+)\s*(?:[-–]|to|—)\s*(\d+)\s*(?:лет|years)?/gi;
  let m;
  while ((m = re.exec(String(text || ""))) !== null) {
    out.push({ lo: parseInt(m[1], 10), hi: parseInt(m[2], 10) });
  }
  return out;
}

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
  // 3. Предмет утверждения: значимые токены утверждения должны
  //    присутствовать в claim (частичное совпадение не значит поддержку)
  const aToks = significantTokens(aText);
  const cToks = significantTokens(cText);
  if (aToks.size > 0) {
    let present = 0;
    for (const t of aToks) if (cToks.has(t)) present += 1;
    if (present / aToks.size < 0.5) {
      reasons.push("assertion_subject_not_in_claim");
    }
  }
  // 4. Категориальная проверка по каждой категории фактов (ТЗ H.1):
  //    pricing — число + валюта + период оплаты; limit — число +
  //    единица + период действия; platform — конкретная платформа;
  //    audience — возраст + тип ограничения. Общая проверка чисел не
  //    заменяет категориальную.
  const aNums = new Set((aText.match(/\d+(?:[.,]\d+)?/g) || []));
  const cNums = new Set((cText.match(/\d+(?:[.,]\d+)?/g) || []));

  // --- pricing: утверждение о цене ---
  if (/price|прицена|тариф|cost|подписк|pricing/i.test(aText)) {
    // 4a. число цены в утверждении должно быть в claim
    if (aNums.size > 0) {
      const missing = [...aNums].filter((n) => !cNums.has(n));
      if (missing.length > 0) {
        reasons.push("assertion_price_value_not_in_claim:" + missing.join(","));
      }
    }
    // 4b. валюта в утверждении должна быть в claim (правило 1)
    //    (проверка ниже в блоке валюты)
    // 4c. период оплаты в утверждении должен быть в claim (правило 2):
    //    единое сравнение нормализованных множеств периодов (day/week/
    //    month/year/one-time + русские эквиваленты).
    const aPer = _periods(aText);
    if (_comparePeriodSets(aPer, _periods(cText)) === "mismatch") {
      reasons.push("assertion_price_period_mismatch:" + [...aPer].join(","));
    }
  }

  // --- limit: утверждение о лимите ---
  if (_hasLimit(aText)) {
    // 4d. число лимита в утверждении должно быть в claim (правило 4)
    if (aNums.size > 0) {
      const missing = [...aNums].filter((n) => !cNums.has(n));
      if (missing.length > 0) {
        reasons.push("assertion_limit_value_not_in_claim:" + missing.join(","));
      }
    }
    // 4e. единица лимита в утверждении должна быть в claim (правило 5)
    const aUnits = _limitUnits(aText);
    if (aUnits.size > 0) {
      const cUnits = _limitUnits(cText);
      for (const u of aUnits) {
        if (!cUnits.has(u)) {
          reasons.push("assertion_limit_unit_not_in_claim:" + u);
        }
      }
    }
    // 4f. период лимита в утверждении должен быть в claim (правило 6):
    //    единое сравнение нормализованных множеств периодов. Если
    //    период указан в утверждении, но отсутствует в claim —
    //    insufficient, не supported.
    const aLPer = _limitPeriods(aText);
    if (aLPer.size > 0) {
      const cLPer = _limitPeriods(cText);
      if (cLPer.size === 0) {
        reasons.push("assertion_limit_period_not_in_claim");
      } else if (_comparePeriodSets(aLPer, cLPer) === "mismatch") {
        reasons.push("assertion_limit_period_mismatch:" + [...aLPer].join(","));
      }
    }
  }
  // 5. Валюта: явная валюта в утверждении должна быть в claim
  const aCur = _currencies(aText);
  const cCur = _currencies(cText);
  if (aCur.size > 0) {
    for (const cur of aCur) {
      if (!cCur.has(cur)) {
        reasons.push("assertion_currency_not_in_claim:" + cur);
      }
    }
  }
  // 6. Период оплаты: единое сравнение нормализованных множеств периодов
  //    (day/week/month/year/one-time + русские эквиваленты). Неизвестный
  //    период (одна сторона пуста) — unknown, не совпадение.
  const aPer = _periods(aText);
  const cPer = _periods(cText);
  if (aPer.size > 0 && cPer.size === 0) {
    reasons.push("assertion_price_period_not_in_claim");
  }
  if (_comparePeriodSets(aPer, cPer) === "mismatch") {
    reasons.push("assertion_price_period_mismatch:" + [...aPer].join(","));
  }
  // 4. Платформы: утверждение не должно распространять claim на другие
  //    платформы
  const PLATFORM_RE = /ios|android|web|windows|macos|linux/gi;
  const aPlats = new Set((aText.match(PLATFORM_RE) || []).map((x) => x.toLowerCase()));
  const cPlats = new Set((cText.match(PLATFORM_RE) || []).map((x) => x.toLowerCase()));
  if (aPlats.size > 0 && EVERYWHERE_PAT.test(aText) && cPlats.size < 2) {
    reasons.push("assertion_platform_generalization");
  }
  if (aPlats.size > 0) {
    // Правило 3: утверждение содержит платформу, claim — не содержит
    // платформы: недостаточно обосновано (insufficient).
    if (cPlats.size === 0) {
      reasons.push("assertion_platform_not_in_claim:" + [...aPlats].join(","));
    } else {
      for (const p of aPlats) {
        if (!cPlats.has(p)) reasons.push("assertion_platform_not_in_claim:" + p);
      }
    }
  }
  // 6. Возраст: диапазон в утверждении должен совпадать с диапазоном в
  //    claim (поддержка «от 3 до 8» не подтверждает «от 3 до 12»)
  const aAges = _ageRanges(aText);
  const cAges = _ageRanges(cText);
  if (aAges.length > 0) {
    const ok = aAges.every((ar) => cAges.some((cr) => cr.lo === ar.lo && cr.hi === ar.hi));
    if (!ok) {
      reasons.push("assertion_age_range_not_in_claim");
    }
  }
  // 8. Бесплатность: утверждение free требует free в claim (не trial)
  if (FREE_ASSERTION_PAT.test(aText) && !FREE_ASSERTION_PAT.test(cText)) {
    reasons.push("assertion_free_not_in_claim");
  }
  if (reasons.length > 0) {
    return { status: "insufficient", reasons };
  }
  return { status: "supported", reasons: [] };
}

/**
 * Проверка одного атомарного утверждения: связь с claims, статусы,
 * смысловое соответствие. Фактуальный атом без supported link —
 * неsupported (insufficient, не пропуск).
 */
function _checkAtomicAssertion(atom, sentence, allClaims, issues) {
  const linked = linkClaims(atom.text, allClaims);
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
  const supportedLinks = [];
  for (const l of linked) {
    // Подтверждение требует и статус claim (allowlist) и смысловое
    // соответствие: без одного из двух — недостаток доказательств.
    if (!claimStatusUsable(l.claim)) {
      continue;
    }
    const v = validateAssertionClaimLink(atom.text, l.claim);
    if (v.status === "supported") {
      supportedLinks.push(l);
    } else if (v.status === "contradicted") {
      issues.push(`contradicted_claim_in_editorial:${l.claim.id}`);
    } else {
      issues.push(`unsupported_assertion_link:${l.claim.id}:${v.reasons.join("|")}`);
    }
  }
  // 3. Фактуальный атом: если нет ни одного supported link —
  //    недостаточно обосновано (insufficient, не пропуск).
  const factual = FACTUAL_PAT.test(atom.text);
  if (factual && linked.length === 0) {
    issues.push(`ungrounded_assertion:${sentence.assertion_id}:${atom.assertion_id}`);
  } else if (factual && supportedLinks.length === 0) {
    issues.push(`unsupported_assertion:${sentence.assertion_id}:${atom.assertion_id}`);
  }
  // 4. усиление факта (проверка по всем связанным claims: claim
  //    рассматривается как предмет обобщения, независимо от
  //    поддерживающей силы link)
  issues.push(...checkStrengthening(atom.text, linked));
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
 * Блок A: аддаптер между результатами проверки Evidence и редакционным
 * контролем. Claims в production pipeline не носят quote_validation /
 * semantic_verification — эти результаты живут в Evidence records
 * (semantic-assessments.json: claim_verification, агрегированные из
 * evidence_verification). Адаптер назначает эти поля claims перед
 * editorial-lint в однозначном формате; отсутствие записи для claim —
 * not_checked (недостаток доказательств, не успешная проверка).
 */
export function applyClaimVerification(claims, claimVerification = {}) {
  return (claims || []).map((c) => {
    if (!c || !c.id) return c;
    // Явно заданные поля на claim (ручные/старые данные) остаются.
    if (c.quote_validation !== undefined && c.semantic_verification !== undefined) {
      return c;
    }
    const v = claimVerification[c.id];
    if (!v || typeof v !== "object") {
      return {
        ...c,
        quote_validation: "not_checked",
        semantic_verification: "not_checked",
      };
    }
    return {
      ...c,
      quote_validation: v.quote_validation || "not_checked",
      semantic_verification: v.semantic_verification || "not_checked",
    };
  });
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
    // Атомарные утверждения: составное утверждение разбивается на
    // проверяемые факты (цена / платформа / возраст / ...). Подтверждение
    // одного факта не подтверждает другие.
    const atoms = splitAtomicAssertions(a.text);
    for (const atom of atoms) {
      _checkAtomicAssertion(atom, a, allClaims, issues);
    }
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
