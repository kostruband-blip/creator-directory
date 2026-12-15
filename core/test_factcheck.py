#!/usr/bin/env python3
"""Offline tests of the Fact Checker (core/quality/factcheck.py, stage 5 of docs/human-enrichment, spec 6.9):

    python3 core/test_factcheck.py

Gemini is faked. The mandatory cases of spec 6.9: a fully confirmed card, a partially confirmed card, an invented
feature, a wrong price, a wrong free plan, an unconfirmed age, contradicting sources, outdated information, a source
that does not say it, no source, a statement wider than its source, the model declaring a fact verified on its own.
Also: scenarios F, G, J of spec 13.3 (age on a children's card, a broken model answer, a translation that adds a
fact), safety and learning promises, the card's own fields, independence of the prompt, versions / re-checks, the
daily-run CLI, limits and the kill switch, junk answers never crash and every record stays valid.
"""
import copy
import json
import os
import random
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys.path and os.path.abspath(sys.path[0]) == os.path.join(REPO, "core"):
    sys.path.pop(0)
sys.path.insert(0, REPO)
from core.quality import enrich as N  # noqa: E402
from core.quality import evidence as E  # noqa: E402
from core.quality import factcheck as F  # noqa: E402
from core.quality import research as R  # noqa: E402
from core import test_research as TR  # noqa: E402
from core import test_enrich as TE  # noqa: E402

TODAY = "2026-12-16"
AT, AT2, AT3 = "2026-12-16T09:00:00Z", "2026-12-16T10:00:00Z", "2026-12-16T11:00:00Z"
CFG = dict(F.DEFAULTS)


