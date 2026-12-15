#!/usr/bin/env python3
"""Offline tests of the SEO & Editorial Reviewer (core/quality/seo.py, stage 6 of docs/human-enrichment, spec 7):

    python3 core/test_seo.py

A useful card passes; a near-copy of another card, template sentences, a thin page, marketing filler, superlatives,
invented personal experience, a self-contradicting text, a page that answers no visitor question, a failed / missing
fact check, technical page problems (noindex, canonical, hreflang, sitemap, JSON-LD, a rating nobody proved, broken
internal links, a page not built yet), translation problems (wrong alphabet, left in English, other numbers, missing
items, a translation that adds a fact) are each caught by the rule meant for it. The optional editor (Gemini, faked)
can only lower scores; it never fails a card on its own word. Re-runs, versions, the validator, the CLI, the kill
switch, junk never crashes - and the committed pages of the three catalogs have no critical technical issue.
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
from core.quality import seo as S  # noqa: E402
from core import test_research as TR  # noqa: E402
from core import test_enrich as TE  # noqa: E402
from core import test_factcheck as TF  # noqa: E402

TODAY = "2026-12-16"
AT4, AT5 = "2026-12-16T12:00:00Z", "2026-12-16T13:00:00Z"
BASE = "https://cd.example"
CFG = dict(S.DEFAULTS)
CARD = dict(TE.CLIP_CARD, desc_en="Clipper turns long recordings into vertical clips.")
ALL = [CARD] + TE.ALL_CREATORS[1:]


def ok(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


# ---------------------------------------------------------------- fixtures
def page(lang, iid="clipper", name="Clipper", noindex=False, canonical=None, hreflang=True, h1=1, jsonld=None,
         links=(), title=None, desc=None):
    path = {"en": "tools/%s/" % iid, "ru": "tools/%s/ru/" % iid, "uk": "tools/%s/uk/" % iid}
    url = {k: "%s/%s" % (BASE, v) for k, v in path.items()}
    ld = jsonld if jsonld is not None else json.dumps([
        {"@context": "https://schema.org", "@type": "SoftwareApplication", "name": name, "url": TR.CLIP,
         "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}},
        {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": []}])
    alt = "".join('<link rel="alternate" hreflang="%s" href="%s" />\n' % (k, url[k]) for k in ("en", "ru", "uk")) + \
        '<link rel="alternate" hreflang="x-default" href="%s" />\n' % url["en"] if hreflang else ""
    return (
        '<!DOCTYPE html>\n<html lang="%s">\n<head>\n<title>%s</title>\n'
        '<meta name="description" content="%s" />\n%s'
        '<link rel="canonical" href="%s" />\n%s<meta property="og:url" content="%s" />\n'
        '<script type="application/ld+json">%s</script>\n</head>\n<body>\n%s<h2>Key facts</h2><h3>Tags</h3>\n'
        '<a href="/">Home</a> <a href="/tools/opus-clip/">OpusClip</a> <a href="https://clipper.example.com/">site</a>\n'
        '%s</body></html>\n') % (
        lang, title or "%s — Pricing, Features and Alternatives | CreatorDirectory" % name,
        desc or "%s: cuts long videos into ready Shorts with captions. Free plan, paid plans and alternatives." % name,
        '<meta name="robots" content="noindex">\n' if noindex else '<meta name="robots" content="index, follow" />\n',
        canonical or url[lang], alt, canonical or url[lang], ld, "<h1>%s</h1>\n" % name * h1,
        "".join('<a href="%s">x</a>\n' % h for h in links))


def mini(pages=True, **kw):
    root = TR.mini_repo()
    with open(os.path.join(root, "tools.json"), "w", encoding="utf-8") as f:
        json.dump({"tools": ALL}, f)
    with open(os.path.join(root, "site.json"), "w", encoding="utf-8") as f:
        json.dump({"site_url": BASE}, f)
    locs = []
    for iid in ("clipper", "opus-clip"):
        for lang in ("en", "ru", "uk"):
            p = os.path.join(root, "tools", iid, *([] if lang == "en" else [lang]))
            os.makedirs(p, exist_ok=True)
            if pages or iid != "clipper":
                with open(os.path.join(p, "index.html"), "w", encoding="utf-8") as f:
                    f.write(page(lang, iid, "Clipper" if iid == "clipper" else "OpusClip",
                                 **(kw if iid == "clipper" else {})))
            locs.append("%s/tools/%s/%s" % (BASE, iid, "" if lang == "en" else lang + "/"))
    with open(os.path.join(root, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write("<urlset>%s</urlset>" % "".join("<url><loc>%s</loc></url>" % u for u in locs))
    return root


def checked(rec=None, fc_answer=None):
    """The enriched Clipper with a passed fact check of this text version."""
    rec = rec or TF.clip()
    outcome, _ = F.check_card(rec, CARD, "creators", TF.gem(fc_answer or TF.answer(rec)), N.Budget(4), ALL,
                              TF.AT3, TF.CFG)
    ok(outcome == "fact_check_passed", "fixture fact check passed: %s" % outcome)
    return rec


def review(rec, root, cfg=None, corpus=None, card=CARD, at=AT4, refresh=False, g=None, budget=None):
    ctx = None if corpus is None else {"corpus": corpus}
    out = S.review_card(rec, card, "creators", ALL, root, at, cfg or CFG, refresh, g, budget, ctx)
    errors, _ = E.validate_record(rec, today=at[:10])
    ok(not errors, "the record stays valid after the review: %s" % errors)
    return out


def sr(rec):
    return rec["reviews"]["seo"]


def kinds(rec, severity=None):
    return {i["kind"] for c in S.CRITERIA for i in sr(rec)["scores"][c]["issues"]
            if severity is None or i["severity"] == severity}


def other(iid, name, items=(), desc=""):
    return {"id": iid, "name": name, "names": S.names_of({"id": iid, "name": name}), "items": list(items),
            "desc": desc}


def set_en(rec, section, texts, ru=None, uk=None):
    """Replace a section in all three languages (the same claims as before)."""
    langs = rec["enrichment"]["languages"]
    cid = TE.cid(rec, "purpose")
    for lang, tx in (("en", texts), ("ru", ru or texts), ("uk", uk or texts)):
        items = [{"text": t, "claims": [cid]} for t in tx]
        langs[lang][section] = (items[0] if items else None) if section in N.SINGLE else items
    return rec


# ---------------------------------------------------------------- tests
def test_useful_card_passes():
    root = mini()
    try:
        rec = checked()
        out, _ = review(rec, root)
        s = sr(rec)
        ok(out == "seo_passed", "a useful card passes: %s %s" % (out, json.dumps(s["scores"], ensure_ascii=False)[:900]))
        ok(set(s["scores"]) == set(S.CRITERIA) and all(s["scores"][c]["explanation"] for c in S.CRITERIA),
           "nine criteria, each explained (spec 7.8)")
        ok(all(s["scores"][c]["score"] is not None for c in S.CRITERIA), "every criterion checked")
        ok(s["average"] is not None and "never decides" in s["average_note"], "the average is information only")
        ok(s["page"]["checked"] and s["page"]["urls"]["ru"] == BASE + "/tools/clipper/ru/", "pages checked")
        ok(s["fact_check_version"] == rec["reviews"]["fact_check"]["version"], "tied to the fact check")
        ok(rec["history"][-1]["event"] == "seo_review_saved", "history")
        ok(not s["ai_review"]["used"], "no Gemini by default")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK useful card: seo_passed, 9 explained criteria, average for information only, no Gemini")


def test_duplicates_and_templates():
    root = mini()
    try:
        rec = checked()
        en = [t for _, _, t in S.text_items(rec["enrichment"]["languages"]["en"], "creators")]
        copy_ = [t.replace("Clipper", "Shortsy") for t in en]
        out, _ = review(rec, root, corpus=[other("shortsy", "Shortsy", copy_)])
        ok(out == "seo_failed" and "near_duplicate" in kinds(rec, "critical"), "a near-copy of another card fails")
        ok(sr(rec)["similar_cards"][0]["id"] == "shortsy" and sr(rec)["scores"]["originality"]["score"] <= 2,
           "the similar card is named")
        ok(any("never reword" in r for r in sr(rec)["recommendations"]), "the advice is to merge, not to reword")
        # a few template sentences shared by several cards
        tmpl = ["%s cuts long videos into ready Shorts with captions." % n for n in ("Alpha", "Beta", "Gamma")]
        corpus = [other(n.lower(), n, [t, "%s has a unique editor for podcasts and webinars only." % n])
                  for n, t in zip(("Alpha", "Beta", "Gamma"), tmpl)]
        out, _ = review(rec, root, corpus=corpus, refresh=True)
        ok("template" in kinds(rec) and "near_duplicate" not in kinds(rec), "template sentences: %s" % kinds(rec))
        ok(sr(rec)["scores"]["template_similarity"]["score"] < 10, "template score lowered")
        # most sentences are a template -> fail
        en_s = [t.replace("Clipper", "X") for t in en]
        corpus = [other("c%d" % i, "Card%d" % i, [t.replace("X", "Card%d" % i) for t in en_s] +
                        ["Card%d is about something else entirely, for knitting patterns." % i]) for i in range(3)]
        out, _ = review(rec, root, corpus=corpus, refresh=True)
        ok(out == "seo_failed" and "template" in kinds(rec, "critical"), "a page made of template sentences fails")
        # the published description of another card copied into this text
        corpus = [other("vizard", "Vizard", desc="Vizard cuts long videos into ready Shorts with captions. There is a free "
                        "plan; paid plans start at $12/month according to the pricing page.")]
        out, _ = review(rec, root, corpus=corpus, refresh=True)
        ok(sr(rec)["similar_cards"][0]["compared_with"] == "published description" and
           kinds(rec) & {"near_duplicate", "similar"}, "copied from another card's published description")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK duplicates: near-copy fails, template sentences warn / fail, published descriptions compared")


def test_thin_content_and_intent():
    root = mini()
    try:
        rec = TF.clip()
        for sec in N.PROFILES["creators"]:
            if sec != "summary":
                set_en(rec, sec, [])
        rec["enrichment"]["alternatives"] = []
        out, _ = review(rec, root)
        ok(out == "seo_failed" and "thin_content" in kinds(rec, "critical"), "a thin page fails: %s" % kinds(rec))
        ok("intent" in kinds(rec) and sr(rec)["scores"]["search_intent_match"]["score"] < 5, "answers few questions")
        ok("few_facts" in kinds(rec), "the essentials are missing")
        recs = " ".join(sr(rec)["recommendations"]).lower()
        ok("research" in recs and not any(w in recs for w in ("keyword", "faq", "longer text", "add words")),
           "recommends research, never keywords / FAQ / length (spec 7.9): %s" % recs)
        ok(sr(rec)["scores"]["factual_support"]["score"] is None and "fact_check_missing" in kinds(rec),
           "no fact check yet -> not checked, not passed")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK thin page fails, search intent, research instead of length, fact check missing")


def test_editorial_rules():
    root = mini()
    try:
        cases = [
            ("advantages", ["The best tool for everyone who makes Shorts."], "superlative", "critical"),
            ("advantages", ["I tried it on my channel and the clips came out fine."], "fake_experience", "critical"),
            ("advantages", ["A powerful, easy-to-use and seamless editor."], "filler", "warning"),
            ("when_to_choose", ["When you need Shorts with captions from long videos.",
                                "When you need Shorts with captions from long videos!"], "repeated", "warning"),
            ("limitations", ["There is no free plan for teams."], "contradiction", "warning"),
            ("advantages", [" ".join(["word"] * 45) + "."], "long_sentence", "warning"),
        ]
        for section, texts, kind, sev in cases:
            rec = checked()
            set_en(rec, section, texts)
            review(rec, root)
            ok(kind in kinds(rec, sev), "%s caught as %s: %s" % (kind, sev, kinds(rec)))
            if sev == "critical":
                ok(sr(rec)["status"] == "seo_failed", "%s fails whatever the average (%s)" % (kind, sr(rec)["average"]))
        rec = checked()
        rec["enrichment"]["languages"]["ru"]["advantages"] = [{"text": "Я попробовал его сам, и мне понравилось.",
                                                               "claims": [TE.cid(rec, "purpose")]}]
        review(rec, root)
        ok("fake_experience" in kinds(rec, "critical"), "personal experience in RU too")
        rec = checked()
        rec["enrichment"]["languages"]["en"]["pricing"]["text"] = "Clipper cuts long videos into ready Shorts."
        review(rec, root)
        ok("heading_mismatch" in kinds(rec), "a pricing section without a price")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK editorial: superlatives / invented experience fail; filler, repeats, contradiction, long sentences, "
          "heading mismatch warn")


def test_factual_support():
    root = mini()
    try:
        rec = checked()
        rec["reviews"]["fact_check"]["status"] = "fact_check_human_review"
        out, _ = review(rec, root)
        ok(out == "seo_human_review" and "fact_check_human_review" in kinds(rec, "human"), "human review: %s" % out)
        rec = checked(fc_answer=None)
        bad = TF.answer(rec, {"pricing": ("not_found", "purpose", "")})
        rec = TF.clip()
        F.check_card(rec, CARD, "creators", TF.gem(bad), N.Budget(4), ALL, TF.AT3, TF.CFG)
        ok(rec["reviews"]["fact_check"]["status"] == "fact_check_failed", "fixture: failed fact check")
        out, _ = review(rec, root)
        ok(out == "seo_failed" and "fact_check_failed" in kinds(rec, "critical"), "a failed fact check fails")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK factual support: from the Fact Checker of this text version (failed -> fail, human -> human)")


def test_technical_seo():
    cases = [
        (dict(noindex=True), "noindex", "critical"),
        (dict(canonical=BASE + "/tools/other/"), "canonical", "critical"),
        (dict(hreflang=False), "hreflang", "warning"),
        (dict(h1=0), "h1", "critical"),
        (dict(h1=2), "h1", "warning"),
        (dict(jsonld="{not json"), "schema", "critical"),
        (dict(jsonld=json.dumps({"@type": "SoftwareApplication", "name": "Clipper", "url": TR.CLIP,
                                 "aggregateRating": {"ratingValue": 4.9}})), "fake_rating", "critical"),
        (dict(jsonld=json.dumps({"@type": "SoftwareApplication", "name": "Somebody Else", "url": "https://x.example/"})),
         "schema", "warning"),
        (dict(links=["/tools/ghost/", "/best/nothing/"]), "broken_link", "warning"),
        (dict(title="Home"), "title", "warning"),
        (dict(desc="Short."), "description", "warning"),
    ]
    for kw, kind, sev in cases:
        root = mini(**kw)
        try:
            rec = checked()
            review(rec, root)
            ok(kind in kinds(rec, sev), "%s -> %s %s: %s" % (kw, kind, sev, kinds(rec)))
            if sev == "critical":
                ok(sr(rec)["status"] == "seo_failed", "%s fails" % kind)
        finally:
            shutil.rmtree(root, ignore_errors=True)
    root = mini()
    try:
        with open(os.path.join(root, "sitemap.xml"), "w", encoding="utf-8") as f:
            f.write("<urlset><url><loc>%s/</loc></url></urlset>" % BASE)
        rec = checked()
        review(rec, root)
        ok("sitemap" in kinds(rec), "a page missing from the sitemap")
        with open(os.path.join(root, "site.json"), "w", encoding="utf-8") as f:
            json.dump({"site_url": BASE, "noindex": True}, f)
        for lang in ("", "ru", "uk"):
            with open(os.path.join(root, "tools", "clipper", lang, "index.html"), "w", encoding="utf-8") as f:
                f.write(page(lang or "en", noindex=True))
        review(rec, root, refresh=True)
        ok("noindex" not in kinds(rec) and "sitemap" not in kinds(rec), "noindex of the whole site is intended")
        paid = dict(CARD, pricing_type="paid")
        with open(os.path.join(root, "site.json"), "w", encoding="utf-8") as f:
            json.dump({"site_url": BASE}, f)
        rec2 = checked()
        S.review_card(rec2, paid, "creators", ALL, root, AT4, CFG)
        ok("schema" in kinds(rec2, "critical"), "price 0 in the structured data of a paid card")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    root = mini(pages=False)
    try:
        rec = checked()
        out, _ = review(rec, root)
        ok(sr(rec)["scores"]["technical_seo"]["score"] is None and "no_page" in kinds(rec) and out == "seo_warning",
           "a page not built yet: not checked, a warning, never a pass")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK technical SEO: noindex, canonical, hreflang, H1, JSON-LD, rating, broken links, title, description, "
          "sitemap, site noindex, price conflict, page not built")


def test_languages():
    root = mini()
    try:
        cid = None
        cases = [
            ("ru", "summary", "Clipper нарізає довгі відео на готові Shorts.", "wrong_script", "critical"),
            ("uk", "summary", "Clipper нарезаёт длинные видео на готовые Shorts.", "wrong_script", "critical"),
            ("ru", "summary", "Clipper cuts long videos into ready Shorts with captions.", "untranslated", "warning"),
            ("ru", "pricing", "Есть бесплатный тариф; платные тарифы — от $15/month, есть 7-дневный пробный период.",
             "numbers_differ", "critical"),
            ("uk", "summary", "Clipper.", "length_ratio", "warning"),
        ]
        for lang, sid, text, kind, sev in cases:
            rec = checked()
            cid = TE.cid(rec, "purpose")
            rec["enrichment"]["languages"][lang][sid] = {"text": text, "claims": [cid]}
            review(rec, root)
            ok(kind in kinds(rec, sev), "%s %s -> %s: %s" % (lang, sid, kind, kinds(rec)))
        rec = checked()
        rec["enrichment"]["languages"]["uk"]["use_cases"] = []
        review(rec, root)
        ok("translation_missing" in kinds(rec), "a missing translated item")
        rec = checked()
        rec["enrichment"]["languages"]["en"]["summary"]["text"] = "Clipper нарезает видео."
        review(rec, root)
        ok("wrong_script" in kinds(rec, "critical"), "Cyrillic in the English text")
        rec = checked()
        rec["reviews"]["fact_check"]["translations"].append({"id": "summary", "lang": "uk", "status": "adds_fact",
                                                             "explanation": "adds 4K export"})
        review(rec, root)
        ok("translation_fact" in kinds(rec, "critical"), "the Fact Checker's translation verdict (scenario J)")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK languages: alphabet, left in English, numbers, length, missing items, adds a fact (EN / RU / UK)")


def test_optional_editor():
    root = mini()
    try:
        rec = checked()
        g = TF.gem({"scores": {"editorial_quality": 4, "language_quality": 10, "information_value": 10,
                               "search_intent_match": 10},
                    "issues": [{"criterion": "language_quality", "lang": "ru", "item": "summary", "severity": "major",
                                "text": "word-by-word translation"},
                               {"criterion": "editorial_quality", "lang": "en", "item": "features.1",
                                "severity": "minor", "text": "could be clearer"}]})
        out, _ = review(rec, root, cfg=dict(CFG, ai_review=True, max_gemini_calls_per_run=1), g=g, budget=N.Budget(1))
        s = sr(rec)
        ok(s["ai_review"]["used"] and len(g.prompts) == 1, "the editor is asked once when switched on")
        ok(s["scores"]["editorial_quality"]["score"] == 4, "the editor lowers a score")
        ok(s["scores"]["originality"]["score"] == 10 and "ai" in kinds(rec, "warning") and out == "seo_warning",
           "a major editor issue is a warning, never a failure on its own: %s" % out)
        p = g.prompts[0]
        ok("claim-" not in p and "src-" not in p and "Never suggest keywords" in p, "independent prompt, no evidence")
        rec = checked()
        g = TF.gem({"scores": {"editorial_quality": 10}, "issues": [{"criterion": "editorial_quality", "lang": "en",
                                                                    "item": "summary", "severity": "human",
                                                                    "text": "reads like a personal review"}]})
        out, _ = review(rec, root, cfg=dict(CFG, ai_review=True), g=g, budget=N.Budget(1))
        ok(out == "seo_human_review", "the editor may ask for a person: %s" % out)
        rec = checked()
        review(rec, root)
        base = sr(rec)["scores"]["editorial_quality"]["score"]
        g = TF.gem({"scores": {"editorial_quality": 10, "information_value": 10}})
        review(rec, root, cfg=dict(CFG, ai_review=True), g=g, budget=N.Budget(1), refresh=True)
        ok(sr(rec)["scores"]["editorial_quality"]["score"] == base, "the editor never raises a score")
        for junk in (None, "x", {"scores": "x"}, {"scores": {"editorial_quality": 99}}, TE.Paused("paused")):
            rec = checked()
            out, _ = review(rec, root, cfg=dict(CFG, ai_review=True), g=TF.gem(junk), budget=N.Budget(1))
            ok(out == "seo_passed" and not sr(rec)["ai_review"]["used"] and sr(rec)["ai_review"]["error"],
               "an unusable editor answer changes nothing: %r -> %s" % (junk, out))
        rec = checked()
        g = TF.gem()
        review(rec, root, g=g, budget=N.Budget(5))
        ok(g.prompts == [], "switched off (default): no Gemini call")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK optional editor: off by default, lowers only, never fails alone, may ask a person, junk ignored")


def test_versions_and_validator():
    root = mini()
    try:
        rec = checked()
        review(rec, root)
        out, why = review(rec, root, at=AT5)
        ok(out == "skipped" and "already reviewed" in why, "same text, facts and fact check -> not again")
        F.check_card(rec, CARD, "creators", TF.gem(TF.answer(rec)), N.Budget(4), ALL, AT4, TF.CFG, refresh=True)
        out, _ = review(rec, root, at=AT5)
        ok(out == "seo_passed" and sr(rec)["version"] == 2 and sr(rec)["previous"][0]["version"] == 1,
           "a new fact check -> reviewed again, the old review kept")
        out, _ = review(rec, root, at=AT5, refresh=True)
        ok(sr(rec)["version"] == 3 and len(sr(rec)["previous"]) == 2, "refresh, keep 2")
        for change, msg in (
                (lambda s: s.update(status="seo_passed", critical_errors=[{"kind": "x"}]), "with critical errors"),
                (lambda s: s.update(status="seo_failed", critical_errors=[]), "failed without"),
                (lambda s: s["scores"]["originality"].update(score=11), "score must be"),
                (lambda s: s["scores"]["originality"].update(explanation=""), "explanation"),
                (lambda s: s["scores"].pop("technical_seo"), "exactly the criteria"),
                (lambda s: s.update(status="seo_great"), "status must be"),
                (lambda s: s.update(enrichment_version=9), "only at version")):
            bad = copy.deepcopy(rec)
            change(bad["reviews"]["seo"])
            errors, _ = E.validate_record(bad, today=TODAY)
            ok(any(msg in e for e in errors), "validator: %s -> %s" % (msg, errors))
        old = copy.deepcopy(rec)
        N.save_version(old, "creators", "enriched", AT5, "creators", E.fact_hash(old), TF.Writer(),
                       TE.good_card(old), {"ru": dict(TE.RU), "uk": dict(TE.UK)}, [], [])
        _, warnings = E.validate_record(old, today=TODAY)
        ok(any("seo" in w and "older text" in w for w in warnings), "a review of an older text -> warning")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK versions (re-run skipped, new fact check -> again, keep 2) and the validator")


def test_run_and_cli():
    root = mini()
    try:
        rec = checked()
        E.save_record(rec, root, today=TODAY)
        ok(S.pending("creators", root) == ["clipper"], "pending: enriched without a current review")
        before = open(os.path.join(root, "tools.json"), encoding="utf-8").read()
        pages_before = open(os.path.join(root, "tools", "clipper", "index.html"), encoding="utf-8").read()
        s = S.run("creators", ["clipper", "nope", "vizard"], root, cfg=CFG, today=TODAY)
        ok(s["statuses"] == {"seo_passed": 1} and s["gemini_calls"] == 0 and len(s["skipped"]) == 2, "run: %s" % s)
        ok(open(os.path.join(root, "tools.json"), encoding="utf-8").read() == before and pages_before == open(
            os.path.join(root, "tools", "clipper", "index.html"), encoding="utf-8").read(), "cards and pages untouched")
        ok(S.pending("creators", root) == [], "reviewed -> not pending")
        ok(E.validate_store(root, TODAY)[0] == [], "store valid")
        s = S.run("creators", ["clipper"], root, cfg=dict(CFG, max_items_per_run=0), today=TODAY, refresh=True)
        ok("limit" in s["skipped"][0]["why"], "per-run limit")
        s = S.run("creators", ["clipper"], root, cfg=dict(CFG, ai_review=True, max_gemini_calls_per_run=1),
                  today=TODAY, refresh=True, make_gemini=lambda: (_ for _ in ()).throw(RuntimeError("no keys")))
        ok(s["statuses"] == {"seo_passed": 1} and s["gemini_calls"] == 0, "no keys: reviewed without the editor")
        cli = [sys.executable, os.path.join(REPO, "core", "quality", "seo.py")]
        out = subprocess.run(cli + ["run", "--catalog", "creators", "--pending", "--root", root], capture_output=True,
                             text=True)
        ok(out.returncode == 0 and "SEO_SUMMARY" in out.stdout, "CLI run: %s %s" % (out.stdout[-300:], out.stderr[-300:]))
        out = subprocess.run(cli + ["show", "creators", "clipper", "--root", root], capture_output=True, text=True)
        ok(out.returncode == 0 and "seo_passed" in out.stdout and "technical_seo" in out.stdout, "show: %s" % out.stdout)
        out = subprocess.run(cli + ["pages", "--catalog", "creators", "--root", root], capture_output=True, text=True)
        ok(out.returncode == 0 and "clipper" not in out.stdout and "canva\n  [warning] EN page is not built" in out.stdout,
           "pages: %s %s" % (out.stdout, out.stderr[-300:]))
        with open(os.path.join(root, "core", "quality.json"), "w", encoding="utf-8") as f:
            json.dump({"enabled": False}, f)
        out = subprocess.run(cli + ["run", "--catalog", "creators", "--ids", "clipper", "--root", root],
                             capture_output=True, text=True)
        ok('"disabled": true' in out.stdout, "kill switch")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK run / CLI: pending, cards and pages untouched, limits, no keys, show, pages, kill switch")


def test_never_crashes():
    rnd = random.Random(11)
    root = mini()
    try:
        base = checked()
        junk_texts = ["", " ", "!!!", "x" * 400, "Clipper " * 60, "1 2 3 4 5", "ыыы ііі", "$$$ €€€", None]
        for n in range(150):
            rec = copy.deepcopy(base)
            langs = rec["enrichment"]["languages"]
            for _ in range(rnd.randint(1, 4)):
                lang = rnd.choice(N.LANGS)
                sec = rnd.choice(N.PROFILES["creators"])
                t = rnd.choice(junk_texts)
                it = {"text": t, "claims": [TE.cid(rec, "purpose")]} if t is not None else None
                if sec in N.SINGLE:
                    langs[lang][sec] = it if it and str(it["text"]).strip() else langs[lang][sec]
                elif it and str(it["text"]).strip():
                    langs[lang][sec] = list(langs[lang][sec] or []) + [it]
            g = TF.gem(rnd.choice([None, {}, {"scores": {}}, {"scores": {"editorial_quality": "x"}, "issues": [1, None]},
                                   {"scores": {"language_quality": 3}, "issues": [{"criterion": "x"}]}]))
            out, _ = S.review_card(rec, CARD, "creators", ALL, root, AT4, dict(CFG, ai_review=n % 2 == 0), True, g,
                                   N.Budget(1), {"corpus": [other("a", "A", ["A cuts videos."]), other("b", "B")]})
            ok(out in E.SEO_RESULTS, "outcome %s" % out)
            errors, _ = E.validate_record(rec, today=TODAY)
            ok(not errors, "junk %d keeps the record valid: %s" % (n, errors))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK 150 junk texts / editor answers: never crashes, records stay valid")


def test_committed_pages():
    for catalog in ("creators", "tales", "classes"):
        rep = S.pages_report(catalog, REPO)
        crit = {iid: [x for x in lines if x.startswith("[critical]")] for iid, lines in rep.items()}
        crit = {k: v for k, v in crit.items() if v}
        ok(not crit, "%s: critical technical issues on committed pages: %s" % (catalog, list(crit.items())[:3]))
    print("OK committed pages of creators / tales / classes: no critical technical issue")


if __name__ == "__main__":
    test_useful_card_passes()
    test_duplicates_and_templates()
    test_thin_content_and_intent()
    test_editorial_rules()
    test_factual_support()
    test_technical_seo()
    test_languages()
    test_optional_editor()
    test_versions_and_validator()
    test_run_and_cli()
    test_never_crashes()
    test_committed_pages()
    print("ALL OK")
