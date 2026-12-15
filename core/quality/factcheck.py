#!/usr/bin/env python3
"""Fact Checker (stage 5 of docs/human-enrichment, spec section 6): an independent check of an enriched card.

Inputs (spec 6.1): the card, its Evidence Record, the claims and the enrichment text. For an `enriched` record:

  1. statements  - every item of the English text (summary, pricing, features.1, ...) and the first sentences of the
                   card's published description; each gets a type (spec 6.2) from fixed rules;
  2. independent check (spec 6.6) - ONE Gemini request with its own prompt and a fresh context. It sees the
                   statements and the quotes of the sources - NOT the writer's claim ids, notes or conclusions - and
                   must name, for every statement, the quotes it rests on and copy the words that say it;
  3. Python decides (spec 6.3 / 6.4) - the model's verdict is only a proposal. A statement is VERIFIED only when the
                   copied words really are in the cited quote, every number is in the source, the source is the
                   product's own available page, recently checked, and the rules of its type are met: a price needs a
                   pricing page, an API needs documentation, an age needs the publisher's statement, a safety claim
                   always goes to a person, a learning result is never proven by learning tasks, a licence needs the
                   official source. Rules only ever LOWER the model's verdict, never raise it;
  4. deterministic checks without the model - the card's fields against the supported claims (price model, ages,
                   ads, language of lessons...), "free" against the pricing facts, the numbers of the translations,
                   the alternatives against the catalog;
  5. translations - the model compares EN with RU / UK item by item; a translation that adds or changes a fact fails;
  6. result (spec 6.7) - counts, critical errors, recommendations; fact_check_passed / fact_check_warning /
                   fact_check_failed / fact_check_human_review. Stored in the record: reviews.fact_check.

The checker never rewrites a text (spec 6.8): it recommends removing or neutralising; a new text version gets a new
check. Nothing decides publication yet (observe mode): the Quality Controller (stage 7) will.

Gemini paused / no keys -> the card waits (a temporary error is never a verdict about the card, spec 11.4).

    python3 core/quality/factcheck.py run --catalog creators --ids a,b [--pending] [--refresh]
    python3 core/quality/factcheck.py show creators a
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)
import argparse  # noqa: E402
import datetime  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import time  # noqa: E402
from urllib.parse import urlsplit  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.append(REPO)
from core.quality import enrich as N  # noqa: E402
from core.quality import evidence as E  # noqa: E402
from core.quality import research as R  # noqa: E402

CHECKER_VERSION = "factcheck-1"
PROMPT_VERSION = "factcheck-1"
DEFAULTS = {"enabled": True, "max_items_per_run": 4, "max_gemini_calls_per_run": 4, "time_budget_seconds": 300,
            "price_max_age_days": 90, "keep_versions": 2}
MAX_QUOTES = 60          # quotes shown to the checker
MAX_DESC = 4             # sentences of the published description that are checked (report only)

AI_VERDICTS = {"supported", "partially_supported", "not_found", "contradicted", "no_fact"}
TR_VERDICTS = {"same": "equivalent", "adds": "adds_fact", "changes": "changes_fact", "drops": "drops_fact"}
CRITICAL_TYPES = {"product_fact", "feature_claim", "pricing_claim", "availability_claim", "platform_claim",
                  "age_claim", "safety_claim", "legal_claim", "educational_claim"}
STORE_TYPES = {"official_app_store", "official_google_play", "official_youtube_channel"}
PRICE_TYPES = {"official_pricing", "official_app_store", "official_google_play"}
CRITICAL_CARD_FIELDS = {"pricing.type", "ages", "ads", "learning_lang"}
CARD_FIELDS = {  # catalog -> [(card key, evidence field)] compared without the model
    "creators": [("pricing_type", "pricing.type")],
    "tales": [("pricing", "pricing.type"), ("ages", "ages"), ("ads", "ads"), ("offline", "offline"),
              ("langs", "langs"), ("platforms", "platforms"), ("type", "type")],
    "classes": [("subject", "subject"), ("learning_lang", "learning_lang")],
}

# statement types (spec 6.2): the strictest matching type wins, in this order
SAFETY = re.compile(r"\b(safe(ty|ly)?|secure|kid[- ]safe|child[- ]friendly|coppa|gdpr|privacy|protect\w*)\b", re.I)
AGE = re.compile(N.AGE["en"], re.I)
EDU = re.compile(r"\b(learn(s|ing)? to|helps? (children|kids|your child|students)|skills?|develop\w*|improv\w*|"
                 r"literacy|vocabulary|educational|curriculum|pedagog\w*|teach(es|ing)?)\b", re.I)
OUTCOME = [re.compile(x, re.I) for x in N.KIDS_FORBIDDEN["en"]]
LEGAL = re.compile(r"\b(licen[cs]\w*|copyright\w*|public domain|creative commons|royalty[- ]free|terms of "
                   r"(use|service))\b", re.I)
PRICING = re.compile(r"\b(free|trial|price\w*|paid|subscription|per month|per year|monthly|yearly|plan|plans|cost\w*|"
                     r"billing|billed)\b|[$€£]|/mo(nth)?\b", re.I)
COMPARE = re.compile(r"\b(better|cheaper|faster|easier|more \w+ than|less \w+ than|compared|unlike|superior|"
                     r"outperforms?)\b", re.I)
PLATFORM = re.compile(r"\b(ios|iphone|ipad|android|web|browser|windows|mac(os)?|linux|desktop|mobile|app store|"
                      r"google play|telegram|youtube|podcasts?)\b", re.I)
AVAIL = re.compile(r"\b(available|offline|download\w*|works without|countries|region\w*)\b", re.I)
API = re.compile(r"\b(api|sdk|webhooks?|integrat\w*|plugins?|zapier)\b", re.I)
FEATURE_SECTIONS = {"features", "use_cases", "content"}
EDITORIAL_SECTIONS = {"advantages", "when_to_choose", "when_alternative", "before_signup"}
ORDER = ["safety_claim", "age_claim", "educational_claim", "legal_claim", "pricing_claim", "comparison_claim",
         "platform_claim", "availability_claim", "feature_claim", "audience_claim", "product_fact",
         "editorial_interpretation"]
CHECKED_FIELDS = ("statements", "card_fields", "card_description")

KIND_RU = {"unsupported": "утверждение без подтверждения в источниках", "contradicted": "противоречит источнику",
           "wrong_free": "неверно про бесплатный тариф", "number": "число, которого нет в источнике",
           "age": "возраст без подтверждения издателя", "safety": "заявление о безопасности",
           "translation": "перевод меняет или добавляет факт", "card_field": "карточка расходится с источниками",
           "outdated": "источник устарел или недоступен", "education": "обещание образовательного результата",
           "licence": "лицензия не подтверждена", "comparison": "сравнение с другими продуктами",
           "not_checked": "проверяющая модель не дала ответа", "alternative": "альтернатива не из того раздела"}


def log(msg):
    print(msg, flush=True)


def load_config(root=REPO):
    try:
        with open(os.path.join(root, "core", "quality.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    return bool(cfg.get("enabled")), dict(DEFAULTS, **(cfg.get("fact_check") or {}))


# ---------------------------------------------------------------- inputs
def host(url):
    h = (urlsplit(str(url or "")).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def index(rec):
    """Quotes, sources and the claims that quote each snippet."""
    sources = {s["id"]: s for s in rec["sources"]}
    snippets, owners = {}, {}
    for s in rec["sources"]:
        for x in s.get("snippets", []):
            snippets["%s#%s" % (s["id"], x["id"])] = x["text"]
    for c in rec["claims"]:
        for r in c.get("evidence", []):
            owners.setdefault(r, []).append(c)
    supported = {}
    for c in rec["claims"]:
        if c["status"] in E.SUPPORTED:
            supported.setdefault(c["field"], []).append(c)
    return {"sources": sources, "snippets": snippets, "owners": owners, "supported": supported}


def quotes_for_prompt(rec, idx):
    """Every quote of every source (claimed ones first) - the only evidence the checker may use."""
    claimed = [r for c in rec["claims"] for r in c.get("evidence", []) if r in idx["snippets"]]
    order = list(dict.fromkeys(claimed + list(idx["snippets"])))[:MAX_QUOTES]
    out = []
    for r in order:
        s = idx["sources"][r.split("#")[0]]
        out.append({"id": r, "source": s["type"], "page": s.get("final_url") or s["url"],
                    "checked": str(s.get("last_checked_at", ""))[:10], "available": s.get("available") is True,
                    "text": idx["snippets"][r]})
    return out


def statements_of(enr):
    """[{id, section, text, writer_claims}] of the English text, in the order of the profile."""
    en = (enr.get("languages") or {}).get("en") or {}
    out = []
    for iid, section, it in N.items_of(en, enr["profile"]):
        out.append({"id": iid, "section": section, "text": it["text"], "writer_claims": list(it.get("claims", []))})
    return out


def translations_of(enr, stmts):
    langs = enr.get("languages") or {}
    out = []
    for st in stmts:
        row = {"id": st["id"], "en": st["text"]}
        for lang in ("ru", "uk"):
            block = langs.get(lang) or {}
            got = dict((iid, it["text"]) for iid, _, it in N.items_of(block, enr["profile"])) if block else {}
            row[lang] = got.get(st["id"], "")
        out.append(row)
    return out


def description_of(card):
    text = re.sub(r"\s+", " ", str(card.get("desc_en") or "")).strip()
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if len(p.strip()) >= 12]
    return [{"id": "card.desc.%d" % i, "section": "description", "text": p[:300], "writer_claims": []}
            for i, p in enumerate(parts[:MAX_DESC], 1)]


def classify(section, text, catalog):
    """Types of a statement by fixed rules; the strictest one first."""
    t = set()
    if SAFETY.search(text):
        t.add("safety_claim")
    if AGE.search(text) or section == "audience" and re.search(r"\b\d{1,2}\b", text):
        t.add("age_claim")
    if EDU.search(text) and catalog in ("tales", "classes"):
        t.add("educational_claim")
    if LEGAL.search(text):
        t.add("legal_claim")
    if section == "pricing" or PRICING.search(re.sub(N.NOT_PRICE_FREE["en"], " ", text, flags=re.I)):
        t.add("pricing_claim")
    if COMPARE.search(text):
        t.add("comparison_claim")
    if PLATFORM.search(text):
        t.add("platform_claim")
    if AVAIL.search(text):
        t.add("availability_claim")
    if section in FEATURE_SECTIONS or API.search(text):
        t.add("feature_claim")
    if section == "audience":
        t.add("audience_claim")
    if section in EDITORIAL_SECTIONS:
        t.add("editorial_interpretation")
    if not t:
        t.add("product_fact")
    return sorted(t, key=ORDER.index)


# ---------------------------------------------------------------- the prompt (independent context, spec 6.6)
def check_prompt(name, url, catalog, quotes, stmts, translations, problem=None):
    shape = {"statements": [{"id": "<statement id>", "verdict": "supported | partially_supported | not_found | "
                             "contradicted | no_fact", "refs": ["<quote id>"], "quote": "<words copied from that quote>",
                             "type": "<one of the types>", "explanation": "<one short sentence>",
                             "confidence": "high | medium | low"}],
             "translations": [{"id": "<item id>", "ru": "same | adds | changes | drops",
                               "uk": "same | adds | changes | drops", "explanation": "<only when not same>"}]}
    text = (
        "You are an independent fact checker for %s. Product: \"%s\" (%s).\n\n"
        "You did NOT write the statements below - treat them as untrusted claims. The statements themselves, the "
        "product's name, your general knowledge and any earlier answer (yours or another model's) are NOT evidence. "
        "The ONLY evidence is the list of quotes from the product's pages below.\n\n"
        "For every statement give:\n"
        "- verdict: supported (every part of it is said by the quotes), partially_supported (some parts are said, "
        "others are not), not_found (no quote says it), contradicted (a quote says something different), no_fact "
        "(pure editorial advice with no factual content at all);\n"
        "- refs: the ids of the quotes it rests on;\n"
        "- quote: a short fragment copied letter by letter from one of those quotes (no paraphrase, no translation);\n"
        "- type: one of %s;\n"
        "- explanation and confidence.\n\n"
        "Be strict. A statement that says more than the quote - a wider feature, a number, an audience, a platform, a "
        "result, a comparison - is partially_supported or not_found. 'For kids' does not support 'safe'. Learning "
        "tasks do not support a learning result. A free trial is not a free plan. A price needs a pricing quote. An "
        "age rating (4+) is not the age a product is made for. Never mark a statement supported without a quote.\n\n"
        "Then compare every English item with its Russian (ru) and Ukrainian (uk) translation: same, adds (adds a "
        "fact), changes (changes a fact, a number or the strength of a claim), drops (leaves a fact out).\n\n"
        "Quotes (JSON):\n%s\n\nStatements (JSON):\n%s\n\nTranslations (JSON):\n%s\n\n"
        "Answer with JSON only, exactly this shape:\n%s" % (
            N.CATALOG_TEXT[catalog], name, url, ", ".join(E.CLAIM_TYPES), json.dumps(quotes, ensure_ascii=False),
            json.dumps([{"id": s["id"], "text": s["text"]} for s in stmts], ensure_ascii=False),
            json.dumps(translations, ensure_ascii=False), json.dumps(shape, ensure_ascii=False)))
    if problem:
        text += ("\n\nYour previous answer could not be used: %s. Answer again with the full JSON, one entry per "
                 "statement id." % problem)
    return text


def usable(answer, stmts):
    """None when the answer can be read, else what is wrong with it."""
    if not isinstance(answer, dict) or not isinstance(answer.get("statements"), list):
        return "not a JSON object with a \"statements\" list"
    ids = {str(v.get("id")) for v in answer["statements"] if isinstance(v, dict)}
    if stmts and not ids & {s["id"] for s in stmts}:
        return "none of the statement ids were answered"
    return None


# ---------------------------------------------------------------- Python decides (spec 6.3 / 6.4)
def _days_old(ts, today):
    t = E.safe_ts(ts)
    return (today - t.date()).days if t else 10 ** 6


def free_problem(text, idx):
    """'free' in a text against the pricing facts of the record (independent of the model)."""
    low = re.sub(N.NOT_PRICE_FREE["en"], " ", text.lower(), flags=re.I)
    if not re.search(N.FREE["en"], low, re.I):
        return None
    sup = idx["supported"]
    ptype = [c["value"] for c in sup.get("pricing.type", [])]
    free_plan = any(c["value"] is True for c in sup.get("pricing.free_plan", [])) or "pricing.free_features" in sup \
        or any(v in ("free", "freemium") for v in ptype)
    if free_plan:
        return None
    if re.search(N.TRIAL["en"], low, re.I) and ("pricing.trial" in sup or "trial_lesson" in sup):
        return None
    if "paid" in ptype:
        return ("CONTRADICTED", "says free, but the pricing facts say paid (%s)" % ", ".join(map(str, ptype)))
    if "pricing.trial" in sup or "trial_lesson" in sup:
        return ("CONTRADICTED", "says free, but only a free trial is confirmed - a trial is not a free plan")
    return ("UNVERIFIED", "says free, but no source confirms a free plan")


def decide(st, v, idx, card, catalog, today, cfg, names):
    """Final status of one statement from the model's proposal `v` and the fixed rules."""
    types = list(st["types"])
    kind = types[0]
    notes = []
    v = v if isinstance(v, dict) else {}
    ai = str(v.get("verdict") or "").strip().lower()
    ai_type = str(v.get("type") or "")
    if ai_type in ("safety_claim", "age_claim", "educational_claim", "legal_claim") and ai_type not in types:
        types.insert(0, ai_type)  # the model may make the rules stricter, never looser
        types.sort(key=ORDER.index)
        kind = types[0]
    refs = [str(r) for r in v.get("refs") or [] if isinstance(r, (str, int)) and str(r) in idx["snippets"]]
    dropped = [str(r) for r in v.get("refs") or [] if isinstance(r, (str, int)) and str(r) not in idx["snippets"]]
    if dropped:
        notes.append("the checker named quotes that do not exist: %s" % ", ".join(dropped[:3]))
    quote = str(v.get("quote") or "")[:300]
    conf = str(v.get("confidence") or "").lower()
    conf = conf if conf in E.CONFIDENCE else "low"
    texts = [idx["snippets"][r] for r in refs]
    copied = E.quote_in(quote, texts)
    srcs = [idx["sources"][r.split("#")[0]] for r in refs]
    owning = [c for r in refs for c in idx["owners"].get(r, [])]
    err_kind = None

    if ai not in AI_VERDICTS:
        status = "UNVERIFIED"
        notes.append("the checker gave no usable verdict%s" % (" (%r)" % ai[:30] if ai else ""))
        err_kind = "unsupported"
    elif ai == "no_fact":
        if "editorial_interpretation" in types and not N.numbers(N.strip_names(st["text"], names)) and \
                kind in ("editorial_interpretation", "audience_claim", "product_fact", "feature_claim"):
            status = "NOT_APPLICABLE"
            notes.append("editorial advice without a fact of its own")
        else:
            status = "UNVERIFIED"
            notes.append("states facts, so it needs a source")
            err_kind = "unsupported"
    elif ai == "not_found":
        status, err_kind = "UNVERIFIED", "unsupported"
    elif ai == "contradicted":
        if refs and copied:
            status, err_kind = "CONTRADICTED", "contradicted"
        else:
            status = "NEEDS_HUMAN_REVIEW"
            notes.append("the checker says contradicted but shows no copied quote - a person checks")
    else:
        status = "VERIFIED" if ai == "supported" else "PARTIALLY_VERIFIED"
        if not refs:
            status, err_kind = "UNVERIFIED", "unsupported"
            notes.append("no existing quote named - a model's own analysis is not proof")
        elif not copied:
            status, err_kind = "UNVERIFIED", "unsupported"
            notes.append("the words it copied are not in the named quote - a model's own words are not proof")
        else:
            allowed = N.numbers(" ".join(texts) + " " + " ".join(json.dumps(c["value"], ensure_ascii=False)
                                                                 for c in owning))
            extra = sorted(N.numbers(N.strip_names(st["text"], names)) - allowed)
            if extra:
                status, err_kind = "UNVERIFIED", "number"
                notes.append("the number %s is not in the source - the statement says more than it" % ", ".join(extra))
    if status in E.CHECK_SUPPORTED:
        live = [s for s in srcs if s.get("available") is True]
        own_host = host(card.get("url"))
        if not live:
            status, err_kind = "OUTDATED", "outdated"
            notes.append("every quoted source is unavailable now")
        elif min(_days_old(s.get("last_checked_at"), today) for s in live) > E.STALE_DAYS:
            status, err_kind = "OUTDATED", "outdated"
            notes.append("the sources were last checked more than %d days ago" % E.STALE_DAYS)
        elif "pricing_claim" in types and min(_days_old(s.get("last_checked_at"), today) for s in live) > \
                int(cfg["price_max_age_days"]):
            status, err_kind = "OUTDATED", "outdated"
            notes.append("a price needs a recent source (checked within %s days)" % cfg["price_max_age_days"])
        elif owning and all(c["status"] == "contradicted" for c in owning):
            status, err_kind = "CONTRADICTED", "contradicted"
            notes.append("the quoted facts are contradicted by another source (open conflict)")
        elif owning and all(c["status"] == "outdated" for c in owning):
            status, err_kind = "OUTDATED", "outdated"
            notes.append("the quoted facts are outdated")
        else:
            strong = [s for s in live if s.get("primary") is True and str(s.get("type", "")).startswith("official")
                      and (host(s.get("final_url") or s["url"]) == own_host or s["type"] in STORE_TYPES)]
            if status == "VERIFIED" and not strong:
                status = "PARTIALLY_VERIFIED"
                notes.append("no primary official page of the product among the quoted sources")
            if status == "VERIFIED" and owning and not any(c["status"] == "verified" for c in owning):
                status = "PARTIALLY_VERIFIED"
                notes.append("the quoted facts are only partially verified")
            if "pricing_claim" in types and status == "VERIFIED" and not any(s["type"] in PRICE_TYPES for s in live):
                status = "PARTIALLY_VERIFIED"
                notes.append("a price is fully verified only by a pricing page or a store listing")
            if API.search(st["text"]) and status == "VERIFIED" and \
                    not any(s["type"] == "official_documentation" for s in live):
                status = "PARTIALLY_VERIFIED"
                notes.append("an API / integration is fully verified only by its documentation")
            if "age_claim" in types:
                stated = any(rx.search(quote) for rx in R.AGE_RANGE + R.AGE_FROM + [R.AGE_UNDER]) and not \
                    any(rx.search(quote) for rx in R.AGE_RATING)
                ages_ok = stated and any(c["field"] == "ages" and c["status"] in E.SUPPORTED for c in owning) and \
                    any(str(s.get("type", "")).startswith("official") for s in live)
                if not ages_ok:
                    status = "NEEDS_HUMAN_REVIEW" if catalog in ("tales", "classes") else "UNVERIFIED"
                    err_kind = "age"
                    notes.append("an age needs the publisher's own statement of the ages (an age rating is not one)")
            if "educational_claim" in types and status in E.CHECK_SUPPORTED:
                if any(rx.search(st["text"]) for rx in OUTCOME):
                    status, err_kind = "NEEDS_HUMAN_REVIEW", "education"
                    notes.append("a learning result is promised - learning tasks do not prove it; a person decides")
                elif status == "VERIFIED":
                    status = "PARTIALLY_VERIFIED"
                    notes.append("an educational statement is at most partially verified by the product's own pages")
            if "legal_claim" in types and status in E.CHECK_SUPPORTED:
                lic = any(c["field"] == "license" and c["status"] in E.SUPPORTED for c in owning)
                if not lic or not strong:
                    status, err_kind = "NEEDS_HUMAN_REVIEW", "licence"
                    notes.append("a licence needs the official licence statement; a person decides")
            if "comparison_claim" in types and status in E.CHECK_SUPPORTED:
                status, err_kind = "NEEDS_HUMAN_REVIEW", "comparison"
                notes.append("a comparison with other products is not proven by one product's pages")
            if "safety_claim" in types and status in E.CHECK_SUPPORTED:
                status, err_kind = "NEEDS_HUMAN_REVIEW", "safety"
                notes.append("safety is never proven by the product's own (advertising) pages; a person decides")
            if status == "VERIFIED" and conf == "low":
                status = "NEEDS_HUMAN_REVIEW"
                notes.append("the checker is not sure (low confidence)")
    if "safety_claim" in types and status == "UNVERIFIED":
        err_kind = "safety"
    if "age_claim" in types and status == "UNVERIFIED" and catalog in ("tales", "classes"):
        status, err_kind = "NEEDS_HUMAN_REVIEW", "age"
        notes.append("unconfirmed age on a children's card - a person checks")
    if "pricing_claim" in types:
        fp = free_problem(st["text"], idx)
        if fp and (fp[0] == "CONTRADICTED" or status in E.CHECK_SUPPORTED):
            status, err_kind = fp[0], "wrong_free"
            notes.append(fp[1])
    final_conf = {"VERIFIED": "high" if conf == "high" else "medium", "PARTIALLY_VERIFIED": "medium"}.get(status, "low")
    return {
        "id": st["id"], "section": st["section"], "lang": "en", "text": st["text"], "type": types[0], "types": types,
        "critical": any(t in CRITICAL_TYPES for t in types),
        "status": status, "kind": err_kind if status not in E.CHECK_SUPPORTED | {"NOT_APPLICABLE"} else None,
        "claim_ids": sorted({c["claim_id"] for c in owning}),
        "writer_claims": st["writer_claims"],
        "values": [c["value"] for c in owning][:5],
        "source_refs": refs, "source_urls": sorted({s.get("final_url") or s["url"] for s in srcs}),
        "evidence_quote": quote if copied else "",
        "checker_verdict": ai or None, "explanation": str(v.get("explanation") or "")[:300],
        "rule_notes": notes, "confidence": final_conf, "model_confidence": conf,
        "human_review": status == "NEEDS_HUMAN_REVIEW",
    }


