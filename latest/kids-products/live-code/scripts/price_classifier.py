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

Дополнение к Разделу 4 (закреплённое правило):
- Платная дополнительная функция (консультация, отдельный курс,
  доп. услуга) САМА ПО СЕБЕ НЕ даёт paid/freemium. Она может повлиять
  на классификацию только как part-of-payment-signal в сочетании
  с доказательством платности ВСЕЙ зоны доступа основного продукта.
- Отрицание бесплатности (не бесплатно/paid is required/cost) засчитывается
  в paid ТОЛЬКО для доступа к ОСНОВНОМУ продукту — не для доставки,
  отдельной услуги, мероприятия или add-on. Отрицание бесплатности
  для add-on не превращает карточку в paid.

Правила:
- free      — подтверждена бесплатность ВЕСЬМУ продукту/доступу
              (не пробный период, не scoped-free).
- freemium  — подтверждено сочетание бесплатного доступа и платных
              функций/тарифов.
- paid      — подтверждена обязательная оплата за продукт или доступ.
- unknown   — доказательств недостаточно для классификации.
"""

import json
import os
import re
from pathlib import Path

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

# Государственная схема «Tax-Free Childcare»: «tax-free» здесь означает
# льготу на оплату ухода за ребёнком, а не бесплатный продукт. Фраза
# удаляется перед проверкой free и даёт только scope (free_scoped).
_TAX_FREE_SCHEME_RE = re.compile(r"\btax[- ]free\s+child\s*care\b", re.I)

# Неценовые конструкции с «free» / «бесплатн…» (PR: ложная бесплатность).
# Удаляются ТОЛЬКО сами конструкции из текста перед определением signals["free"];
# соседние предложения и самостоятельные утверждения о бесплатном продукте,
# тарифе, плане или базовом доступе не затрагиваются.
#   - бесплатная доставка;
#   - бесплатный возврат;
#   - беспроцентная рассрочка и финансирование.
# Регистр и пунктуация/дефисы/пробелы между словами допускаются.
# Английские модификаторы доставки между «free» и «shipping/delivery»:
# география (U.S., US, UK, mainland) и класс (standard, express, next day).
# Один фрагмент используется и в исключении ниже, и в guard
# «only_shipping_free» — иначе «Free U.S. shipping» проходит мимо исключения.
_EN_SHIPPING_MODIFIERS = (
    r"(?:(?:u\.\s?s\.|us|uk|mainland|standard|express|next[\s-]day"
    r"|international|worldwide|domestic)[\s-]+)*"
)
_NON_PRICE_FREE_RE = re.compile(
    "|".join((
        # Бесплатная доставка (англ.)
        r"\bfree[\s-]+" + _EN_SHIPPING_MODIFIERS + r"(?:shipping|delivery)\b",
        r"\b(?:shipping|delivery)[\s-]+is[\s-]+free\b",
        # Бесплатная доставка (рус.)
        r"\bбесплатная[\s-]+доставка\b",
        r"\bдоставка[\s-]+бесплатн(?:а|о)\b",
        # Русская доставка с промежуточными прилагательными и глаголами (P0).
        # Допускается только перечисленный набор модификаторов и связок; союзы
        # и знаки препинания НЕ допускаются, поэтому «бесплатный тариф для
        # доставки» и «Доставка по России. Бесплатный план» не затрагиваются.
        r"\bбесплатн\w*[\s-]+(?:(?:быстр|экспресс|курьерск|стандартн|срочн|обычн|ежедневн"
        r"|международн|внутренн|почтов|наземн|авиа)\w*[\s-]+)*доставк\w*",
        r"\bдоставк\w*(?:[\s-]+(?:будет|станет|всегда|полностью|для\s+вас|по\s+(?:всей\s+)?росси\w*"
        r"|по\s+стране|от\s+\d[\d\s]*руб\w*\.?|при\s+заказе|заказе\s+от\s+\d[\d\s]*руб\w*\.?"
        r"|в\s+пункт\w*(?:\s+выдач\w*)?|\d[\d\s]*руб\w*\.?))*[\s-]+(?:(?:будет|станет|всегда|полностью)[\s-]+|(?:осуществля|предоставля|производ|выполня|организу|оформля|доступн)\w*[\s-]+)?бесплатн\w*",
        r"\bдоставл\w*[\s-]+бесплатн\w*",
        r"\bбесплатн\w*[\s-]+доставл\w*",
        r"\bбесплатн\w*[\s-]+доставим\w*",
        r"\bдоставим\w*[\s-]+(?:\w+[\s-]+)?бесплатн\w*",
        # Инвертированная русская доставка: «доставка [в/по/для …] бесплатная». Между словами
        # не допускаются союзы и слова тарифа/плана, поэтому «доставка и бесплатный тариф»
        # не затрагивается; «бесплатный тариф/план» после доставки тоже сохраняется.
        r"\bдоставк\w*(?:[\s-]+(?!(?:и|или|а|но|тариф\w*|план\w*|подписк\w*)\b)[\w-]+){0,3}"
        r"[\s-]+бесплатн\w*(?![\s-]+(?:тариф|план|подписк))",
        # Хвостовой FREE в строке праздничного графика доставки («8:59pm PST / 11:59pm EST FREE»).
        r"\d{1,2}:\d{2}\s*[ap]m\s+(?:pst|pdt|est|edt|cst|cdt|mst|mdt|utc|gmt)\s*/\s*"
        r"\d{1,2}:\d{2}\s*[ap]m\s+(?:pst|pdt|est|edt|cst|cdt|mst|mdt|utc|gmt)\s+free\b",
        # Бесплатный возврат (англ.)
        r"\bfree[\s-]+returns?\b",
        r"\breturns?[\s-]+(?:are|is)[\s-]+free\b",
        # Бесплатный возврат (рус.)
        r"\bбесплатный[\s-]+возврат(?:[\s-]+товара)?\b",
        r"\bвозврат[\s-]+бесплатный\b",
        # Беспроцентная рассрочка и финансирование
        r"\binterest[\s-]+free\b",
        r"\b0\s*%[\s-]+interest\b",
        r"\bбеспроцентн\w*[\s-]+рассрочк\w*",
        r"\bрассрочк\w*[\s-]+без[\s-]+процент\w*",
        r"\bбез[\s-]+процентов\b",
        r"\bбез[\s-]+переплат\w*",
    )),
    re.I,
)

# Сигналы пробного периода. Сам пробный период НЕ является free.
_TRIAL_PATTERNS = (
    re.compile(r"\btrial\b", re.I),
    re.compile(r"пробн", re.I),
)

# Временный бесплатный доступ с числом и единицей срока (7/14/30 дней и т.п.).
# Такие конструкции удаляются из анализа free ТОЛЬКО целиком (вместе со
# сроком); соседние самостоятельные предложения о бесплатном базовом плане
# в том же утверждении остаются и по-прежнему дают free.
_DUR_EN = r"\d+\s*-?\s*(?:days?|weeks?|months?)"
_DUR_RU = r"\d+(?:[.,]\d+)*\s*-?\s*(?:дн\w*|недел\w*|месяц\w*)"
_TEMP_FREE_ACCESS_PATTERNS = (
    # бесплатность -> срок -> слово о пробном периоде: «free 7-day trial»
    re.compile(rf"\bfree\s+{_DUR_EN}\s+trial(?:\s+period)?\b", re.I),
    # срок -> бесплатность -> слово о пробном периоде: «7-day free trial»
    re.compile(rf"\b{_DUR_EN}\s+free\s+(?:trial|access|period)\b", re.I),
    # слово о пробном периоде -> срок: «free trial for 14 days»
    re.compile(rf"\bfree\s+trial\s+(?:for|of|lasts?)?\s*{_DUR_EN}", re.I),
    # бесплатность -> срок без слова о пробном периоде: «free for 30 days»
    re.compile(rf"\bfree\s+(?:for|during)\s+(?:the\s+first\s+)?{_DUR_EN}", re.I),
    re.compile(rf"\bfree\s+{_DUR_EN}", re.I),
    # русские: бесплатность -> срок -> пробный период (с дефисом и без)
    re.compile(
        rf"бесплатн\w*\s+(?:{_DUR_RU}[- ]?)?пробн\w*\s+период\w*(?:\s+{_DUR_RU})?",
        re.I),
    # русские: срок -> бесплатный -> пробный период («7-дневный бесплатный пробный период»)
    re.compile(rf"{_DUR_RU}[- ]?\s*бесплатн\w*\s+пробн\w*\s+период\w*", re.I),
    # русские: пробный период + предлог срока («пробный период на 14 дней»)
    re.compile(
        rf"пробн\w*\s+период\w*\s+(?:на\s+|в\s+течение\s+|длительностью\s+)?{_DUR_RU}"
        rf"(?:\s+бесплатн\w*)?",
        re.I),
    # русские: бесплатно + срок без слова о пробном периоде («бесплатно на 7 дней»)
    re.compile(rf"бесплатн\w*\s+(?:на\s+|в\s+течение\s+|для\s+)?{_DUR_RU}", re.I),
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
    # Бесплатная замена деталей / комплектующих / игровых элементов — это
    # бесплатность части продукта (scope), а не всего продукта.
    re.compile(r"\breplacements?\b", re.I),
    re.compile(r"\breplace\w*\b[^.;]{0,80}\bfree\s+of\s+charge\b", re.I),
    re.compile(r"\bgame\s+pieces?\b", re.I),
    re.compile(r"\bspare\s+parts?\b", re.I),
    re.compile(r"\bparts?\b", re.I),
    re.compile(r"бесплатн\w*\s+замен\w*", re.I),
    re.compile(r"замен\w*\s+(?:деталей|детали|деталь|комплектующ\w*|запчаст\w*|элемент\w*)", re.I),
    re.compile(r"игров\w*\s+элемент\w*", re.I),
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
    # Платный тариф с периодом без слэша и без «per»: «$ 125 Year», «$ 1,495 Month».
    # Валюта, сумма и период идут подряд; «$5 per month» и «$5/year» сюда не входят.
    re.compile(r"[$€£]\s*\d[\d,]*(?:\.\d+)?\s+(?:year|month)s?\b", re.I),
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

# === Смысловые роли цены (Дефект 2) ===
# Роли определяют, к чему относится ценовое утверждение: самому
# продукту (subscription/one_time/free), доставке (shipping), пробному
# периоду (trial) или стипендии/гранту (scholarship_or_grant).
# shipping/trial/scholarship_or_grant НЕ классифицируют продукт как
# free — они не подтверждают бесплатный доступ к продукту.

# Роль shipping (доставка): бесплатная доставка — это не бесплатность
# продукта.
_SHIPPING_PATTERNS = (
    re.compile(r"\bfree\s+(?:express\s+|next[- ]day\s+|standard\s+|uk\s+mainland\s+|mainland\s+uk\s+)?(?:shipping|delivery)\b", re.I),
    re.compile(r"\b(?:shipping|delivery)\s+(?:is\s+)?free\b", re.I),
    re.compile(r"\bshipping\b", re.I),
    re.compile(r"\bdelivery\b", re.I),
    re.compile(r"бесплатн\w*\s+(?:экспресс[- ])?доставка", re.I),
    re.compile(r"доставка\s+(?:бесплатн|free)", re.I),
    re.compile(r"доставка", re.I),
)

# Не-продуктовые упоминания free (рассылка, розыгрыши, промо-акции):
# «free giveaways», «giveaway», «newsletter», «free express shipping».
_NON_PRODUCT_FREE_PATTERNS = (
    re.compile(r"\bfree\s+giveaways?\b", re.I),
    re.compile(r"\bgiveaways?\b", re.I),
    re.compile(r"\bnewsletter\b", re.I),
    re.compile(r"\bfree\s+express\s+shipping\b", re.I),
    re.compile(r"бесплатн\w*\s+(?:розыгрыш\w*|раздач\w*)", re.I),
    re.compile(r"\bрассылк\w*\b", re.I),
)

# Роль trial (пробный период): уже покрыта _TRIAL_PATTERNS; роль
# переиспользуется в агрегации.

# Роль scholarship_or_grant (ограниченная стипендия/грант): это
# не бесплатность продукта, а ограниченная финансовая помощь.
_SCHOLARSHIP_PATTERNS = (
    re.compile(r"\bscholarships?\b", re.I),
    re.compile(r"\bgrants?\b", re.I),
    re.compile(r"\bfinancial\s+aid\b", re.I),
    re.compile(r"стипенди", re.I),
    re.compile(r"грант", re.I),
    re.compile(r"финансовая\s+помощ", re.I),
)

# Роль product_subscription: подтверждённая цена подписки либо членства
# на сам продукт (в любой валюте) — это платный продукт.
# Разрешено название продукта/тарифа/аудитории между термином тарифа
# (subscription / membership / подписка / членство) и глаголом/признаком
# стоимости (is / costs / prices / at / стоит / составляет / приходитится +
# сумма с валютой) в пределах одного простого предложения — без привязки
# к конкретным брендам. Не срабатывает на пожертвования, доставку, скидки
# и пробный период (последние отсеиваются отдельной проверкой контекста).
_PRODUCT_SUBSCRIPTION_PATTERNS = (
    re.compile(r"\bsubscription\s+(?:is|costs?|prices?|at)\s*[$€£\d]", re.I),
    re.compile(r"\bsubscription\s+price\b", re.I),
    re.compile(r"\b(?:monthly|yearly|annual)\s+subscription\s+(?:is|costs?)", re.I),
    re.compile(r"\bmembership\s+(?:is|costs?|prices?|at)\s*[$€£\d]", re.I),
    re.compile(r"\bmembership\s+(?:fee|price)\b", re.I),
    re.compile(r"подписка\s+(?:стоит|составляет|приходится|приходит|costs|prices?)\s*[$€£\d]", re.I),
    re.compile(r"цена\s+подписки", re.I),
    re.compile(r"подписку\s+стоит", re.I),
    re.compile(r"членство\s+(?:стоит|составляет|приходится|приходит|costs|prices?)\s*[$€£\d]", re.I),
    re.compile(r"цена\s+членства", re.I),
)

# --- Распознавание роли тарифа/членства с названием между термином и
# признаком стоимости (дополнение к разделу 4, подтверждено аудитом
# SHA 20b45ca: Reading Eggs «подписка Reading Eggs стоит 9,99 фунтов» и
# Mystery Science «школьное членство стоит 2199 долларов» не ловились
# шаблоном, потому что название стояло между существительным и глаголом).
# Стем «членств» покрывает все падежи (членство/членства/членствам);
# стем «подписк» — подписка/подписки/подписку.
_TARIFF_TERM_RE = re.compile(r"\b(?:subscription|membership)\b|подписк|членств", re.I)
_COST_MARKER_RE = re.compile(
    r"\b(?:is|costs?|prices?|runs?|at)\b|стоит|составляет|приходится|приходит",
    re.I,
)
_AMOUNT_RE = re.compile(r"[$€£]|\d", re.I)

# Прямая форма цены тарифа: «цена подписки/членства — сумма»,
# «subscription/membership price — $X».
_PRICE_OF_TARIFF_RE = re.compile(
    r"\b(?:subscription|membership)\s+(?:price|fee)\b"
    r"|\bprice\s+of\s+(?:the\s+)?(?:subscription|membership)\b"
    r"|цена\s+(?:подписки|членства)",
    re.I,
)

# Слова в окне между термином тарифа и признаком стоимости, которые делают
# окно непродуктовым: пожертвования, доставка, скидки, пробный период.
_NON_PRODUCT_WINDOW_RE = re.compile(
    r"\b(?:trial|пробн|shipping|delivery|доставк|пожертвован|donat|скидк|discount|"
    r"grant|стипенди|refund|возврат|giveaways?|newsletter|рассылк)",
    re.I,
)
# Пробный период ДО термина тарифа (trial subscription / пробная подписка).
_TRIAL_PREFIX_RE = re.compile(r"\btrial\b|пробн", re.I)

# Распространённые аббревиатуры: точка внутри них НЕ разрывает предложение.
_ABBREVIATIONS = frozenset({
    "e.g", "i.e", "u.s", "dr", "mr", "mrs", "ms", "inc", "ltd", "co",
    "etc", "vs", "approx", "dept", "est", "no", "fig", "al", "jr", "sr",
    "st", "ave", "blvd", "ph.d", "b.a", "m.a", "cf", "resp",
})

# Максимальная длина окна между термином тарифа и признаком стоимости
# (название продукта/тарифа/аудитории). Граница предложения всегда
# ограничивает окно — кап — только защита от бесконечного сканирования.
_TARIFF_WINDOW_MAX = 80


def _sentence_boundary(text: str, pos: int) -> int:
    """Индекс границы предложения после pos (или len(text)).

    Точка — граница предложения, если за ней идёт пробел/конец и это НЕ
    десятичная точка (9.99, .99) и НЕ аббревиатура (e.g., u.s., inc.).
    Аббревиатуры с точкой внутри слова не разрывают окно, когда их точка
    не завершает предложение.
    """
    n = len(text)
    i = pos
    while i < n:
        ch = text[i]
        if ch in "!?\n":
            return i
        if ch == ".":
            prev = text[i - 1] if i > 0 else ""
            nxt = text[i + 1] if i + 1 < n else ""
            # Десятичная точка: 9.99, .99, $9.99.
            if (prev.isdigit() and nxt.isdigit()) or nxt.isdigit():
                i += 1
                continue
            # Точка + пробел/конец — граница предложения.
            if not nxt or nxt.isspace():
                # Аббревиатура: слово до точки — в списке аббревиатур.
                tok_m = re.search(r"([A-Za-z.]+)\s*$", text[:i])
                if tok_m:
                    tok = tok_m.group(1).rstrip(".").lower()
                    if tok in _ABBREVIATIONS:
                        i += 1
                        continue
                return i
        i += 1
    return n


def product_tariff_price_match(text: str) -> bool:
    """Роль подтверждённой цены тарифа/членства самого продукта.

    Термин тарифа (subscription / membership / подписка / членство) и
    признак стоимости (is / costs / prices / at / стоит / составляет +
    сумма с валютой) могут отделяться названием продукта, тарифа или
    аудитории в пределах одного простого предложения (без привязки к
    конкретным брендам). Не срабатывает, когда область между термином и
    признаком стоимости содержит пожертвования, доставку, скидки или пробный
    период — такие формулировки не подтверждают цену самого продукта.
    Упоминания доставки/пробного периода ПОСЛЕ приведённой цены возможны и
    не отменяют подтверждённую цену тарифа.
    """
    if not text:
        return False
    # Прямая форма «цена подписки/членства — сумма».
    for m in _PRICE_OF_TARIFF_RE.finditer(text):
        sent = text[m.end():_sentence_boundary(text, m.end())]
        if _AMOUNT_RE.search(sent[:40]):
            return True
    for m in _TARIFF_TERM_RE.finditer(text):
        # Пробный период перед термином тарифа — не регулярная подписка.
        prefix = text[max(0, m.start() - 40):m.start()]
        if _TRIAL_PREFIX_RE.search(prefix):
            continue
        # Окно после термина: до границы предложения, максимум 80 символов.
        start = m.end()
        window = text[start:_sentence_boundary(text, start)]
        if len(window) > _TARIFF_WINDOW_MAX:
            window = window[:_TARIFF_WINDOW_MAX]
        # Признак стоимости + сумма в окне. Фильтр не-продуктовых слов
        # применяется к ОБЛАСТИ МЕЖДУ термином и признаком стоимости —
        # именно там должно стоять название продукта/тарифа/аудитории.
        for cm in _COST_MARKER_RE.finditer(window):
            gap = window[:cm.start()]
            if _NON_PRODUCT_WINDOW_RE.search(gap):
                continue
            if _AMOUNT_RE.search(window[cm.end():]):
                return True
    return False

# Роль product_one_time: подтверждённая разовая цена самого продукта.
# Требует контекста продукта: общая формулировка «the price is $10»
# без объекта не подтверждает цену самого продукта.
_PRODUCT_ONE_TIME_PATTERNS = (
    re.compile(r"\bone[- ]?time\s+(?:purchase|price|fee)\b", re.I),
    re.compile(r"\bpurchase\s+(?:price|cost)\b", re.I),
    re.compile(
        r"\b(?:product|service|plan|subscription)\s+"
        r"(?:price|cost)\s+(?:is|of)?\s*[$€£]",
        re.I),
    re.compile(r"\bproduct\s+costs?\s*[$€£]\d", re.I),
    re.compile(r"единоразов(?:ая|ое)\s+(?:оплат|цена|покупк)", re.I),
    re.compile(r"разовая\s+оплата", re.I),
)

# Явное отрицание бесплатности самого продукта.
_NEGATED_PRODUCT_FREE_PATTERNS = (
    re.compile(r"\bisn'?t\s+a\s+free\s+program\b", re.I),
    re.compile(r"\bis\s+not\s+a\s+free\s+program\b", re.I),
    re.compile(r"\bnot\s+a\s+free\s+program\b", re.I),
    re.compile(r"\bnot\s+free\s+to\s+use\b", re.I),
    re.compile(r"не\s+бесплатная\s+программа", re.I),
    re.compile(r"не\s+бесплатный\s+продукт", re.I),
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


# Именованный платный тариф: название тарифа + ненулевая цена + явный период оплаты.
# Используется ТОЛЬКО для freemium при уже подтверждённом бесплатном тарифе того же элемента.
# Общее правило «$N per month» (paid_weak) НЕ меняется: см. test_period_with_per_or_slash_*.
_NAMED_TIER_NAME_RE = re.compile(r"\b(?:pro|business|plus|premium|team|enterprise)\b", re.I)
_NAMED_TIER_PRICE_RE = re.compile(r"\$\s*[1-9]|\b[1-9]\d*(?:[.,]\d+)?\s*(?:долл\w*|dollars?|usd)\b", re.I)
_NAMED_TIER_PERIOD_RE = re.compile(
    r"billed\s+(?:yearly|monthly|annually)\b"
    r"|per\s+user\s*(?:/|per\s+)\s*(?:month|year)\b"
    r"|/\s*user\s*/\s*(?:month|year)\b"
    r"|\bв\s+месяц\b|\bв\s+год\b"
    r"|ежегодн\w*\s+выставлен\w*\s+счет\w*|ежемесячн\w*\s+оплат\w*",
    re.I,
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


def _signals_of(text: str) -> dict:
    """Сигналы цены из произвольного текста (цитата или утверждение)."""
    return _classify_claim({"statement": text})


# === Кросс-языковой допуск (русский перевод цитаты) ===
# Утверждение может быть переводом англоязычной цитаты. Сигналы ценовой роли
# распознаются по английским шаблонам, поэтому русскую формулировку перед
# извлечением сигналов переводим к тем же ценовым терминам. Применяется ТОЛЬКО
# когда утверждение и цитата на разных языках; пара одного языка не меняется.
_CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_RU_PRICE_TERMS = (
    (re.compile(r"(\d+(?:[.,]\d+)*)\s*(?:долларов\w*|доллар\w*)(?:\s+сша)?", re.I), r"$\1"),
    (re.compile(r"(\d+(?:[.,]\d+)*)\s*фунт\w*", re.I), r"£\1"),
    (re.compile(r"(\d+(?:[.,]\d+)*)\s*евро", re.I), r"€\1"),
    (re.compile(r"в\s+месяц\w*|ежемесячн\w*|/\s*мес\w*", re.I), " /month "),
    (re.compile(r"в\s+год\w*|ежегодн\w*", re.I), " /year "),
    (re.compile(r"единовременн\w*\s+(?:покупк\w*|оплат\w*)|разов\w*\s+(?:покупк\w*|оплат\w*)", re.I),
     " one-time purchase "),
    (re.compile(r"подписк\w*", re.I), " subscription "),
    (re.compile(r"членств\w*", re.I), " membership "),
    (re.compile(r"стоимост\w*|стоят\b|стоит\b|составляет\b|по\s+цене|цен[аеуы]\b", re.I), " costs "),
)


def _is_cyrillic_text(text: str) -> bool:
    return len(_CYRILLIC_RE.findall(text)) > len(_LATIN_RE.findall(text))


def _cross_language_signal_text(text: str, other: str) -> str:
    """Текст для извлечения сигналов: русский текст против латинской пары
    переводится к ценовым терминам. Пары одного языка возвращаются как есть.
    """
    if not _is_cyrillic_text(text) or _is_cyrillic_text(other) or not _LATIN_RE.search(other):
        return text
    out = text
    for pattern, repl in _RU_PRICE_TERMS:
        out = pattern.sub(repl, out)
    return re.sub(r"\s+", " ", out).strip()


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

    # Кросс-языковой допуск: русский перевод цитаты сравнивается по тем же
    # ценовым ролям, что и англоязычная пара (см. _cross_language_signal_text).
    q = _signals_of(_cross_language_signal_text(quote_norm, statement_norm))
    s = _signals_of(_cross_language_signal_text(statement_norm, quote_norm))

    negated_free = _has_any(_NEGATED_FREE_PATTERNS, quote_norm)
    q_free = q["free"]
    q_free_scoped = q["free_scoped"]
    q_mandatory = q["mandatory_payment"]
    q_paid_plans = q["paid_plans"]
    q_paid_features = q["paid_features"]
    q_paid_weak = q["paid_weak"]
    q_trial = q["trial"]
    # Дефект 2: новые смысловые роли.
    q_product_subscription = q["product_subscription"]
    q_product_one_time = q["product_one_time"]
    q_negated_product_free = q["negated_product_free"]
    q_product_paid = (
        q_product_subscription or q_product_one_time or q_negated_product_free)
    q_has_info = bool(
        q_free or q_free_scoped or q_mandatory or q_paid_plans
        or q_paid_features or q_paid_weak or q_trial
        or q_product_paid
    )
    if not q_has_info:
        # Цитата без ценовой информации — не доказательство.
        return SEMANTIC_INSUFFICIENT

    s_free = s["free"]
    s_free_scoped = s["free_scoped"]
    s_mandatory = s["mandatory_payment"]
    s_paid_plans = s["paid_plans"]
    s_paid_features = s["paid_features"]
    # Дефект 2: новые смысловые роли.
    s_product_subscription = s["product_subscription"]
    s_product_one_time = s["product_one_time"]
    s_negated_product_free = s["negated_product_free"]
    s_product_paid = (
        s_product_subscription or s_product_one_time or s_negated_product_free)
    s_asserts_free = s_free or s_free_scoped

    # Негация бесплатности в цитате.
    if negated_free:
        if s_asserts_free:
            return SEMANTIC_CONTRADICTED
        if s_mandatory and q_mandatory:
            return SEMANTIC_ENTAILED
        if s_product_paid and q_product_paid:
            # Утверждение платности (отрицание бесплатности / цена
            # продукта) подтверждается цитатой с той же ролью.
            return SEMANTIC_ENTAILED
        return SEMANTIC_INSUFFICIENT

    # Противоречия.
    if s_asserts_free and q_mandatory:
        return SEMANTIC_CONTRADICTED
    if s_mandatory and q_free:
        return SEMANTIC_CONTRADICTED
    if s_product_paid and q_free and not q_product_paid:
        # Утверждение платности продукта, цитата — бесплатный продукт.
        return SEMANTIC_CONTRADICTED

    # Утверждение mandatory_payment.
    if s_mandatory:
        # Оплата обязательна следует только из обязательной оплаты.
        if q_mandatory:
            return SEMANTIC_ENTAILED
        # Наличие платных тарифов НЕ доказывает обязательность оплаты.
        return SEMANTIC_INSUFFICIENT

    # Утверждение платности самого продукта (цена подписки/разовой
    # оплаты или отрицание бесплатности продукта).
    if s_product_paid:
        # Платность продукта следует из цитаты с той же ролью
        # (цена продукта или отрицание его бесплатности).
        if q_product_paid:
            return SEMANTIC_ENTAILED
        # Цитата с обязательной оплатой также подтверждает платность.
        if q_mandatory:
            return SEMANTIC_ENTAILED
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


_SAVED_VERDICT_KEYS = ("semanticAssessment", "semantic_verdict")
# "not_provided" — признак отсутствия вердикта конвейера, а не вердикт.
_NO_SAVED_VERDICT = {"", "not_provided"}


def _saved_semantic_verdict(fact: dict):
    """Сохранённый вердикт основного конвейера или None, если его не передали."""
    for key in _SAVED_VERDICT_KEYS:
        val = str(fact.get(key) or "").strip().lower()
        if val not in _NO_SAVED_VERDICT:
            return val
    return None


def _claim_is_admissible(fact: dict) -> bool:
    """Пригодность claim для классификации: доказательная цепочка.

    Требуются все три условия (контракт ценового утверждения):
    1. evidenceClass == "fact" — claim прошёл gate проверки цитаты
       (exact/normalized_exact/multi_span; fuzzy не принимается).
    2. Непустая цитата: _claim_quote_text(fact) берёт excerpt или quote
       и требует непустую строку после strip().
    3. Семантический вердикт == "entailed". Источник вердикта:
       - сохранённый вердикт основного конвейера (поле semanticAssessment
         или semantic_verdict), если он передан;
       - локальный semantic_verifier(statement, quote) только как fallback,
         когда сохранённого вердикта в fact нет.

    Точное совпадение цитаты (exact/normalized_exact/multi_span)
    подтверждает только наличие цитаты на странице, НЕ семантическую
    истинность утверждения. Поэтому evidenceClass == "fact" сам по себе
    недостаточен: без семантического подтверждения claim не участвует
    в классификации цены. Claims с evidenceClass "experience"/"inference"
    или без evidenceClass — не доказательство.
    """
    if str(fact.get("evidenceClass") or "").strip() != _EVIDENCE_FACT:
        return False
    quote = _claim_quote_text(fact)
    if not quote:
        # Цитата отсутствует (пустые excerpt и quote).
        return False
    saved = _saved_semantic_verdict(fact)
    if saved is not None:
        return saved == SEMANTIC_ENTAILED
    semantic_status = semantic_verifier(
        str(fact.get("statement") or ""), quote
    )
    return semantic_status == SEMANTIC_ENTAILED


def _classify_claim(fact: dict) -> dict:
    """Классифицирует один pricing-claim.

    Возвращает словарь сигналов:
    {"free", "free_scoped", "trial", "mandatory_payment",
     "paid_plans", "paid_features", "paid_weak", "shipping",
     "scholarship_or_grant", "product_subscription", "product_one_time",
     "negated_product_free"}.

    free=True только при подтверждённой бесплатности ВСЕГО продукта/доступа
    (whole-product-объект или общий free без scope-объекта). free_scoped=True
    при бесплатности части продукта (scope-объект без whole-product-объекта).

    Платные сигналы по приоритету (первый совпавший):
    mandatory_payment > paid_plans > paid_features > paid_weak.

    Смысловые роли (Дефект 2): shipping/trial/scholarship_or_grant НЕ
    классифицируют продукт как free. product_subscription/product_one_time
    — подтверждённая цена самого продукта → платность.
    negated_product_free — явное отрицание бесплатности продукта → платность.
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
        "shipping": False,
        "non_product_free": False,
        "scholarship_or_grant": False,
        "product_subscription": False,
        "product_one_time": False,
        "negated_product_free": False,
        "named_paid_tier": False,
    }

    if _has_any(_TRIAL_PATTERNS, text):
        signals["trial"] = True

    # Смысловые роли (не классифицируют продукт как free).
    if _has_any(_SHIPPING_PATTERNS, text):
        signals["shipping"] = True
    if _has_any(_NON_PRODUCT_FREE_PATTERNS, text):
        signals["non_product_free"] = True
    if _has_any(_SCHOLARSHIP_PATTERNS, text):
        signals["scholarship_or_grant"] = True
    # Роль тарифа/членства: цена самого продукта с разрешением названия
    # между термином тарифа и признаком стоимости (без срабатывания на
    # пожертвования, доставку, скидки, пробный период).
    if product_tariff_price_match(text):
        signals["product_subscription"] = True
    if _has_any(_PRODUCT_ONE_TIME_PATTERNS, text):
        signals["product_one_time"] = True
    if _has_any(_NEGATED_PRODUCT_FREE_PATTERNS, text):
        signals["negated_product_free"] = True
    # Именованный платный тариф с ценой и периодом оплаты (см. _NAMED_TIER_*).
    if (_NAMED_TIER_NAME_RE.search(text) and _NAMED_TIER_PRICE_RE.search(text)
            and _NAMED_TIER_PERIOD_RE.search(text)):
        signals["named_paid_tier"] = True

    # «Tax-Free Childcare» — льгота на оплату ухода, а не бесплатный продукт:
    # фраза убирается из проверки free и даёт только scope.
    free_text = _TAX_FREE_SCHEME_RE.sub(" ", text)
    # Неценовые конструкции (доставка / возврат / беспроцентная рассрочка)
    # исключаются до определения free; остальной текст claim не трогается.
    free_text = _NON_PRICE_FREE_RE.sub(" ", free_text)
    if _TAX_FREE_SCHEME_RE.search(text) and not _has_any(_FREE_PATTERNS, free_text):
        signals["free_scoped"] = True
    free_hit = _has_any(_FREE_PATTERNS, free_text)
    if free_hit:
        # «free trial» / «пробный период» / «try it free for the first
        # month» — не бесплатность продукта.
        # Временный бесплатный доступ со сроком удаляется целиком до
        # остальных правил (см. _TEMP_FREE_ACCESS_PATTERNS).
        temp_stripped = free_text
        for _pat in _TEMP_FREE_ACCESS_PATTERNS:
            temp_stripped = _pat.sub(" ", temp_stripped)
        rest = re.sub(
            r"\bfree\s+trial\b|\btry\s+it\s+free\b"
            r"|\bfree\s+for\s+(?:the\s+)?(?:first\s+\w+\s+|[0-9]+\s*day)"
            r"|пробн\w*\s+период|пробный\s+период",
            " ",
            temp_stripped,
        )
        if _has_any(_FREE_PATTERNS, rest):
            # Дефект 2: free-сигнал, связанный только с доставкой
            # («free shipping», «free express shipping», «free delivery»,
            # «бесплатная доставка») — не подтверждает бесплатный продукт.
            rest_no_shipping = re.sub(
                r"\bfree[\s-]+" + _EN_SHIPPING_MODIFIERS + r"(?:shipping|delivery)\b"
                r"|(?:shipping|delivery)\s+(?:is\s+)?free\b"
                r"|бесплатн\w*\s+(?:экспресс[- ])?доставка|доставка\s+(?:бесплатн\w*|free)",
                " ",
                rest,
                flags=re.I,
            )
            # Не-продуктовые упоминания: free giveaways / giveaway / newsletter.
            rest_no_non_product = re.sub(
                r"\bfree\s+giveaways?\b|\bgiveaways?\b|\bnewsletter\b"
                r"|бесплатн\w*\s+(?:розыгрыш\w*|раздач\w*)",
                " ",
                rest_no_shipping,
                flags=re.I,
            )
            # Дефект 2: free-сигнал, связанный только со стипендией/грантом
            # («free scholarships») — не подтверждает бесплатный тариф
            # самого продукта.
            rest_no_grant = re.sub(
                r"\bfree\s+scholarships?\b|\bfree\s+grants?\b"
                r"|\bfinancial\s+aid\s+(?:is\s+)?(?:free|available)\b"
                r"|бесплатн\w*\s+стипенди\w*|бесплатн\w*\s+гранты?\b",
                " ",
                rest,
            )
            only_shipping_free = (
                signals["shipping"]
                and not _has_any(_FREE_PATTERNS, rest_no_shipping))
            only_non_product_free = (
                signals["non_product_free"]
                and not _has_any(_FREE_PATTERNS, rest_no_non_product))
            only_grant_free = (
                signals["scholarship_or_grant"]
                and not _has_any(_FREE_PATTERNS, rest_no_grant))
            if only_shipping_free or only_non_product_free or only_grant_free:
                # Free-сигнал относится только к доставке / giveaway /
                # newsletter / стипендии → не бесплатный продукт.
                signals["free"] = False
                signals["free_scoped"] = False
            else:
                # Объект, на который направлен free-сигнал, проверяется по
                # всему тексту claim: whole-продукт берёт приоритет над
                # scoped (часть продукта).
                has_whole = _has_any(_WHOLE_PRODUCT_PATTERNS, free_text)
                has_scope = _has_any(_SCOPE_PATTERNS, free_text)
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

    # Отрицание бесплатности продукта перекрывает free-сигнал в той же
    # цитате: «isn't a free program» содержит «free», но это отрицание,
    # а не подтверждение бесплатности продукта (кейс Reading Eggs).
    if signals["negated_product_free"]:
        signals["free"] = False

    return signals


