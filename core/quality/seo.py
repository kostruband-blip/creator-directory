#!/usr/bin/env python3
"""SEO & Editorial Reviewer (stage 6 of docs/human-enrichment, spec section 7): is the page useful to a visitor?

It reviews an `enriched` card - the text from the evidence (stage 4, EN/RU/UK) that the page will show - and the
card's page as it is built today. The question (spec 7.1) is not "is the text unique / long / full of keywords" but
"does the visitor learn something concrete that helps to understand the item, compare and decide".

Nine criteria (spec 7.8), each with a score 0-10 (or null = could not be checked), an explanation and the issues
behind it. Everything is measured by fixed rules in Python (spec 7.3: normalisation, fragments, hashes, repeated
sequences, similarity, structure):

  information_value    - how many of the facts a visitor needs (purpose, price, features, ages, languages...) the
                         text really gives (cited facts), minus empty phrases ("easy to use", "wide range of");
  originality          - similarity with the texts of every other card of the catalog (enriched texts and published
                         descriptions; names and numbers removed, 3-word shingles): a near-copy fails;
  content_depth        - filled sections and words; a page with almost nothing is thin. Length is never a goal;
  search_intent_match  - the visitor's questions of this catalog (spec 7.4: the task, the price, the free plan,
                         alternatives, the audience / the age, the language...) that the text answers;
  editorial_quality    - marketing filler, unconfirmed superlatives ("the best for everyone"), invented personal
                         experience ("I tried", "my kids love"), repeated items, a section that does not match its
                         heading, sentences too long to read, the text contradicting itself;
  template_similarity  - sentences that are the same skeleton (name -> X, number -> N) as on other cards: the same
                         intro, the same conclusion, the same list of advantages;
  factual_support      - the result of the Fact Checker (stage 5) for this very text version;
  technical_seo        - the built page (EN, RU, UK): title, description, one H1 with the name, heading order,
                         canonical, hreflang, crawlable (no stray noindex), in the sitemap, JSON-LD valid and about this
                         item, no rating that nothing proves, no conflicting metadata, no broken internal links;
  language_quality     - EN, RU, UK separately (spec 7.7): every item translated, the right alphabet, not left in
                         English, the same numbers, not much shorter / longer than the original, the Fact Checker's
                         translation verdicts.

Statuses (spec 7.10): seo_failed - a critical issue, whatever the average (spec 7.8); seo_human_review - nothing
critical, but a person must decide; seo_warning - issues or a weak criterion; seo_passed. The average is stored for
information only and never decides anything.

An optional independent Gemini review (off by default: "ai_review": false - the daily Gemini limit is spent by the
enrichment and the fact check) may add issues and LOWER the language / editorial / value / intent scores; it can
never raise a score or fail a card on its own word.

The reviewer never writes or rewrites text (spec 7.9): no keywords, FAQ, length, ratings or comparisons are invented;
the recommendations are "research more facts", "remove the filler", "merge or describe the real difference".
Nothing decides publication yet (observe mode): the Quality Controller (stage 7) will.

    python3 core/quality/seo.py run --catalog creators --ids a,b [--pending] [--refresh]
    python3 core/quality/seo.py show creators a
    python3 core/quality/seo.py pages --catalog creators       # technical check of every built card page
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)
import argparse  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import time  # noqa: E402
from urllib.parse import urlsplit  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.append(REPO)
from core.quality import enrich as N  # noqa: E402
from core.quality import evidence as E  # noqa: E402

REVIEWER_VERSION = "seo-1"
PROMPT_VERSION = "seo-1"
DEFAULTS = {"enabled": True, "max_items_per_run": 10, "ai_review": False, "max_gemini_calls_per_run": 0,
            "time_budget_seconds": 300, "min_score": 6, "near_duplicate": 0.6, "similar": 0.4,
            "template_share_fail": 0.5, "template_share_warn": 0.25, "template_min_cards": 2,
            "thin_words": 25, "short_words": 60, "keep_versions": 2}
CRITERIA = E.SEO_CRITERIA
AI_CRITERIA = ("information_value", "search_intent_match", "editorial_quality", "language_quality")
AVERAGE_WEIGHTS = {"information_value": 2, "originality": 1.5, "content_depth": 1, "search_intent_match": 1.5,
                   "editorial_quality": 1, "template_similarity": 1, "factual_support": 2, "technical_seo": 1,
                   "language_quality": 1}

# where the built pages of a card are (the existing builders - nothing here changes them)
PAGES = {
    "creators": {"root": "", "langs": {"en": "tools/{id}/", "ru": "tools/{id}/ru/", "uk": "tools/{id}/uk/"}},
    "tales": {"root": "kids-directory", "langs": {"en": "t/{id}/", "ru": "ru/t/{id}/", "uk": "uk/t/{id}/"}},
    "classes": {"root": "kids-directory",
                "langs": {"en": "classes/{id}/", "ru": "ru/classes/{id}/", "uk": "uk/classes/{id}/"}},
}
TITLE_LEN = (15, 70)
DESC_LEN = (50, 170)

# what a visitor of each catalog needs to know (groups of evidence fields; one cited field answers the group).
# The first CORE[catalog] groups are the essentials (60% of the score), the rest add value (40%).
CORE = {"creators": 2, "tales": 4, "classes": 2}
KEY_FACTS = {
    "creators": [("what it does", ("purpose", "features", "integrations", "api")),
                 ("price", ("pricing.type", "pricing.free_plan", "pricing.paid_from", "pricing.trial")),
                 ("who it is for", ("audience", "telegram_bot")),
                 ("where it works", ("platforms", "signup_required")),
                 ("limits", ("limits", "pricing.notes"))],
    "tales": [("what it is", ("type", "content", "songs", "skills")),
              ("ages", ("ages", "age_rating")),
              ("languages", ("langs",)),
              ("price", ("pricing.type", "pricing.free_plan", "pricing.paid_from", "pricing.trial",
                         "pricing.free_features", "pricing.paid_features")),
              ("how it is used", ("platforms", "offline", "ads", "requirements"))],
    "classes": [("subject", ("subject", "purpose", "program")),
                ("language of the lessons", ("learning_lang",)),
                ("ages", ("ages", "age_rating")),
                ("format", ("format", "group_format", "equipment")),
                ("price", ("price", "trial_lesson"))],
}

# ---------------------------------------------------------------- editorial rules (deterministic)
FILLER = {
    "en": r"\b(easy[- ]to[- ]use|user[- ]friendly|wide (range|variety) of|a variety of|high[- ]quality|state[- ]of[- ]the[- ]art|"
          r"cutting[- ]edge|seamless(ly)?|game[- ]chang\w*|next[- ]level|unlock (the|your)|elevate your|supercharg\w*|"
          r"effortless(ly)?|powerful|innovative|robust|all[- ]in[- ]one solution|must[- ]have|one[- ]stop|stunning|"
          r"amazing|incredible|in today'?s (digital|fast)|look no further|whether you'?re an?|takes? \w+ to the next)\b",
    "ru": r"(удобн\w* и прост\w*|широк\w* (спектр|выбор|возможност)|высококачествен\w*|инновацион\w*|мощн\w*|"
          r"в современном мире|не имеет аналогов|на новый уровень)",
    "uk": r"(зручн\w* і прост\w*|широк\w* (спектр|вибір|можливост)|високоякісн\w*|інновацій\w*|потужн\w*|"
          r"у сучасному світі|не має аналогів|на новий рівень)",
}
SUPERLATIVE = {
    "en": r"(\bbest\b|#\s?1\b|\bnumber one\b|\bleading\b|\btop[- ]rated\b|\bperfect\b|\bultimate\b|\bunmatched\b|"
          r"\bworld[- ]class\b|\brevolutionary\b|\bfor everyone\b)",
    "ru": r"(лучш\w*|№\s?1|лидер\w*|идеальн\w*|непревзойд\w*|для всех без исключения)",
    "uk": r"(найкращ\w*|№\s?1|лідер\w*|ідеальн\w*|неперевершен\w*|для всіх без винятку)",
}
FAKE_EXPERIENCE = {
    "en": r"(\b(i|we|i've|we've) (tried|tested|used|love[sd]?|recommend\w*|found|personally)\b|\bin my experience\b|"
          r"\bour (team|experts?|editors?|testers?) (tested|tried|used|found)\b|\bmy (kids?|son|daughter|children|"
          r"students|channel)\b|\bhands[- ]on (test|review)\b)",
    "ru": r"(\b(я|мы) (попробовал\w*|протестировал\w*|использовал\w*|рекомендуем|проверил\w*|сами)\b|по моему опыту|"
          r"\bмо(й|я|и|его|ему) (ребён\w*|ребен\w*|сын\w*|доч\w*|дет\w*)|наша команда (протестировала|проверила))",
    "uk": r"(\b(я|ми) (спробував\w*|протестував\w*|використовував\w*|рекомендуємо|перевірил\w*|самі)\b|з мого досвіду|"
          r"\bм(ій|оя|ої|оїй) (дитин\w*|син\w*|доньк\w*|діт\w*)|наша команда (протестувала|перевірила))",
}
PRICE_WORDS = {
    "en": r"(\bfree\b|\bpaid\b|\bprice|\bpricing|\bcost|\btrial\b|subscription|\bplans?\b|\bmonth|\byear|[$€£]|\bunknown\b)",
    "ru": r"(бесплатн|платн|цен|стоим|пробн|подписк|тариф|месяц|год|[$€£]|неизвестн)",
    "uk": r"(безкоштовн|платн|цін|вартіст|пробн|підписк|тариф|місяц|рік|[$€£]|невідом)",
}
NO_FREE = r"\b(no free (plan|version|tier)|there is no free|without a free plan|paid[- ]only (app|service|tool))\b"
CYR_RU_ONLY = re.compile(r"[ыэёъ]", re.I)
CYR_UK_ONLY = re.compile(r"[іїєґ]", re.I)
CYR = re.compile(r"[а-яёіїєґ]", re.I)
LATIN = re.compile(r"[a-z]", re.I)
LONG_SENTENCE = 40   # words

KIND_RU = {"near_duplicate": "почти копия другой карточки", "similar": "похожа на другую карточку",
           "template": "шаблонные фразы, как на других карточках", "thin_content": "почти нет содержания",
           "short": "мало содержания", "few_facts": "мало конкретных фактов", "filler": "рекламная вода",
           "superlative": "превосходные степени без подтверждения", "fake_experience": "выдуманный личный опыт",
           "repeated": "повторы внутри текста", "heading_mismatch": "раздел не соответствует заголовку",
           "long_sentence": "слишком длинные фразы", "contradiction": "текст противоречит сам себе",
           "intent": "не отвечает на вопросы посетителя", "fact_check_failed": "не прошла проверку фактов",
           "fact_check_human_review": "проверка фактов ждёт человека", "fact_check_warning": "замечания проверки фактов",
           "fact_check_missing": "проверка фактов ещё не сделана", "no_page": "страница ещё не собрана",
           "title": "заголовок страницы (title)", "description": "описание страницы (description)", "h1": "заголовок H1",
           "headings": "порядок заголовков", "canonical": "canonical", "hreflang": "hreflang",
           "noindex": "страница закрыта от поиска (noindex)", "sitemap": "нет в sitemap",
           "schema": "структурированные данные", "fake_rating": "рейтинг в разметке без данных",
           "metadata_conflict": "противоречивые метаданные", "broken_link": "битые внутренние ссылки",
           "language_missing": "нет языковой версии", "translation_missing": "непереведённые пункты",
           "wrong_script": "чужой алфавит в тексте", "untranslated": "текст оставлен по-английски",
           "numbers_differ": "числа в переводе другие", "length_ratio": "перевод заметно короче или длиннее",
           "translation_fact": "перевод добавляет или меняет факт", "translation_drops": "перевод теряет факт",
           "ai": "замечание независимого редактора", "ai_human": "редактор просит решение человека"}


def log(msg):
    print(msg, flush=True)


def load_config(root=REPO):
    try:
        with open(os.path.join(root, "core", "quality.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    return bool(cfg.get("enabled")), dict(DEFAULTS, **(cfg.get("seo_review") or {}))


# ---------------------------------------------------------------- text helpers
def words(text):
    return re.findall(r"[\w$€£%+#'-]+", str(text or ""), re.U)


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?;])\s+", str(text or "")) if s.strip()]


def names_of(card):
    out = {str(card.get(k)).strip() for k in ("name", "name_en", "id") if card.get(k)}
    out |= {n.replace("-", " ") for n in out}
    return sorted((n for n in out if len(n) >= 2), key=len, reverse=True)


def skeleton(text, names=()):
    """Lower case, the item's names -> x, numbers -> n, no punctuation: the same sentence on another card matches."""
    t = " " + str(text or "").lower() + " "
    for n in names:
        t = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(n.lower()), " x ", t)
    t = re.sub(r"\d+(?:[.,]\d+)?", " n ", t)
    t = re.sub(r"[^\w\s]", " ", t, flags=re.U)
    return re.sub(r"\s+", " ", t).strip()