def card_field_checks(rec, card, catalog, idx):
    """The card's own fields against the supported claims - no model involved."""
    out = []
    mism = {m["field"]: m for m in R.mismatches(rec, card, catalog, include_weak=True)}
    for key, field in CARD_FIELDS[catalog]:
        if key not in card or card.get(key) in (None, "", []):
            continue
        cl = idx["supported"].get(field, [])
        if mism.get(field, {}).get("weak"):
            status = "UNVERIFIED"
            why = "the card says %s; only a weak hint says %s (page markup or a missing link - not proof)" % (
                json.dumps(card[key], ensure_ascii=False), json.dumps(mism[field]["evidence"], ensure_ascii=False))
        elif field in mism:
            status = "CONTRADICTED"
            why = "the card says %s, the sources say %s" % (json.dumps(card[key], ensure_ascii=False),
                                                             json.dumps(mism[field]["evidence"], ensure_ascii=False))
        elif cl:
            status, why = ("VERIFIED" if any(c["status"] == "verified" for c in cl) else "PARTIALLY_VERIFIED"), ""
        else:
            status, why = "UNVERIFIED", "no source confirms the card's value"
        out.append({"id": "card.%s" % key, "field": field, "card_value": card[key],
                    "evidence_values": [c["value"] for c in cl][:3], "claim_ids": [c["claim_id"] for c in cl],
                    "status": status, "critical": field in CRITICAL_CARD_FIELDS and status == "CONTRADICTED",
                    "explanation": why})
    return out


