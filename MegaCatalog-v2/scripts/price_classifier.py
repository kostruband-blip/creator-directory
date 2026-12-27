"""Блок A: строгая классификация цены из подтверждённых pricing-claims.

Классификация ведётся только по признакам подтверждённых pricing-claims
с валидной доказательной цепочкой. Запрещён дефолт paid: отсутствие
доказательства платности не является доказательством платности.

Разделены два независимых признака доказательства (контракт ценового
утверждения):
- quoteVerified — цитата присутствует в источнике (проверяется pipeline:
  gate сопоставления цитаты exact/normalized_exact/multi_span).
- semanticStatus — смысл утверждения следует из цитаты (проверяется
  детерминированным консервативным semantic_verifier). Точное совпадение
  цитаты само по себе НЕ доказывает семантическую истинность утверждения.

Классификация цены требует: evidenceClass == "fact" + quoteVerified +
semanticStatus == "entailed". Без семантического подтверждения claim
не допускается (unknown, не paid и не free по умолчанию).

Три независимых платных признака (не смешиваются):
- mandatory_payment — оплата обязательна для использования продукта
  (→ paid).
- paid_plans — существуют платные тарифы/планы (НЕ доказывает
  mandatory_payment; сам по себе → unknown).
- paid_features — существуют платные дополнительные функции
  (сочетание с бесплатным доступом → freemium).

Доверенное происхождение price_tier:
- Явное поле price_tier НЕ является самостоятельным доказательством и
  НЕ имеет приоритета. Агрегация семантических сигналов ВСЕХ
  допустимых pricing-claims — единственный источник итоговой
  классификации. price_tier допустимо только как вето-проверка:
  он принимается после агрегации, если не противоречит итоговой
  категории (free допускает freemium), иначе — unknown. Согласованный
  с отдельным claim price_tier НЕ может перекрыть противоречащий ему
  итог по всем доказательствам.
  price_tier из raw (непроверенный ввод) НЕ доверяется.

Scope (область действия):
- Бесплатность отдельного курса, функции, тарифа или зоны НЕ
  автоматически распространяется на весь продукт. Claim с free-сигналом
  и scope-объектом (курс/функция/...) без whole-product-объекта
  (продукт/сервис/платформа/доступ/план/тариф) классифицируется как
  scoped-free и не даёт free для всей карточки.
- Отсутствие упоминания бесплатного тарифа НЕ доказывает его отсутствие.

Правила:
- free      — подтверждена бесплатность ВЕСЬМУ продукту/доступу
              (не пробный период, не scoped-free).
- freemium  — подтверждено сочетание бесплатного доступа и платных
              функций/тарифов.
- paid      — подтверждена обязательная оплата за продукт или доступ.
- unknown   — доказательств недостаточно для классификации.
"""

import re

# Допустимые классы цены.
PRICE_CLASSES = ("free", "freemium", "paid", "unknown")

# Метки для витрины (ru).
PRICE_LABELS = {
    "free": "Бесплатно",
    "freemium": "Freemium",
    "paid": "Платный",
    "unknown": "Неизвестно",
}

# Допустимые значения явного поля price_tier.
PRICE_TIER_VALUES = frozenset(PRICE_CLASSES)

# Закреплённый реестр бесплатных продуктов (редакционный).
# Происхождение: ручной editorial-реестр, подтверждённый при прогоне
# каталога. Механизм актуализации: corroboration-проверка — slug из
# registry классифицируется как free ТОЛЬКО при наличии подтверждённого
# unscoped free-claim (evidenceClass "fact"). Без corroboration → unknown.
PINNED_FREE_SLUGS = frozenset({
    "thumbnail-title-lab",
    "nicheradar-ai",
    "content-repurposer",
    "koshorts-ai-studio",
})

# Доверенное evidenceClass для pricing-claims.
_EVIDENCE_FACT = "fact"