def _trusted_price_tier(facts: list, pre_filtered: bool = False) -> str | None:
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

    pre_filtered=True: facts уже прошли _admissible_pricing_claims()
    (повторная проверка допустимости пропускается). По умолчанию facts —
    сырой список, и допустимость проверяется здесь (обратная совместимость).
    """
    trusted = []
    for f in (facts or []):
        if not isinstance(f, dict):
            continue
        if str(f.get("category") or "") != "pricing":
            continue
        if not pre_filtered and not _claim_is_admissible(f):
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
        elif s["free"] and (
            s["paid_plans"] or s["paid_features"]
            or s["product_subscription"] or s["product_one_time"]
            or s["negated_product_free"]
        ):
            # Бесплатный тариф самого продукта + подтверждённая цена
            # подписки/разовой оплаты или отрицание бесплатности → freemium.
            evidence_tier = "freemium"
        elif s["free"]:
            evidence_tier = "free"
        elif (
            s["product_subscription"] or s["product_one_time"]
            or s["negated_product_free"]
        ):
            # Подтверждённая цена самого продукта или отрицание
            # бесплатности — платный продукт.
            evidence_tier = "paid"
        else:
            # Только платные тарифы/функции, scoped-free, shipping,
            # trial, scholarship_or_grant или недостаточные сведения —
            # недостаточно для price_tier.
            evidence_tier = "unknown"

        if tier != evidence_tier:
            # Несогласованность price_tier и доказательств.
            return "unknown"
        trusted.append(tier)

    # Несколько подтверждённых, но противоречащих price_tier.
    if len(set(trusted)) > 1:
        return "unknown"

    return trusted[0] if trusted else None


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
        "shipping": False,
        "scholarship_or_grant": False,
        "product_subscription": False,
        "product_one_time": False,
        "negated_product_free": False,
        "named_paid_tier": False,
    }
    for fact in pricing:
        s = _classify_claim(fact)
        for key in signals:
            signals[key] = signals[key] or s[key]
    # product_paid: подтверждённая цена самого продукта (подписка,
    # разовая оплата) или явное отрицание бесплатности продукта.
    signals["product_paid"] = (
        signals["product_subscription"]
        or signals["product_one_time"]
        or signals["negated_product_free"]
    )
    return signals


def _classify_from_signals(signals: dict) -> str:
    """Итоговая категория по агрегированным сигналам доказательств.

    Единственный источник итоговой классификации. price_tier здесь
    не участвует — он может лишь наложить вето на результат.

    Смысловые роли (Дефект 2):
    - shipping/trial/scholarship_or_grant НЕ классифицируют продукт
      как free;
    - подтверждённая цена самого продукта (product_subscription /
      product_one_time) или явное отрицание бесплатности продукта
      (negated_product_free) дают paid;
    - free + product_paid → freemium (бесплатный тариф самого продукта
      плюс подтверждённая цена).
    """
    # Противоречие: подтверждённый бесплатный продукт + обязательная оплата.
    if signals["free"] and signals["mandatory_payment"]:
        return "unknown"

    # Обязательная оплата за использование — платный продукт.
    if signals["mandatory_payment"]:
        return "paid"

    # Подтверждённая цена самого продукта или отрицание его бесплатности.
    if signals["product_paid"]:
        if signals["free"]:
            # Бесплатный тариф самого продукта + подтверждённая цена
            # подписки/разовой оплаты → freemium.
            return "freemium"
        return "paid"

    # Бесплатный продукт/доступ.
    if signals["free"]:
        if signals["paid_plans"] or signals["paid_features"]:
            # Бесплатный доступ + платные функции/тарифы → freemium.
            return "freemium"
        # Бесплатный тариф + именованный платный тариф с ценой и периодом оплаты → freemium.
        if signals.get("named_paid_tier"):
            return "freemium"
        return "free"

    # Бесплатность только части продукта — не бесплатный продукт.
    if signals["free_scoped"]:
        return "unknown"

    # Только наличие платных тарифов/функций — не платный продукт.
    # Наличие платных тарифов НЕ доказывает обязательную оплату.
    # shipping/trial/scholarship_or_grant сами по себе не дают free.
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
    explicit = _trusted_price_tier(pricing, pre_filtered=True)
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

    Противоречие «подтверждённая бесплатность всего продукта + подтверждённая
    обязательная оплата» → unknown, независимо от slug, обрабатывает
    _classify_from_signals() внутри classify_price(): это тот же набор
    допустимых claims и те же агрегированные сигналы, поэтому отдельная
    предварительная агрегация здесь не нужна.

    Запрещён дефолт paid.
    """
    return classify_price(facts)