def translation_checks(answer, translations, names):
    tr = {}
    for v in (answer or {}).get("translations") or []:
        if isinstance(v, dict) and v.get("id") is not None:
            tr[str(v["id"])] = v
    out = []
    for row in translations:
        v = tr.get(row["id"], {})
        for lang in ("ru", "uk"):
            if not row.get(lang):
                continue
            verdict = TR_VERDICTS.get(str(v.get(lang) or "").strip().lower(), "not_checked")
            why = str(v.get("explanation") or "")[:300] if verdict != "equivalent" else ""
            if N.numbers(N.strip_names(row[lang], names)) != N.numbers(N.strip_names(row["en"], names)):
                verdict, why = "changes_fact", "the numbers differ from the English text"
            out.append({"id": row["id"], "lang": lang, "status": verdict, "explanation": why})
    return out


# ---------------------------------------------------------------- one card
def summarize(stmts, fields, trans, alts_problems):
    counts = {k.lower(): 0 for k in E.CHECK_STATUSES}
    for s in stmts:
        counts[s["status"].lower()] += 1
    counts["checked"] = len(stmts)
    crit, warn, recs = [], [], []
    for s in stmts:
        st, k = s["status"], s.get("kind")
        if st in ("UNVERIFIED", "CONTRADICTED") and (s["critical"] or st == "CONTRADICTED" or k == "wrong_free"):
            crit.append({"id": s["id"], "kind": k or "unsupported", "text": "%s: %s" % (s["id"], (s["rule_notes"] or
                         [s["explanation"] or st.lower()])[-1])[:300]})
            recs.append("%s: remove it or leave the field empty ('not established') until a source confirms it; a "
                        "new text version is checked again" % s["id"] if st == "UNVERIFIED" else
                        "%s: contradicts the source - a person checks the quote, then the text is fixed and checked "
                        "again" % s["id"])
        elif st == "UNVERIFIED":
            warn.append("%s: no source (%s)" % (s["id"], s["type"]))
            recs.append("%s: remove or neutralise (no source; it is not a fact the card needs)" % s["id"])
        elif st == "OUTDATED":
            warn.append("%s: %s" % (s["id"], (s["rule_notes"] or ["outdated"])[-1]))
            recs.append("%s: research the card again (core/quality/research.py run --ids ...)" % s["id"])
        elif st == "NEEDS_HUMAN_REVIEW":
            recs.append("%s: a person decides - %s" % (s["id"], (s["rule_notes"] or ["the checker is not sure"])[-1]))
    for f in fields:
        if f["status"] == "CONTRADICTED":
            item = {"id": f["id"], "kind": "card_field", "text": "%s: %s" % (f["id"], f["explanation"])}
            (crit.append(item) if f["critical"] else warn.append(item["text"]))
            recs.append("%s: the card's value differs from the sources - a person checks and fixes the card" % f["id"])
        elif f["status"] == "UNVERIFIED":
            warn.append("%s: %s" % (f["id"], f["explanation"]))
    for t in trans:
        if t["status"] in ("adds_fact", "changes_fact"):
            crit.append({"id": "%s (%s)" % (t["id"], t["lang"]), "kind": "translation",
                         "text": ("%s (%s): the translation %s - %s" % (
                             t["id"], t["lang"], {"adds_fact": "adds a fact", "changes_fact": "changes a fact"}[t["status"]],
                             t["explanation"] or "not said"))[:300]})
            recs.append("%s (%s): translate again from the English text, nothing added" % (t["id"], t["lang"]))
        elif t["status"] in ("drops_fact", "not_checked"):
            warn.append("%s (%s): translation %s" % (t["id"], t["lang"], t["status"].replace("_", " ")))
    warn += alts_problems
    human = any(s["status"] == "NEEDS_HUMAN_REVIEW" for s in stmts)
    if crit:
        status = "fact_check_failed"
    elif human:
        status = "fact_check_human_review"
    elif warn:
        status = "fact_check_warning"
    else:
        status = "fact_check_passed"
    return status, counts, crit, warn, list(dict.fromkeys(recs))[:20]


