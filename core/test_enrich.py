#!/usr/bin/env python3
"""Offline tests of the enrichment (core/quality/enrich.py, stage 4 of docs/human-enrichment):

    python3 core/test_enrich.py

Gemini is faked. Checked: only researched cards get a text; the fact base holds only supported claims; every item
cites facts; invented numbers, unsupported free plans (a trial is not a free plan), ages without an age fact, safety /
medical / educational promises, superlatives, teacher qualifications, other products named, foreign alternatives are
caught; one repair round, then a person decides (enrichment_review); translations say the same (items, numbers,
letters, no stronger words); versions and history; the same facts are never rewritten; Gemini paused -> the card
waits; broken answers -> enrichment_failed; changed facts make the text stale; the daily-run CLI, limits, kill switch;
junk answers never crash and every record stays valid.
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
from core.quality import research as R  # noqa: E402
from core import test_research as TR  # noqa: E402

TODAY = "2026-12-16"
AT, AT2, AT3 = "2026-12-16T09:00:00Z", "2026-12-16T10:00:00Z", "2026-12-16T11:00:00Z"


def ok(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


class Paused(Exception):
    pass


class FakeGemini:
    """Answers in order; an Exception instance is raised. Records the prompts."""

    def __init__(self, answers):
        self.answers, self.prompts, self.used = list(answers), [], []

    def ask_json(self, prompt):
        self.prompts.append(prompt)
        if not self.answers:
            raise Paused("every text cell is paused; the first one resumes at 2026-12-17 08:00 UTC")
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        self.used.append("gemini-test-flash")
        return a(prompt) if callable(a) else copy.deepcopy(a)


CLIP_CARD = {"id": "clipper", "name": "Clipper", "url": TR.CLIP, "category": "shorts", "pricing_type": "freemium"}
ALL_CREATORS = [CLIP_CARD, {"id": "opus-clip", "name": "OpusClip", "category": "shorts", "featured": True},
                {"id": "vizard", "name": "Vizard", "category": "shorts"},
                {"id": "canva", "name": "Canva", "category": "design"}]


def creators_rec():
    site = TR.Site({TR.CLIP: (200, TR.CLIP_HOME), TR.CLIP + "pricing": (200, TR.CLIP_PRICING)})
    rec = E.new_record("creators", "clipper", at=AT)
    R.research_card(rec, CLIP_CARD, "creators", TR.fetcher(site), at=AT)
    ok(rec["status"] == "researched", "fixture researched")
    return rec


def cid(rec, field):
    return next(c["claim_id"] for c in rec["claims"] if c["field"] == field and c["status"] in E.SUPPORTED)


def good_card(rec):
    c = lambda f: cid(rec, f)  # noqa: E731
    return {
        "summary": {"text": "Clipper cuts long videos into ready Shorts with captions.", "claims": [c("purpose")]},
        "audience": [],
        "use_cases": [{"text": "Turning long videos into short clips.", "claims": [c("purpose")]}],
        "features": [{"text": "Captions on the clips, as the site describes it.", "claims": [c("purpose")]},
                     {"text": "The site mentions an API.", "claims": [c("api")]}],
        "pricing": {"text": "There is a free plan; paid plans start at $12/month according to the pricing page, and a "
                            "7-day free trial is offered.",
                    "claims": [c("pricing.type"), c("pricing.free_plan"), c("pricing.paid_from"), c("pricing.trial")]},
        "advantages": [{"text": "A free plan lets you try it without paying.", "claims": [c("pricing.free_plan")]}],
        "limitations": [],
        "when_to_choose": [{"text": "When you need Shorts with captions from long videos.", "claims": [c("purpose")]}],
        "when_alternative": [],
        "alternatives": ["opus-clip", "vizard"],
    }


RU = {"summary": "Clipper нарезает длинные видео на готовые Shorts с субтитрами.",
      "use_cases.1": "Превращение длинных видео в короткие клипы.",
      "features.1": "Субтитры на клипах, как описывает сайт.",
      "features.2": "На сайте упоминается API.",
      "pricing": "Есть бесплатный тариф; платные тарифы — от $12/month по данным страницы цен, есть 7-дневный бесплатный "
                 "пробный период.",
      "advantages.1": "Бесплатный тариф позволяет попробовать без оплаты.",
      "when_to_choose.1": "Когда нужны Shorts с субтитрами из длинных видео."}
UK = {"summary": "Clipper нарізає довгі відео на готові Shorts із субтитрами.",
      "use_cases.1": "Перетворення довгих відео на короткі кліпи.",
      "features.1": "Субтитри на кліпах, як описує сайт.",
      "features.2": "На сайті згадується API.",
      "pricing": "Є безкоштовний тариф; платні тарифи — від $12/month за даними сторінки цін, є 7-денний безкоштовний "
                 "пробний період.",
      "advantages.1": "Безкоштовний тариф дає змогу спробувати без оплати.",
      "when_to_choose.1": "Коли потрібні Shorts із субтитрами з довгих відео."}


def budget(n=10):
    return N.Budget(n)


def test_fact_base_and_profiles():
    rec = creators_rec()
    facts = N.fact_base(rec)
    ok(facts and all(f["status"] in E.SUPPORTED for f in facts), "only supported claims are facts")
    ok(all(f["quotes"] for f in facts), "each fact carries its quotes")
    ok(N.profile_of({"type": "app"}, "tales") == "tales_game" and N.profile_of({"section": "games"}, "tales") ==
       "tales_game" and N.profile_of({"type": "website"}, "tales") == "tales_story", "TaleNook profiles")
    alts = N.alternatives_for(CLIP_CARD, "creators", ALL_CREATORS)
    ok([a["id"] for a in alts] == ["opus-clip", "vizard"], "alternatives from the same catalog section only: %s" % alts)
    kids = [{"id": "a", "name": "A", "ages": ["3-5"]}, {"id": "b", "name": "B", "ages": ["7-10"]},
            {"id": "c", "name": "C", "ages": ["5-7"], "section": "games"}, {"id": "d", "name": "D", "ages": ["0-3", "3-5"]}]
    ok([a["id"] for a in N.alternatives_for(kids[0], "tales", kids)] == ["d"], "tales: same profile, ages overlap")
    p = N.write_prompt("Clipper", "creators", "creators", facts, alts, [])
    ok("Use ONLY the facts" in p and "trial" in p and "Shorts" in p and "desc_en" not in p,
       "the prompt holds the facts and the rules, not the card's Gemini description")
    print("OK inputs: fact base = supported claims with quotes, profiles, alternatives from the catalog, prompt")


def test_enriched():
    rec = creators_rec()
    g = FakeGemini([good_card(rec), {"ru": RU, "uk": UK}])
    out, why = N.enrich_card(rec, CLIP_CARD, "creators", g, ALL_CREATORS, budget(), AT2)
    ok(out == "enriched", "a checked card is enriched: %s %s" % (out, why))
    errors, _ = E.validate_record(rec, today=TODAY)
    ok(not errors, "valid record: %s" % errors[:3])
    enr = rec["enrichment"]
    ok(rec["status"] == "enriched" and enr["version"] == 1 and enr["model_version"] == "gemini-test-flash" and
       enr["prompt_version"] == N.PROMPT_VERSION, "versioned: %s" % {k: enr[k] for k in ("version", "model_version")})
    ok(set(enr["languages"]) == {"en", "ru", "uk"} and enr["languages"]["uk"]["pricing"]["text"].startswith("Є"),
       "three languages")
    ok(enr["languages"]["ru"]["features"][1]["claims"] == enr["languages"]["en"]["features"][1]["claims"],
       "translations carry the same claims")
    ok(enr["alternatives"] == ["opus-clip", "vizard"] and set(enr["source_claims"]) <= {c["claim_id"] for c in rec["claims"]},
       "alternatives and source claims")
    ok(enr["fact_base_sha256"] == E.fact_hash(rec), "facts checksum")
    ok(any("not claimed" in n for n in enr["editorial_notes"]), "editorial notes by code: %s" % enr["editorial_notes"])
    ok(len(g.prompts) == 2 and "Translate" in g.prompts[1], "write + translate = 2 calls")
    ok(rec["history"][-2]["event"] == "enrichment_saved" and rec["history"][-2]["model"] == "gemini-test-flash",
       "history keeps model and prompt version")
    # the same facts: no rewrite
    out, why = N.enrich_card(rec, CLIP_CARD, "creators", FakeGemini([]), ALL_CREATORS, budget(), AT3)
    ok(out == "skipped" and "same facts" in why, "no uncontrolled rewrites: %s" % why)
    # refresh on purpose: version 2, version 1 kept
    g = FakeGemini([good_card(rec), {"ru": RU, "uk": UK}])
    out, _ = N.enrich_card(rec, CLIP_CARD, "creators", g, ALL_CREATORS, budget(), AT3, refresh=True)
    ok(out == "enriched" and rec["enrichment"]["version"] == 2 and rec["enrichment"]["previous"][0]["version"] == 1,
       "refresh = new version, the old one kept")
    ok(not E.validate_record(rec, today=TODAY)[0], "valid after refresh")
    print("OK enriched: 3 languages, claims per item, versions, model / prompt recorded, no rewrite of the same facts")


def bad(rec, **changes):
    d = good_card(rec)
    for k, v in changes.items():
        d[k] = v
    return d


def test_checks_catch_inventions():
    rec = creators_rec()
    c = lambda f: cid(rec, f)  # noqa: E731
    cases = [
        (bad(rec, features=[{"text": "Supports 50 languages.", "claims": [c("purpose")]}]), "number 50"),
        (bad(rec, features=[{"text": "Exports to TikTok.", "claims": []}]), "cites no fact"),
        (bad(rec, features=[{"text": "Fast exports.", "claims": ["claim-999"]}]), "not a supported fact"),
        (bad(rec, advantages=[{"text": "The best clipper on the market.", "claims": [c("purpose")]}]), "superlative"),
        (bad(rec, advantages=[{"text": "Free to use for everyone.", "claims": [c("pricing.trial")]}]), "trial is not"),
        (bad(rec, advantages=[{"text": "Free to use for everyone.", "claims": [c("purpose")]}]), "no free-plan"),
        (bad(rec, pricing={"text": "Captions are included.", "claims": [c("purpose")]}), "no pricing fact"),
        (bad(rec, audience=[{"text": "Made for kids aged 8 and up.", "claims": [c("purpose")]}]), "age"),
        (bad(rec, when_alternative=[{"text": "If you need more, OpusClip may fit.", "claims": [c("purpose")]}]),
         "another product"),
        (bad(rec, alternatives=["canva"]), "not one of the offered"),
        (bad(rec, summary={"text": "See https://clipper.example.com for more.", "claims": [c("purpose")]}), "links"),
        (bad(rec, summary={"text": "Clipper нарезает видео.", "claims": [c("purpose")]}), "Cyrillic"),
        (bad(rec, summary=None), "summary: missing"),
        (bad(rec, features=[{"text": "Safe for work clips.", "claims": [c("purpose")]}]), "safe"),
    ]
    facts = N.fact_base(rec)
    alts = N.alternatives_for(CLIP_CARD, "creators", ALL_CREATORS)
    for draft, want in cases:
        d = N.normalize(draft, "creators")
        probs = N.check_draft(d, "creators", "creators", facts, alts, ["Clipper"]) if d else ["summary: missing"]
        ok(any(want.lower() in p.lower() for p in probs), "%s is caught: %s" % (want, probs))
    ok(N.check_draft(N.normalize(good_card(rec), "creators"), "creators", "creators", facts, alts, ["Clipper"]) == [],
       "the good card passes")
    print("OK checks: invented numbers, uncited items, fake claims, superlatives, trial vs free plan, ages, other "
          "products, foreign alternatives, links, letters, safety - all caught")


def test_repair_then_review():
    rec = creators_rec()
    c = lambda f: cid(rec, f)  # noqa: E731
    wrong = bad(rec, features=[{"text": "Supports 50 languages.", "claims": [c("purpose")]}])
    g = FakeGemini([wrong, good_card(rec), {"ru": RU, "uk": UK}])
    out, _ = N.enrich_card(rec, CLIP_CARD, "creators", g, ALL_CREATORS, budget(), AT2)
    ok(out == "enriched" and "rejected by the checks" in g.prompts[1] and "number 50" in g.prompts[1],
       "one repair round with the problems listed")
    rec = creators_rec()
    g = FakeGemini([wrong, wrong])
    out, why = N.enrich_card(rec, CLIP_CARD, "creators", g, ALL_CREATORS, budget(), AT2)
    ok(out == "enrichment_review" and rec["status"] == "enrichment_review" and "50" in why, "still wrong -> review")
    ok(len(g.prompts) == 2 and set(rec["enrichment"]["languages"]) == {"en"} and rec["enrichment"]["problems"],
       "no translation of a rejected draft; draft and problems kept for the person")
    ok(not E.validate_record(rec, today=TODAY)[0], "valid review record")
    print("OK repair: one round with the problems; still wrong -> enrichment_review (draft + problems kept)")


def test_translation_checks():
    rec = creators_rec()
    cases = [
        (dict(RU, pricing=RU["pricing"].replace("$12", "$10")), UK, "numbers differ"),
        (dict(RU, summary="Clipper — лучший сервис: нарезает длинные видео на Shorts."), UK, "лучш"),
        (RU, dict(UK, summary="Clipper нарізає довгі відео на готові Shorts з субтитрами ы."), "Russian letters"),
        (dict(RU, summary="Clipper нарізає відео на Shorts із субтитрами, їх багато."), UK, "Ukrainian letters"),
        (dict(RU, extra="Лишний пункт."), UK, "not in the English"),
        ({k: v for k, v in RU.items() if k != "features.2"}, UK, "missing"),
        (dict(RU, summary="Clipper cuts long videos into ready Shorts with captions."), UK, "not written in"),
        (dict(RU, summary="Clipper."), UK, "length"),
    ]
    facts = N.fact_base(rec)
    alts = N.alternatives_for(CLIP_CARD, "creators", ALL_CREATORS)
    draft = N.normalize(good_card(rec), "creators")
    for ru, uk, want in cases:
        probs = N.check_translation({"ru": ru, "uk": uk}, draft, "creators", "creators", facts, alts, ["Clipper"])
        ok(any(want.lower() in p.lower() for p in probs), "translation: %s caught: %s" % (want, probs))
    ok(N.check_translation({"ru": RU, "uk": UK}, draft, "creators", "creators", facts, alts, ["Clipper"]) == [],
       "the good translation passes")
    rec = creators_rec()
    badtr = {"ru": dict(RU, pricing=RU["pricing"].replace("$12", "$10")), "uk": UK}
    out, why = N.enrich_card(rec, CLIP_CARD, "creators", FakeGemini([good_card(rec), badtr, badtr]), ALL_CREATORS,
                             budget(), AT2)
    ok(out == "enrichment_review" and "numbers differ" in why and set(rec["enrichment"]["languages"]) == {"en"},
       "a translation that changes a number twice -> review, English kept")
    print("OK translations: same items, same numbers, no stronger words, letters of each language, no added meaning")


TALE_URL = "https://moonbeds.example.com/"


def tales_rec():
    home = TR.page("Moonbeds - bedtime stories", "<p>Moonbeds: bedtime stories for children aged 3-6 years. "
                   "Completely free, no ads. Works offline.</p>",
                   head='<link rel="alternate" hreflang="uk" href="/uk/"><link rel="alternate" hreflang="en" href="/">')
    card = {"id": "moonbeds", "name": "Moonbeds", "url": TALE_URL, "type": "website", "ages": ["3-5"]}
    rec = E.new_record("tales", "moonbeds", at=AT)
    R.research_card(rec, card, "tales", TR.fetcher(TR.Site({TALE_URL: (200, home)})), at=AT)
    ok(rec["status"] == "researched", "tales fixture researched: %s" % rec["status"])
    return rec, card


def test_kids_rules():
    rec, card = tales_rec()
    facts = N.fact_base(rec)
    c = lambda f: cid(rec, f)  # noqa: E731
    base = {"summary": {"text": "Moonbeds offers bedtime stories for children aged 3-6, according to the site.",
                        "claims": [c("ages"), c("name")]},
            "audience": [{"text": "Children aged 3-6.", "claims": [c("ages")]}],
            "content": [], "format": [{"text": "A website; it works offline, the developer says.",
                                       "claims": [c("type"), c("offline")]}],
            "pricing": {"text": "Free, as the site says.", "claims": [c("pricing.type")]},
            "advantages": [{"text": "No ads, the developer states.", "claims": [c("ads")]}], "limitations": []}
    d = N.normalize(base, "tales_story")
    ok(N.check_draft(d, "tales_story", "tales", facts, [], ["Moonbeds"]) == [], "a careful kids card passes: %s"
       % N.check_draft(d, "tales_story", "tales", facts, [], ["Moonbeds"]))
    for text, want in (("Safe stories for kids.", "safe"), ("Develops speech and imagination.", "develops"),
                       ("Calms anxiety before sleep.", "anxiety"), ("Children will learn to read.", "will learn")):
        d2 = N.normalize(dict(base, advantages=[{"text": text, "claims": [c("ads")]}]), "tales_story")
        probs = N.check_draft(d2, "tales_story", "tales", facts, [], ["Moonbeds"])
        ok(any(want in p.lower() for p in probs), "kids: %s caught %s" % (want, probs))
    for lang, text, want in (("ru", "Развивает речь ребёнка.", "развива"), ("uk", "Безпечні казки для дітей.", "безпечн")):
        probs = N.text_problems(text, lang, "tales", [c("ads")], {f["id"]: f for f in facts}, ["Moonbeds"], [], "x")
        ok(any(want in p for p in probs), "kids %s: %s caught %s" % (lang, want, probs))
    probs = N.text_problems("Lessons with qualified teachers.", "en", "classes", [], {}, [], [], "x")
    ok(any("qualified teachers" in p for p in probs), "classes: teacher qualifications caught")
    ok(any("safety" in n for n in N.editorial_notes(rec, "tales")) and
       any("licence" in n for n in N.editorial_notes(rec, "tales")), "kids editorial notes")
    print("OK kids: no safety, medical or educational promises, no teacher qualifications, licence note")


def test_only_researched_and_failures():
    rec = creators_rec()
    rec2 = copy.deepcopy(rec)
    rec2["claims"] = [x for x in rec2["claims"] if x["field"] != "pricing.type"]
    E.set_status(rec2, E.derive_status(rec2), at=AT)
    out, why = N.enrich_card(rec2, CLIP_CARD, "creators", FakeGemini([]), ALL_CREATORS, budget(), AT2)
    ok(out == "skipped" and "research_incomplete" in why, "research_incomplete -> no text: %s" % why)
    out, why = N.enrich_card(copy.deepcopy(rec), CLIP_CARD, "creators", FakeGemini([]), ALL_CREATORS, budget(), AT2)
    ok(out == "skipped" and "unavailable" in why, "Gemini paused -> the card waits (stays researched): %s" % why)
    r3 = copy.deepcopy(rec)
    out, why = N.enrich_card(r3, CLIP_CARD, "creators", FakeGemini([["not", "a", "card"]]), ALL_CREATORS, budget(), AT2)
    ok(out == "enrichment_failed" and r3["status"] == "enrichment_failed" and not E.validate_record(r3, today=TODAY)[0],
       "a non-card answer -> enrichment_failed")
    r4 = copy.deepcopy(rec)
    out, why = N.enrich_card(r4, CLIP_CARD, "creators", FakeGemini([ValueError("no valid JSON: x")]), ALL_CREATORS,
                             budget(), AT2)
    ok(out == "enrichment_failed", "broken JSON -> enrichment_failed")
    out, why = N.enrich_card(copy.deepcopy(rec), CLIP_CARD, "creators", FakeGemini([good_card(rec)]), ALL_CREATORS,
                             N.Budget(1), AT2)
    ok(out == "skipped" and "budget" in why, "a card is not started without budget for write + translate")
    # facts change after the text: research marks it stale and goes back to the research status
    rec = creators_rec()
    N.enrich_card(rec, CLIP_CARD, "creators", FakeGemini([good_card(rec), {"ru": RU, "uk": UK}]), ALL_CREATORS,
                  budget(), AT2)
    site = TR.Site({TR.CLIP: (200, TR.CLIP_HOME), TR.CLIP + "pricing": (200, TR.page("Pricing", "<p>Pro $19/month.</p>"))})
    R.research_card(rec, CLIP_CARD, "creators", TR.fetcher(site), at=AT3)
    ok(rec["status"] == "researched" and rec["enrichment"]["stale"], "changed facts -> text stale, status researched")
    ok(not E.validate_record(rec, today=TODAY)[0], "valid after the downgrade: %s" % E.validate_record(rec, today=TODAY)[0])
    print("OK statuses: only researched; paused -> waits; broken -> failed; budget; changed facts -> stale")


def test_evidence_validator():
    rec = creators_rec()
    N.enrich_card(rec, CLIP_CARD, "creators", FakeGemini([good_card(rec), {"ru": RU, "uk": UK}]), ALL_CREATORS,
                  budget(), AT2)
    r = copy.deepcopy(rec)
    r["enrichment"]["source_claims"].append("claim-999")
    ok(any("does not exist" in e for e in E.validate_record(r, today=TODAY)[0]), "citing a missing claim")
    r = copy.deepcopy(rec)
    r["enrichment"]["status"] = "enrichment_review"
    ok(any("does not match" in e for e in E.validate_record(r, today=TODAY)[0]), "status mismatch")
    r = copy.deepcopy(rec)
    for c in r["claims"]:
        if c["claim_id"] in r["enrichment"]["source_claims"]:
            c["status"] = "outdated"
            break
    ok(any("re-check, not enriched" in e for e in E.validate_record(r, today=TODAY)[0]), "enriched on an outdated fact")
    r = copy.deepcopy(rec)
    r["enrichment"] = {}
    ok(any("without an enrichment block" in e for e in E.validate_record(r, today=TODAY)[0]), "enriched without text")
    print("OK validator: the text must match the status and cite claims that exist and are still supported")


def test_run_and_cli():
    root = TR.mini_repo()
    try:
        json.dump({"tools": ALL_CREATORS}, open(os.path.join(root, "tools.json"), "w"))
        rec = creators_rec()
        E.save_record(rec, root, today=TODAY)
        before = open(os.path.join(root, "tools.json")).read()
        cfg = dict(N.DEFAULTS)
        g = FakeGemini([good_card(rec), {"ru": RU, "uk": UK}])
        s = N.run("creators", ["clipper", "canva", "ghost"], root, g=g, cfg=cfg, today=TODAY)
        ok(s["statuses"] == {"enriched": 1} and s["gemini_calls"] == 2, "summary %s" % s)
        ok({x["id"] for x in s["skipped"]} == {"canva", "ghost"}, "no record / no card skipped: %s" % s["skipped"])
        ok(open(os.path.join(root, "tools.json")).read() == before, "card files are never changed")
        errors, _, n = E.validate_store(root, TODAY)
        ok(not errors and n == 1, "store valid: %s" % errors)
        ok(N.pending("creators", root) == [], "nothing pending after the text")
        # no keys -> Gemini is never created for nothing; with work it reports, does not crash
        rec2 = creators_rec()
        rec2["item_id"] = "opus-clip"
        E.save_record(rec2, root, today=TODAY)
        ok(N.pending("creators", root) == ["opus-clip"], "pending = researched without a text")

        def no_keys():
            raise RuntimeError("no GEMINI_API_KEY in the environment")
        s = N.run("creators", ["opus-clip"], root, cfg=cfg, today=TODAY, make_gemini=no_keys)
        ok(s["items"] == [] and "unavailable" in s["skipped"][0]["why"], "no keys -> waits: %s" % s)
        s = N.run("creators", ["opus-clip"], root, g=FakeGemini([]), cfg=dict(cfg, max_items_per_run=0), today=TODAY)
        ok("limit" in s["skipped"][0]["why"], "per-run limit")
        env = dict(os.environ)
        for k in list(env):
            if k.startswith("GEMINI_API_KEY"):
                env.pop(k)
        out = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "enrich.py"), "run", "--catalog",
                              "creators", "--pending", "--root", root], capture_output=True, text=True, env=env)
        ok(out.returncode == 0 and "ENRICH_SUMMARY" in out.stdout and "unavailable" in out.stdout,
           "CLI without keys: %s" % (out.stdout + out.stderr)[-600:])
        out = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "enrich.py"), "show", "creators",
                              "clipper", "--lang", "uk", "--root", root], capture_output=True, text=True)
        ok(out.returncode == 0 and "Clipper нарізає" in out.stdout, "show: %s" % out.stdout[-300:])
        json.dump({"enabled": True, "enrichment": {"enabled": False}}, open(os.path.join(root, "core", "quality.json"), "w"))
        out = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "enrich.py"), "run", "--catalog",
                              "creators", "--pending", "--root", root], capture_output=True, text=True, env=env)
        ok('"disabled": true' in out.stdout, "enrichment switched off on its own")
    finally:
        shutil.rmtree(root)
    print("OK run: records written and valid, cards untouched, pending, no keys -> waits, limits, CLI, kill switch")


def test_never_crashes():
    rnd = random.Random(11)
    rec0 = creators_rec()
    ids = [c["claim_id"] for c in rec0["claims"]] + ["claim-999", None, 5]
    junk = [None, 1, "x", [], {}, {"summary": "plain"}, {"summary": {"text": 5, "claims": "x"}},
            {"features": [None, {"text": "Free!"}, "str"]}, {"ru": {}, "uk": []}]
    for i in range(200):
        rec = copy.deepcopy(rec0)

        def rand_card(_p):
            d = {}
            for s in N.PROFILES["creators"] + ["alternatives", "junk"]:
                if rnd.random() < 0.6:
                    item = {"text": rnd.choice(["Free 12 best", "Clipper cuts videos.", "", "ages 3+", "$12/month",
                                                "Безопасно", "x" * 400]),
                            "claims": [rnd.choice(ids) for _ in range(rnd.randint(0, 3))]}
                    d[s] = item if s in N.SINGLE else [item] * rnd.randint(0, 7)
            return d if rnd.random() < 0.8 else rnd.choice(junk)

        def rand_tr(_p):
            return {"ru": {k: rnd.choice(["Клиппер", "12", "", "ї"]) for k in RU}, "uk": rnd.choice([UK, {}, None])}
        answers = [rnd.choice([rand_card, rand_tr, ValueError("no valid JSON"), rand_card]) for _ in range(5)]
        out, _ = N.enrich_card(rec, CLIP_CARD, "creators", FakeGemini(answers), ALL_CREATORS, budget(5), AT2)
        errors, _ = E.validate_record(rec, today=TODAY)
        ok(not errors, "junk answer %d (%s) -> valid record: %s" % (i, out, errors[:3]))
    print("OK fuzz: 200 junk answer sequences, every record valid")


if __name__ == "__main__":
    test_fact_base_and_profiles()
    test_enriched()
    test_checks_catch_inventions()
    test_repair_then_review()
    test_translation_checks()
    test_kids_rules()
    test_only_researched_and_failures()
    test_evidence_validator()
    test_run_and_cli()
    test_never_crashes()
    print("ALL OK")