# Сигналы бесплатности. «бесплатн» покрывает бесплатно/бесплатно/бесплатные.
_FREE_PATTERNS = (
    re.compile(r"\bfree\b", re.I),
    re.compile(r"бесплатн", re.I),
    re.compile(r"\bno cost\b", re.I),
    re.compile(r"\bfree of charge\b", re.I),
    re.compile(r"без оплаты", re.I),
)

# Сигналы пробного периода. Сам пробный период НЕ является free.
_TRIAL_PATTERNS = (
    re.compile(r"\btrial\b", re.I),
    re.compile(r"пробн", re.I),
)

# Whole-product-объекты: упоминание таких объектов с free-сигналом
# подтверждает бесплатность ВЕСЬМУ продукту/доступу (включая тариф/план —
# «бесплатный тариф/план» — это бесплатный доступ к продукту).
_WHOLE_PRODUCT_PATTERNS = (
    re.compile(r"\bproduct\b", re.I),
    re.compile(r"\bservice\b", re.I),
    re.compile(r"\bplatform\b", re.I),
    re.compile(r"\baccess\b", re.I),
    re.compile(r"\bapp\b", re.I),
    re.compile(r"\bapplication\b", re.I),
    re.compile(r"\bsoftware\b", re.I),
    re.compile(r"\bplan\b", re.I),
    re.compile(r"\btier\b", re.I),
    re.compile(r"\btariff\b", re.I),
    re.compile(r"\bsubscription\b", re.I),
    re.compile(r"\bпродукт\b", re.I),
    re.compile(r"\bпродукция\b", re.I),
    re.compile(r"\bсервис\b", re.I),
    re.compile(r"\bплатформа\b", re.I),
    re.compile(r"\bдоступ\b", re.I),
    re.compile(r"\bприложение\b", re.I),
    re.compile(r"\bпрограмма\b", re.I),
    re.compile(r"\bплан\b", re.I),
    re.compile(r"\bтариф\b", re.I),
    re.compile(r"\bподписка\b", re.I),
)

# Scope-объекты: упоминание таких объектов с free-сигналом — это
# бесплатность части продукта, НЕ всего продукта.
_SCOPE_PATTERNS = (
    re.compile(r"\bcourses?\b", re.I),
    re.compile(r"\bcourse\b", re.I),
    re.compile(r"\bfeatures?\b", re.I),
    re.compile(r"\bfeature\b", re.I),
    re.compile(r"\btools?\b", re.I),
    re.compile(r"\btool\b", re.I),
    re.compile(r"\bactivities?\b", re.I),
    re.compile(r"\bsections?\b", re.I),
    re.compile(r"\bmodules?\b", re.I),
    re.compile(r"\boptions?\b", re.I),
    re.compile(r"курс", re.I),
    re.compile(r"функци", re.I),
    re.compile(r"функционал", re.I),
    re.compile(r"инструмент", re.I),
    re.compile(r"раздел", re.I),
    re.compile(r"модуль", re.I),
    re.compile(r"опция", re.I),
    re.compile(r"деятельность", re.I),
)

# Обязательная оплата (mandatory_payment): оплата REQUIRED для использования
# продукта. Это доказывает платность продукта. Не смешивается с
# paid_plans (доступны платные тарифы — это не обязательность оплаты).
_MANDATORY_PAYMENT_PATTERNS = (
    re.compile(r"\brequires?\s+(?:a\s+)?paid\b", re.I),
    re.compile(r"\brequires?\s+payment\b", re.I),
    re.compile(r"\bpayment\s+required\b", re.I),
    re.compile(r"\b(?:paid\s+)?subscription\s+(?:is\s+)?required\b", re.I),
    re.compile(r"\bmust\s+pay\b", re.I),
    re.compile(r"\bpay\s+to\s+use\b", re.I),
    re.compile(r"\bto\s+use\s+.*\b(?:paid|payment|fee|subscription)\b", re.I),
    re.compile(r"\brequires?\s+(?:a\s+)?(?:paid\s+)?subscription\b", re.I),
    re.compile(r"\bpaid\s+(?:service|product|access)\b", re.I),
    re.compile(r"\b(?:product|service)\s+(?:is\s+)?(?:a\s+)?paid\b", re.I),
    re.compile(r"\bneed(?:s|ed)?\s+to\s+pay\b", re.I),
    re.compile(r"обязательн.*оплат", re.I),
    re.compile(r"оплат.*обязательн", re.I),
    re.compile(r"требует\s+оплат", re.I),
    re.compile(r"нужн(?:а|о)\s+оплат", re.I),
    re.compile(r"нельзя\s+без\s+оплат", re.I),
    re.compile(r"(?<!бес)платн(?:ый|ая|ое)\s+доступ", re.I),
    re.compile(r"доступ\s+(?<!бес)платен", re.I),
    re.compile(r"продукт\s+(?:полностью\s+)?(?<!бес)платн", re.I),
    re.compile(r"сервис\s+(?:полностью\s+)?(?<!бес)платн", re.I),
    re.compile(r"(?<!бес)платная\s+подписка\s+требуется", re.I),
    re.compile(r"требуется\s+(?<!бес)платн", re.I),
)