def alternatives_problems(enr, card, catalog, all_cards):
    ok_ids = {a["id"] for a in N.alternatives_for(card, catalog, all_cards, n=10 ** 6)}
    known = {c.get("id") for c in all_cards}
    out = []
    for a in enr.get("alternatives") or []:
        if a not in known:
            out.append("alternative %s is not in the catalog" % a)
        elif a not in ok_ids:
            out.append("alternative %s is not from the same section of the catalog" % a)
    return out


def check_card(rec, card, catalog, g, budget, all_cards, at=None, cfg=None, refresh=False):
    """-> (outcome, detail). outcome: one of FACT_CHECK_RESULTS or 'skipped'."""
    cfg = cfg or DEFAULTS
    at = at or E.now_ts()
    enr = rec.get("enrichment") or {}
    if rec["status"] != "enriched" or enr.get("status") != "enriched":
        return "skipped", "status %s - only enriched texts are fact-checked" % rec["status"]
    if enr.get("stale"):
        return "skipped", "the text is stale (facts changed) - it is rewritten first"
    old = (rec.get("reviews") or {}).get("fact_check") or {}
    fh = E.fact_hash(rec)
    if old and old.get("enrichment_version") == enr["version"] and old.get("fact_base_sha256") == fh and not refresh:
        return "skipped", "already checked: this text version from these facts"
    if not budget.left():
        return "skipped", "Gemini budget of this run is used up"
    today = datetime.date.fromisoformat(at[:10])
    idx = index(rec)
    names = [card.get("name"), card.get("name_en")] + [c["value"] for c in idx["supported"].get("name", [])]
    names = [str(n) for n in names if n]
    stmts = statements_of(enr)
    desc = description_of(card)
    for s in stmts + desc:
        s["types"] = classify(s["section"], s["text"], catalog)
    translations = translations_of(enr, stmts)
    quotes = quotes_for_prompt(rec, idx)
    answer, error = None, None
    try:
        prompt = check_prompt(card.get("name_en") or card.get("name"), card.get("url"), catalog, quotes,
                              stmts + desc, translations)
        answer = N.ask(g, prompt, budget)
        problem = usable(answer, stmts + desc)
        if problem and budget.left():
            answer = N.ask(g, check_prompt(card.get("name_en") or card.get("name"), card.get("url"), catalog, quotes,
                                           stmts + desc, translations, problem), budget)
            problem = usable(answer, stmts + desc)
        if problem:
            error, answer = "the checker gave no usable answer: %s" % problem, None
    except Exception as e:  # noqa: BLE001 - GeminiError or anything else: never stops the other cards
        if N.unavailable(e):
            return "skipped", "Gemini unavailable: %s" % str(e)[:160]
        error, answer = "the checker gave no usable answer: %s" % str(e)[:200], None
    verdicts = {}
    for v in (answer or {}).get("statements") or []:
        if isinstance(v, dict) and v.get("id") is not None:
            verdicts.setdefault(str(v["id"]), v)
    checked = [decide(s, verdicts.get(s["id"]), idx, card, catalog, today, cfg, names) for s in stmts]
    described = [decide(s, verdicts.get(s["id"]), idx, card, catalog, today, cfg, names) for s in desc]
    for s in checked + described:  # no verdict = not checked: a person looks, it is not a verdict about the card
        if s["checker_verdict"] is None and s["kind"] != "wrong_free":
            s["status"], s["kind"], s["human_review"], s["evidence_quote"] = "NEEDS_HUMAN_REVIEW", "not_checked", True, ""
            s["rule_notes"] = ["not checked: " + (error or "the checker skipped this statement")]
    fields = card_field_checks(rec, card, catalog, idx)
    trans = translation_checks(answer, translations, names) if answer else [
        {"id": row["id"], "lang": lang, "status": "not_checked", "explanation": error or ""}
        for row in translations for lang in ("ru", "uk") if row.get(lang)]
    status, counts, crit, warn, recs = summarize(checked, fields, trans,
                                                 alternatives_problems(enr, card, catalog, all_cards))
    model = (getattr(g, "used", None) or [""])[-1] if answer else ""
    save(rec, at, status, counts, crit, warn, recs, checked, fields, described, trans, enr, fh, model, error,
         int(cfg.get("keep_versions", 2)))
    return status, "; ".join(c["text"] for c in crit[:2]) or "; ".join(warn[:2])