# === Стадийная классификация (CHECK-10, п. 4):
# (1) фактический тип продукта -> (2) kind -> (3) цена ->
# (4) категория активного профиля -> (5) карточка и бейджи ->
# (6) проверка перед экспортом.

_PHYSICAL_PRODUCT_RE = re.compile(
    r"\b(?:physical\s+(?:product|goods|kit|kits|book|books|toy|toys)|craft\s+kits?|"
    r"activity\s+kits?|paint\s+your\s+own|lip\s+balms?|body\s+scrubs?|rocks?\s+kit|"
    r"dispatched|mainland\s+uk\s+delivery|next\s+day\s+delivery|free\s+express\s+shipping|"
    r"box\s+of\s+toys|subscription\s+box|orders?\s+over|физическ\w+\s+товар\w*|"
    r"набор\w*\s+для\s+творчеств\w*|игрушк\w*|доставк\w*\s+заказ\w*)\b",
    re.I,
)
_AI_SERVICE_RE = re.compile(
    r"\b(?:ai\s+(?:assistant|video|voice|image|generator|tool|service|avatar|dubbing)|"
    r"text[- ]to[- ]speech|lip[- ]sync|llm|machine\s+learning\s+api|"
    r"нейросет\w*|ии[- ]сервис|ии[- ]генератор)\b",
    re.I,
)
_DIGITAL_APP_RE = re.compile(
    r"\b(?:mobile\s+app|ios\s+app|android\s+app|app\s+store|google\s+play|"
    r"web\s+app|online\s+platform|learning\s+platform|parental\s+control|"
    r"saas|browser\s+extension|приложени\w*|онлайн[- ]платформ\w*)\b",
    re.I,
)
_ALLOWED_CONTRACT_KINDS = ("tool", "ai_service", "automation_platform")