# Наличие платных тарифов/планов (paid_plans): платные тарифы существуют.
# Это НЕ доказывает mandatory_payment — у продукта может быть бесплатный
# тариф, а платные тарифы — дополнительные возможности.
_PAID_PLANS_PATTERNS = (
    re.compile(r"\bpaid\s+plans?\b", re.I),
    re.compile(r"\bpaid\s+tiers?\b", re.I),
    re.compile(r"\bpaid\s+options?\b", re.I),
    re.compile(r"\bpaid\s+subscription\s+(?:plans?|tiers?|options?)?\b", re.I),
    re.compile(r"\bpaid\s+plans?\s+(?:are\s+)?(?:available|offered|exist)\b", re.I),
    re.compile(r"\bpaid\s+programs?\b", re.I),
    re.compile(r"\boffer(?:s|ing)?\s+paid\b", re.I),
    re.compile(r"\bavailable\s+paid\b", re.I),
    re.compile(r"(?<!бес)платные\s+тарифы", re.I),
    re.compile(r"(?<!бес)платные\s+планы", re.I),
    re.compile(r"(?<!бес)платные\s+опции", re.I),
    re.compile(r"(?<!бес)платные\s+программы", re.I),
    re.compile(r"доступны\s+(?<!бес)платные", re.I),
    re.compile(r"есть\s+(?<!бес)платные", re.I),
    re.compile(r"предлагает\s+(?<!бес)платные", re.I),
    re.compile(r"продукт\s+предлагает\s+(?<!бес)платн", re.I),
)

# Платные дополнительные функции (paid_features): платные функции
# существуют — сигнал для freemium (в сочетании с бесплатным доступом).
_PAID_FEATURES_PATTERNS = (
    re.compile(r"\bpaid\s+features?\b", re.I),
    re.compile(r"\bpaid\s+functional(?:ity)?\b", re.I),
    re.compile(r"\bpaid\s+add-?ons?\b", re.I),
    re.compile(r"\bpaid\s+tools?\b", re.I),
    re.compile(r"(?<!бес)платные\s+функции", re.I),
    re.compile(r"(?<!бес)платный\s+функционал", re.I),
    re.compile(r"(?<!бес)платные\s+инструменты", re.I),
    re.compile(r"(?<!бес)платные\s+доп(?:олнительные)?\s+функции", re.I),
)

# Слабые сигналы платности: упоминание тарифа/цены/подписки без явного
# утверждения об обязательной оплате. Одиночный weak-сигнал не доказывает
# платность продукта.
_PAID_WEAK_PATTERNS = (
    re.compile(r"\btariff\b", re.I),
    re.compile(r"тариф", re.I),
    re.compile(r"\bprice\b", re.I),
    re.compile(r"\bcena\b", re.I),
    re.compile(r"цена", re.I),
    re.compile(r"\bsubscription\b", re.I),
    re.compile(r"подписк", re.I),
    re.compile(r"\bmembership\b", re.I),
    re.compile(r"\$\s*\d", re.I),
    re.compile(r"\bруб", re.I),
)