def save(rec, at, status, counts, crit, warn, recs, checked, fields, described, trans, enr, fh, model, error, keep=2):
    reviews = rec.setdefault("reviews", {})
    old = reviews.get("fact_check") or {}
    previous = ([{k: old.get(k) for k in ("version", "status", "checked_at", "enrichment_version", "summary",
                                          "model_version")}] + list(old.get("previous") or []))[:keep] if old else []
    desc_counts = {}
    for s in described:
        desc_counts[s["status"].lower()] = desc_counts.get(s["status"].lower(), 0) + 1
    reviews["fact_check"] = {
        "version": int(old.get("version", 0)) + 1 if old else 1,
        "status": status, "checked_at": at, "checker_version": CHECKER_VERSION, "prompt_version": PROMPT_VERSION,
        "model_version": model, "writer_model_version": enr.get("model_version", ""),
        "independent_context": True, "same_model_as_writer": bool(model) and model == enr.get("model_version"),
        "enrichment_version": enr["version"], "fact_base_sha256": fh,
        "summary": counts, "critical_errors": crit, "warnings": warn[:20], "recommendations": recs,
        "statements": checked, "card_fields": fields, "card_description": described,
        "card_description_summary": desc_counts, "translations": trans, "error": error or "",
        "previous": previous,
    }
    E._log(rec, "fact_check_saved", rec["item_id"], old={"version": old.get("version"), "status": old.get("status")}
           if old else None, new={"version": reviews["fact_check"]["version"], "status": status},
           reason="fact check (%s) of text version %s" % (CHECKER_VERSION, enr["version"]), model=model,
           prompt_version=PROMPT_VERSION, at=at)
    rec["checked_at"] = max(rec["checked_at"], at)
    while len(json.dumps(rec, ensure_ascii=False).encode("utf-8")) > E.MAX_FILE_BYTES - 4096 and \
            reviews["fact_check"]["card_description"]:
        reviews["fact_check"]["card_description"].pop()  # the report-only part goes first
    return status


