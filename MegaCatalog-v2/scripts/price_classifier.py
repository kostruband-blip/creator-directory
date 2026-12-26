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

Доверенное происхождение price_tier:
- Явное поле price_tier доверяется ТОЛЬКО на pricing-fact с
  evidenceClass == "fact" (подтверждённая доказательная цепочка).
  price_tier из raw (непроверенный ввод) НЕ доверяется — он может
  перекрыть подтверждённую платность.

Scope (область действия):
- Бесплатность отдельного курса, функции, тарифа или зоны НЕ
  автоматически распространяется на весь продукт. Claim с free-сигналом
  и scope-объектом (курс/функция/тариф/...) без whole-product-объекта
  (продукт/сервис/платформа/доступ) классифицируется как scoped-free и
  не даёт free для всей карточки.

Правила:
- free      — подтверждена бесплатность ВЕСЬМУ продукту/доступу
              (не пробный период, не scoped-free).
- freemium  — подтверждено сочетание бесплатного доступа и платных
              функций/тарифов/ограничений.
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
# Это устраняет бездоказательное присвоение free по slug.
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
# подтверждает бесплатность ВЕСЬМУ продукту/доступу.
_WHOLE_PRODUCT_PATTERNS = (
    re.compile(r"\bproduct\b", re.I),
    re.compile(r"\bservice\b", re.I),
    re.compile(r"\bplatform\b", re.I),
    re.compile(r"\baccess\b", re.I),
    re.compile(r"\bapp\b", re.I),
    re.compile(r"\bapplication\b", re.I),
    re.compile(r"\bsoftware\b", re.I),
    re.compile(r"продукт", re.I),
    re.compile(r"продукция", re.I),
    re.compile(r"сервис", re.I),
    re.compile(r"платформа", re.I),
    re.compile(r"доступ", re.I),
    re.compile(r"приложение", re.I),
    re.compile(r"программа", re.I),
)

# Scope-объекты: упоминание таких объектов с free-сигналом — это
# бесплатность части продукта, НЕ всего продукта.
_SCOPE_PATTERNS = (
    re.compile(r"\bcourses?\b", re.I),
    re.compile(r"\bcourse\b", re.I),
    re.compile(r"\bfeatures?\b", re.I),
    re.compile(r"\bfeature\b", re.I),
    re.compile(r"\bplan\b", re.I),
    re.compile(r"\btier\b", re.I),
    re.compile(r"\btools?\b", re.I),
    re.compile(r"\btool\b", re.I),
    re.compile(r"\bactivities?\b", re.I),
    re.compile(r"\bsections?\b", re.I),
    re.compile(r"\bmodules?\b", re.I),
    re.compile(r"\boptions?\b", re.I),
    re.compile(r"курс", re.I),
    re.compile(r"функци", re.I),
    re.compile(r"функционал", re.I),
    re.compile(r"план", re.I),
    re.compile(r"тариф", re.I),
    re.compile(r"инструмент", re.I),
    re.compile(r"раздел", re.I),
    re.compile(r"модуль", re.I),
    re.compile(r"опция", re.I),
    re.compile(r"деятельность", re.I),
)