# Негация бесплатности в цитате («No free plan», «not free», «нет
# бесплатного»). Наличие free-сигнала в такой цитате не означает
# бесплатность — это отрицание, которое может противоречить утверждению.
_NEGATED_FREE_PATTERNS = (
    re.compile(r"\bno\s+longer\s+free\b", re.I),
    re.compile(r"\bno\s+free\b", re.I),
    re.compile(r"\bnot\s+free\b", re.I),
    re.compile(r"\bwithout\s+(?:any\s+)?free", re.I),
    re.compile(r"нет\s+бесплатн", re.I),
    re.compile(r"без\s+бесплатн", re.I),
    re.compile(r"не\s+бесплатн", re.I),
)


# --- Семантик-верификатор (доказательство смысла, не только цитаты) ---
# Разделены два независимых признака:
# - quoteVerified: цитата присутствует в источнике (проверяется pipeline —
#   gate сопоставления цитаты: exact/normalized_exact/multi_span).
# - semanticStatus: смысл утверждения следует из цитаты — проверяется
#   детерминированным, консервативным semantic_verifier (без платных API,
#   без самоотчёта Gemini). exact-совпадение цитаты само по себе НЕ
#   доказывает семантическую истинность утверждения.
# Примечание: в repo существует research/semantic_verifier.py (Gemini-
# оценка entailed/inconclusive/contradicted), но он НЕ подключён к
# process_one() — его вердикт не попадает в evidence-store-bundle. Поэтому
# классификатор цены использует этот детерминированный консервативный
# верификатор, а не pipeline-вердикт.
SEMANTIC_ENTAILED = "entailed"
SEMANTIC_CONTRADICTED = "contradicted"
SEMANTIC_INSUFFICIENT = "insufficient"


def _has_any(patterns, text: str) -> bool:
    return any(p.search(text) for p in patterns)


def _claim_text(fact: dict) -> str:
    """Объединённый текст claim: утверждение + дословная цитата."""
    parts = [
        str(fact.get("statement") or ""),
        str(fact.get("excerpt") or fact.get("quote") or ""),
    ]
    return " ".join(p for p in parts if p).strip()


def _signals_of(text: str) -> dict:
    """Сигналы цены из произвольного текста (цитата или утверждение)."""
    return _classify_claim({"statement": text})