def shingles(text, names=(), k=3):
    w = skeleton(text, names).split()
    return {" ".join(w[i:i + k]) for i in range(max(0, len(w) - k + 1))}


def jaccard(a, b):
    return len(a & b) / float(len(a | b)) if a and b else 0.0


def containment(small, big):
    return len(small & big) / float(len(small)) if small and big else 0.0


def text_items(block, profile):
    """[(item id, section, text)] of one language block."""
    return [(iid, sec, str(it.get("text") or "")) for iid, sec, it in N.items_of(block or {}, profile)
            if isinstance(it, dict) and str(it.get("text") or "").strip()]


def full_text(block, profile):
    return " ".join(t for _, _, t in text_items(block, profile))


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- the corpus: every other card of the catalog
def corpus(catalog, root, all_cards, me):
    """[{id, name, text (enriched EN or ''), desc}] of the other cards; their names are removed in comparisons."""
    out = []
    d = os.path.join(root, E.STORE, catalog)
    texts = {}
    if os.path.isdir(d):
        for n in sorted(os.listdir(d)):
            if not n.endswith(".json") or n[:-5] == me:
                continue
            try:
                rec = E.load_record(os.path.join(d, n))
            except (OSError, ValueError):
                continue
            enr = rec.get("enrichment") or {}
            en = (enr.get("languages") or {}).get("en")
            if enr.get("status") in ("enriched", "enrichment_review") and isinstance(en, dict) and enr.get("profile") \
                    in N.PROFILES:
                texts[rec.get("item_id")] = [t for _, _, t in text_items(en, enr["profile"])]
    for c in all_cards:
        if not c.get("id") or c.get("id") == me:
            continue
        out.append({"id": c["id"], "name": str(c.get("name_en") or c.get("name") or c["id"]), "names": names_of(c),
                    "items": texts.get(c["id"], []), "desc": str(c.get("desc_en") or "")})
    return out


# ---------------------------------------------------------------- criteria
def issue(criterion, kind, text, severity="warning"):
    return {"criterion": criterion, "kind": kind, "severity": severity, "text": text[:300]}


