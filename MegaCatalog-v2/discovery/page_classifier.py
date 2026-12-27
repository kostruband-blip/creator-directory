"""Page Classification — классификация страниц по фактическому содержимому.

Обязательные категории:
- company     — компания и владелец;
- product     — продукты и сервисы;
- capability  — возможности и функции;
- pricing     — цены и тарифы;
- limits      — ограничения;
- audience    — целевая аудитория;
- methodology — методика и образовательный подход;
- research    — исследования и доказательства;
- faq         — вопросы и ответы;
- support     — поддержка;
- terms       — условия использования;
- refund      — возвраты и отмена подписки;
- accessibility — доступность;
- alternative — альтернативы и сравнения;
- other       — остальные страницы.

Категория определяется не только по URL или HTML title, но и по
содержимому. Одна страница может относиться к нескольким категориям.

Классификация не является доказательством (evidence) — она лишь
помечает назначение страницы для research-процесса.
"""

from __future__ import annotations

import re

CATEGORIES = (
    "company", "product", "capability", "pricing", "limits", "audience",
    "methodology", "research", "faq", "support", "terms", "refund",
    "accessibility", "alternative", "other",
)

# Ключевые признаки каждой категории. Значения — regex-patterns.
_SIGNALS = {
    "company": [
        r"\babout us\b", r"\babout our (company|story|team)\b",
        r"\bcompany (story|overview|info)\b", r"\bwho we are\b",
        r"\bfounded in\b", r"\bour story\b", r"\bmission\b",
    ],
    "product": [
        r"\bproducts?\b", r"\bwhat we offer\b", r"\bfeatures?\b",
        r"\bservice(s)?\b", r"\bplatform\b", r"\bsolution",
    ],
    "capability": [
        r"\bhow (it|we|it works)\b", r"\bcapabilit", r"\bfeatures?\b",
        r"\bwhat (can|you can)\b", r"\bfunctionality\b", r"\bhow to use\b",
    ],
    "pricing": [
        r"\bpricing\b", r"\bplans\b", r"\bsubscription\b", r"\bprice",
        r"\bfree trial\b", r"\bbilling\b", r"\bcost", r"\bper month\b",
    ],
    "limits": [
        r"\blimit(s)?\b", r"\brestriction", r"\bnot available\b",
        r"\brequirements?\b", r"\brequire(s)?\b", r"\bprerequisite",
    ],
    "audience": [
        r"\bfor (ages|children|kids|students|parents|teachers)\b",
        r"\btarget (audience|age group)\b", r"\bage group\b",
        r"\bdesigned for\b", r"\bsuitable for\b",
    ],
    "methodology": [
        r"\bmethod(ology)?\b", r"\bhow (we|it) teach\b",
        r"\blearning approach\b", r"\bcurriculum\b", r"\bpedagog",
        r"\bapproach\b", r"\beducational approach\b",
    ],
    "research": [
        r"\bresearch\b", r"\bstudies?\b", r"\bstudies show\b",
        r"\bevidence\b", r"\bproven\b", r"\bstudied\b",
        r"\bacadem", r"\bscience of\b",
    ],
    "faq": [
        r"\bfaq\b", r"\bfrequently asked\b", r"\bquestions?\b",
        r"\banswers?\b",
    ],
    "support": [
        r"\bsupport\b", r"\bhelp (center|centre)\b", r"\bcontact us\b",
        r"\bget (help|support)\b", r"\bcustomer (care|support)\b",
        r"\breach us\b",
    ],
    "terms": [
        r"\bterms? (of|of use|service)\b", r"\bprivacy\b",
        r"\bconditions\b", r"\bacceptance\b", r"\bgdpr\b", r"\bccookie",
    ],
    "refund": [
        r"\brefund", r"\bcancel(lation)?\b", r"\bmoney back\b",
        r"\bcancel (your|the) subscription\b", r"\breturn policy\b",
    ],
    "accessibility": [
        r"\baccessib", r"\bwcag\b", r"\bscreen reader\b",
        r"\bdisabilit", r"\bada compliance\b",
    ],
    "alternative": [
        r"\balternative", r"\bcompare\b", r"\bcompetitor", r"\bvs\.?\b",
        r"\binstead of\b", r"\bbetter than\b",
    ],
}

# Признаки в URL (weak signal, но учитывается при совпадении с содержимым).
_URL_SIGNALS = {
    "pricing": [r"/pricing", r"/price", r"/plans", r"/subscription"],
    "refund": [r"/refund", r"/cancel", r"/billing"],
    "faq": [r"/faq", r"/faqs"],
    "support": [r"/support", r"/help", r"/contact"],
    "terms": [r"/terms", r"/privacy", r"/conditions"],
    "accessibility": [r"/accessibility", r"/accessible"],
    "research": [r"/research", r"/studies", r"/evidence"],
    "methodology": [r"/methodology", r"/method", r"/curriculum",
                    r"/how-it-works", r"/how_we_teach"],
    "company": [r"/about", r"/company", r"/about-us", r"/about-blake",
                r"/about-3p-learning"],
    "product": [r"/products", r"/product"],
    "capability": [r"/features", r"/capabilities", r"/how-it-works"],
    "audience": [r"/audience", r"/ages", r"/for-kids", r"/for-teachers"],
    "limits": [r"/limits", r"/requirements", r"/restrictions"],
    "alternative": [r"/alternative", r"/compare", r"/comparison"],
}

_URL_PATTERNS = {k: [re.compile(p, re.I) for p in v]
                 for k, v in _URL_SIGNALS.items()}
_SIGNAL_PATTERNS = {k: [re.compile(p, re.I) for p in v]
                    for k, v in _SIGNALS.items()}


def classify_page(
    url: str = "",
    title: str = "",
    text: str = "",
) -> dict:
    """Классифицировать страницу по содержимому.

    Возвращает {categories: [...], matched: {cat: [signals]}}.
    Приоритет — содержимое; URL/title — weak signal. Страница без
    признаков любого типа получает категорию "other".
    """
    text_l = (text or "").lower()
    url_l = (url or "").lower()
    title_l = (title or "").lower()

    matched: dict = {}
    for cat, patterns in _SIGNAL_PATTERNS.items():
        hits = [p.pattern for p in patterns if p.search(text_l)]
        if not hits:
            # weak signal: URL или title
            weak = [p.pattern for p in _URL_PATTERNS.get(cat, [])
                    if p.search(url_l)]
            if weak and (title_l and cat in title_l.lower()
                         or weak):
                hits = ["url_signal:" + weak[0]]
        if hits:
            matched[cat] = hits

    if not matched:
        categories = ["other"]
        matched = {"other": ["no_signals"]}
    else:
        categories = sorted(matched.keys(), key=CATEGORIES.index)
    return {"categories": categories, "matched": matched}