def classify_product_type(raw: dict | None, facts: list | None) -> dict:
    """Stage 1: evidence-based actual product type with contradiction rules.

    Signals are collected from item metadata (name, summary/editorial) and
    verified facts (statement + quote). Contradictory equal-weight signals
    resolve conservatively to 'unknown' instead of defaulting to 'ai_service'.
    """
    raw = raw if isinstance(raw, dict) else {}
    texts = [
        str(raw.get("name") or raw.get("itemName") or ""),
        str((raw.get("editorial") or {}).get("lead") or raw.get("summary") or ""),
    ]
    for f in (facts or []):
        if isinstance(f, dict):
            texts.append(str(f.get("statement") or ""))
            texts.append(str(f.get("quote") or ""))
    blob = " ".join(t for t in texts if t)
    phys_hits = len(_PHYSICAL_PRODUCT_RE.findall(blob))
    ai_hits = len(_AI_SERVICE_RE.findall(blob))
    app_hits = len(_DIGITAL_APP_RE.findall(blob))
    scores = {
        "physical_product": phys_hits,
        "ai_service": ai_hits,
        "digital_app": app_hits,
    }
    best_type, best_score = max(scores.items(), key=lambda kv: kv[1])
    if best_score == 0:
        return {
            "product_type": "unknown",
            "scores": scores,
            "conflict": False,
            "evidence_rule": "no_product_type_signals",
        }
    tied = [k for k, v in scores.items() if v == best_score]
    if len(tied) > 1:
        return {
            "product_type": "unknown",
            "scores": scores,
            "conflict": True,
            "tied_types": sorted(tied),
            "evidence_rule": "contradictory_equal_signals_fail_closed",
        }
    if best_type == "physical_product" and ai_hits > 0 and ai_hits >= phys_hits * 0.5:
        return {
            "product_type": "unknown",
            "scores": scores,
            "conflict": True,
            "tied_types": ["ai_service", "physical_product"],
            "evidence_rule": "material_physical_vs_ai_conflict",
        }
    return {
        "product_type": best_type,
        "scores": scores,
        "conflict": False,
        "evidence_rule": f"dominant_evidence_{best_type}",
    }