def score_from(base, issues):
    """10 (or a measured base) minus 2 per warning; a critical issue caps it at 2."""
    s = base - 2 * sum(1 for i in issues if i["severity"] == "warning")
    if any(i["severity"] == "critical" for i in issues):
        s = min(s, 2)
    return round(max(0.0, min(10.0, s)), 1)


def cited_fields(rec, block, profile):
    by_id = {c["claim_id"]: c for c in rec["claims"]}
    out = set()
    for _, _, it in N.items_of(block or {}, profile):
        for cid in it.get("claims", []) if isinstance(it, dict) else []:
            c = by_id.get(cid)
            if c and c["status"] in E.SUPPORTED:
                out.add(c["field"])
    return out


def information_value(rec, enr, catalog, en_items):
    crit = "information_value"
    cited = cited_fields(rec, enr["languages"]["en"], enr["profile"])
    known = {c["field"] for c in rec["claims"] if c["status"] in E.SUPPORTED}
    groups = KEY_FACTS[catalog]
    have = [g for g, fields in groups if cited & set(fields)]
    unused = [g for g, fields in groups if g not in have and known & set(fields)]
    unknown = [g for g, fields in groups if not known & set(fields)]
    issues, recs = [], []
    filler = [t for _, _, t in en_items if re.search(FILLER["en"], t, re.I)]
    if filler:
        issues.append(issue(crit, "filler", "empty phrases that tell nothing: %s" % "; ".join(
            re.search(FILLER["en"], t, re.I).group(0) for t in filler[:3])))
    core = [g for g, _ in groups[:CORE[catalog]]]
    lacking = [g for g in core if g not in have]
    if lacking:
        issues.append(issue(crit, "few_facts", "the text does not give the essentials: %s" % ", ".join(lacking)))
    if unused:
        recs.append("the evidence confirms %s, but the text does not say it - a new text version may use it"
                    % ", ".join(unused))
    if unknown:
        recs.append("not confirmed by the sources: %s - research again instead of writing more" % ", ".join(unknown))
    extra = [g for g, _ in groups[CORE[catalog]:]]
    base = 6.0 * (len(core) - len(lacking)) / len(core) + (4.0 * sum(1 for g in extra if g in have) / len(extra)
                                                          if extra else 4.0)
    expl = "%d of %d key facts in the text (%s)%s" % (len(have), len(groups), ", ".join(have) or "none",
                                                     "; unknown in the sources: " + ", ".join(unknown) if unknown else "")
    return {"score": score_from(base, [i for i in issues if i["kind"] != "few_facts"]), "explanation": expl,
            "issues": issues}, recs


def similarity(en_items, names, others, cfg):
    """originality + template_similarity against every other card (spec 7.3)."""
    mine = " ".join(t for _, _, t in en_items)
    my_sh = shingles(mine, names)
    sims = []
    for o in others:
        best, how = 0.0, ""
        if o["items"]:
            v = jaccard(my_sh, shingles(" ".join(o["items"]), o["names"]))
            if v > best:
                best, how = v, "text"
        dsh = shingles(o["desc"], o["names"])
        if len(dsh) >= 8:
            v = containment(dsh, my_sh)
            if v > best:
                best, how = v, "published description"
        if best > 0:
            sims.append({"id": o["id"], "name": o["name"], "similarity": round(best, 3), "compared_with": how})
    sims.sort(key=lambda x: -x["similarity"])
    top = sims[0] if sims else None
    issues = []
    if top and top["similarity"] >= cfg["near_duplicate"]:
        issues.append(issue("originality", "near_duplicate", "%d%% the same as %s (%s) - it adds nothing a visitor "
                            "would not find there" % (top["similarity"] * 100, top["name"], top["compared_with"]),
                            "critical"))
    elif top and top["similarity"] >= cfg["similar"]:
        issues.append(issue("originality", "similar", "%d%% the same as %s (%s)" % (
            top["similarity"] * 100, top["name"], top["compared_with"])))
    originality = {"score": score_from(10.0 * (1 - (top["similarity"] if top else 0.0)), []),
                   "explanation": "closest card: %s, %d%% shared 3-word fragments (names and numbers removed)" % (
                       top["name"], top["similarity"] * 100) if top else "no other card shares fragments",
                   "issues": issues}
    # template sentences: the same skeleton on several other cards
    seen = {}
    for o in others:
        sk = {skeleton(s, o["names"]) for t in o["items"] + [o["desc"]] for s in sentences(t)}
        for s in sk:
            if len(s.split()) >= 5:
                seen.setdefault(s, set()).add(o["id"])
    mine_s = [(iid, s) for iid, _, t in en_items for s in sentences(t) if len(skeleton(s, names).split()) >= 5]
    shared = [(iid, s, seen.get(skeleton(s, names), set())) for iid, s in mine_s]
    tmpl = [(iid, s, ids) for iid, s, ids in shared if len(ids) >= cfg["template_min_cards"]]
    share = len(tmpl) / float(len(mine_s)) if mine_s else 0.0
    t_issues = []
    if share >= cfg["template_share_fail"]:
        t_issues.append(issue("template_similarity", "template", "%d of %d sentences are a template used on other "
                              "cards (e.g. \"%s\")" % (len(tmpl), len(mine_s), tmpl[0][1][:80]), "critical"))
    elif share >= cfg["template_share_warn"] or (tmpl and mine_s and tmpl[0][0] == mine_s[0][0] and len(tmpl) > 1):
        t_issues.append(issue("template_similarity", "template", "template sentences shared with other cards: %s" % "; ".join(
            "\"%s\" (%d cards)" % (s[:60], len(ids)) for _, s, ids in tmpl[:2])))
    if mine_s and seen.get(skeleton(mine_s[0][1], names), set()) and len(seen[skeleton(mine_s[0][1], names)]) >= \
            cfg["template_min_cards"] and not t_issues:
        t_issues.append(issue("template_similarity", "template", "the same opening sentence as %d other cards" % len(
            seen[skeleton(mine_s[0][1], names)])))
    template = {"score": score_from(10.0 * (1 - share), [i for i in t_issues if i["severity"] == "critical"]),
                "explanation": "%d of %d sentences also on %d+ other cards" % (len(tmpl), len(mine_s),
                                                                              cfg["template_min_cards"]),
                "issues": t_issues}
    return originality, template, sims[:5]


def content_depth(enr, en_items, cfg):
    crit = "content_depth"
    profile = enr["profile"]
    filled = [s for s in N.PROFILES[profile] if (enr["languages"]["en"] or {}).get(s)]
    n = len(words(" ".join(t for _, _, t in en_items)))
    issues = []
    if n < cfg["thin_words"] or len(filled) < 2:
        issues.append(issue(crit, "thin_content", "only %d words in %d section(s): the page has no value of its own"
                            % (n, len(filled)), "critical"))
    elif n < cfg["short_words"] or len(filled) < 3:
        issues.append(issue(crit, "short", "only %d words in %d sections" % (n, len(filled))))
    base = 5.0 * min(1.0, n / 120.0) + 5.0 * len(filled) / len(N.PROFILES[profile])
    return {"score": score_from(base, [i for i in issues if i["severity"] == "critical"]),
            "explanation": "%d words, %d of %d sections filled (length is not a goal)" % (
                n, len(filled), len(N.PROFILES[profile])), "issues": issues}