# Сильные сигналы платности: явная оплата/платный доступ.
# (?<!бес) — «платн» внутри «бесплатно/бесплатный» не считается сигналом
# платности. «subscription» без явной оплаты — weak (подписка не обязательно
# платная). «membership» — weak.
_PAID_STRONG_PATTERNS = (
    re.compile(r"\bpaid\b", re.I),
    re.compile(r"\bpayment\b", re.I),
    re.compile(r"\bpay\b", re.I),
    re.compile(r"\bpaying\b", re.I),
    re.compile(r"\bbilling\b", re.I),
    re.compile(r"(?<!бес)платн", re.I),
    re.compile(r"оплат", re.I),
    re.compile(r"платеж", re.I),
    re.compile(r"\bsubscription\s+(?:is\s+)?paid\b", re.I),
    re.compile(r"подписка\s+платн", re.I),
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
SEMANTIC_ENTAILED = "entailed"
SEMANTIC_CONTRADICTED = "contradicted"
SEMANTIC_INSUFFICIENT = "insufficient"


def _signals_of(text: str) -> dict:
    """Сигналы цены из произвольного текста (цитата или утверждение)."""
    return _classify_claim({"statement": text})


def _has_any(patterns, text: str) -> bool:
    return any(p.search(text) for p in patterns)


def _claim_text(fact: dict) -> str:
    """Объединённый текст claim: утверждение + дословная цитата."""
    parts = [
        str(fact.get("statement") or ""),
        str(fact.get("excerpt") or fact.get("quote") or ""),
    ]
    return " ".join(p for p in parts if p).strip()


def semantic_verifier(statement: str, quote: str) -> str:
    """Проверка смысловой связи утверждения с цитатой.

    Детерминированный, консервативный верификатор (без платных API,
    без самоотчёта Gemini). Точноe совпадение цитаты с текстом страницы
    само по себе НЕ доказывает семантическую истинность утверждения —
    это разные проверки. верификатор определяет, следует ли смысл
    утверждения из цитаты.

    Возвращает:
    - entailed     — утверждение следует из цитаты (соответствие и
      согласованность scope);
    - contradicted — цитата противоречит утверждению;
    - insufficient — цитата не позволяет сделать вывод (нет ценовой
      информации, размытие, высказывание выходит за рамки цитаты).

    Консервативный принцип: когда есть сомнение — insufficient, не
    entailed. Никогда не возвращает paid/free по умолчанию.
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
    q_paid_strong = q["paid_strong"]
    q_paid_weak = q["paid_weak"]
    q_trial = q["trial"]
    q_has_info = bool(
        q_free or q_free_scoped or q_paid_strong or q_paid_weak or q_trial
    )
    if not q_has_info:
        # Цитата без ценовой информации — не доказательство.
        return SEMANTIC_INSUFFICIENT

    s_free = s["free"]
    s_free_scoped = s["free_scoped"]
    s_paid = s["paid_strong"]
    s_asserts_free = s_free or s_free_scoped

    # Негация бесплатности в цитате.
    if negated_free:
        if s_asserts_free:
            return SEMANTIC_CONTRADICTED
        if s_paid and q_paid_strong:
            return SEMANTIC_ENTAILED
        return SEMANTIC_INSUFFICIENT

    # Противоречие: утверждение free, цитата платна (strong).
    if s_asserts_free and q_paid_strong:
        return SEMANTIC_CONTRADICTED
    # Утверждение paid, цитата free-unscoped → противоречие.
    if s_paid and q_free:
        return SEMANTIC_CONTRADICTED

    # Высказывание выходит за рамки цитаты.
    # Утверждение free-unscoped, цитата только trial → не следует.
    if s_free and q_trial and not q_free and not q_free_scoped:
        return SEMANTIC_INSUFFICIENT
    # Overgeneralization: утверждение free-unscoped, цитата free-scoped.
    if s_free and q_free_scoped and not q_free:
        return SEMANTIC_INSUFFICIENT
    # Утверждение paid, цитата только weak-сигнал → недостаточно.
    if s_paid and q_paid_weak and not q_paid_strong:
        return SEMANTIC_INSUFFICIENT

    # Прямое подтверждение с согласованным scope.
    if s_free and q_free:
        return SEMANTIC_ENTAILED
    if s_free_scoped and q_free_scoped:
        return SEMANTIC_ENTAILED
    if s_free_scoped and q_free:
        return SEMANTIC_ENTAILED
    if s_paid and q_paid_strong:
        return SEMANTIC_ENTAILED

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
    {"free": bool, "free_scoped": bool, "trial": bool,
     "paid_strong": bool, "paid_weak": bool}.

    free=True только при подтверждённой бесплатности ВСЕГО продукта/доступа
    (whole-product-объект или общий free без scope-объекта). free_scoped=True
    при бесплатности части продукта (scope-объект без whole-product-объекта).
    """
    text = _claim_text(fact).lower()
    signals = {
        "free": False,
        "free_scoped": False,
        "trial": False,
        "paid_strong": False,
        "paid_weak": False,
    }

    if _has_any(_TRIAL_PATTERNS, text):
        signals["trial"] = True

    free_hit = _has_any(_FREE_PATTERNS, text)
    if free_hit:
        # «free trial» / «пробный период» — не бесплатность продукта.
        # Удаляем ВСЕ вхождения пробных фраз, затем смотрим, осталось ли
        # упоминание бесплатности вне пробного контекста.
        rest = re.sub(
            r"\bfree\s+trial\b|пробн\w*\s+период|пробный\s+период",
            " ",
            text,
        )
        if _has_any(_FREE_PATTERNS, rest):
            has_whole = _has_any(_WHOLE_PRODUCT_PATTERNS, rest)
            has_scope = _has_any(_SCOPE_PATTERNS, rest)
            if has_whole:
                # Бесплатность всего продукта/доступа.
                signals["free"] = True
            elif has_scope:
                # Бесплатность части продукта — не весь продукт.
                signals["free_scoped"] = True
            else:
                # free без явного объекта — общая免费ность.
                signals["free"] = True

    # open-source — НЕ автоматическое доказательство бесплатности всего
    # продукта (облачный сервис на open-source может быть платным).
    # Открытый исходный код сам по себе не добавляет free-сигнал.

    if _has_any(_PAID_STRONG_PATTERNS, text):
        signals["paid_strong"] = True
    if _has_any(_PAID_WEAK_PATTERNS, text):
        signals["paid_weak"] = True

    return signals


def _trusted_price_tier(facts: list) -> str | None:
    """Доверенное явное price_tier из pricing-fact с evidenceClass "fact".

    price_tier доверяется ТОЛЬКО на подтверждённом pricing-fact
    (доказательная цепочка). price_tier из raw НЕ доверяется.
    """
    for f in (facts or []):
        if not isinstance(f, dict):
            continue
        if str(f.get("category") or "") != "pricing":
            continue
        if not _claim_is_admissible(f):
            continue
        tier = f.get("price_tier")
        if isinstance(tier, str) and tier in PRICE_TIER_VALUES:
            return tier
    return None


def _pinned_slug(raw) -> str | None:
    """Slug закреплённого бесплатного продукта из registry (если есть)."""
    if not isinstance(raw, dict):
        return None
    slug = str(raw.get("slug") or raw.get("id") or "").strip().lower()
    return slug if slug in PINNED_FREE_SLUGS else None


def classify_price(facts: list) -> str:
    """Строгий классификатор цены по структурированным pricing-claims.

    facts: список фактов из approved-dataset
    ({id, category, statement, evidenceClass, excerpt, url}).
    Учитываются только подтверждённые pricing-claims
    (evidenceClass "fact"). Запрещён дефолт paid.
    """
    # 1. Доверенное явное price_tier (на подтверждённом pricing-fact).
    explicit = _trusted_price_tier(facts)
    if explicit is not None:
        return explicit

    # 2. Подтверждённые pricing-claims с доказательной цепочкой.
    pricing = [
        f for f in (facts or [])
        if isinstance(f, dict)
        and str(f.get("category") or "") == "pricing"
        and _claim_is_admissible(f)
    ]
    if not pricing:
        return "unknown"

    free_any = False
    free_scoped_any = False
    paid_strong_any = False
    paid_weak_any = False
    for fact in pricing:
        s = _classify_claim(fact)
        free_any = free_any or s["free"]
        free_scoped_any = free_scoped_any or s["free_scoped"]
        paid_strong_any = paid_strong_any or s["paid_strong"]
        paid_weak_any = paid_weak_any or s["paid_weak"]

    if free_any and paid_strong_any:
        # Бесплатный доступ + платные функции/тарифы → freemium.
        return "freemium"
    if free_any:
        return "free"
    if free_scoped_any and paid_strong_any:
        # Бесплатная часть + платность продукта → freemium.
        return "freemium"
    if free_scoped_any:
        # Бесплатность части продукта — не бесплатный весь продукт.
        return "unknown"
    if paid_strong_any:
        return "paid"
    if paid_weak_any:
        # Упоминание тарифа/цены/подписки без явной оплаты — недостаточно.
        return "unknown"
    return "unknown"


def detect_price(raw, facts):
    """Классификация цены для build-full-cards.py.

    Приоритет:
    1. Доверенное price_tier на подтверждённом pricing-fact (evidenceClass
       "fact"). price_tier из raw НЕ доверяется.
    2. Закреплённый реестр (PINNED_FREE_SLUGS) — только при corroboration:
       наличие подтверждённого unscoped free-claim → free. Без corroboration
       — классификация по claims (не принудительно free).
    3. Строгая классификация по подтверждённым pricing-claims
       (classify_price).

    Запрещён дефолт paid.
    """
    # 1. Доверенное price_tier (только на подтверждённом fact).
    explicit = _trusted_price_tier(facts)
    if explicit is not None:
        return explicit

    # 2. Закреплённый реестр с corroboration-проверкой.
    pinned = _pinned_slug(raw)
    if pinned is not None:
        # Corroboration: должен быть подтверждённый unscoped free-claim.
        pricing = [
            f for f in (facts or [])
            if isinstance(f, dict)
            and str(f.get("category") or "") == "pricing"
            and _claim_is_admissible(f)
        ]
        for fact in pricing:
            s = _classify_claim(fact)
            if s["free"]:
                return "free"
        # Pinned без corroboration — не принудительно free.

    # 3. Строгая классификация по claims.
    return classify_price(facts)
