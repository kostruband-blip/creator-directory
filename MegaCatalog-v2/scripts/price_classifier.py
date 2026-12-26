"""Блок A: строгая классификация цены из подтверждённых pricing-claims.

Классификация ведётся только по признакам подтверждённых pricing-claims
с валидной доказательной цепочкой (evidenceClass == "fact", статус
supported). Запрещён дефолт paid: отсутствие доказательства платности
не является доказательством платности.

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


def _has_any(patterns, text: str) -> bool:
    return any(p.search(text) for p in patterns)


def _claim_text(fact: dict) -> str:
    """Объединённый текст claim: утверждение + дословная цитата."""
    parts = [
        str(fact.get("statement") or ""),
        str(fact.get("excerpt") or fact.get("quote") or ""),
    ]
    return " ".join(p for p in parts if p).strip()


def _claim_is_admissible(fact: dict) -> bool:
    """Пригодность claim для классификации: доказательная цепочка.

    Требуется evidenceClass == "fact" (подтверждённый факт). Claim с
    evidenceClass "experience"/"inference" или без evidenceClass — не
    доказательство, не участвует в классификации цены.

    Контракт evidenceClass == "fact" (из gemini_pipeline._evidence_class_for):
    - "fact" присваивается claims всех категорий, кроме caveat
      (caveat → "experience", субъективный, не доказательство).
    - "fact"-claim попадает в evidence-store ТОЛЬКО после прохождения
      gate проверки цитаты (exact / normalized_exact / multi_span);
      fuzzy-only отклоняется (BLOCKER-01: fuzzy != evidence).
    Следовательно, "fact" гарантирует, что цитата присутствует в
    странице (entailed) и claim прошёл проверку — это достаточное
    условие для классификации цены по доказательствам.
    """
    return str(fact.get("evidenceClass") or "").strip() == _EVIDENCE_FACT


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