def search_intent(rec, enr, catalog):
    en = enr["languages"]["en"] or {}
    cited = cited_fields(rec, en, enr["profile"])
    txt = lambda s: " ".join(t for iid, sec, t in text_items(en, enr["profile"]) if sec == s)  # noqa: E731
    has = lambda *ss: any(en.get(s) for s in ss)  # noqa: E731
    age = lambda: bool(re.search(N.AGE["en"], txt("audience"), re.I)) or bool(cited & {"ages", "age_rating"})  # noqa
    free = bool(re.search(r"\b(free|trial|paid|no free)\b", txt("pricing"), re.I))
    if catalog == "creators":
        intents = [("find a tool for a task", has("use_cases", "features")), ("the price", has("pricing")),
                   ("the free plan", free), ("alternatives", bool(enr.get("alternatives")) or has("when_alternative")),
                   ("for whom", has("audience", "when_to_choose")), ("compare", has("advantages", "limitations"))]
    elif catalog == "tales":
        intents = [("what is inside", has("content", "use_cases", "features")), ("by age", age()),
                   ("the language", "langs" in cited or bool(re.search(r"\b(english|ukrainian|russian|polish|german|"
                                                                     r"spanish|language)", full_text(en, enr["profile"]),
                                                                     re.I))),
                   ("the price", has("pricing")), ("does it suit", has("advantages", "limitations"))]
    else:
        intents = [("the subject", has("summary")), ("by age", age()), ("the format", has("format")),
                   ("the price", has("pricing")), ("before signing up", has("before_signup", "limitations"))]
    missing = [n for n, okk in intents if not okk]
    issues = [issue("search_intent_match", "intent", "the page does not answer: %s" % ", ".join(missing))] \
        if len(missing) * 2 > len(intents) else []
    return {"score": score_from(10.0 * (len(intents) - len(missing)) / len(intents), []),
            "explanation": "answers %d of %d questions of a visitor%s" % (
                len(intents) - len(missing), len(intents), " (not: %s)" % ", ".join(missing) if missing else ""),
            "issues": issues}


def editorial(enr):
    crit = "editorial_quality"
    profile = enr["profile"]
    issues = []
    for lang in N.LANGS:
        items = text_items((enr["languages"].get(lang) or {}), profile)
        for kind, rules, sev in (("fake_experience", FAKE_EXPERIENCE, "critical"),
                                 ("superlative", SUPERLATIVE, "critical")):
            hits = [(iid, re.search(rules[lang], t, re.I).group(0)) for iid, _, t in items
                    if re.search(rules[lang], t, re.I)]
            if hits:
                issues.append(issue(crit, kind, "%s (%s): %s" % (
                    {"fake_experience": "personal experience that did not happen",
                     "superlative": "a superlative nothing confirms"}[kind], lang,
                    ", ".join("%s \"%s\"" % h for h in hits[:3])), sev))
        if lang != "en":
            hits = [iid for iid, _, t in items if re.search(FILLER[lang], t, re.I)]
            if hits:
                issues.append(issue(crit, "filler", "marketing filler (%s): %s" % (lang, ", ".join(hits[:3]))))
        heading = [iid for iid, sec, t in items if sec == "pricing" and not re.search(PRICE_WORDS[lang], t, re.I)]
        if heading:
            issues.append(issue(crit, "heading_mismatch", "the pricing section (%s) says nothing about the price" % lang))
    en = text_items(enr["languages"].get("en") or {}, profile)
    filler = [iid for iid, _, t in en if re.search(FILLER["en"], t, re.I)]
    if filler:
        issues.append(issue(crit, "filler", "marketing filler (en): %s" % ", ".join(filler[:3])))
    rep = []
    for i in range(len(en)):
        for j in range(i + 1, len(en)):
            a, b = shingles(en[i][2]), shingles(en[j][2])
            if len(a) >= 3 and len(b) >= 3 and jaccard(a, b) >= 0.7:
                rep.append("%s = %s" % (en[i][0], en[j][0]))
    if rep:
        issues.append(issue(crit, "repeated", "the same item twice: %s" % ", ".join(rep[:3])))
    long_ = [iid for iid, _, t in en for s in sentences(t) if len(words(s)) > LONG_SENTENCE]
    if long_:
        issues.append(issue(crit, "long_sentence", "sentences over %d words: %s" % (LONG_SENTENCE,
                                                                                    ", ".join(sorted(set(long_))[:3]))))
    pricing = " ".join(t for _, sec, t in en if sec == "pricing")
    lim = " ".join(t for _, sec, t in en if sec == "limitations")
    if re.search(r"\bfree (plan|version|tier)\b", pricing, re.I) and not re.search(NO_FREE, pricing, re.I) and \
            re.search(NO_FREE, lim, re.I):
        issues.append(issue(crit, "contradiction", "the price says there is a free plan, the limits say there is none"))
    n = sum(1 for i in issues if i["severity"] == "warning")
    return {"score": score_from(10.0, issues),
            "explanation": "clear and concrete" if not issues else "%d issue(s): %s" % (
                len(issues), ", ".join(sorted({i["kind"] for i in issues}))) + ("" if n < 3 else ""),
            "issues": issues}


def factual_support(rec, enr):
    crit = "factual_support"
    fc = (rec.get("reviews") or {}).get("fact_check") or {}
    if not fc or fc.get("enrichment_version") != enr.get("version") or fc.get("fact_base_sha256") != E.fact_hash(rec):
        return {"score": None, "explanation": "no fact check of this text version yet - checked again after it",
                "issues": [issue(crit, "fact_check_missing", "the Fact Checker has not checked this text version")]}
    s = fc.get("summary") or {}
    n = max(1, int(s.get("checked") or 0))
    share = (int(s.get("verified") or 0) + int(s.get("not_applicable") or 0) +
             0.5 * int(s.get("partially_verified") or 0)) / float(n)
    st = fc.get("status")
    issues = []
    if st == "fact_check_failed":
        issues.append(issue(crit, "fact_check_failed", "the Fact Checker failed the text: %s" % "; ".join(
            str(c.get("text", ""))[:80] for c in (fc.get("critical_errors") or [])[:2]), "critical"))
    elif st == "fact_check_human_review":
        issues.append(issue(crit, "fact_check_human_review", "the Fact Checker wants a person to decide", "human"))
    elif st == "fact_check_warning":
        issues.append(issue(crit, "fact_check_warning", "the Fact Checker has warnings"))
    return {"score": score_from(10.0 * share, [i for i in issues if i["severity"] == "critical"]),
            "explanation": "%s: %s of %d statements verified, %s partially" % (
                st, s.get("verified", 0), n, s.get("partially_verified", 0)), "issues": issues}