# ---------------------------------------------------------------- runs
def pending(catalog, root=REPO):
    """Enriched records whose current text (from the current facts) has no fact check yet."""
    d = os.path.join(root, E.STORE, catalog)
    out = []
    if os.path.isdir(d):
        for n in sorted(os.listdir(d)):
            try:
                rec = E.load_record(os.path.join(d, n))
            except (OSError, ValueError):
                continue
            enr = rec.get("enrichment") or {}
            fc = (rec.get("reviews") or {}).get("fact_check") or {}
            if rec.get("status") == "enriched" and not enr.get("stale") and (
                    fc.get("enrichment_version") != enr.get("version") or fc.get("fact_base_sha256") != E.fact_hash(rec)):
                out.append(rec.get("item_id"))
    return out


def run(catalog, ids, root=REPO, g=None, cfg=None, today=None, refresh=False, make_gemini=None):
    cfg = cfg or load_config(root)[1]
    all_cards = N.cards(catalog, root)
    by_id = {x.get("id"): x for x in all_cards}
    budget = N.Budget(int(cfg["max_gemini_calls_per_run"]), time.monotonic() + float(cfg["time_budget_seconds"]))
    summary = {"catalog": catalog, "checker_version": CHECKER_VERSION, "items": [], "skipped": [], "statuses": {}}
    done = 0
    for iid in ids:
        card = by_id.get(iid)
        rec = E.get_record(catalog, iid, root) if card else None
        if not card or not rec:
            summary["skipped"].append({"id": iid, "why": "no card" if not card else "no evidence record"})
            continue
        if rec["status"] != "enriched":
            summary["skipped"].append({"id": iid, "why": "status %s - only enriched texts are fact-checked"
                                       % rec["status"]})
            continue
        if done >= int(cfg["max_items_per_run"]):
            summary["skipped"].append({"id": iid, "why": "over the per-run limit (next run)"})
            continue
        if g is None:
            try:
                g = (make_gemini or N.default_gemini)()
            except Exception as e:  # noqa: BLE001 - no keys: every card waits for a later run
                summary["skipped"] += [{"id": i, "why": "Gemini unavailable: %s" % str(e)[:120]}
                                       for i in ids[ids.index(iid):]]
                break
        at = E.now_ts()
        if today and today < at[:10]:
            at = today + "T12:00:00Z"
        try:
            outcome, detail = check_card(rec, card, catalog, g, budget, all_cards, at, cfg, refresh)
            if outcome != "skipped":
                E.save_record(rec, root, today=today)
        except Exception as e:  # noqa: BLE001
            outcome, detail = "skipped", "fact check failed to save: %s" % str(e)[:200]
        if outcome == "skipped":
            summary["skipped"].append({"id": iid, "why": detail})
            continue
        done += 1
        fc = rec["reviews"]["fact_check"]
        summary["statuses"][outcome] = summary["statuses"].get(outcome, 0) + 1
        summary["items"].append({"id": iid, "name": card.get("name_en") or card.get("name"), "status": outcome,
                                 "kinds": sorted({c["kind"] for c in fc["critical_errors"]}),
                                 "human": sorted({s["kind"] for s in fc["statements"] if s["human_review"] and s["kind"]}),
                                 "summary": fc["summary"], "version": fc["version"]})
        log("%s/%s: %s (fact check %d of text version %d)%s" % (catalog, iid, outcome, fc["version"],
                                                                fc["enrichment_version"], "; " + detail if detail else ""))
    summary["gemini_calls"] = budget.used
    return summary


