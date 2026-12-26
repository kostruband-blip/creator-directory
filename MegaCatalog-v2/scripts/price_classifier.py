"""Блок A: строгая классификация цены из структурированных pricing-claims.

Заменяет эвристику «regex по объединенному тексту + дефолт paid»
(build-full-cards.detect_price). Классификация ведётся только по
признакам подтверждённых pricing-claims: категория, утверждение,
дословная цитата, область действия, сигналы оплаты/пробного периода.

Правила (ТЗ Блок A):
- free      — подтверждена бесплатность продукта или соответствующего
              функционала (не пробный период).
- freemium  — подтверждено сочетание бесплатного доступа и платных
              функциях/тарифов/ограничений.
- paid      — подтверждена обязательная оплата за продукт или доступ.
- unknown   — доказательств недостаточно для классификации.

Запрещено возвращать paid по умолчанию: отсутствие распознанного
доказательства платности не является доказательством платности.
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

# Закреплённые бесплатные продукты: явно бесплатные, классифицируются как
# "free" независимо от уёрстинга pricing-claimов (подтверждено в каталоге).
PINNED_FREE_SLUGS = frozenset({
    "thumbnail-title-lab",
    "nicheradar-ai",
    "content-repurposer",
    "koshorts-ai-studio",
})

# Допустимые значения явного поля price_tier.
PRICE_TIER_VALUES = frozenset(PRICE_CLASSES)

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

# Сигналы открытого источника: упоминание open source в pricing-claim
# подтверждает бесплатный доступ (заменяет старый slug-хак detect_price).
_OPENSOURCE_PATTERNS = (
    re.compile(r"open[- ]source", re.I),
    re.compile(r"открыт\w*\s+исходн\w*\s+код", re.I),
    re.compile(r"открытый исходный код", re.I),
)

# Сильные сигналы платности: явная оплата/подписка/платный доступ.
# (?<!бес) — «платн» внутри «бесплатно/бесплатный» не считается сигналом
# платности. «membership» без явной оплаты — weak (ТЗ: membership required
# подтверждает платность только при подтверждённой обязательной оплате).
_PAID_STRONG_PATTERNS = (
    re.compile(r"\bpaid\b", re.I),
    re.compile(r"(?<!бес)платн", re.I),
    re.compile(r"подписк", re.I),
    re.compile(r"\bsubscription\b", re.I),
)

# Слабые сигналы платности: упоминание тарифа/цены/membership без явного
# утверждения об обязательной оплате. Одиночный weak-сигнал не доказывает
# платность продукта (может быть просто контекстным упоминанием).
_PAID_WEAK_PATTERNS = (
    re.compile(r"\btariff\b", re.I),
    re.compile(r"тариф", re.I),
    re.compile(r"\bprice\b", re.I),
    re.compile(r"\bcena\b", re.I),
    re.compile(r"цена", re.I),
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


def _classify_claim(fact: dict) -> set:
    """Классифицирует один pricing-claim.

    Возвращает множество сигналов: {"free", "trial", "paid_strong",
    "paid_weak"}. Сигнал free не ставится, если free-слово встречается
    только в сочетании с пробным периодом («free trial»).
    """
    text = _claim_text(fact).lower()
    signals = set()

    if _has_any(_TRIAL_PATTERNS, text):
        signals.add("trial")

    free_hit = _has_any(_FREE_PATTERNS, text)
    if free_hit:
        # «free trial» / «пробный период» — не бесплатность продукта.
        # Удаляем ВСЕ вхождения пробных фраз, затем смотрим, осталось ли
        # в тексте упоминание бесплатности вне пробного контекста.
        rest = re.sub(
            r"\bfree\s+trial\b|пробн\w*\s+период|пробный\s+период",
            " ",
            text,
        )
        if _has_any(_FREE_PATTERNS, rest):
            signals.add("free")

    # Открытый исходный код в pricing-claim — подтверждённая бесплатность.
    if _has_any(_OPENSOURCE_PATTERNS, text) and not re.search(
        r"\$\s*[1-9]", text
    ):
        signals.add("free")

    if _has_any(_PAID_STRONG_PATTERNS, text):
        signals.add("paid_strong")
    if _has_any(_PAID_WEAK_PATTERNS, text):
        signals.add("paid_weak")

    return signals


def _explicit_price_tier(raw, facts) -> str | None:
    """Явное поле price_tier из raw или facts.

    Приоритет: raw["price_tier"] > fact["price_tier"] (первый pricing-fact).
    Возвращает валидное значение или None, если поле отсутствует/невалидно.
    """
    for src in (raw, facts):
        if not isinstance(src, dict):
            continue
        tier = src.get("price_tier")
        if isinstance(tier, str) and tier in PRICE_TIER_VALUES:
            return tier
    if isinstance(facts, list):
        for f in facts:
            if isinstance(f, dict) and str(f.get("category") or "") == "pricing":
                tier = f.get("price_tier")
                if isinstance(tier, str) and tier in PRICE_TIER_VALUES:
                    return tier
    return None


def _pinned_free(raw) -> bool:
    """Проверка закреплённого бесплатного продукта по slug."""
    if not isinstance(raw, dict):
        return False
    slug = str(raw.get("slug") or raw.get("id") or "").strip().lower()
    return slug in PINNED_FREE_SLUGS


def classify_price(facts: list) -> str:
    """Строгий классификатор цены по структурированным pricing-claims.

    facts: список фактов из approved-dataset
    ({id, category, statement, evidenceClass, excerpt, url}).
    учитываются только факты категории pricing (подтверждённые claim-ы,
    вы exported из supported-набора — evidenceClass "fact").

    Возвращает one of PRICE_CLASSES. Запрещён дефолт paid.
    """
    # Явное поле price_tier — приоритет над уёрстингом claims.
    explicit = _explicit_price_tier(None, facts)
    if explicit is not None:
        return explicit

    pricing = [
        f for f in (facts or [])
        if isinstance(f, dict) and str(f.get("category") or "") == "pricing"
    ]
    if not pricing:
        return "unknown"

    free_any = False
    paid_strong_any = False
    paid_weak_any = False
    for fact in pricing:
        signals = _classify_claim(fact)
        free_any = free_any or "free" in signals
        paid_strong_any = paid_strong_any or "paid_strong" in signals
        paid_weak_any = paid_weak_any or "paid_weak" in signals

    if free_any and paid_strong_any:
        # Бесплатный доступ + платные функции/тарифы → freemium.
        return "freemium"
    if free_any:
        return "free"
    if paid_strong_any:
        return "paid"
    if paid_weak_any:
        # Упоминание тарифа/цены без явной оплаты — недостаточно для paid.
        return "unknown"
    return "unknown"


def detect_price(raw, facts):
    """Классификация цены для build-full-cards.py.

    Приоритет:
    1. Явное поле price_tier (raw или facts) — если задано валидно.
    2. Закреплённый бесплатный продукт (PINNED_FREE_SLUGS) → "free".
    3. Строгая классификация по подтверждённым pricing-claims
       (classify_price).

    Запрещён дефолт paid: отсутствие доказательства платности не является
    доказательством платности.
    """
    explicit = _explicit_price_tier(raw, facts)
    if explicit is not None:
        return explicit
    if _pinned_free(raw):
        return "free"
    return classify_price(facts)