def semantic_verifier(statement: str, quote: str) -> str:
    """Проверка смысловой связи утверждения с цитатой.

    Детерминированный, консервативный верификатор (без платных API,
    без самоотчёта Gemini). Точное совпадение цитаты с текстом страницы
    само по себе НЕ доказывает семантическую истинность утверждения —
    это разные проверки. верификатор определяет, следует ли смысл
    утверждения из цитаты.

    Важно: наличие платных тарифов (paid_plans) НЕ доказывает
    обязательность оплаты (mandatory_payment). Верификатор не
    расширяет цитату за пределы её содержания: неоднозначные
    формулировки — insufficient.

    Возвращает:
    - entailed     — утверждение следует из цитаты (соответствие и
      согласованность scope);
    - contradicted — цитата противоречит утверждению;
    - insufficient — цитата не позволяет сделать вывод.

    Консервативный принцип: когда есть сомнение — insufficient.
    """
    statement_norm = re.sub(r"\s+", " ", (statement or "")).strip()
    quote_norm = re.sub(r"\s+", " ", (quote or "")).strip()
    if not quote_norm:
        return SEMANTIC_INSUFFICIENT

    q = _signals_of(quote_norm)
    s = _signals_of(statement_norm)

    negated_free = _has_any(_NEGATED_FREE_PATTERNS, quote_norm)
    q_free = q["free"]
    q_free_scoped = q["free_scoped"]
    q_mandatory = q["mandatory_payment"]
    q_paid_plans = q["paid_plans"]
    q_paid_features = q["paid_features"]
    q_paid_weak = q["paid_weak"]
    q_trial = q["trial"]
    q_has_info = bool(
        q_free or q_free_scoped or q_mandatory or q_paid_plans
        or q_paid_features or q_paid_weak or q_trial
    )
    if not q_has_info:
        # Цитата без ценовой информации — не доказательство.
        return SEMANTIC_INSUFFICIENT

    s_free = s["free"]
    s_free_scoped = s["free_scoped"]
    s_mandatory = s["mandatory_payment"]
    s_paid_plans = s["paid_plans"]
    s_paid_features = s["paid_features"]
    s_asserts_free = s_free or s_free_scoped

    # Негация бесплатности в цитате.
    if negated_free:
        if s_asserts_free:
            return SEMANTIC_CONTRADICTED
        if s_mandatory and q_mandatory:
            return SEMANTIC_ENTAILED
        return SEMANTIC_INSUFFICIENT

    # Противоречия.
    if s_asserts_free and q_mandatory:
        return SEMANTIC_CONTRADICTED
    if s_mandatory and q_free:
        return SEMANTIC_CONTRADICTED

    # Утверждение mandatory_payment.
    if s_mandatory:
        # Оплата обязательна следует только из обязательной оплаты.
        if q_mandatory:
            return SEMANTIC_ENTAILED
        # Наличие платных тарифов НЕ доказывает обязательность оплаты.
        return SEMANTIC_INSUFFICIENT

    # Утверждение free (весь продукт).
    if s_free:
        if q_free:
            return SEMANTIC_ENTAILED
        # Scope mismatch / overgeneralization.
        if q_free_scoped or q_trial:
            return SEMANTIC_INSUFFICIENT
        # Цитата платных тарифов/функций не подтверждает бесплатный продукт.
        if q_paid_plans or q_paid_features:
            return SEMANTIC_INSUFFICIENT
        return SEMANTIC_INSUFFICIENT

    # Утверждение free_scoped (часть продукта).
    if s_free_scoped:
        if q_free_scoped:
            return SEMANTIC_ENTAILED
        if q_free:
            return SEMANTIC_ENTAILED
        return SEMANTIC_INSUFFICIENT

    # Утверждение paid_plans (есть платные тарифы).
    if s_paid_plans:
        if q_paid_plans:
            return SEMANTIC_ENTAILED
        # Обязательная оплата влечёт существование платного тарифа.
        if q_mandatory:
            return SEMANTIC_ENTAILED
        return SEMANTIC_INSUFFICIENT

    # Утверждение paid_features (есть платные функции).
    if s_paid_features:
        if q_paid_features:
            return SEMANTIC_ENTAILED
        return SEMANTIC_INSUFFICIENT

    # Консервативный дефолт.
    return SEMANTIC_INSUFFICIENT


def _claim_quote_text(fact: dict) -> str:
    """Текст цитаты claim (excerpt или quote)."""
    for key in ("excerpt", "quote"):
        val = str(fact.get(key) or "").strip()
        if val:
            return val
    return ""


def _claim_is_admissible(fact: dict) -> bool:
    """Пригодность claim для классификации: доказательная цепочка.

    Требуется все три условия (контракт ценового утверждения):
    1. evidenceClass == "fact" — claim прошёл gate проверки цитаты
       (exact/normalized_exact/multi_span; fuzzy не принимается).
    2. quoteVerified — цитата присутствует (непусто).
    3. semanticStatus == "entailed" — смысл утверждения следует из
       цитаты, по проверке semantic_verifier().

    Точное совпадение цитаты (exact/normalized_exact/multi_span)
    подтверждает только наличие цитаты на странице, НЕ семантическую
    истинность утверждения. Поэтому evidenceClass == "fact" сам по себе
    недостаточен: без семантического подтверждения claim не участвует
    в классификации цены (не допускается). Claims с
    evidenceClass "experience"/"inference" или без evidenceClass — не
    доказательство.
    """
    if str(fact.get("evidenceClass") or "").strip() != _EVIDENCE_FACT:
        return False
    quote = _claim_quote_text(fact)
    if not quote:
        # quoteVerified = False — цитата отсутствует.
        return False
    semantic_status = semantic_verifier(
        str(fact.get("statement") or ""), quote
    )
    return semantic_status == SEMANTIC_ENTAILED