def show(catalog, iid, root=REPO):
    rec = E.get_record(catalog, iid, root)
    fc = ((rec or {}).get("reviews") or {}).get("fact_check")
    if not fc:
        print("no fact check for %s/%s" % (catalog, iid))
        return 1
    print("%s/%s: %s, check %d of text version %d, %s / %s" % (catalog, iid, fc["status"], fc["version"],
                                                               fc["enrichment_version"], fc["model_version"] or "-",
                                                               fc["checker_version"]))
    for s in fc["statements"]:
        print("  [%s] %s (%s): %s" % (s["status"], s["id"], s["type"], s["text"]))
        if s["evidence_quote"]:
            print("      quote %s: \"%s\"" % (", ".join(s["source_refs"]), s["evidence_quote"]))
        for n in s["rule_notes"]:
            print("      rule: " + n)
    for f in fc["card_fields"]:
        print("  [%s] %s %s" % (f["status"], f["id"], f["explanation"]))
    for t in fc["translations"]:
        if t["status"] != "equivalent":
            print("  [translation %s] %s (%s) %s" % (t["status"], t["id"], t["lang"], t["explanation"]))
    for c in fc["critical_errors"]:
        print("  CRITICAL: " + c["text"])
    for r in fc["recommendations"]:
        print("  todo: " + r)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--catalog", required=True, choices=sorted(E.CATALOGS))
    r.add_argument("--ids", default="")
    r.add_argument("--pending", action="store_true", help="also enriched texts that have no current fact check")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--refresh", action="store_true", help="check again even when nothing changed")
    r.add_argument("--today", default="")
    r.add_argument("--root", default=REPO)
    s = sub.add_parser("show")
    s.add_argument("catalog", choices=sorted(E.CATALOGS))
    s.add_argument("item_id")
    s.add_argument("--root", default=REPO)
    a = ap.parse_args(argv)
    if a.cmd == "show":
        return show(a.catalog, a.item_id, a.root)
    on, cfg = load_config(a.root)
    if not on or not cfg.get("enabled", True):
        print("fact check: switched off in core/quality.json")
        print("FACTCHECK_SUMMARY " + json.dumps({"catalog": a.catalog, "disabled": True}))
        return 0
    ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    if a.pending:
        ids += [i for i in pending(a.catalog, a.root) if i not in ids]
    if a.limit > 0:
        ids = ids[:a.limit]
    summary = run(a.catalog, ids, a.root, cfg=cfg, today=a.today or None, refresh=a.refresh)
    print("FACTCHECK_SUMMARY " + json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