def resolve_item_kind(product_type: str, raw: dict | None = None) -> str:
    """Stage 2: map actual product_type to contract-valid ItemKind.

    src/lib/contracts.ts restricts ItemKind to:
      {"tool", "ai_service", "automation_platform"}.
    Physical goods and non-AI products MUST NOT be labeled 'ai_service'.
    """
    if product_type == "ai_service":
        return "ai_service"
    if product_type in {"physical_product", "digital_app", "unknown"}:
        return "tool"
    existing = str((raw or {}).get("kind") or "").strip()
    if existing in _ALLOWED_CONTRACT_KINDS and existing != "ai_service":
        return existing
    return "tool"


def validate_category_for_profile(category: str, profile_tabs: list | None,
                                  *, stage: str = "card") -> dict:
    """Stage 4/6: verify category belongs to the active profile tab set."""
    allowed = {
        str(t.get("key") or "").strip().lower()
        for t in (profile_tabs or [])
        if isinstance(t, dict) and str(t.get("key") or "").strip()
    }
    cat_norm = str(category or "").strip().lower()
    if not allowed:
        return {"valid": bool(cat_norm), "category": cat_norm, "stage": stage, "reason": "no_profile_tabs_constraint"}
    if cat_norm in allowed:
        return {"valid": True, "category": cat_norm, "stage": stage, "reason": "category_in_active_profile"}
    return {
        "valid": False,
        "category": cat_norm,
        "allowed": sorted(allowed),
        "stage": stage,
        "reason": f"category_not_in_active_profile:{cat_norm}",
    }