def language_quality(rec, enr, names):
    crit = "language_quality"
    profile = enr["profile"]
    langs = enr.get("languages") or {}
    en = text_items(langs.get("en") or {}, profile)
    issues = []
    cyr_en = [iid for iid, _, t in en if CYR.search(t)]
    if cyr_en:
        issues.append(issue(crit, "wrong_script", "Cyrillic in the English text: %s" % ", ".join(cyr_en[:3]), "critical"))
    for lang in ("ru", "uk"):
        block = langs.get(lang)
        if not isinstance(block, dict):
            issues.append(issue(crit, "language_missing", "no %s version" % lang.upper(), "critical"))
            continue
        got = {iid: t for iid, _, t in text_items(block, profile)}
        missing = [iid for iid, _, _ in en if not got.get(iid)]
        if missing:
            issues.append(issue(crit, "translation_missing", "%s: not translated %s" % (lang, ", ".join(missing[:4]))))
        bad = CYR_UK_ONLY if lang == "ru" else CYR_RU_ONLY
        wrong = [iid for iid, t in got.items() if bad.search(t)]
        if wrong:
            issues.append(issue(crit, "wrong_script", "%s text with letters of the other language: %s" % (
                lang, ", ".join(wrong[:3])), "critical"))
        same, latin, nums, ratio = [], [], [], []
        for iid, _, t in en:
            tr = got.get(iid)
            if not tr:
                continue
            sk_en, sk_tr = skeleton(t, names), skeleton(tr, names)
            if len(sk_en.split()) >= 4 and sk_en == sk_tr:
                same.append(iid)
            else:
                stripped = re.sub(r"(?<!\w)(%s)(?!\w)" % "|".join(re.escape(n) for n in names) if names else "$^", " ",
                                  tr, flags=re.I)
                lat, cyr = len(LATIN.findall(stripped)), len(CYR.findall(stripped))
                if lat > 12 and lat > cyr:
                    latin.append(iid)
            if N.numbers(t) != N.numbers(tr):
                nums.append(iid)
            if len(t) >= 40 and not 0.45 <= len(tr) / float(len(t)) <= 2.5:
                ratio.append(iid)
        if same or latin:
            issues.append(issue(crit, "untranslated", "%s: left in English %s" % (lang, ", ".join((same + latin)[:4]))))
        if nums:
            issues.append(issue(crit, "numbers_differ", "%s: other numbers than in English %s" % (lang, ", ".join(nums[:4])),
                                "critical"))
        if ratio:
            issues.append(issue(crit, "length_ratio", "%s: much shorter or longer than the original %s" % (
                lang, ", ".join(ratio[:4]))))
    fc = (rec.get("reviews") or {}).get("fact_check") or {}
    if fc.get("enrichment_version") == enr.get("version"):
        tr = [t for t in fc.get("translations") or [] if isinstance(t, dict)]
        bad = ["%s (%s)" % (t.get("id"), t.get("lang")) for t in tr if t.get("status") in ("adds_fact", "changes_fact")]
        drops = ["%s (%s)" % (t.get("id"), t.get("lang")) for t in tr if t.get("status") == "drops_fact"]
        if bad:
            issues.append(issue(crit, "translation_fact", "the Fact Checker: a translation adds or changes a fact: %s"
                                % ", ".join(bad[:3]), "critical"))
        if drops:
            issues.append(issue(crit, "translation_drops", "the Fact Checker: a translation loses a fact: %s"
                                % ", ".join(drops[:3])))
    return {"score": score_from(10.0, issues), "explanation": "EN, RU and UK checked separately" + (
        "" if not issues else ": " + ", ".join(sorted({i["kind"] for i in issues}))), "issues": issues}


# ---------------------------------------------------------------- the built page (spec 7.6)
ATTR = re.compile(r"([\w:-]+)\s*=\s*(\"[^\"]*\"|'[^']*')")


unescape = E.unescape


def tags(page, name):
    return [{k.lower(): unescape(v[1:-1]) for k, v in ATTR.findall(m.group(1))}
            for m in re.finditer(r"<%s\b([^>]*)>" % name, page, re.I)]