def _classify_claim(fact: dict) -> dict:
    """Классифицирует один pricing-claim.

    Возвращает словарь сигналов:
    {"free", "free_scoped", "trial", "mandatory_payment",
     "paid_plans", "paid_features", "paid_weak"}.

    free=True только при подтверждённой бесплатности ВСЕГО продукта/доступа
    (whole-product-объект или общий free без scope-объекта). free_scoped=True
    при бесплатности части продукта (scope-объект без whole-product-объекта).

    Платные сигналы по приоритету (первый совпавший):
    mandatory_payment > paid_plans > paid_features > paid_weak.
    """
    text = _claim_text(fact).lower()
    signals = {
        "free": False,
        "free_scoped": False,
        "trial": False,
        "mandatory_payment": False,
        "paid_plans": False,
        "paid_features": False,
        "paid_weak": False,
    }

    if _has_any(_TRIAL_PATTERNS, text):
        signals["trial"] = True

    free_hit = _has_any(_FREE_PATTERNS, text)
    if free_hit:
        # «free trial» / «пробный период» — не бесплатность продукта.
        rest = re.sub(
            r"\bfree\s+trial\b|пробн\w*\s+период|пробный\s+период",
            " ",
            text,
        )
        if _has_any(_FREE_PATTERNS, rest):
            # Объект, на который направлен free-сигнал, проверяется по
            # всему тексту claim: whole-продукт берёт приоритет над
            # scoped (часть продукта).
            has_whole = _has_any(_WHOLE_PRODUCT_PATTERNS, text)
            has_scope = _has_any(_SCOPE_PATTERNS, text)
            if has_whole:
                signals["free"] = True
            elif has_scope:
                signals["free_scoped"] = True
            else:
                signals["free"] = True

    # open-source — НЕ автоматическое доказательство бесплатности.

    # Платные сигналы по приоритету.
    if _has_any(_MANDATORY_PAYMENT_PATTERNS, text):
        signals["mandatory_payment"] = True
    elif _has_any(_PAID_PLANS_PATTERNS, text):
        signals["paid_plans"] = True
    elif _has_any(_PAID_FEATURES_PATTERNS, text):
        signals["paid_features"] = True
    elif _has_any(_PAID_WEAK_PATTERNS, text):
        signals["paid_weak"] = True

    return signals


def _trusted_price_tier(facts: list) -> str | None:
    """Согласованное явное price_tier из подтверждённого pricing-fact.

    price_tier НЕ является самостоятельным доказательством и НЕ имеет
    приоритета. Возвращает согласованное значение tier ONLY как
    вето-проверку для classify_price(): принимается после агрегации
    сигналов ВСЕХ допустимых claims, если не противоречит итоговой
    категории (см. _TIER_COMPATIBLE_WITH). price_tier принимается ТОЛЬКО
    тогда, когда согласуется с семантически подтверждённым содержанием
    своего claim (доказательная цепочка: evidenceClass "fact" + непустая
    цитата + semantic_verifier == entailed). При любом противоречии
    price_tier vs содержание claim — возвращается unknown, спорное значение
    не выдаётся. Несколько противоречащих подтверждённых tier → unknown.
    price_tier из raw НЕ доверяется.
    """
    trusted = []
    for f in (facts or []):
        if not isinstance(f, dict):
            continue
        if str(f.get("category") or "") != "pricing":
            continue
        if not _claim_is_admissible(f):
            continue
        tier = f.get("price_tier")
        if not isinstance(tier, str) or tier not in PRICE_TIER_VALUES:
            continue

        # Фактическая категория по семантическим сигналам claim.
        s = _classify_claim(f)
        if s["free"] and s["mandatory_payment"]:
            # Противоречие внутри claim: бесплатный продукт + обязательная
            # оплата — спорное значение не может быть принято.
            return "unknown"
        if s["mandatory_payment"]:
            evidence_tier = "paid"
        elif s["free"] and (s["paid_plans"] or s["paid_features"]):
            evidence_tier = "freemium"
        elif s["free"]:
            evidence_tier = "free"
        else:
            # Только платные тарифы/функции, scoped-free или
            # недостаточные сведения — недостаточно для price_tier.
            evidence_tier = "unknown"

        if tier != evidence_tier:
            # Несогласованность price_tier и доказательств.
            return "unknown"
        trusted.append(tier)

    # Несколько подтверждённых, но противоречащих price_tier.
    if len(set(trusted)) > 1:
        return "unknown"

    return trusted[0] if trusted else None


