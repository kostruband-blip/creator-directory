#!/usr/bin/env python3
"""Enrichment (stage 4 of docs/human-enrichment): card texts written only from the Evidence Store.

For a card whose record is `researched`:
  1. fact base  - the supported claims (verified / partially verified) with their quotes; nothing else (the card's
                  own Gemini description is NOT a fact);
  2. writing    - Gemini writes the English sections of the card's profile; every item cites the claim ids it rests
                  on; alternatives are picked only from catalog cards offered by this code;
  3. checking   - fixed rules (this file, no model): cited claims exist and are supported, every number of the text is
                  in the cited facts, free plan / trial / paid are not mixed up, ages only with an age claim, no
                  safety / medical / educational promises, no superlatives, no teacher qualifications, no other
                  product named, letters of the language. One repair round with the problems listed;
  4. translation - Russian and Ukrainian, item by item; checked to say the same: same items, same numbers, no word
                  that strengthens the claim, the letters of each language;
  5. status     - enriched (every check passed) / enrichment_review (a person decides; the draft and the problems are
                  kept) / enrichment_failed (the model gave nothing usable). Gemini paused or without keys -> the card
                  stays `researched` and is tried on a later run.

Versions: every new text is a new version (model, prompt version, checksum of the facts); the previous ones are kept.
The same facts are never rewritten (no uncontrolled rewrites); `--refresh` makes a new version on purpose.

Nothing is shown on the sites yet: the text waits for the independent fact check (stage 5) and the owner's go.

    python3 core/quality/enrich.py run --catalog creators --ids a,b [--refresh]
    python3 core/quality/enrich.py run --catalog tales --pending --limit 3     # researched cards without a text
    python3 core/quality/enrich.py show creators a [--lang ru]
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)
import argparse  # noqa: E402
import copy  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import time  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.append(REPO)
from core.quality import evidence as E  # noqa: E402

PROMPT_VERSION = "enrich-1"
LANGS = ["en", "ru", "uk"]
DEFAULTS = {"enabled": True, "max_items_per_run": 4, "max_gemini_calls_per_run": 6, "time_budget_seconds": 600,
            "keep_versions": 2}
MAX_ITEM = 300           # characters of one item
MAX_ITEMS = 5            # items of one list section

PROFILES = {
    "creators": ["summary", "audience", "use_cases", "features", "pricing", "advantages", "limitations",
                 "when_to_choose", "when_alternative"],
    "tales_story": ["summary", "audience", "content", "format", "pricing", "advantages", "limitations"],
    "tales_game": ["summary", "audience", "use_cases", "features", "pricing", "advantages", "limitations"],
    "classes": ["summary", "audience", "format", "pricing", "limitations", "before_signup"],
}
SINGLE = {"summary", "pricing"}
HELP = {
    "summary": "one or two sentences: what it is",
    "audience": "who it is for (ages only from an ages fact)",
    "use_cases": "tasks it is used for / what the child does in it",
    "features": "what it offers, as the facts say",
    "content": "what the stories / songs are, as the facts say",
    "format": "how it is used: website, app, audio, live lessons, languages of the interface",
    "pricing": "free plan vs free trial vs paid, exactly as the facts say; nothing if no pricing fact",
    "advantages": "strengths that follow directly from the facts (no superlatives)",
    "limitations": "limits that follow directly from the facts (paid only, ads, interface only in one language, age "
                   "rating...); an empty list when the facts show none - never invent",
    "when_to_choose": "situations where this tool fits, from the facts",
    "when_alternative": "situations where another tool may fit better (do not name products)",
    "before_signup": "what a parent should check on the school's site before signing up (unconfirmed facts)",
}
CATALOG_TEXT = {"creators": "a catalog of tools for content creators (CreatorDirectory)",
                "tales": "a family catalog of fairy tales, kids' songs and learning games (TaleNook)",
                "classes": "a family catalog of online classes for children (TaleNook)"}

# ---------------------------------------------------------------- rules of the check (deterministic)
FORBIDDEN = {
    "en": [r"\bsafe(ty|ly)?\b", r"\bguarantee[sd]?\b", r"\bcertified\b", r"\baward", r"\bbest\b", r"#\s?1\b",
           r"\bnumber one\b", r"\bleading\b", r"\btop[- ]rated\b", r"\bproven\b", r"\bperfect\b", r"\brevolutionary\b",
           r"\bworld[- ]class\b", r"\bunmatched\b", r"\bultimate\b"],
    "ru": [r"безопасн", r"гарант", r"сертифиц", r"лучш", r"№\s?1", r"лидер", r"доказан", r"идеальн", r"революц",
           r"непревзойд"],
    "uk": [r"безпечн", r"гарант", r"сертифік", r"найкращ", r"кращ\w* за", r"№\s?1", r"лідер", r"доведен", r"ідеальн",
           r"революц", r"неперевершен"],
}
KIDS_FORBIDDEN = {  # tales + classes: no medical, psychological or educational promises
    "en": [r"\btherap", r"\banxiety\b", r"\badhd\b", r"\bautism\b", r"\bcure", r"\bheal", r"\bimproves?\b",
           r"\bboosts?\b", r"\bdevelops?\b", r"\bteach(es)? (empathy|kindness|reading|children to)", r"\bclinical",
           r"\bguaranteed results?\b", r"\bwill learn\b", r"\bcalms?\b"],
    "ru": [r"терапи", r"тревожн", r"лечит", r"улучша", r"развива", r"научит", r"клиническ", r"успокаива"],
    "uk": [r"терапі", r"тривожн", r"лікує", r"покращу", r"розвива", r"навчить", r"клінічн", r"заспокою"],
}
TEACHERS = {  # classes: no teacher qualifications (nothing in the evidence can prove them)
    "en": [r"\b(qualified|experienced|expert|professional|certified|licensed) (teachers?|tutors?|instructors?)\b",
           r"\bnative[- ]speak"],
    "ru": [r"квалифицир", r"опытн\w* (преподав|учител|педагог)", r"носител\w* язык", r"профессиональн\w* (преподав|педагог)"],
    "uk": [r"кваліфікован", r"досвідчен\w* (викладач|вчител|педагог)", r"носі\w* мов", r"професійн\w* (викладач|педагог)"],
}
FREE = {"en": r"\bfree\b", "ru": r"бесплатн", "uk": r"безкоштовн"}
NOT_PRICE_FREE = {"en": r"\b(ad|ads|sign[- ]?up|registration|watermark|risk|hands|distraction)[- ]free\b",
                  "ru": r"без\s+рекламы", "uk": r"без\s+реклами"}
TRIAL = {"en": r"\btrial\b", "ru": r"пробн", "uk": r"пробн"}
AGE = {"en": r"\b(ages?|aged|years?[- ]old|year-olds?|toddlers?|preschool\w*)\b|\b\d{1,2}\s*\+",
       "ru": r"\bлет\b|возраст|\b\d{1,2}\s*\+", "uk": r"\bроків\b|\bвік|\b\d{1,2}\s*\+"}
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
PRICING_FIELDS = {"pricing.type", "pricing.free_plan", "pricing.trial", "pricing.paid_from", "pricing.notes",
                  "pricing.free_features", "pricing.paid_features", "price", "trial_lesson"}
TRIAL_ONLY = {"pricing.trial", "trial_lesson"}


def log(msg):
    print(msg, flush=True)


def load_config(root=REPO):
    try:
        with open(os.path.join(root, "core", "quality.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    return bool(cfg.get("enabled")), dict(DEFAULTS, **(cfg.get("enrichment") or {}))


def cards(catalog, root=REPO):
    c = E.CATALOGS[catalog]
    with open(os.path.join(root, c["data"]), encoding="utf-8") as f:
        return json.load(f)[c["key"]]


def profile_of(card, catalog):
    if catalog == "tales":
        return "tales_game" if card.get("section") == "games" or card.get("type") == "app" else "tales_story"
    return catalog


# ---------------------------------------------------------------- inputs
def fact_base(rec):
    """[{id, field, value, status, quotes, notes}] of the supported claims - the only facts the text may use."""
    snippets = {"%s#%s" % (s["id"], x["id"]): x["text"] for s in rec["sources"] for x in s.get("snippets", [])}
    out = []
    for c in rec["claims"]:
        if c["status"] in E.SUPPORTED:
            out.append({"id": c["claim_id"], "field": c["field"], "value": c["value"], "status": c["status"],
                        "quotes": [snippets[r] for r in c.get("evidence", []) if r in snippets][:3],
                        "notes": (c.get("notes") or "")[:200]})
    return out


def _ages(card):
    spans = []
    for a in card.get("ages") or []:
        m = re.match(r"^(\d+)-(\d+)$", str(a))
        if m:
            spans.append((int(m.group(1)), int(m.group(2))))
    return spans


def alternatives_for(card, catalog, all_cards, n=6):
    """Catalog cards that could replace this one: same category / section / subject. Only these may be named."""
    me = card.get("id")
    if catalog == "creators":
        cats = {card.get("category")} | set(card.get("extra_categories") or [])
        pool = [x for x in all_cards if x.get("id") != me and
                ({x.get("category")} | set(x.get("extra_categories") or [])) & cats]
    elif catalog == "tales":
        prof, mine = profile_of(card, catalog), _ages(card)
        pool = [x for x in all_cards if x.get("id") != me and profile_of(x, catalog) == prof and
                (not mine or any(a < d and c < b for a, b in mine for c, d in _ages(x)))]
    else:
        pool = [x for x in all_cards if x.get("id") != me and x.get("subject") == card.get("subject")]
    pool.sort(key=lambda x: (not x.get("featured"), str(x.get("name_en") or x.get("name")).lower()))
    return [{"id": x["id"], "name": x.get("name_en") or x.get("name")} for x in pool[:n] if x.get("id")]


def editorial_notes(rec, catalog):
    """Notes for the editor, made by code: what is not confirmed and must not be claimed."""
    sup = {c["field"] for c in rec["claims"] if c["status"] in E.SUPPORTED}
    notes = []
    lack = [f for f in E.FIELDS[catalog] if f not in sup and f in (
        "pricing.type", "pricing.free_plan", "pricing.paid_from", "ages", "langs", "ads", "offline", "features",
        "audience", "learning_lang", "trial_lesson", "price", "platforms")]
    if lack:
        notes.append("not confirmed by the sources, so not claimed: " + ", ".join(lack))
    weak = sorted({c["field"] for c in rec["claims"] if c["status"] == "partially_verified"})
    if weak:
        notes.append("partially verified (hedged in the text): " + ", ".join(weak))
    if catalog in ("tales", "classes"):
        lic = [c for c in rec["claims"] if c["field"] == "license" and c["status"] in E.SUPPORTED]
        notes.append("licence: %s - only short own wording, no copied texts or images" % lic[0]["value"] if lic else
                     "no licence found: texts, images and fragments of the source are not copied (own wording only)")
        notes.append("no safety, medical or educational promises are made (nothing in the sources can prove them)")
    return notes


# ---------------------------------------------------------------- prompts
def write_prompt(card_name, catalog, profile, facts, candidates, unconfirmed, problems=None, previous=None,
                 revision=None):
    sections = PROFILES[profile]
    shape = {s: ({"text": "...", "claims": ["claim-001"]} if s in SINGLE else [{"text": "...", "claims": ["claim-002"]}])
             for s in sections}
    shape["alternatives"] = ["<id from the candidate list>"]
    rules = [
        "Use ONLY the facts below. Every item cites, in \"claims\", the ids of the facts it is based on.",
        "Do not add anything that is not in the facts: no features, numbers, prices, ages, languages, ratings, awards, "
        "statistics, reviews, lesson counts, results or guarantees. A shorter correct card is better than a longer one; "
        "length is not quality. Leave a list empty rather than guess.",
        "Facts with status partially_verified must be hedged (\"the site says…\", \"according to the pricing page…\").",
        "Free plan, free trial and paid are different things: say \"free\" only with a free-plan / free-price fact, "
        "say \"trial\" for a trial fact, never turn a trial into a free plan.",
        "No superlatives or marketing (best, leading, perfect, #1, guaranteed, award), no safety claims ('safe').",
        "Plain neutral English, each item at most 220 characters, no URLs, no HTML, no emojis.",
        "Do not name any other product in the texts. For \"alternatives\" pick up to 3 ids from the candidate list "
        "only (or none).",
    ]
    if catalog in ("tales", "classes"):
        rules.append("This is for children: no medical, psychological or educational promises (does not 'develop', "
                     "'improve', 'teach', 'calm', no therapy); 'for kids' does not mean 'safe'. Ages only from an ages "
                     "fact; an age rating (e.g. 4+) is not the age the product is made for.")
    if catalog == "classes":
        rules.append("Say nothing about teachers' qualifications, experience or native speakers.")
    text = ("You write the sections of a card in %s for \"%s\".\n\nRules:\n- %s\n\nSections (%s):\n%s\n\n"
            "Facts (JSON):\n%s\n\nNot confirmed (never state these as facts): %s\n\nCandidate alternatives (JSON):\n%s\n\n"
            "Answer with JSON only, exactly this shape:\n%s" % (
                CATALOG_TEXT[catalog], card_name, "\n- ".join(rules), ", ".join(sections),
                "\n".join("- %s: %s" % (s, HELP[s]) for s in sections), json.dumps(facts, ensure_ascii=False),
                ", ".join(unconfirmed) or "nothing", json.dumps(candidates, ensure_ascii=False),
                json.dumps(shape, ensure_ascii=False)))
    if revision:
        text += ("\n\n%s of the current version of this card asked for corrections:\n- %s\n"
                 "Current version:\n%s\nWrite a new version that fixes every remark using ONLY the facts above "
                 "(remove an item rather than keep an unsupported or template statement; never reword only to look "
                 "different)." % ("A human reviewer" if revision.get("by") == "human" else "An independent quality check",
                                  "\n- ".join(str(x)[:300] for x in revision["problems"][:15]),
                                  json.dumps(revision.get("current"), ensure_ascii=False)[:6000]))
    if problems:
        text += ("\n\nYour previous answer was rejected by the checks:\n- %s\nPrevious answer:\n%s\nFix every problem "
                 "(remove an item rather than keep an unsupported statement) and answer with the full JSON again." % (
                     "\n- ".join(problems[:15]), json.dumps(previous, ensure_ascii=False)[:6000]))
    return text


def translate_prompt(texts, problems=None):
    text = ("Translate every text into Russian (\"ru\") and Ukrainian (\"uk\").\n"
            "- Keep the meaning exactly: add nothing, drop nothing, do not strengthen or soften anything "
            "(\"the site says\" stays a hedge).\n"
            "- Keep every number, price, currency, age and product name exactly as written.\n"
            "- Russian: Russian letters only (never і, ї, є, ґ). Ukrainian: Ukrainian letters only (never ы, э, ё, ъ).\n"
            "- No superlatives, no promises, no safety claims.\n"
            "Answer with JSON only: {\"ru\": {\"<id>\": \"...\"}, \"uk\": {\"<id>\": \"...\"}} with exactly the same "
            "ids.\n\nTexts (JSON):\n%s" % json.dumps(texts, ensure_ascii=False))
    if problems:
        text += "\n\nThe previous translation was rejected:\n- %s\nTranslate again, fixing every problem." % \
            "\n- ".join(problems[:15])
    return text


# ---------------------------------------------------------------- reading the model's answer
def _item(x):
    if isinstance(x, str):
        return {"text": x.strip(), "claims": []}
    if isinstance(x, dict):
        claims = x.get("claims")
        claims = [str(c) for c in claims if isinstance(c, (str, int))] if isinstance(claims, list) else []
        return {"text": str(x.get("text") or "").strip(), "claims": claims}
    return None


def normalize(raw, profile):
    """Model JSON -> {section: item | [items]}, 'alternatives': [ids]}; None when it is not a card at all."""
    if not isinstance(raw, dict):
        return None
    out = {}
    for s in PROFILES[profile]:
        v = raw.get(s)
        if s in SINGLE:
            if isinstance(v, list):
                v = v[0] if v else None
            it = _item(v) if v is not None else None
            out[s] = it if it and it["text"] else None
        else:
            items = [_item(x) for x in (v if isinstance(v, list) else [v] if v else [])]
            out[s] = [x for x in items if x and x["text"]]
    alts = raw.get("alternatives")
    out["alternatives"] = [str(a) for a in alts if isinstance(a, (str, int))] if isinstance(alts, list) else []
    if not out.get("summary") and not any(out[s] for s in PROFILES[profile] if s not in SINGLE):
        return None
    return out


def items_of(draft, profile):
    """[(item id, section, item)] in order: summary, pricing, audience.1, ..."""
    out = []
    for s in PROFILES[profile]:
        v = draft.get(s)
        if s in SINGLE:
            if v:
                out.append((s, s, v))
        else:
            for i, it in enumerate(v or [], 1):
                out.append(("%s.%d" % (s, i), s, it))
    return out


# ---------------------------------------------------------------- the checks
def numbers(s):
    return {n.replace(",", ".").rstrip("0").rstrip(".") if "." in n.replace(",", ".") else n
            for n in NUMBER.findall(s or "")}


def strip_names(text, names):
    for n in sorted({n for n in names if n and len(n) >= 2}, key=len, reverse=True):
        text = re.sub(re.escape(n), " ", text, flags=re.I)
    return text


def text_problems(text, lang, catalog, cited, facts_by_id, own_names, other_names, where):
    """Problems of one item's text in one language."""
    p = []
    if not text.strip():
        return ["%s (%s): empty" % (where, lang)]
    if len(text) > MAX_ITEM:
        p.append("%s (%s): %d characters (at most %d)" % (where, lang, len(text), MAX_ITEM))
    if re.search(r"https?://|www\.|<[a-z/]", text, re.I):
        p.append("%s (%s): no links or HTML in the text" % (where, lang))
    plain = strip_names(text, own_names)
    low = plain.lower()
    rules = FORBIDDEN[lang] + (KIDS_FORBIDDEN[lang] if catalog in ("tales", "classes") else []) + \
        (TEACHERS[lang] if catalog == "classes" else [])
    for rx in rules:
        m = re.search(rx, low, re.I)
        if m:
            p.append("%s (%s): \"%s\" is a promise / superlative / unprovable claim" % (where, lang, m.group(0)))
    fields = {facts_by_id[c]["field"] for c in cited if c in facts_by_id}
    allowed = set()
    for c in cited:
        f = facts_by_id.get(c)
        if f:
            allowed |= numbers(json.dumps(f["value"], ensure_ascii=False) + " " + " ".join(f["quotes"]) + " " +
                               f["notes"])
    for n in sorted(numbers(plain) - allowed):
        p.append("%s (%s): the number %s is not in the cited facts" % (where, lang, n))
    free_text = re.sub(NOT_PRICE_FREE[lang], " ", low, flags=re.I)
    if re.search(FREE[lang], free_text, re.I):
        free_price = any(facts_by_id[c]["field"] == "pricing.free_plan" and facts_by_id[c]["value"] is True
                         for c in cited if c in facts_by_id) or "pricing.free_features" in fields or any(
            facts_by_id[c]["field"] == "pricing.type" and facts_by_id[c]["value"] in ("free", "freemium")
            for c in cited if c in facts_by_id)
        if not free_price and not fields & TRIAL_ONLY:
            p.append("%s (%s): says free, but cites no free-plan / free-price fact" % (where, lang))
        elif not free_price and not re.search(TRIAL[lang], low, re.I):
            p.append("%s (%s): only a trial is confirmed - a trial is not a free plan" % (where, lang))
    if re.search(AGE[lang], low, re.I) and not fields & {"ages", "age_rating"}:
        p.append("%s (%s): mentions an age without citing an ages fact" % (where, lang))
    for n in other_names:
        if n and len(n) >= 3 and re.search(r"(?<!\w)%s(?!\w)" % re.escape(n), text, re.I) and \
                n.lower() not in " ".join(own_names).lower():
            p.append("%s (%s): names another product (%s) - only the alternatives list may" % (where, lang, n))
    if lang == "en" and re.search(r"[а-яёіїєґ]", plain, re.I):
        p.append("%s (en): Cyrillic letters in the English text" % where)
    if lang in ("ru", "uk"):
        if len(re.findall(r"[а-яёіїєґ]", plain, re.I)) < max(3, len(re.findall(r"[a-z]", plain, re.I)) // 2):
            p.append("%s (%s): not written in %s" % (where, lang, {"ru": "Russian", "uk": "Ukrainian"}[lang]))
        if lang == "ru" and re.search(r"[іїєґ]", plain, re.I):
            p.append("%s (ru): Ukrainian letters (і ї є ґ) in the Russian text" % where)
        if lang == "uk" and re.search(r"[ыэёъ]", plain, re.I):
            p.append("%s (uk): Russian letters (ы э ё ъ) in the Ukrainian text" % where)
    return p


def check_draft(draft, profile, catalog, facts, candidates, own_names):
    """Problems of the English draft (empty list = it may be translated)."""
    p = []
    by_id = {f["id"]: f for f in facts}
    other = [c["name"] for c in candidates]
    if not draft.get("summary"):
        p.append("summary: missing")
    for iid, section, it in items_of(draft, profile):
        if not it["claims"]:
            p.append("%s: cites no fact - an item without a fact must not exist" % iid)
        bad = [c for c in it["claims"] if c not in by_id]
        if bad:
            p.append("%s: cites %s, which is not a supported fact" % (iid, ", ".join(bad)))
        cited = [c for c in it["claims"] if c in by_id]
        if section == "pricing" and not {by_id[c]["field"] for c in cited} & PRICING_FIELDS:
            p.append("pricing: cites no pricing fact (leave it out when the price is not confirmed)")
        p += text_problems(it["text"], "en", catalog, cited, by_id, own_names, other, iid)
    for s in PROFILES[profile]:
        if s not in SINGLE and len(draft.get(s) or []) > MAX_ITEMS:
            p.append("%s: %d items (at most %d)" % (s, len(draft[s]), MAX_ITEMS))
    ids = {c["id"] for c in candidates}
    for a in draft.get("alternatives", []):
        if a not in ids:
            p.append("alternatives: %s is not one of the offered catalog cards" % a)
    if len(draft.get("alternatives", [])) > 3:
        p.append("alternatives: at most 3")
    return p


def check_translation(tr, draft, profile, catalog, facts, candidates, own_names):
    """Problems of the ru / uk texts against the checked English draft."""
    p = []
    by_id = {f["id"]: f for f in facts}
    other = [c["name"] for c in candidates]
    items = items_of(draft, profile)
    if not isinstance(tr, dict):
        return ["translation: not a JSON object"]
    for lang in ("ru", "uk"):
        got = tr.get(lang)
        if not isinstance(got, dict):
            p.append("translation: no %s texts" % lang)
            continue
        extra = set(got) - {iid for iid, _, _ in items}
        if extra:
            p.append("%s: items that are not in the English text: %s" % (lang, ", ".join(sorted(map(str, extra)))[:200]))
        for iid, section, it in items:
            t = got.get(iid)
            if not isinstance(t, str) or not t.strip():
                p.append("%s %s: missing" % (lang, iid))
                continue
            t = t.strip()
            if numbers(strip_names(t, own_names)) != numbers(strip_names(it["text"], own_names)):
                p.append("%s %s: the numbers differ from the English text (%s vs %s)" % (
                    lang, iid, ", ".join(sorted(numbers(strip_names(t, own_names)))) or "none",
                    ", ".join(sorted(numbers(strip_names(it["text"], own_names)))) or "none"))
            ratio = len(t) / max(1, len(it["text"]))
            if not 0.5 <= ratio <= 2.2:
                p.append("%s %s: length differs too much from the English text (x%.1f) - added or dropped meaning?"
                         % (lang, iid, ratio))
            p += [x for x in text_problems(t, lang, catalog, [c for c in it["claims"] if c in by_id], by_id, own_names,
                                           other, iid) if "is not in the cited facts" not in x]
    return p


# ---------------------------------------------------------------- one card
class Budget:
    def __init__(self, calls, deadline=None, clock=time.monotonic):
        self.calls, self.deadline, self.clock = calls, deadline, clock
        self.used = 0

    def left(self):
        return self.calls - self.used > 0 and (self.deadline is None or self.clock() < self.deadline)


def ask(g, prompt, budget):
    budget.used += 1
    return g.ask_json(prompt)


def unavailable(e):
    """Gemini errors that are not the card's fault: try again on a later run."""
    s = str(e).lower()
    return any(w in s for w in ("paused", "no gemini_api_key", "no text models", "no answer after", "resumes at"))


def revision_request(rec):
    """The Quality Controller's open request for a new version of the CURRENT text (spec 8.7), or None."""
    enr = rec.get("enrichment") or {}
    rev = ((rec.get("quality") or {}).get("controller") or {}).get("revision") or {}
    if rev.get("requested") and rev.get("for_version") == enr.get("version") and \
            rev.get("fact_base_sha256") == E.fact_hash(rec) and rec.get("status") in E.ENRICHMENT_STATUSES:
        return rev
    return None


def human_request(rec, catalog, root=REPO):
    """A person's REQUEST_REVISION of the current text (stage 8, quality/review/decisions), or None."""
    from core.quality import review as R  # late: review needs nothing of enrich, enrich only this
    return R.human_request(rec, catalog, root)


def enrich_card(rec, card, catalog, g, all_cards, budget, at=None, refresh=False, keep=2, human=None):
    """-> (outcome, detail). outcome: enriched / enrichment_review / enrichment_failed / skipped.
    `human`: a person's open REQUEST_REVISION (human_request) - handled like the controller's request."""
    at = at or E.now_ts()
    fh = E.fact_hash(rec)
    old = rec.get("enrichment") or {}
    rev = revision_request(rec) or human
    if not refresh and not rev and old.get("fact_base_sha256") == fh and old.get("status") in E.ENRICHMENT_STATUSES \
            and not old.get("stale"):
        return "skipped", "already written from the same facts (use --refresh for a new version)"
    if rec["status"] != "researched" and not ((refresh or rev) and rec["status"] in E.ENRICHMENT_STATUSES):
        return "skipped", "status %s - only researched cards get a text" % rec["status"]
    if E.derive_status(rec) != "researched":
        return "skipped", "the evidence no longer supports researched (%s)" % E.derive_status(rec)
    facts = fact_base(rec)
    if budget.calls - budget.used < 2 or not budget.left():
        return "skipped", "Gemini budget of this run is used up"
    profile = profile_of(card, catalog)
    candidates = alternatives_for(card, catalog, all_cards)
    names = [n for n in (card.get("name"), card.get("name_en")) if n]
    unconfirmed = [f for f in E.REQUIRED[catalog] if f not in {x["field"] for x in facts}]
    problems, draft, tr = [], None, None
    try:
        revision = dict(rev, current=(old.get("languages") or {}).get("en")) if rev else None
        raw = ask(g, write_prompt(names[0] if names else card.get("id"), catalog, profile, facts, candidates,
                                  unconfirmed, revision=revision), budget)
        draft = normalize(raw, profile)
        if draft is None:
            out = save_version(rec, catalog, "enrichment_failed", at, profile, fh, g, None, None, [],
                               ["the model's answer is not a card"], keep)
            answered(rec, rev)
            return out, "the model's answer is not a card"
        problems = check_draft(draft, profile, catalog, facts, candidates, names)
        if problems and budget.calls - budget.used >= 2 and budget.left():
            raw2 = ask(g, write_prompt(names[0] if names else card.get("id"), catalog, profile, facts, candidates,
                                       unconfirmed, problems, raw), budget)
            d2 = normalize(raw2, profile)
            if d2 is not None:
                draft, problems = d2, check_draft(d2, profile, catalog, facts, candidates, names)
        if not problems:
            texts = {iid: it["text"] for iid, _, it in items_of(draft, profile)}
            if not budget.left():
                return "skipped", "Gemini budget of this run is used up before the translation"
            tr = ask(g, translate_prompt(texts), budget)
            tp = check_translation(tr, draft, profile, catalog, facts, candidates, names)
            if tp and budget.left():
                tr = ask(g, translate_prompt(texts, tp), budget)
                tp = check_translation(tr, draft, profile, catalog, facts, candidates, names)
            problems = tp
    except Exception as e:  # noqa: BLE001 - GeminiError or anything else: never stops the other cards
        if unavailable(e):
            return "skipped", "Gemini unavailable: %s" % str(e)[:160]
        out = save_version(rec, catalog, "enrichment_failed", at, profile, fh, g, draft, None, [],
                           ["the model gave no usable answer: %s" % str(e)[:200]], keep)
        answered(rec, rev)
        return out, str(e)[:200]
    status = "enrichment_review" if problems else "enriched"
    save_version(rec, catalog, status, at, profile, fh, g, draft, tr if not problems else None,
                 [a for a in draft.get("alternatives", []) if a in {c["id"] for c in candidates}][:3], problems, keep)
    answered(rec, rev)
    return status, "; ".join(problems[:3])


def answered(rec, rev):
    """The new version answers the controller's request: it is closed (the attempt stays counted)."""
    if rev and rev.get("by") != "human":  # a person's request is answered by the new version itself
        r = rec["quality"]["controller"]["revision"]
        r["requested"] = False
        r["answered_version"] = rec["enrichment"]["version"]


def save_version(rec, catalog, status, at, profile, fh, g, draft, tr, alternatives, problems, keep=2):
    old = copy.deepcopy(rec.get("enrichment") or {})
    previous = old.pop("previous", []) if old else []
    if old:
        previous = ([old] + previous)[:keep]
    langs = {}
    if draft:
        for lang in LANGS:
            if lang != "en" and not (isinstance(tr, dict) and isinstance(tr.get(lang), dict)):
                continue
            block = {"language": lang}
            for s in PROFILES[profile]:
                def tx(iid, it):
                    t = it["text"] if lang == "en" else str(tr[lang].get(iid, "")).strip()
                    return {"text": t, "claims": list(it["claims"])}
                v = draft.get(s)
                if s in SINGLE:
                    block[s] = tx(s, v) if v else None
                else:
                    block[s] = [tx("%s.%d" % (s, i), it) for i, it in enumerate(v or [], 1)]
            langs[lang] = block
    cited = sorted({c for b in langs.values() for s, v in b.items() if s != "language"
                    for it in (v if isinstance(v, list) else [v] if v else []) for c in it["claims"]})
    claim_ids = {c["claim_id"] for c in rec["claims"]}
    model = (getattr(g, "used", None) or [""])[-1]
    rec["enrichment"] = {
        "version": int(old.get("version", 0)) + 1 if old else 1,
        "status": status, "created_at": at, "profile": profile,
        "model_version": model, "prompt_version": PROMPT_VERSION, "fact_base_sha256": fh,
        "languages": langs, "alternatives": alternatives,
        "editorial_notes": editorial_notes(rec, catalog),
        "source_claims": [c for c in cited if c in claim_ids],
        "problems": [str(x)[:300] for x in problems[:20]],
        "previous": previous,
    }
    E._log(rec, "enrichment_saved", rec["item_id"], old={"version": old.get("version")} if old else None,
           new={"version": rec["enrichment"]["version"], "status": status}, reason="enrichment (%s)" % PROMPT_VERSION,
           model=model, prompt_version=PROMPT_VERSION, at=at)
    E.set_status(rec, status, reason="enrichment (%s)" % PROMPT_VERSION, at=at)
    while len(json.dumps(rec, ensure_ascii=False).encode("utf-8")) > E.MAX_FILE_BYTES - 4096 and \
            rec["enrichment"]["previous"]:
        rec["enrichment"]["previous"].pop()  # the oldest version goes first (it stays in git history)
    return status


# ---------------------------------------------------------------- runs
def pending(catalog, root=REPO):
    d = os.path.join(root, E.STORE, catalog)
    out = []
    if os.path.isdir(d):
        for n in sorted(os.listdir(d)):
            try:
                rec = E.load_record(os.path.join(d, n))
            except (OSError, ValueError):
                continue
            enr = rec.get("enrichment") or {}
            if rec.get("status") == "researched" and (not enr.get("status") or enr.get("stale")) or \
                    revision_request(rec) or (rec.get("status") in E.ENRICHMENT_STATUSES and
                                              human_request(rec, catalog, root)):
                out.append(rec.get("item_id"))
    return out


def run(catalog, ids, root=REPO, g=None, cfg=None, today=None, refresh=False, make_gemini=None):
    """Write texts for the given card ids -> summary. Gemini is created only when a card really needs it."""
    cfg = cfg or load_config(root)[1]
    all_cards = cards(catalog, root)
    by_id = {x.get("id"): x for x in all_cards}
    budget = Budget(int(cfg["max_gemini_calls_per_run"]), time.monotonic() + float(cfg["time_budget_seconds"]))
    summary = {"catalog": catalog, "prompt_version": PROMPT_VERSION, "items": [], "skipped": [], "statuses": {}}
    done = 0
    for iid in ids:
        card = by_id.get(iid)
        rec = E.get_record(catalog, iid, root) if card else None
        if not card or not rec:
            summary["skipped"].append({"id": iid, "why": "no card" if not card else "no evidence record"})
            continue
        human = human_request(rec, catalog, root) if rec["status"] in E.ENRICHMENT_STATUSES else None
        if rec["status"] != "researched" and not ((refresh or revision_request(rec) or human) and
                                                  rec["status"] in E.ENRICHMENT_STATUSES):
            summary["skipped"].append({"id": iid, "why": "status %s - only researched cards get a text"
                                       % rec["status"]})
            continue
        if done >= int(cfg["max_items_per_run"]):
            summary["skipped"].append({"id": iid, "why": "over the per-run limit (next run)"})
            continue
        if g is None:
            try:
                g = (make_gemini or default_gemini)()
            except Exception as e:  # noqa: BLE001 - no keys: every card waits for a later run
                summary["skipped"] += [{"id": i, "why": "Gemini unavailable: %s" % str(e)[:120]}
                                       for i in ids[ids.index(iid):]]
                break
        at = E.now_ts()
        if today and today < at[:10]:
            at = today + "T12:00:00Z"
        try:
            outcome, detail = enrich_card(rec, card, catalog, g, all_cards, budget, at, refresh,
                                          int(cfg.get("keep_versions", 2)), human)
            if outcome != "skipped":
                E.save_record(rec, root, today=today)
        except Exception as e:  # noqa: BLE001
            outcome, detail = "skipped", "enrichment failed to save: %s" % str(e)[:200]
        if outcome == "skipped":
            summary["skipped"].append({"id": iid, "why": detail})
            continue
        done += 1
        summary["statuses"][outcome] = summary["statuses"].get(outcome, 0) + 1
        summary["items"].append({"id": iid, "name": card.get("name_en") or card.get("name"), "status": outcome,
                                 "problems": rec["enrichment"]["problems"][:3],
                                 "version": rec["enrichment"]["version"]})
        log("%s/%s: %s (version %d)%s" % (catalog, iid, outcome, rec["enrichment"]["version"],
                                          "; " + detail if outcome != "enriched" and detail else ""))
    summary["gemini_calls"] = budget.used
    return summary


def default_gemini():
    from core.gemini import Gemini
    return Gemini()


def show(catalog, iid, lang="en", root=REPO):
    rec = E.get_record(catalog, iid, root)
    if not rec or not rec.get("enrichment"):
        print("no text for %s/%s" % (catalog, iid))
        return 1
    enr = rec["enrichment"]
    print("%s/%s: %s, version %d, %s, %s%s" % (catalog, iid, enr["status"], enr["version"], enr["model_version"] or "?",
                                                enr["prompt_version"], " (stale)" if enr.get("stale") else ""))
    block = enr["languages"].get(lang) or {}
    for s in PROFILES.get(enr.get("profile"), []):
        v = block.get(s)
        for it in (v if isinstance(v, list) else [v] if v else []):
            print("  [%s] %s  (%s)" % (s, it["text"], ", ".join(it["claims"])))
    for n in enr["editorial_notes"]:
        print("  note: " + n)
    for p in enr["problems"]:
        print("  PROBLEM: " + p)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--catalog", required=True, choices=sorted(E.CATALOGS))
    r.add_argument("--ids", default="")
    r.add_argument("--pending", action="store_true", help="also researched cards that have no text yet")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--refresh", action="store_true", help="a new version even when the facts did not change")
    r.add_argument("--today", default="")
    r.add_argument("--root", default=REPO)
    s = sub.add_parser("show")
    s.add_argument("catalog", choices=sorted(E.CATALOGS))
    s.add_argument("item_id")
    s.add_argument("--lang", default="en", choices=LANGS)
    s.add_argument("--root", default=REPO)
    a = ap.parse_args(argv)
    if a.cmd == "show":
        return show(a.catalog, a.item_id, a.lang, a.root)
    on, cfg = load_config(a.root)
    if not on or not cfg.get("enabled", True):
        print("enrichment: switched off in core/quality.json")
        print("ENRICH_SUMMARY " + json.dumps({"catalog": a.catalog, "disabled": True}))
        return 0
    ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    if a.pending:
        ids += [i for i in pending(a.catalog, a.root) if i not in ids]
    if a.limit > 0:
        ids = ids[:a.limit]
    summary = run(a.catalog, ids, a.root, cfg=cfg, today=a.today or None, refresh=a.refresh)
    print("ENRICH_SUMMARY " + json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