def strip_tags(s):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def site_url(catalog, root):
    try:
        with open(os.path.join(root, PAGES[catalog]["root"], "site.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    return str(cfg.get("site_url") or "").rstrip("/"), bool(cfg.get("noindex"))


def page_paths(catalog, iid):
    return {lang: p.format(id=iid) for lang, p in PAGES[catalog]["langs"].items()}


def _exists(site_dir, path, vercel):
    path = path.split("#")[0].split("?")[0]
    p = path.lstrip("/")
    full = os.path.join(site_dir, p)
    if not p or os.path.isfile(full) or os.path.isfile(os.path.join(full, "index.html")) or \
            os.path.isfile(full.rstrip("/") + ".html"):
        return True
    return any(re.match(rx, path) for rx in vercel)


def vercel_sources(site_dir):
    """Paths answered by vercel.json rewrites / redirects (they are not files)."""
    try:
        with open(os.path.join(site_dir, "vercel.json"), encoding="utf-8") as f:
            v = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for r in (v.get("rewrites") or []) + (v.get("redirects") or []):
        src = str(r.get("source") or "")
        if not src or r.get("has"):
            continue
        rx = re.sub(r":\w+\*", ".*", src)
        rx = re.sub(r":\w+", "[^/]+", rx)
        rx = rx.replace("{/}?", "/?")
        out.append("^" + rx + "$")
    return out


def sitemap_locs(site_dir):
    try:
        with open(os.path.join(site_dir, "sitemap.xml"), encoding="utf-8") as f:
            return set(re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", f.read()))
    except OSError:
        return set()


def check_page(catalog, card, root=REPO, ctx=None):
    """-> {checked, pages: {lang: url}, issues, explanation}. Reads the committed pages, never builds or changes them."""
    crit = "technical_seo"
    site_dir = os.path.join(root, PAGES[catalog]["root"])
    base, site_noindex = (ctx or {}).get("site") or site_url(catalog, root)
    locs = (ctx or {}).get("locs")
    if locs is None:
        locs = sitemap_locs(site_dir)
    vercel = (ctx or {}).get("vercel")
    if vercel is None:
        vercel = vercel_sources(site_dir)
    paths = page_paths(catalog, card["id"])
    urls = {lang: "%s/%s" % (base, p) for lang, p in paths.items()}
    issues, found = [], {}
    for lang, p in paths.items():
        f = os.path.join(site_dir, p, "index.html")
        try:
            with open(f, encoding="utf-8") as fh:
                found[lang] = fh.read()
        except OSError:
            issues.append(issue(crit, "no_page", "%s page is not built: /%s" % (lang.upper(), p)))
    if not found:
        return {"checked": False, "pages": urls, "issues": issues, "explanation": "the page is not built yet"}
    name = str(card.get("name") or "").strip()
    names = [n.lower() for n in names_of(card)]
    for lang, page in found.items():
        L = lang.upper()
        m = re.search(r"<title>(.*?)</title>", page, re.I | re.S)
        title = strip_tags(m.group(1)) if m else ""
        if not title:
            issues.append(issue(crit, "title", "%s: no title" % L, "critical"))
        elif not TITLE_LEN[0] <= len(title) <= TITLE_LEN[1] + 30:
            issues.append(issue(crit, "title", "%s: title of %d characters" % (L, len(title))))
        elif not any(n in title.lower() for n in names):
            issues.append(issue(crit, "title", "%s: the title does not name the item" % L))
        metas = tags(page, "meta")
        desc = [x.get("content", "") for x in metas if x.get("name", "").lower() == "description"]
        if not desc or not desc[0].strip():
            issues.append(issue(crit, "description", "%s: no meta description" % L))
        elif not DESC_LEN[0] <= len(desc[0]) <= DESC_LEN[1] + 30:
            issues.append(issue(crit, "description", "%s: meta description of %d characters" % (L, len(desc[0]))))
        if len(desc) > 1:
            issues.append(issue(crit, "metadata_conflict", "%s: %d meta descriptions" % (L, len(desc))))
        h = [(int(x.group(1)), strip_tags(x.group(2))) for x in
             re.finditer(r"<h([1-6])\b[^>]*>(.*?)</h\1>", page, re.I | re.S)]
        h1 = [t for lv, t in h if lv == 1]
        if len(h1) != 1:
            issues.append(issue(crit, "h1", "%s: %d H1 headings (one is needed)" % (L, len(h1)), "critical" if not h1
                                else "warning"))
        elif not any(n in h1[0].lower() for n in names):
            issues.append(issue(crit, "h1", "%s: the H1 \"%s\" does not name the item" % (L, h1[0][:60])))
        prev = 0
        for lv, t in h:
            if prev and lv > prev + 1:
                issues.append(issue(crit, "headings", "%s: H%d after H%d (\"%s\")" % (L, lv, prev, t[:40])))
                break
            prev = lv
        links = tags(page, "link")
        canon = [x.get("href", "") for x in links if x.get("rel", "").lower() == "canonical"]
        if len(canon) != 1:
            issues.append(issue(crit, "canonical", "%s: %d canonical links" % (L, len(canon)), "critical"))
        elif canon[0].rstrip("/") != urls[lang].rstrip("/"):
            issues.append(issue(crit, "canonical", "%s: canonical points to %s, not to the page itself" % (
                L, canon[0]), "critical"))
        alt = {x.get("hreflang", "").lower(): x.get("href", "") for x in links
               if x.get("rel", "").lower() == "alternate" and x.get("hreflang")}
        for code, want in list(urls.items()) + [("x-default", urls["en"])]:
            if code not in alt:
                issues.append(issue(crit, "hreflang", "%s: no hreflang %s" % (L, code)))
            elif alt[code].rstrip("/") != want.rstrip("/"):
                issues.append(issue(crit, "hreflang", "%s: hreflang %s points to %s" % (L, code, alt[code])))
        robots = " ".join(x.get("content", "") for x in metas if x.get("name", "").lower() == "robots").lower()
        if "noindex" in robots and not site_noindex:
            issues.append(issue(crit, "noindex", "%s: the page says noindex, the site does not" % L, "critical"))
        if locs and urls[lang] not in locs and not site_noindex:
            issues.append(issue(crit, "sitemap", "%s: not in sitemap.xml" % L))
        og = {x.get("property", "").lower(): x.get("content", "") for x in metas if x.get("property")}
        if og.get("og:url") and canon and og["og:url"].rstrip("/") != canon[0].rstrip("/"):
            issues.append(issue(crit, "metadata_conflict", "%s: og:url differs from canonical" % L))
        hl = re.search(r"<html\b[^>]*\blang=\"([\w-]+)\"", page, re.I)
        if hl and hl.group(1).split("-")[0].lower() != lang:
            issues.append(issue(crit, "metadata_conflict", "%s: <html lang=\"%s\">" % (L, hl.group(1))))
        issues += schema_issues(page, L, card, catalog, name)
        broken = sorted({href for href in re.findall(r"<a\b[^>]*\bhref=\"([^\"]+)\"", page, re.I)
                         for path in [_internal(href, base)] if path is not None and not _exists(site_dir, path, vercel)})
        if broken:
            issues.append(issue(crit, "broken_link", "%s: %d broken internal link(s): %s" % (L, len(broken),
                                                                                         ", ".join(broken[:3]))))
    return {"checked": True, "pages": urls, "issues": issues,
            "explanation": "%d page(s) checked: %s" % (len(found), "no problems" if not issues else ", ".join(
                sorted({i["kind"] for i in issues})))}


def _internal(href, base):
    href = unescape(href.strip())
    if href.startswith("//") or href.startswith(("mailto:", "tel:", "javascript:", "#")):
        return None
    if base and href.startswith(base):
        return href[len(base):] or "/"
    if href.startswith("/"):
        return href
    return None


def schema_issues(page, L, card, catalog, name):
    crit = "technical_seo"
    out = []
    blocks = re.findall(r"<script[^>]*type=\"application/ld\+json\"[^>]*>(.*?)</script>", page, re.I | re.S)
    if not blocks:
        return [issue(crit, "schema", "%s: no structured data (JSON-LD)" % L)]
    items = []
    for b in blocks:
        try:
            v = json.loads(b)
        except ValueError:
            out.append(issue(crit, "schema", "%s: JSON-LD is not valid JSON" % L, "critical"))
            continue
        for x in (v if isinstance(v, list) else [v]):
            if isinstance(x, dict):
                items += [x] + [g for g in x.get("@graph", []) if isinstance(g, dict)]
    text = json.dumps(items, ensure_ascii=False)
    if re.search(r"\"(aggregateRating|ratingValue|reviewRating)\"", text):
        out.append(issue(crit, "fake_rating", "%s: a rating in the structured data that no source proves" % L, "critical"))
    main = [x for x in items if x.get("@type") not in ("BreadcrumbList", "WebSite", "Organization", "ItemList",
                                                       "FAQPage", "WebPage")]
    if not main:
        return out
    m = main[0]
    nm = str(m.get("name") or "")
    if nm and names_of(card) and not any(n.lower() in nm.lower() for n in names_of(card)):
        out.append(issue(crit, "schema", "%s: the structured data names \"%s\", the card \"%s\"" % (L, nm[:40], name)))
    u = str(m.get("url") or "")
    if u and card.get("url") and _norm_url(u) != _norm_url(card["url"]):
        out.append(issue(crit, "schema", "%s: the structured data links %s, the card %s" % (L, u[:60], card["url"])))
    offers = m.get("offers") if isinstance(m.get("offers"), dict) else {}
    ptype = str(card.get("pricing_type") or card.get("pricing") or "").lower()
    price = str(offers.get("price", "")).strip()
    if offers and ptype == "paid" and price in ("0", "0.0", "0.00"):
        out.append(issue(crit, "schema", "%s: the structured data says price 0, the card says paid" % L, "critical"))
    if offers and ptype == "free" and price and price not in ("0", "0.0", "0.00"):
        out.append(issue(crit, "schema", "%s: the structured data has a price, the card says free" % L, "critical"))
    return out


def _norm_url(u):
    s = urlsplit(str(u).strip().lower())
    h = s.netloc[4:] if s.netloc.startswith("www.") else s.netloc
    return h + s.path.rstrip("/")


# ---------------------------------------------------------------- optional independent AI review
def ai_prompt(name, catalog, profile, langs):
    shape = {"scores": {c: "0-10" for c in AI_CRITERIA},
             "issues": [{"criterion": "<one of %s>" % ", ".join(AI_CRITERIA), "lang": "en | ru | uk",
                         "item": "<item id>", "severity": "minor | major | human", "text": "<what is wrong, briefly>"}]}
    body = {lang: {iid: t for iid, _, t in text_items(langs.get(lang) or {}, profile)} for lang in N.LANGS}
    return (
        "You are an independent editor of %s. Judge ONLY how useful and well written this page text about \"%s\" is "
        "for a visitor who must understand the item, compare and decide. Do not judge whether facts are true (another "
        "check does that) and do not rewrite anything.\n"
        "information_value: concrete, useful information vs general phrases. search_intent_match: does it answer what "
        "a visitor of this catalog asks (the task, the price, the age, the language, alternatives...). "
        "editorial_quality: clear, logical, no marketing filler, no repetition, no invented personal experience, "
        "headings match their content. language_quality: RU and UK read naturally (not word-by-word machine "
        "translation), correct terms, the same meaning as EN.\n"
        "Never suggest keywords, FAQ, more length, ratings or comparisons. severity \"human\" = a person must look "
        "(e.g. the text seems to describe experience nobody had).\n"
        "Answer with JSON only, exactly this shape:\n%s\n\nTEXT (item id -> text):\n%s"
        % (N.CATALOG_TEXT.get(catalog, catalog), name, json.dumps(shape, ensure_ascii=False),
           json.dumps(body, ensure_ascii=False, indent=1)))


def read_ai(answer):
    """-> ({criterion: score}, [issues]) or None when the answer is unusable."""
    if not isinstance(answer, dict) or not isinstance(answer.get("scores"), dict):
        return None
    scores = {}
    for c in AI_CRITERIA:
        v = answer["scores"].get(c)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 10:
            scores[c] = float(v)
    if not scores:
        return None
    out = []
    for x in answer.get("issues") if isinstance(answer.get("issues"), list) else []:
        if not isinstance(x, dict) or x.get("criterion") not in AI_CRITERIA or not str(x.get("text") or "").strip():
            continue
        sev = x.get("severity")
        if sev not in ("minor", "major", "human"):
            continue
        out.append({"criterion": x["criterion"], "kind": "ai_human" if sev == "human" else "ai",
                    "severity": "human" if sev == "human" else "warning" if sev == "major" else "note",
                    "text": ("editor (%s %s): %s" % (str(x.get("lang") or "")[:2], str(x.get("item") or "")[:20],
                                                     str(x["text"])))[:300]})
    return scores, out[:10]


# ---------------------------------------------------------------- the review
def summarize(scores, cfg):
    crit = [i for c in CRITERIA for i in scores[c]["issues"] if i["severity"] == "critical"]
    human = [i for c in CRITERIA for i in scores[c]["issues"] if i["severity"] == "human"]
    warn = [i for c in CRITERIA for i in scores[c]["issues"] if i["severity"] == "warning"]
    weak = [c for c in CRITERIA if scores[c]["score"] is not None and scores[c]["score"] < cfg["min_score"]]
    unchecked = [c for c in CRITERIA if scores[c]["score"] is None]
    if crit:
        status = "seo_failed"
    elif human:
        status = "seo_human_review"
    elif warn or weak or unchecked:
        status = "seo_warning"
    else:
        status = "seo_passed"
    got = [(AVERAGE_WEIGHTS[c], scores[c]["score"]) for c in CRITERIA if scores[c]["score"] is not None]
    avg = round(sum(w * s for w, s in got) / sum(w for w, _ in got), 1) if got else None
    return status, avg, crit, human, warn, weak, unchecked


RECOMMEND = {
    "near_duplicate": "merge it with the similar card or describe what really differs - never reword only to pass "
                      "this check",
    "similar": "check whether both cards are needed; keep only real, confirmed differences",
    "template": "a new text version should say what is specific to this item (from its facts) instead of the "
                "sentences every card has",
    "thin_content": "research the item again (more confirmed facts) before it is shown; do not lengthen the text",
    "short": "more confirmed facts would help - research, not longer wording",
    "few_facts": "research the missing facts; until they are confirmed, the text must not claim them",
    "filler": "remove the filler phrases in a new text version",
    "superlative": "remove the superlative (nothing confirms it)",
    "fake_experience": "remove the personal experience - nobody had it",
    "repeated": "remove the repeated item",
    "heading_mismatch": "move the item to the section it belongs to",
    "long_sentence": "split the long sentences",
    "contradiction": "fix the contradiction in a new text version (check the pricing facts)",
    "fact_check_failed": "fix the Fact Checker's critical errors first",
    "fact_check_missing": "wait for the Fact Checker (it runs before this review)",
    "noindex": "find out why the page says noindex (the site does not) before it is published",
    "canonical": "the canonical must point to the page itself",
    "fake_rating": "remove the rating from the structured data",
    "broken_link": "fix or remove the broken internal links",
    "wrong_script": "translate again: the text has letters of another language",
    "numbers_differ": "translate again: the numbers must be the same as in English",
    "untranslated": "translate the items left in English",
    "translation_missing": "translate the missing items",
    "language_missing": "translate the text",
    "translation_fact": "translate again: the translation must not add or change a fact",
}


def review_card(rec, card, catalog, all_cards, root=REPO, at=None, cfg=None, refresh=False, g=None, budget=None,
                ctx=None):
    """-> (outcome, detail). outcome: one of SEO_RESULTS or 'skipped'."""
    cfg = cfg or DEFAULTS
    at = at or E.now_ts()
    enr = rec.get("enrichment") or {}
    if rec["status"] != "enriched" or enr.get("status") != "enriched" or not isinstance(enr.get("languages"), dict) \
            or not isinstance(enr["languages"].get("en"), dict) or enr.get("profile") not in N.PROFILES:
        return "skipped", "status %s - only enriched texts are reviewed" % rec["status"]
    if enr.get("stale"):
        return "skipped", "the text is stale (facts changed) - it is rewritten first"
    fc = (rec.get("reviews") or {}).get("fact_check") or {}
    key = review_key(rec)
    old = (rec.get("reviews") or {}).get("seo") or {}
    if old and old.get("review_key") == key and not refresh:
        return "skipped", "already reviewed: this text version, these facts, this fact check"
    names = names_of(card)
    en_items = text_items(enr["languages"]["en"], enr["profile"])
    others = (ctx or {}).get("corpus")
    if others is None:
        others = corpus(catalog, root, all_cards, card.get("id"))
    scores, recs = {}, []
    scores["information_value"], recs = information_value(rec, enr, catalog, en_items)
    scores["originality"], scores["template_similarity"], similar = similarity(en_items, names, others, cfg)
    scores["content_depth"] = content_depth(enr, en_items, cfg)
    scores["search_intent_match"] = search_intent(rec, enr, catalog)
    scores["editorial_quality"] = editorial(enr)
    scores["factual_support"] = factual_support(rec, enr)
    page = check_page(catalog, card, root, ctx)
    tech = [i for i in page["issues"]]
    scores["technical_seo"] = {"score": score_from(10.0, tech) if page["checked"] else None,
                               "explanation": page["explanation"], "issues": tech}
    scores["language_quality"] = language_quality(rec, enr, names)
    ai = {"used": False, "model": "", "error": ""}
    if cfg.get("ai_review") and g is not None and budget is not None and budget.left():
        try:
            got = read_ai(N.ask(g, ai_prompt(card.get("name_en") or card.get("name"), catalog, enr["profile"],
                                             enr["languages"]), budget))
        except Exception as e:  # noqa: BLE001 - the editor is optional: the rules' review stands without it
            got, ai["error"] = None, str(e)[:200]
        if got:
            ai_scores, ai_issues = got
            ai["used"], ai["model"] = True, (getattr(g, "used", None) or [""])[-1]
            for c, v in ai_scores.items():  # the editor can only lower a score, never raise it
                if scores[c]["score"] is not None and v < scores[c]["score"]:
                    scores[c]["explanation"] += "; editor: %s" % v
                    scores[c]["score"] = round(v, 1)
            for i in ai_issues:
                if i["severity"] != "note":
                    scores[i["criterion"]]["issues"].append(i)
                else:
                    recs.append(i["text"])
        elif not ai["error"]:
            ai["error"] = "the editor's answer was not usable"
    status, avg, crit, human, warn, weak, unchecked = summarize(scores, cfg)
    for i in crit + human + warn:
        r = RECOMMEND.get(i["kind"])
        if r and r not in recs:
            recs.append(r)
    save(rec, at, status, scores, avg, crit, human, warn, weak, unchecked, recs, similar, page, enr, fc, key, ai,
         int(cfg.get("keep_versions", 2)))
    return status, "; ".join(i["text"] for i in (crit or human or warn)[:2])


def review_key(rec):
    enr = rec.get("enrichment") or {}
    fc = (rec.get("reviews") or {}).get("fact_check") or {}
    return "%s:%s:%s" % (enr.get("version"), E.fact_hash(rec)[:16], fc.get("version") or 0)


def save(rec, at, status, scores, avg, crit, human, warn, weak, unchecked, recs, similar, page, enr, fc, key, ai,
         keep=2):
    reviews = rec.setdefault("reviews", {})
    old = reviews.get("seo") or {}
    previous = ([{k: old.get(k) for k in ("version", "status", "reviewed_at", "enrichment_version", "average")}] +
                list(old.get("previous") or []))[:keep] if old else []
    reviews["seo"] = {
        "version": int(old.get("version", 0)) + 1 if old else 1,
        "status": status, "reviewed_at": at, "reviewer_version": REVIEWER_VERSION, "prompt_version": PROMPT_VERSION,
        "enrichment_version": enr["version"], "fact_base_sha256": E.fact_hash(rec),
        "fact_check_version": fc.get("version") if fc else None, "review_key": key,
        "scores": scores, "average": avg, "average_note": "for information only - never decides publication",
        "critical_errors": crit, "human_review": human, "warnings": warn[:20], "weak_criteria": weak,
        "not_checked": unchecked, "recommendations": recs[:15], "similar_cards": similar,
        "page": {"checked": page["checked"], "urls": page["pages"]},
        "ai_review": ai, "previous": previous,
    }
    E._log(rec, "seo_review_saved", rec["item_id"], old={"version": old.get("version"), "status": old.get("status")}
           if old else None, new={"version": reviews["seo"]["version"], "status": status},
           reason="SEO & editorial review (%s) of text version %s" % (REVIEWER_VERSION, enr["version"]),
           model=ai.get("model", ""), prompt_version=PROMPT_VERSION if ai.get("used") else "", at=at)
    rec["checked_at"] = max(rec["checked_at"], at)
    return status


# ---------------------------------------------------------------- runs
def pending(catalog, root=REPO):
    """Enriched records without a review of their current text / facts / fact check."""
    d = os.path.join(root, E.STORE, catalog)
    out = []
    if os.path.isdir(d):
        for n in sorted(os.listdir(d)):
            try:
                rec = E.load_record(os.path.join(d, n))
            except (OSError, ValueError):
                continue
            enr = rec.get("enrichment") or {}
            seo = (rec.get("reviews") or {}).get("seo") or {}
            if rec.get("status") == "enriched" and not enr.get("stale") and seo.get("review_key") != review_key(rec):
                out.append(rec.get("item_id"))
    return out


def run(catalog, ids, root=REPO, cfg=None, today=None, refresh=False, g=None, make_gemini=None):
    cfg = cfg or load_config(root)[1]
    all_cards = N.cards(catalog, root)
    by_id = {x.get("id"): x for x in all_cards}
    site_dir = os.path.join(root, PAGES[catalog]["root"])
    ctx = {"site": site_url(catalog, root), "locs": sitemap_locs(site_dir), "vercel": vercel_sources(site_dir)}
    budget = N.Budget(int(cfg.get("max_gemini_calls_per_run", 0)), time.monotonic() + float(cfg["time_budget_seconds"]))
    summary = {"catalog": catalog, "reviewer_version": REVIEWER_VERSION, "items": [], "skipped": [], "statuses": {},
               "ai_review": bool(cfg.get("ai_review"))}
    done = 0
    for iid in ids:
        card = by_id.get(iid)
        rec = E.get_record(catalog, iid, root) if card else None
        if not card or not rec:
            summary["skipped"].append({"id": iid, "why": "no card" if not card else "no evidence record"})
            continue
        if rec["status"] != "enriched":
            summary["skipped"].append({"id": iid, "why": "status %s - only enriched texts are reviewed" % rec["status"]})
            continue
        if done >= int(cfg["max_items_per_run"]):
            summary["skipped"].append({"id": iid, "why": "over the per-run limit (next run)"})
            continue
        if cfg.get("ai_review") and g is None and budget.left():
            try:
                g = (make_gemini or N.default_gemini)()
            except Exception as e:  # noqa: BLE001 - no keys: the review goes on without the optional editor
                log("seo: the optional editor is unavailable (%s)" % str(e)[:120])
                budget.calls = 0
        at = E.now_ts()
        if today and today < at[:10]:
            at = today + "T12:00:00Z"
        ctx["corpus"] = corpus(catalog, root, all_cards, iid)
        try:
            outcome, detail = review_card(rec, card, catalog, all_cards, root, at, cfg, refresh, g, budget, ctx)
            if outcome != "skipped":
                E.save_record(rec, root, today=today)
        except Exception as e:  # noqa: BLE001
            outcome, detail = "skipped", "review failed to save: %s" % str(e)[:200]
        if outcome == "skipped":
            summary["skipped"].append({"id": iid, "why": detail})
            continue
        done += 1
        sr = rec["reviews"]["seo"]
        summary["statuses"][outcome] = summary["statuses"].get(outcome, 0) + 1
        summary["items"].append({"id": iid, "name": card.get("name_en") or card.get("name"), "status": outcome,
                                 "kinds": sorted({i["kind"] for i in sr["critical_errors"] + sr["human_review"]}),
                                 "warnings": sorted({i["kind"] for i in sr["warnings"]}),
                                 "average": sr["average"], "version": sr["version"]})
        log("%s/%s: %s (review %d of text version %d, average %s)%s" % (
            catalog, iid, outcome, sr["version"], sr["enrichment_version"], sr["average"], "; " + detail if detail else ""))
    summary["gemini_calls"] = budget.used
    return summary


def pages_report(catalog, root=REPO):
    """Technical check of every built card page of a catalog (no evidence needed) -> {id: [issue texts]}."""
    site_dir = os.path.join(root, PAGES[catalog]["root"])
    ctx = {"site": site_url(catalog, root), "locs": sitemap_locs(site_dir), "vercel": vercel_sources(site_dir)}
    out = {}
    for card in N.cards(catalog, root):
        if card.get("id"):
            r = check_page(catalog, card, root, ctx)
            if r["issues"]:
                out[card["id"]] = ["[%s] %s" % (i["severity"], i["text"]) for i in r["issues"]]
    return out


def show(catalog, iid, root=REPO):
    rec = E.get_record(catalog, iid, root)
    sr = ((rec or {}).get("reviews") or {}).get("seo")
    if not sr:
        print("no SEO review for %s/%s" % (catalog, iid))
        return 1
    print("%s/%s: %s, review %d of text version %d (average %s - information only)" % (
        catalog, iid, sr["status"], sr["version"], sr["enrichment_version"], sr["average"]))
    for c in CRITERIA:
        s = sr["scores"][c]
        print("  %-20s %4s  %s" % (c, "-" if s["score"] is None else s["score"], s["explanation"]))
        for i in s["issues"]:
            print("      [%s] %s" % (i["severity"], i["text"]))
    for x in sr["similar_cards"][:3]:
        print("  similar: %s %d%% (%s)" % (x["name"], x["similarity"] * 100, x["compared_with"]))
    for r in sr["recommendations"]:
        print("  todo: " + r)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--catalog", required=True, choices=sorted(E.CATALOGS))
    r.add_argument("--ids", default="")
    r.add_argument("--pending", action="store_true", help="also enriched texts without a current review")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--refresh", action="store_true", help="review again even when nothing changed")
    r.add_argument("--today", default="")
    r.add_argument("--root", default=REPO)
    s = sub.add_parser("show")
    s.add_argument("catalog", choices=sorted(E.CATALOGS))
    s.add_argument("item_id")
    s.add_argument("--root", default=REPO)
    p = sub.add_parser("pages")
    p.add_argument("--catalog", required=True, choices=sorted(E.CATALOGS))
    p.add_argument("--root", default=REPO)
    a = ap.parse_args(argv)
    if a.cmd == "show":
        return show(a.catalog, a.item_id, a.root)
    if a.cmd == "pages":
        rep = pages_report(a.catalog, a.root)
        for iid, lines in sorted(rep.items()):
            print(iid)
            for line in lines:
                print("  " + line)
        print("%s: %d card page(s) with technical issues" % (a.catalog, len(rep)))
        return 0
    on, cfg = load_config(a.root)
    if not on or not cfg.get("enabled", True):
        print("seo review: switched off in core/quality.json")
        print("SEO_SUMMARY " + json.dumps({"catalog": a.catalog, "disabled": True}))
        return 0
    ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    if a.pending:
        ids += [i for i in pending(a.catalog, a.root) if i not in ids]
    if a.limit > 0:
        ids = ids[:a.limit]
    summary = run(a.catalog, ids, a.root, cfg=cfg, today=a.today or None, refresh=a.refresh)
    print("SEO_SUMMARY " + json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