def _pinned_slug(raw) -> str | None:
    """Slug закреплённого бесплатного продукта из registry (если есть)."""
    if not isinstance(raw, dict):
        return None
    slug = str(raw.get("slug") or raw.get("id") or "").strip().lower()
    return slug if slug in PINNED_FREE_SLUGS else None


def _admissible_pricing_claims(facts: list) -> list:
    """Подтверждённые pricing-claims с доказательной цепочкой.

    Единый источник допустимых claims для classify_price/detect_price:
    category "pricing" + _claim_is_admissible (fact + цитата +
    semantic_verifier == entailed).
    """
    return [
        f for f in (facts or [])
        if isinstance(f, dict)
        and str(f.get("category") or "") == "pricing"
        and _claim_is_admissible(f)
    ]


# Совместимость price_tier с итоговой классификацией по доказательствам.
# price_tier НЕ является самостоятельным доказательством и не имеет
# приоритета: он допускается только как вето-проверка после агрегации
# ВСЕХ подтверждённых claims. tier принимается, если не противоречит
# итоговой категории (free допускает freemium — бесплатный доступ есть
# в обоих случаях); любое противоречие → unknown.
_TIER_COMPATIBLE_WITH = {
    "free": ("free", "freemium"),
    "freemium": ("freemium",),
    "paid": ("paid",),
    "unknown": ("unknown",),
}


def _aggregate_signals(pricing: list) -> dict:
    """Агрегация семантических сигналов ВСЕХ допустимых pricing-claims.

    Единый источник итоговой классификации: агрегация проводится по
    всем подтверждённым claims, а не по первому попавшему.
    """
    signals = {
        "free": False,
        "free_scoped": False,
        "mandatory_payment": False,
        "paid_plans": False,
        "paid_features": False,
    }
    for fact in pricing:
        s = _classify_claim(fact)
        for key in signals:
            signals[key] = signals[key] or s[key]
    return signals


def _classify_from_signals(signals: dict) -> str:
    """Итоговая категория по агрегированным сигналам доказательств.

    Единственный источник итоговой классификации. price_tier здесь
    не участвует — он может лишь наложить вето на результат.
    """
    # Противоречие: подтверждённый бесплатный продукт + обязательная оплата.
    if signals["free"] and signals["mandatory_payment"]:
        return "unknown"

    # Обязательная оплата за использование — платный продукт.
    if signals["mandatory_payment"]:
        return "paid"

    # Бесплатный продукт/доступ.
    if signals["free"]:
        if signals["paid_plans"] or signals["paid_features"]:
            # Бесплатный доступ + платные функции/тарифы → freemium.
            return "freemium"
        return "free"

    # Бесплатность только части продукта — не бесплатный продукт.
    if signals["free_scoped"]:
        return "unknown"

    # Только наличие платных тарифов/функций — не платный продукт.
    # Наличие платных тарифов НЕ доказывает обязательную оплату.
    if signals["paid_plans"] or signals["paid_features"]:
        return "unknown"

    return "unknown"