def resolve_profile_category(raw: dict | None, facts: list | None,
                             product_type: str,
                             profile_tabs: list | None) -> str:
    """Stage 4: resolve category inside the active profile tab set.

    - If an explicit category is already set on raw/card, preserve it verbatim
      so Stage 4/6 validation rejects out-of-profile categories (e.g. 'shorts'
      in kids-products) instead of silently masking them.
    - If unset and profile_tabs are configured, score declarative tab keywords
      against slug/name/lead/capability facts; fallback uses physical_product ->
      'toys', then 'family', then first configured tab — NEVER SaaS 'shorts'.
    """
    raw = raw if isinstance(raw, dict) else {}
    explicit = re.sub(r"[^a-z0-9-]+", "-", str(raw.get("category") or "").strip().lower()).strip("-")
    if explicit and explicit not in {"general", "other", "saas", "tool", "ai"}:
        return explicit
    tabs = [t for t in (profile_tabs or []) if isinstance(t, dict) and str(t.get("key") or "").strip()]
    if not tabs:
        return explicit
    tab_keys = {str(t["key"]).strip().lower() for t in tabs}
    slug = str(raw.get("slug") or "").lower()
    name = str(raw.get("name") or raw.get("itemName") or "").lower()
    lead = str((raw.get("editorial") or {}).get("lead") or "").lower()
    head = f"{slug} {name} {lead}"
    caps = " ".join(
        f"{f.get('statement', '')} {f.get('quote', '')}"
        for f in (facts or [])
        if isinstance(f, dict) and f.get("category") == "capability"
    ).lower()
    best_key, best_score = None, 0
    for tab in tabs:
        kws = [str(kw).lower() for kw in (tab.get("keywords") or []) if str(kw).strip()]
        if not kws:
            continue
        score = sum(head.count(kw) for kw in kws) * 3 + sum(caps.count(kw) for kw in kws)
        if score > best_score:
            best_key, best_score = str(tab["key"]).strip().lower(), score
    if best_key:
        return best_key
    if product_type == "physical_product" and "toys" in tab_keys:
        return "toys"
    if "family" in tab_keys:
        return "family"
    return str(tabs[0]["key"]).strip().lower()