def ok(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


class Writer:
    used = ["gemini-writer-pro"]


# ---------------------------------------------------------------- fixtures
def enriched(rec, catalog, profile, draft, ru, uk, at=AT2, alternatives=()):
    """An enriched record exactly as the writer saved it (the writer's own checks are not the point here)."""
    N.save_version(rec, catalog, "enriched", at, profile, E.fact_hash(rec), Writer(), draft, {"ru": ru, "uk": uk},
                   list(alternatives), [])
    errors, _ = E.validate_record(rec, today=TODAY)
    ok(not errors, "fixture is a valid enriched record: %s" % errors)
    return rec


def clip():
    rec = TE.creators_rec()
    d = TE.good_card(rec)
    return enriched(rec, "creators", "creators", d, dict(TE.RU), dict(TE.UK), alternatives=d["alternatives"])


def ref(rec, field):
    return next(c["evidence"][0] for c in rec["claims"] if c["field"] == field and c["status"] in E.SUPPORTED)


GOOD = {  # statement id -> (verdict, quote ref field, words copied from that quote)
    "summary": ("supported", "purpose", "cuts long videos into ready Shorts with captions"),
    "use_cases.1": ("supported", "purpose", "cuts long videos into ready Shorts"),
    "features.1": ("supported", "purpose", "Shorts with captions"),
    "features.2": ("supported", "api", "REST API documentation is open"),
    "pricing": ("supported", "pricing.free_plan", "Free plan 3 videos a month, watermark. Pro $12/month"),
    "advantages.1": ("supported", "pricing.free_plan", "Free plan 3 videos a month"),
    "when_to_choose.1": ("supported", "purpose", "Shorts with captions"),
}


def answer(rec, overrides=None, translations=None, drop=()):
    """The checker's answer: GOOD verdicts, changed by overrides {id: dict | (verdict, field, quote)}."""
    out = []
    for sid, (verdict, field, quote) in GOOD.items():
        if sid in drop:
            continue
        out.append({"id": sid, "verdict": verdict, "refs": [ref(rec, field)], "quote": quote,
                    "type": "product_fact", "explanation": "the page says it", "confidence": "high"})
    for sid, v in (overrides or {}).items():
        out = [x for x in out if x["id"] != sid]
        if isinstance(v, tuple):
            verdict, field, quote = v
            v = {"id": sid, "verdict": verdict, "refs": [ref(rec, field)] if field else [], "quote": quote,
                 "type": "product_fact", "explanation": "", "confidence": "high"}
        out.append(dict(v, id=sid))
    tr = [{"id": sid, "ru": "same", "uk": "same"} for sid in GOOD]
    for t in translations or []:
        tr = [x for x in tr if x["id"] != t["id"]] + [t]
    return {"statements": out, "translations": tr}


def gem(*answers):
    g = TE.FakeGemini(list(answers))
    g.used = []
    return g


def check(rec, card, g, catalog="creators", all_cards=None, at=AT3, cfg=None, budget=4, refresh=False):
    out = F.check_card(rec, card, catalog, g, N.Budget(budget), all_cards or TE.ALL_CREATORS, at, cfg or CFG, refresh)
    errors, _ = E.validate_record(rec, today=at[:10])
    ok(not errors, "the record stays valid after the check: %s" % errors)
    return out


def st(rec, sid, group="statements"):
    return next(s for s in rec["reviews"]["fact_check"][group] if s["id"] == sid)


def with_item(rec, section, en, ru, uk, claims_field="purpose"):
    """A text item the writer added (an invented feature, a wrong price...) in all three languages."""
    cid = next(c["claim_id"] for c in rec["claims"] if c["field"] == claims_field and c["status"] in E.SUPPORTED)
    langs = rec["enrichment"]["languages"]
    for lang, t in (("en", en), ("ru", ru), ("uk", uk)):
        it = {"text": t, "claims": [cid]}
        if section in N.SINGLE:
            langs[lang][section] = it
        else:
            langs[lang][section] = list(langs[lang][section]) + [it]
    return rec


# ---------------------------------------------------------------- spec 6.9
def test_fully_confirmed():
    rec = clip()
    g = gem(answer(rec))
    outcome, _ = check(rec, TE.CLIP_CARD, g)
    fc = rec["reviews"]["fact_check"]
    ok(outcome == "fact_check_passed" and fc["status"] == outcome, "a confirmed card passes: %s %s"
       % (outcome, fc["critical_errors"] or fc["warnings"]))
    ok(st(rec, "summary")["status"] == "VERIFIED" and st(rec, "pricing")["status"] == "VERIFIED",
       "statements with copied quotes from the product's pricing / home page are VERIFIED")
    ok(st(rec, "features.2")["status"] == "PARTIALLY_VERIFIED", "an API named on the home page -> partially")
    r2 = clip()
    for c in r2["claims"]:
        if c["field"] == "api":
            c["status"] = "verified"
    check(r2, TE.CLIP_CARD, gem(answer(r2)))
    ok(st(r2, "features.2")["status"] == "PARTIALLY_VERIFIED" and "documentation" in " ".join(
        st(r2, "features.2")["rule_notes"]), "an API is fully verified only by its documentation (spec 6.2)")
    s = st(rec, "summary")
    ok(s["source_refs"] and s["source_urls"] == [TR.CLIP] and s["evidence_quote"] and s["claim_ids"] and
       s["confidence"] == "high" and s["human_review"] is False and s["type"] == "product_fact",
       "spec 6.3 fields: claim, quote, source, result, confidence, human review: %s" % s)
    ok(fc["summary"]["checked"] == 7 and fc["summary"]["verified"] == 6 and fc["summary"]["partially_verified"] == 1,
       "counts (spec 6.7): %s" % fc["summary"])
    ok(all(t["status"] == "equivalent" for t in fc["translations"]) and len(fc["translations"]) == 14,
       "translations compared item by item")
    ok(st(rec, "card.pricing_type", "card_fields")["status"] == "VERIFIED", "the card's price model is confirmed")
    ok(fc["enrichment_version"] == 1 and fc["fact_base_sha256"] == E.fact_hash(rec) and fc["model_version"] ==
       "gemini-test-flash" and fc["writer_model_version"] == "gemini-writer-pro" and fc["prompt_version"] ==
       F.PROMPT_VERSION and fc["independent_context"] and not fc["same_model_as_writer"], "versions recorded")
    ok(rec["history"][-1]["event"] == "fact_check_saved" and rec["status"] == "enriched",
       "history entry; the record status is not touched (stage 7 decides)")
    print("OK fully confirmed card: VERIFIED with copied quotes, API -> partially, counts, versions -> passed")


def test_partially_confirmed():
    rec = clip()
    g = gem(answer(rec, {"use_cases.1": ("partially_supported", "purpose", "cuts long videos")}))
    outcome, _ = check(rec, TE.CLIP_CARD, g)
    ok(st(rec, "use_cases.1")["status"] == "PARTIALLY_VERIFIED", "partially supported -> PARTIALLY_VERIFIED")
    ok(outcome == "fact_check_passed", "a hedged partial statement does not fail the card: %s" % outcome)
    print("OK partially confirmed card: PARTIALLY_VERIFIED, not a failure")


def test_invented_feature_and_self_verification():
    rec = with_item(clip(), "features", "Exports straight to TikTok and Instagram.",
                    "Экспортирует прямо в TikTok и Instagram.", "Експортує просто в TikTok та Instagram.")
    g = gem(answer(rec, {"features.3": ("not_found", None, "")},
                   [{"id": "features.3", "ru": "same", "uk": "same"}]))
    outcome, _ = check(rec, TE.CLIP_CARD, g)
    s = st(rec, "features.3")
    ok(s["status"] == "UNVERIFIED" and s["critical"] and outcome == "fact_check_failed",
       "invented feature -> UNVERIFIED, critical, failed: %s %s" % (s["status"], outcome))
    fc = rec["reviews"]["fact_check"]
    ok(any(c["id"] == "features.3" and c["kind"] == "unsupported" for c in fc["critical_errors"]),
       "named in the critical errors")
    ok(any("features.3" in r and "remove" in r for r in fc["recommendations"]), "recommendation: remove, no rewrite")
    ok(rec["enrichment"]["languages"]["en"]["features"][2]["text"] == "Exports straight to TikTok and Instagram.",
       "the checker never rewrites the text (spec 6.8)")
    # the model tries to declare it verified on its own (spec 6.9 last case)
    tries = [
        {"verdict": "supported", "refs": [ref(rec, "purpose")], "quote": "exports straight to TikTok"},  # own words
        {"verdict": "supported", "refs": [], "quote": "cuts long videos"},                                 # no source
        {"verdict": "supported", "refs": ["src-009#s1"], "quote": "cuts long videos"},                     # fake source
        {"verdict": "VERIFIED", "refs": [ref(rec, "purpose")], "quote": "cuts long videos"},               # its status
        {"verdict": "supported", "status": "VERIFIED", "refs": [ref(rec, "pricing.trial")],
         "quote": "Start a 7-day free trial"},                                                            # wrong quote
    ]
    for i, t in enumerate(tries):
        r2 = copy.deepcopy(rec)
        check(r2, TE.CLIP_CARD, gem(answer(r2, {"features.3": dict(t, confidence="high")})), refresh=True)
        s = st(r2, "features.3")
        if i < 4:
            ok(s["status"] == "UNVERIFIED", "self-declared verification #%d is not accepted: %s %s"
               % (i, s["status"], s["rule_notes"]))
    # a hand-edited record with VERIFIED and an invented quote is rejected by the validator
    bad = copy.deepcopy(rec)
    s = st(bad, "features.3")
    s.update({"status": "VERIFIED", "source_refs": [ref(bad, "purpose")], "evidence_quote": "exports to TikTok"})
    ok(any("not copied from the cited source" in e for e in E.validate_record(bad, today=TODAY)[0]),
       "validator: VERIFIED needs a quote copied from the source")
    print("OK invented feature -> UNVERIFIED / failed; self-declared verification (own words, no / fake source, "
          "its own status) is never accepted")


def test_wrong_price_and_wider_than_source():
    rec = clip()
    langs = rec["enrichment"]["languages"]
    langs["en"]["pricing"]["text"] = "There is a free plan; paid plans start at $9/month."
    langs["ru"]["pricing"]["text"] = "Есть бесплатный тариф; платные тарифы — от $9/month."
    langs["uk"]["pricing"]["text"] = "Є безкоштовний тариф; платні тарифи — від $9/month."
    langs["en"]["features"][0]["text"] = "Captions in 40 languages."
    langs["ru"]["features"][0]["text"] = "Субтитры на 40 языках."
    langs["uk"]["features"][0]["text"] = "Субтитри 40 мовами."
    g = gem(answer(rec))  # the model wrongly says "supported" for both
    outcome, _ = check(rec, TE.CLIP_CARD, g)
    p, f = st(rec, "pricing"), st(rec, "features.1")
    ok(p["status"] == "UNVERIFIED" and p["kind"] == "number" and "9" in " ".join(p["rule_notes"]),
       "wrong price: $9 is not in the source: %s" % p)
    ok(f["status"] == "UNVERIFIED" and "40" in " ".join(f["rule_notes"]), "wider than the source: 40 languages")
    ok(outcome == "fact_check_failed", "failed")
    r2 = clip()
    check(r2, TE.CLIP_CARD, gem(answer(r2, {"use_cases.1": ("partially_supported", "purpose", "cuts long videos")})))
    ok(st(r2, "use_cases.1")["status"] == "PARTIALLY_VERIFIED", "a statement the checker finds wider -> partially")
    print("OK wrong price and a statement wider than its source -> UNVERIFIED (numbers not in the source)")


def paidcut():
    p = "https://paidcut.example.com/"
    site = TR.Site({p: (200, TR.page("PaidCut - edit podcasts", "<p>PaidCut edits podcast audio automatically.</p>"
                                     "<a href='/pricing'>Pricing</a>",
                                     head='<meta name="description" content="PaidCut edits podcast audio automatically.">')),
                    p + "pricing": (200, TR.page("Pricing - PaidCut",
                                                 "<p>Pro $20/month. Start a 14-day free trial. No free plan.</p>"))})
    card = {"id": "paidcut", "name": "PaidCut", "url": p, "category": "audio", "pricing_type": "paid"}
    rec = E.new_record("creators", "paidcut", at=AT)
    R.research_card(rec, card, "creators", TR.fetcher(site), at=AT)
    ok(rec["status"] == "researched", "paidcut researched: %s" % rec["status"])
    ok(TR.one(rec, "pricing.free_plan")["value"] is False, "'No free plan' is read as no free plan (research fix)")
    ok(TR.one(rec, "pricing.type")["value"] == "paid", "paid + trial -> paid")
    c = lambda f: next(x["claim_id"] for x in rec["claims"] if x["field"] == f)  # noqa: E731
    draft = {"summary": {"text": "PaidCut edits podcast audio automatically.", "claims": [c("purpose")]},
             "audience": [], "use_cases": [], "features": [],
             "pricing": {"text": "Free to use.", "claims": [c("pricing.trial")]},
             "advantages": [], "limitations": [], "when_to_choose": [], "when_alternative": [], "alternatives": []}
    ru = {"summary": "PaidCut автоматически редактирует аудио подкастов.", "pricing": "Бесплатно."}
    uk = {"summary": "PaidCut автоматично редагує аудіо подкастів.", "pricing": "Безкоштовно."}
    return enriched(rec, "creators", "creators", draft, ru, uk), card


def test_wrong_free_plan():
    rec, card = paidcut()
    a = {"statements": [
        {"id": "summary", "verdict": "supported", "refs": [ref(rec, "purpose")], "quote": "edits podcast audio",
         "confidence": "high"},
        {"id": "pricing", "verdict": "supported", "refs": [ref(rec, "pricing.trial")], "quote": "14-day free trial",
         "confidence": "high"}],
        "translations": [{"id": "summary", "ru": "same", "uk": "same"}, {"id": "pricing", "ru": "same", "uk": "same"}]}
    outcome, _ = check(rec, card, gem(a), all_cards=[card])
    p = st(rec, "pricing")
    ok(p["status"] == "CONTRADICTED" and p["kind"] == "wrong_free" and outcome == "fact_check_failed",
       "'free' with only a trial and 'no free plan' -> CONTRADICTED by Python, whatever the model says: %s" % p)
    ok(any(c["kind"] == "wrong_free" for c in rec["reviews"]["fact_check"]["critical_errors"]), "critical: wrong_free")
    print("OK wrong free plan: a trial is not a free plan -> CONTRADICTED, failed")


def moonbeds():
    home = TR.page("Moonbeds - bedtime stories", "<p>Bedtime stories for children aged 3-6 years. Completely free, "
                   "no ads.</p><p>Rated for 3+ by our own review.</p>",
                   head='<link rel="alternate" hreflang="uk" href="/uk/">')
    site = TR.Site({TR.KID: (200, home)})
    card = {"id": "moonbeds", "name": "Moonbeds", "name_en": "Moonbeds", "url": TR.KID, "type": "website",
            "section": "stories", "ages": ["3-5", "5-7"], "langs": ["en", "uk"], "platforms": ["web"],
            "pricing": "free", "ads": False}
    rec = E.new_record("tales", "moonbeds", at=AT)
    R.research_card(rec, card, "tales", TR.fetcher(site), at=AT)
    ok(rec["status"] == "researched", "moonbeds researched: %s %s" % (rec["status"], [c["field"] for c in rec["claims"]]))
    c = lambda f: next(x["claim_id"] for x in rec["claims"] if x["field"] == f and x["status"] in E.SUPPORTED)  # noqa
    draft = {"summary": {"text": "Moonbeds is a website with bedtime stories.", "claims": [c("type")]},
             "audience": [{"text": "Children aged 3-6, as the site states.", "claims": [c("ages")]}],
             "content": [], "format": [],
             "pricing": {"text": "Free, with no ads according to the site.", "claims": [c("pricing.type"), c("ads")]},
             "advantages": [], "limitations": [], "alternatives": []}
    ru = {"summary": "Moonbeds — сайт со сказками на ночь.", "audience.1": "Дети 3-6 лет, как указано на сайте.",
          "pricing": "Бесплатно и без рекламы, по данным сайта."}
    uk = {"summary": "Moonbeds — сайт з казками на ніч.", "audience.1": "Діти 3-6 років, як зазначено на сайті.",
          "pricing": "Безкоштовно і без реклами, за даними сайту."}
    return enriched(rec, "tales", "tales_story", draft, ru, uk), card


def kid_answer(rec, audience):
    return {"statements": [
        {"id": "summary", "verdict": "supported", "refs": [ref(rec, "type")], "quote": "Moonbeds - bedtime stories",
         "confidence": "high"},
        dict({"id": "audience.1", "confidence": "high"}, **audience),
        {"id": "pricing", "verdict": "supported", "refs": [ref(rec, "pricing.type")],
         "quote": "Completely free, no ads", "confidence": "high"}],
        "translations": [{"id": i, "ru": "same", "uk": "same"} for i in ("summary", "audience.1", "pricing")]}


def test_age_rules():
    rec, card = moonbeds()
    outcome, _ = check(rec, card, gem(kid_answer(rec, {"verdict": "supported", "refs": [ref(rec, "ages")],
                                                       "quote": "children aged 3-6 years"})),
                       catalog="tales", all_cards=[card])
    ok(st(rec, "audience.1")["status"] == "VERIFIED" and st(rec, "audience.1")["type"] == "age_claim",
       "the publisher's own ages -> VERIFIED age_claim")
    ok(outcome == "fact_check_passed", "kids card with confirmed facts passes: %s %s" % (
        outcome, rec["reviews"]["fact_check"]["critical_errors"] or rec["reviews"]["fact_check"]["warnings"]))
    # scenario F: the age rests on an age rating / is not found -> never VERIFIED, a person checks
    for v in ({"verdict": "supported", "refs": [ref(rec, "age_rating")], "quote": "Rated for 3+"},
              {"verdict": "not_found", "refs": [], "quote": ""}):
        r2, c2 = moonbeds()
        outcome, _ = check(r2, c2, gem(kid_answer(r2, v)), catalog="tales", all_cards=[c2])
        s = st(r2, "audience.1")
        ok(s["status"] == "NEEDS_HUMAN_REVIEW" and s["kind"] == "age" and outcome == "fact_check_human_review",
           "unconfirmed age on a children's card -> human review (scenario F): %s %s" % (s["status"], outcome))
    print("OK ages: the publisher's statement verifies; an age rating or nothing -> a person checks (scenario F)")


def test_safety_and_learning_promises():
    rec, card = moonbeds()
    with_item(rec, "advantages", "100% safe for kids.", "На 100% безопасно для детей.", "На 100% безпечно для дітей.",
              claims_field="ads")
    with_item(rec, "content", "Teaches empathy and calms anxiety.", "Учит эмпатии и снимает тревожность.",
              "Вчить емпатії та знімає тривожність.", claims_field="ads")
    a = kid_answer(rec, {"verdict": "supported", "refs": [ref(rec, "ages")], "quote": "children aged 3-6 years"})
    q = ref(rec, "pricing.type")  # the snippet says both things word for word
    a["statements"] += [{"id": "advantages.1", "verdict": "supported", "refs": [q], "quote": "100% safe for kids",
                         "confidence": "high"},
                        {"id": "content.1", "verdict": "supported", "refs": [q], "quote": "Completely free",
                         "confidence": "high"}]
    a["translations"] += [{"id": "advantages.1", "ru": "same", "uk": "same"}, {"id": "content.1", "ru": "same",
                                                                               "uk": "same"}]
    snip = rec["sources"][0]["snippets"]
    for x in snip:  # make the page say it, as real marketing pages do
        if x["text"].startswith("Moonbeds - bedtime stories Bedtime"):
            x["text"] = x["text"][:200] + " 100% safe for kids. Teaches empathy and calms anxiety."
    a["statements"][-1]["quote"] = "Teaches empathy and calms anxiety"
    outcome, _ = check(rec, card, gem(a), catalog="tales", all_cards=[card])
    s1, s2 = st(rec, "advantages.1"), st(rec, "content.1")
    ok(s1["type"] == "safety_claim" and s1["status"] == "NEEDS_HUMAN_REVIEW" and "advertising" in " ".join(
        s1["rule_notes"]), "safety from the product's own page -> a person decides: %s" % s1)
    ok(s2["type"] == "educational_claim" and s2["status"] == "NEEDS_HUMAN_REVIEW",
       "a learning / psychological result -> a person decides: %s" % s2)
    ok(outcome == "fact_check_human_review", "card -> fact_check_human_review: %s" % outcome)
    print("OK safety and learning promises are never VERIFIED from the product's own pages -> human review")


def test_contradicted_and_outdated():
    rec = clip()
    # the checker shows a quote that says something different
    check(rec, TE.CLIP_CARD, gem(answer(rec, {"features.1": ("contradicted", "pricing.free_plan", "watermark")})))
    ok(st(rec, "features.1")["status"] == "CONTRADICTED" and rec["reviews"]["fact_check"]["status"] ==
       "fact_check_failed", "contradicted with a copied quote -> CONTRADICTED, failed")
    r1 = clip()
    check(r1, TE.CLIP_CARD, gem(answer(r1, {"features.1": ("contradicted", None, "")})))
    ok(st(r1, "features.1")["status"] == "NEEDS_HUMAN_REVIEW", "'contradicted' without a quote -> a person checks")
    # contradicting sources: the quoted fact is contradicted by another source (decided by the record, not the model)
    r2 = clip()
    idx = F.index(r2)
    for c in r2["claims"]:
        if c["field"] == "purpose":
            c["status"] = "contradicted"
    idx = F.index(r2)
    stmt = {"id": "summary", "section": "summary", "text": "Clipper cuts long videos into ready Shorts with captions.",
            "writer_claims": [], "types": ["product_fact"]}
    v = {"verdict": "supported", "refs": [ref(clip(), "purpose")], "quote": "cuts long videos", "confidence": "high"}
    import datetime
    d = F.decide(stmt, v, idx, TE.CLIP_CARD, "creators", datetime.date(2026, 12, 16), CFG, ["Clipper"])
    ok(d["status"] == "CONTRADICTED", "a quote whose facts are contradicted by another source -> CONTRADICTED")
    # outdated: sources unavailable / checked long ago / an old price
    r3 = clip()
    check(r3, TE.CLIP_CARD, gem(answer(r3)), at="2027-04-01T09:00:00Z")
    ok(st(r3, "pricing")["status"] == "OUTDATED" and st(r3, "summary")["status"] == "VERIFIED",
       "a price checked > 90 days ago is outdated, the rest is not")
    ok(r3["reviews"]["fact_check"]["status"] == "fact_check_warning" and any(
        "research" in x for x in r3["reviews"]["fact_check"]["recommendations"]),
       "outdated -> warning + 're-research' (a temporary gap is not a verdict)")
    r4 = clip()
    check(r4, TE.CLIP_CARD, gem(answer(r4)), at="2027-07-01T09:00:00Z")
    ok(st(r4, "summary")["status"] == "OUTDATED", "sources checked > 180 days ago -> OUTDATED")
    r5 = clip()
    for s in r5["sources"]:
        s["available"], s["http_status"] = False, 503
    out = F.decide(stmt, v, F.index(r5), TE.CLIP_CARD, "creators", datetime.date(2026, 12, 16), CFG, ["Clipper"])
    ok(out["status"] == "OUTDATED" and "unavailable" in out["rule_notes"][-1],
       "unavailable source -> OUTDATED, not false (scenario H)")
    print("OK contradictions (checker quote / conflicting sources), outdated prices, old and unavailable sources")


def test_wrong_source_and_no_source():
    rec = clip()
    g = gem(answer(rec, {"features.1": ("supported", "name", "Shorts with captions"),     # quote not in that source
                         "use_cases.1": ("supported", None, "cuts long videos")}))      # no source
    outcome, _ = check(rec, TE.CLIP_CARD, g)
    ok(st(rec, "features.1")["status"] == "UNVERIFIED" and "not in the named quote" in " ".join(
        st(rec, "features.1")["rule_notes"]), "a source that does not say it -> UNVERIFIED")
    ok(st(rec, "use_cases.1")["status"] == "UNVERIFIED", "no source -> UNVERIFIED")
    ok(outcome == "fact_check_failed", "critical feature statements without a source -> failed")
    print("OK a source that does not say it / no source -> UNVERIFIED")


def test_translation_adds_fact():
    rec = clip()
    rec["enrichment"]["languages"]["ru"]["summary"]["text"] = \
        "Clipper нарезает длинные видео на готовые Shorts с субтитрами и озвучкой на 30 языках."
    g = gem(answer(rec, translations=[{"id": "summary", "ru": "adds", "uk": "same", "explanation": "adds voice-over"}]))
    outcome, _ = check(rec, TE.CLIP_CARD, g)
    tr = [t for t in rec["reviews"]["fact_check"]["translations"] if t["id"] == "summary" and t["lang"] == "ru"][0]
    ok(tr["status"] == "changes_fact" or tr["status"] == "adds_fact", "the translation adds a fact: %s" % tr)
    ok(outcome == "fact_check_failed" and any(c["kind"] == "translation" for c in
                                              rec["reviews"]["fact_check"]["critical_errors"]),
       "scenario J: translation not accepted, critical")
    r2 = clip()
    r2["enrichment"]["languages"]["uk"]["pricing"]["text"] = \
        "Є безкоштовний тариф; платні тарифи — від $15/month за даними сторінки цін, є 7-денний пробний період."
    check(r2, TE.CLIP_CARD, gem(answer(r2)))  # the model says "same" - the numbers say otherwise
    tr = [t for t in r2["reviews"]["fact_check"]["translations"] if t["id"] == "pricing" and t["lang"] == "uk"][0]
    ok(tr["status"] == "changes_fact" and "numbers" in tr["explanation"], "Python: numbers differ -> changes_fact")
    print("OK translations: a new fact or other numbers in RU / UK -> failed (scenario J)")


def test_card_fields_and_alternatives():
    rec = clip()
    card = dict(TE.CLIP_CARD, pricing_type="free")
    outcome, _ = check(rec, card, gem(answer(rec)))
    f = st(rec, "card.pricing_type", "card_fields")
    ok(f["status"] == "CONTRADICTED" and f["critical"] and outcome == "fact_check_failed",
       "the card says free, the sources say freemium -> critical: %s" % f)
    r2 = clip()
    r2["enrichment"]["alternatives"] = ["canva"]
    outcome, _ = check(r2, TE.CLIP_CARD, gem(answer(r2)))
    ok(outcome == "fact_check_warning" and any("canva" in w for w in r2["reviews"]["fact_check"]["warnings"]),
       "an alternative from another section -> warning")
    r3 = clip()
    card3 = dict(TE.CLIP_CARD, desc_en="Clipper cuts long videos into Shorts. It is used by 2 million creators.")
    a = answer(r3, {"card.desc.1": ("supported", "purpose", "cuts long videos"),
                    "card.desc.2": ("not_found", None, "")})
    outcome, _ = check(r3, card3, gem(a))
    d2 = st(r3, "card.desc.2", "card_description")
    ok(d2["status"] == "UNVERIFIED" and outcome == "fact_check_passed",
       "the published description is checked and reported, it does not fail the new text: %s" % outcome)
    ok(r3["reviews"]["fact_check"]["card_description_summary"].get("unverified") == 1, "description summary")
    print("OK card fields against the evidence (critical when the price model differs), alternatives, description")


def test_independent_prompt():
    rec = clip()
    rec["enrichment"]["editorial_notes"].append("WRITER-NOTE-XYZ")
    g = gem(answer(rec))
    check(rec, TE.CLIP_CARD, g)
    p = g.prompts[0]
    ok("claim-0" not in p and "WRITER-NOTE-XYZ" not in p and "gemini-writer-pro" not in p,
       "the checker does not see the writer's claim ids, notes or model")
    ok("NOT evidence" in p and "Free plan 3 videos a month" in p and ref(rec, "pricing.free_plan") in p,
       "it sees the source quotes and the rule that its own answers are not evidence")
    ok("Exports" not in p and "\"summary\"" in p, "only the statements of the text")
    print("OK independence (spec 6.6): own prompt, quotes only, no writer conclusions")


def test_broken_answer_paused_budget():
    rec = clip()
    g = gem({"nonsense": 1}, ["also", "junk"])
    outcome, _ = check(rec, TE.CLIP_CARD, g)
    fc = rec["reviews"]["fact_check"]
    ok(len(g.prompts) == 2 and "could not be used" in g.prompts[1], "one more request with the problem named")
    ok(outcome == "fact_check_human_review" and fc["error"] and all(
        s["status"] == "NEEDS_HUMAN_REVIEW" and s["kind"] == "not_checked" for s in fc["statements"]),
       "scenario G: broken JSON -> nothing accepted, error recorded, a person looks: %s" % outcome)
    ok(all(t["status"] == "not_checked" for t in fc["translations"]), "translations not checked")
    ok(F.check_card(rec, TE.CLIP_CARD, "creators", gem(answer(rec)), N.Budget(4), TE.ALL_CREATORS, AT3, CFG)[0] ==
       "skipped", "no endless loop: the same text version is not checked again without --refresh")
    r2 = clip()
    outcome, why = F.check_card(r2, TE.CLIP_CARD, "creators", gem(TE.Paused("every text cell is paused; resumes at x")),
                                N.Budget(4), TE.ALL_CREATORS, AT3, CFG)
    ok(outcome == "skipped" and "unavailable" in why and not r2["reviews"].get("fact_check"),
       "Gemini paused -> the card waits, no verdict (spec 11.4)")
    ok(F.check_card(r2, TE.CLIP_CARD, "creators", gem(answer(r2)), N.Budget(0), TE.ALL_CREATORS, AT3, CFG)[0] ==
       "skipped", "no budget -> waits")
    r3 = TE.creators_rec()
    ok(F.check_card(r3, TE.CLIP_CARD, "creators", gem(), N.Budget(4), TE.ALL_CREATORS, AT3, CFG)[0] == "skipped",
       "only enriched texts are checked")
    print("OK broken answer -> one retry, then a person (scenario G); paused / no budget / not enriched -> waits")


def test_versions_and_recheck():
    rec = clip()
    check(rec, TE.CLIP_CARD, gem(answer(rec)))
    ok(F.check_card(rec, TE.CLIP_CARD, "creators", gem(answer(rec)), N.Budget(4), TE.ALL_CREATORS, AT3, CFG)[0] ==
       "skipped", "same text, same facts -> not checked again")
    check(rec, TE.CLIP_CARD, gem(answer(rec)), refresh=True)
    fc = rec["reviews"]["fact_check"]
    ok(fc["version"] == 2 and fc["previous"][0]["version"] == 1, "--refresh -> version 2, version 1 kept")
    # a new text version gets a new check; the old check is flagged by the validator
    d = TE.good_card(rec)
    N.save_version(rec, "creators", "enriched", AT3, "creators", E.fact_hash(rec), Writer(), d,
                   {"ru": TE.RU, "uk": TE.UK}, d["alternatives"], [])
    ok(any("older text" in w for w in E.validate_record(rec, today=TODAY)[1]), "validator: the check is out of date")
    bad = copy.deepcopy(rec)
    bad["reviews"]["fact_check"]["enrichment_version"] = 9
    ok(any("only at version" in e for e in E.validate_record(bad, today=TODAY)[0]), "a check of a future text: error")
    bad = copy.deepcopy(rec)
    bad["reviews"]["fact_check"]["status"] = "fact_check_passed"
    bad["reviews"]["fact_check"]["critical_errors"] = [{"id": "x", "kind": "unsupported", "text": "x"}]
    ok(any("passed with critical" in e for e in E.validate_record(bad, today=TODAY)[0]), "passed + critical: error")
    print("OK versions: no re-check of the same text, --refresh keeps the previous, new text -> new check")


def test_run_and_cli():
    root = TR.mini_repo()
    try:
        with open(os.path.join(root, "tools.json"), "w", encoding="utf-8") as f:
            json.dump({"tools": TE.ALL_CREATORS}, f)
        rec = clip()
        E.save_record(rec, root, today=TODAY)
        ok(F.pending("creators", root) == ["clipper"], "pending: enriched without a current check")
        before = open(os.path.join(root, "tools.json"), encoding="utf-8").read()
        s = F.run("creators", ["clipper", "nope"], root, g=gem(answer(rec)), cfg=CFG, today=TODAY)
        ok(s["statuses"] == {"fact_check_passed": 1} and s["gemini_calls"] == 1 and s["skipped"][0]["id"] == "nope",
           "run: %s" % s)
        ok(open(os.path.join(root, "tools.json"), encoding="utf-8").read() == before, "cards are never changed")
        ok(F.pending("creators", root) == [], "checked -> not pending")
        ok(E.validate_store(root, TODAY)[0] == [], "store valid")
        s = F.run("creators", ["clipper"], root, cfg=CFG, today=TODAY, refresh=True,
                  make_gemini=lambda: (_ for _ in ()).throw(RuntimeError("no GEMINI_API_KEY")))
        ok(s["skipped"] and "unavailable" in s["skipped"][0]["why"] and not s["items"], "no keys -> waits")
        s = F.run("creators", ["clipper"], root, g=gem(answer(rec)), cfg=dict(CFG, max_items_per_run=0), today=TODAY,
                  refresh=True)
        ok("limit" in s["skipped"][0]["why"], "per-run limit")
        env = dict(os.environ, GEMINI_API_KEY="", GEMINI_API_KEY_2="", GEMINI_API_KEY_3="")
        out = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "factcheck.py"), "run", "--catalog",
                              "creators", "--pending", "--root", root], capture_output=True, text=True, env=env)
        ok(out.returncode == 0 and "FACTCHECK_SUMMARY" in out.stdout, "CLI: %s %s" % (out.stdout[-300:], out.stderr[-300:]))
        out = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "factcheck.py"), "show", "creators",
                              "clipper", "--root", root], capture_output=True, text=True)
        ok(out.returncode == 0 and "VERIFIED" in out.stdout and "quote" in out.stdout, "show: %s" % out.stdout[:300])
        q = os.path.join(root, "core", "quality.json")
        with open(q, "w", encoding="utf-8") as f:
            json.dump({"enabled": False}, f)
        out = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "factcheck.py"), "run", "--catalog",
                              "creators", "--ids", "clipper", "--root", root], capture_output=True, text=True)
        ok('"disabled": true' in out.stdout, "kill switch")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK run / CLI: pending, cards untouched, no keys -> waits, limits, show, kill switch")