def classify_price(facts: list) -> str:
    """Строгий классификатор цены по структурированным pricing-claims.

    facts: список фактов из approved-dataset
    ({id, category, statement, evidenceClass, excerpt, url}).
    Учитываются только подтверждённые pricing-claims
    (evidenceClass "fact").

    Архитектура (price_tier не обходит глобальную проверку):
    1. Агрегация семантических сигналов ВСЕХ допустимых pricing-claims
       через _admissible_pricing_claims() — единственный источник
       итоговой классификации.
    2. Глобальные противоречия (free + mandatory_payment) → unknown.
    3. price_tier НЕ является самостоятельным доказательством и не
       имеет приоритета: после агрегации он принимается только как
       вето-проверка (см. _TIER_COMPATIBLE_WITH). При любом
       противоречии с итоговой категорией → unknown, даже если
       price_tier согласуется с отдельным claim.

    Итоговые правила (разделение mandatory_payment и paid_plans):
    - free      — подтверждён бесплатный продукт/доступ, без доказанной
      обязательной оплаты.
    - freemium  — подтверждён бесплатный доступ + платные функции/тарифы.
    - paid      — подтверждана обязательная оплата за использование.
    - unknown   — только наличие платных тарифов, только scoped-free,
      противоречивые или недостаточные доказательства.

    Отсутствие упоминания бесплатного тарифа НЕ доказывает его отсутствие.
    Запрещён дефолт paid.
    """
    # 1. Агрегация сигналов всех допустимых pricing-claims.
    pricing = _admissible_pricing_claims(facts)
    if not pricing:
        return "unknown"

    signals = _aggregate_signals(pricing)
    evidence_class = _classify_from_signals(signals)

    # 2. price_tier как вето-проверка (не приоритетный источник):
    #    согласованный с отдельным claim price_tier не может перекрыть
    #    противоречащий ему итог по всем доказательствам.
    explicit = _trusted_price_tier(facts)
    if explicit is not None:
        allowed = _TIER_COMPATIBLE_WITH.get(explicit, ())
        if evidence_class not in allowed:
            return "unknown"

    return evidence_class


def detect_price(raw, facts):
    """Классификация цены для build-full-cards.py.

    price_tier НЕ имеет приоритета: агрегация доказательств по всем
    допустимым claims — единственный источник итоговой классификации.
    _trusted_price_tier() вызывается только внутри classify_price() как
    вето-проверка, а не как ранний приоритетный источник результата.

    Приоритет:
    1. Противоречие по всем допустимым pricing-claims: подтверждённая
       бесплатность всего продукта + подтверждённая обязательная оплата
       → unknown — независимо от slug.
    2. Закреплённый реестр (PINNED_FREE_SLUGS) — corroboration, не
       самостоятельное доказательство: не обходит глобальную проверку
       противоречий и классификацию по claims.
    3. Строгая классификация по подтверждённым pricing-claims
       (classify_price: агрегация сигналов + вето price_tier).

    Запрещён дефолт paid.
    """
    # Допустимые pricing-claims (общая агрегация для всех этапов).
    pricing = _admissible_pricing_claims(facts)

    # 1. Противоречие: подтверждённая бесплатность всего продукта +
    #    подтверждённая обязательная оплата → unknown, независимо от
    #    slug. Закреплённый реестр не обходит эту проверку.
    free_any = any(_classify_claim(f)["free"] for f in pricing)
    mandatory_any = any(
        _classify_claim(f)["mandatory_payment"] for f in pricing)
    if free_any and mandatory_any:
        return "unknown"

    # 2. Закреплённый реестр — corroboration, не самостоятельное
    #    доказательство. Подтверждает бесплатность только при corroboration
    #    (допустимый unscoped free-claim), но не обходит глобальную
    #    классификацию: итог определяется classify_price().
    pinned = _pinned_slug(raw)
    if pinned is not None:
        # Corroboration: должен быть подтверждённый unscoped free-claim.
        # Без corroboration реестр ничего не даёт (не принудительно free).
        has_unscoped_free = any(
            _classify_claim(f)["free"] for f in pricing)
        if not has_unscoped_free:
            # Pinned без corroboration — классификация по claims.
            return classify_price(facts)

    # 3. Строгая классификация по claims (агрегация + вето price_tier).
    return classify_price(facts)