SEMANTIC_MODES = ("off", "shadow", "live")
SHADOW_SIDECAR = "semantic-attributes-shadow.json"
_GENERIC_CATEGORIES = {"general", "other", "saas", "tool", "ai"}


def semantic_mode() -> str:
    """Режим семантического классификатора; по умолчанию и при неверном значении — off."""
    value = (os.environ.get("MC_SEMANTIC_ATTRIBUTES") or "off").strip().lower()
    return value if value in SEMANTIC_MODES else "off"


def _category_key(value) -> str:
    """Нормализация категории так же, как в resolve_profile_category."""
    return re.sub(r"[^a-z0-9-]+", "-", str(value or "").strip().lower()).strip("-")


def _tab_keys(profile_tabs: list | None) -> set:
    return {
        str(t.get("key") or "").strip().lower()
        for t in (profile_tabs or [])
        if isinstance(t, dict) and str(t.get("key") or "").strip()
    }


def _semantic_outcome(name: str, raw_in: dict, facts: list | None,
                      profile_tabs: list | None) -> dict:
    """Ленивый импорт research.* — только в shadow/live. Любой сбой → откат."""
    try:
        from research import semantic_attribute_classifier as sac
    except Exception as exc:
        return {"source": "fallback", "model": None,
                "reason": f"import_{type(exc).__name__}", "answer": None, "accepted": {}}
    try:
        admissible = [f for f in (facts or []) if isinstance(f, dict) and _claim_is_admissible(f)]
        tabs = [t for t in (profile_tabs or []) if isinstance(t, dict)]
        return sac.resolve_semantic_attributes(name, admissible, tabs)
    except Exception as exc:
        return {"source": "fallback", "model": None,
                "reason": f"error_{type(exc).__name__}", "answer": None, "accepted": {}}