def test_never_crashes():
    rnd = random.Random(7)
    base = clip()
    junk = [None, 1, "x", [], {}, {"statements": None}, {"statements": [None, 1, "x"]},
            {"statements": [{"id": "summary"}]}, {"statements": [{"id": "summary", "verdict": "supported", "refs": "x"}]},
            {"statements": [{"id": "summary", "verdict": "supported", "refs": [None, {}], "quote": None}]},
            {"statements": [{"id": 5, "verdict": 7}], "translations": "x"},
            {"statements": [{"id": "pricing", "verdict": "contradicted", "refs": ["src-002#s1"], "quote": "$12/month"}],
             "translations": [None, {"id": None}, {"id": "summary", "ru": 3}]}]
    for i in range(200):
        rec = copy.deepcopy(base)
        a = rnd.choice(junk) if i % 3 else answer(rec, {rnd.choice(list(GOOD)): {
            "verdict": rnd.choice(sorted(F.AI_VERDICTS) + ["?", None]), "refs": rnd.choice([[], ["src-001#s2"], ["x"]]),
            "quote": rnd.choice(["", "cuts long videos", "made up words", None]),
            "type": rnd.choice(E.CLAIM_TYPES + ["?"]), "confidence": rnd.choice(["high", "low", None])}})
        g = gem(copy.deepcopy(a), copy.deepcopy(a))
        outcome, _ = F.check_card(rec, TE.CLIP_CARD, "creators", g, N.Budget(rnd.choice([1, 2, 4])), TE.ALL_CREATORS,
                                  AT3, CFG)
        ok(outcome in E.FACT_CHECK_RESULTS, "every answer gives a result: %s" % outcome)
        errors, _ = E.validate_record(rec, today=TODAY)
        ok(not errors, "junk answer #%d keeps the record valid: %s" % (i, errors[:3]))
    print("OK 200 junk answers: never crashes, every record valid")


if __name__ == "__main__":
    test_fully_confirmed()
    test_partially_confirmed()
    test_invented_feature_and_self_verification()
    test_wrong_price_and_wider_than_source()
    test_wrong_free_plan()
    test_age_rules()
    test_safety_and_learning_promises()
    test_contradicted_and_outdated()
    test_wrong_source_and_no_source()
    test_translation_adds_fact()
    test_card_fields_and_alternatives()
    test_independent_prompt()
    test_broken_answer_paused_budget()
    test_versions_and_recheck()
    test_run_and_cli()
    test_never_crashes()
    print("ALL OK")