def _apply_semantic(accepted: dict, det_type: str, det_price: str, det_cat: str,
                    explicit_ok: bool, tab_keys: set) -> tuple:
    """Итоговые (type, price, category) при принятых значениях модели."""
    final_type = accepted.get("product_type") or det_type
    final_price = accepted.get("price") or det_price
    final_cat = det_cat
    if tab_keys and accepted.get("category") and not explicit_ok:
        final_cat = accepted["category"]
    return final_type, final_price, final_cat


def _write_shadow_sidecar(run_dir, payload: dict) -> bool:
    if not run_dir:
        return False
    try:
        from scripts.atomic_io import atomic_replace

        blob = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
        return bool(atomic_replace(Path(run_dir) / SHADOW_SIDECAR, blob))
    except Exception:
        return False


def classify_product_pipeline(raw: dict | None, facts: list | None,
                              profile_tabs: list | None = None,
                              category: str | None = None,
                              *, run_dir: str | None = None) -> dict:
    """Run ordered 6-stage classification (product_type -> kind -> price -> category -> badges -> check).

    MC_SEMANTIC_ATTRIBUTES=off (по умолчанию): поведение и выход как без семантики, research.* не импортируется.
    shadow: выход не меняется, сравнение пишется в run_dir/semantic-attributes-shadow.json.
    live: принимаются значения модели с валидным claim_id (см. research/semantic_attribute_classifier.py).
    """
    mode = semantic_mode()
    raw_in = dict(raw) if isinstance(raw, dict) else {}
    if category is not None:
        raw_in["category"] = category
    tab_keys = _tab_keys(profile_tabs)
    explicit = _category_key(raw_in.get("category"))
    if mode == "live" and tab_keys and explicit and explicit not in tab_keys:
        # Невалидная явная категория очищается перед откатом на resolve_profile_category().
        raw_in.pop("category", None)
        explicit = ""

    stage1 = classify_product_type(raw_in, facts)
    det_type = stage1["product_type"]
    det_price = detect_price(raw_in, facts)
    det_cat = resolve_profile_category(raw_in, facts, det_type, profile_tabs)

    sem = None
    if mode != "off":
        name = str(raw_in.get("name") or raw_in.get("itemName") or raw_in.get("slug") or "")
        sem = _semantic_outcome(name, raw_in, facts, profile_tabs)
    accepted = (sem or {}).get("accepted") or {}
    explicit_ok = bool(explicit) and explicit in tab_keys and explicit not in _GENERIC_CATEGORIES
    cand_type, cand_price, cand_cat = _apply_semantic(
        accepted, det_type, det_price, det_cat, explicit_ok, tab_keys)

    if mode == "live" and sem is not None:
        final_type, final_price, resolved_cat = cand_type, cand_price, cand_cat
    else:
        final_type, final_price, resolved_cat = det_type, det_price, det_cat

    kind = resolve_item_kind(final_type, raw_in)
    cat_check = validate_category_for_profile(resolved_cat, profile_tabs, stage="pre_export")
    result = {
        "stage_order": [
            "product_type",
            "kind",
            "price",
            "profile_category",
            "card_and_badges",
            "pre_export_check",
        ],
        "product_type": final_type,
        "product_type_evidence": stage1,
        "kind": kind,
        "price": final_price,
        "price_label": PRICE_LABELS.get(final_price, PRICE_LABELS["unknown"]),
        "category": resolved_cat,
        "category_check": cat_check,
        "ok": cat_check["valid"] and not (final_type == "physical_product" and kind == "ai_service"),
    }

    if mode == "shadow" and sem is not None:
        divergence = {
            "product_type": cand_type != det_type,
            "price": cand_price != det_price,
            "category": cand_cat != det_cat,
        }
        _write_shadow_sidecar(run_dir, {
            "version": 1,
            "mode": "shadow",
            "logical_model": "semantic-attr-v1",
            "source": sem.get("source"),
            "model": sem.get("model"),
            "fallback_reason": sem.get("reason") if sem.get("source") == "fallback" else None,
            "deterministic": {"product_type": det_type, "price": det_price, "category": det_cat},
            "candidate": {"product_type": cand_type, "price": cand_price, "category": cand_cat},
            "accepted": accepted,
            "divergence": divergence,
            "counters": {
                "items": 1,
                "divergent_fields": sum(1 for v in divergence.values() if v),
                "fallbacks": 1 if sem.get("source") == "fallback" else 0,
                "reasons": {str(sem.get("reason")): 1} if sem.get("reason") else {},
            },
        })
    if mode == "live" and sem is not None:
        result["semantic"] = {"source": sem.get("source"), "reason": sem.get("reason")}
    return result
