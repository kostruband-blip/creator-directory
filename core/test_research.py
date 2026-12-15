#!/usr/bin/env python3
"""Offline tests of the Research Engine (core/quality/research.py, stage 3 of docs/human-enrichment):

    python3 core/test_research.py

No network: every page comes from a fake site. Checked: facts with quotes from official pages, price model / free
plan / trial / lowest price, conflicts keep both values, an age is never read from the product name, no "safe"
claim, licence unknown -> nothing may be copied, robots.txt / 401 / 403 / 429 / CAPTCHA / login are never forced,
a pause between requests to one site, blocked domains are never opened, re-checks keep history (outdated, not
deleted), the card is compared with the evidence, records validate, the card files are not touched, the kill switch,
the time budget and junk pages never crash the engine.
"""
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys.path and os.path.abspath(sys.path[0]) == os.path.join(REPO, "core"):
    sys.path.pop(0)  # core/html.py must not shadow the stdlib html module
sys.path.insert(0, REPO)
from core.quality import evidence as E  # noqa: E402
from core.quality import research as R  # noqa: E402

TODAY = "2026-12-16"
AT = "2026-12-16T09:00:00Z"
AT2 = "2026-12-16T11:00:00Z"
HTML = "text/html; charset=utf-8"


def ok(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


class Site:
    """Fake web: {url: (status, body) | (status, body, final_url, content type)}; records every request."""

    def __init__(self, pages):
        self.pages, self.asked = dict(pages), []

    def __call__(self, url, timeout=20, max_bytes=0):
        self.asked.append(url)
        if url not in self.pages:
            if url.endswith("/robots.txt"):
                return 404, url, "text/plain", ""
            return 404, url, HTML, ""
        v = self.pages[url]
        status, body = v[0], v[1]
        final = v[2] if len(v) > 2 else url
        ctype = v[3] if len(v) > 3 else HTML
        if isinstance(status, Exception):
            raise status
        return status, final, ctype, body


class Clock:
    def __init__(self):
        self.t, self.slept = 1000.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def fetcher(site, delay=0.0, deadline=None, clock=None):
    clock = clock or Clock()
    return R.Fetcher(opener=site, delay=delay, deadline=deadline, sleep=clock.sleep, clock=clock)


def page(title, body, head="", lang="en"):
    return ('<html lang="%s"><head><title>%s</title>%s<script>var x="Ages 1-2 years"</script></head><body>%s'
            '</body></html>' % (lang, title, head, body))


def claims(rec, field):
    return [c for c in rec["claims"] if c["field"] == field]


def one(rec, field, status=None):
    cs = [c for c in claims(rec, field) if status is None or c["status"] == status]
    ok(len(cs) == 1, "one %s claim (%s) in %s" % (field, status, json.dumps(rec["claims"], ensure_ascii=False)[:1500]))
    return cs[0]


def valid(rec):
    errors, _ = E.validate_record(rec, today=TODAY)
    ok(not errors, "the record validates: %s" % errors[:5])


def quotes_ok(rec):
    for s in rec["sources"]:
        for sn in s["snippets"]:
            ok(len(sn["text"]) <= E.MAX_SNIPPET and "<" not in sn["text"], "short plain quotes only: %r" % sn["text"])
    for c in rec["claims"]:
        if c["status"] in E.SUPPORTED:
            ok(c["evidence"], "%s quotes its source" % c["field"])


CLIP = "https://clipper.example.com/"
CLIP_HOME = page("Clipper - turn long videos into Shorts",
                 '<h1>Clipper</h1><p>Turn long videos into Shorts in minutes.</p><a href="/pricing">Pricing</a>'
                 '<a href="/faq">FAQ</a><a href="https://twitter.com/clipper">Twitter</a>'
                 '<p>Developers: REST API documentation is open.</p><footer>© 2025 Clipper Labs. All rights reserved.'
                 '</footer>',
                 head='<meta name="description" content="Clipper cuts long videos into ready Shorts with captions.">')
CLIP_PRICING = page("Pricing - Clipper",
                    "<h2>Free plan</h2><p>3 videos a month, watermark.</p><h2>Pro</h2><p>$12/month billed yearly or "
                    "$15 per month monthly.</p><p>Start a 7-day free trial.</p>" + "<p>lorem ipsum</p>" * 400)


def test_creators():
    site = Site({CLIP: (200, CLIP_HOME), CLIP + "pricing": (200, CLIP_PRICING), CLIP + "faq": (200, page("FAQ", "?"))})
    rec = E.new_record("creators", "clipper", at=AT)
    card = {"id": "clipper", "name": "Clipper", "url": CLIP, "pricing_type": "paid"}
    info = R.research_card(rec, card, "creators", fetcher(site), at=AT)
    valid(rec)
    quotes_ok(rec)
    ok(rec["status"] == "researched", "creators card with name, url, purpose, price model -> researched: %s"
       % rec["status"])
    ok(one(rec, "name")["status"] == "verified" and one(rec, "url")["value"] == CLIP, "name and address")
    ok("ready Shorts" in one(rec, "purpose")["value"], "purpose = the site's own description")
    pt = one(rec, "pricing.type")
    ok(pt["value"] == "freemium" and pt["status"] == "verified", "free plan + prices -> freemium %s" % pt)
    ok(one(rec, "pricing.free_plan")["value"] is True and "7-day" in one(rec, "pricing.trial")["value"], "plan, trial")
    pf = one(rec, "pricing.paid_from")
    ok(pf["value"] == "$12/month" and pf["status"] == "partially_verified" and "billing" in pf["notes"],
       "lowest price, with its terms, never stronger than partially verified: %s" % pf)
    ok(one(rec, "publisher")["value"] == "Clipper Labs", "publisher from the copyright line")
    ok(one(rec, "api")["status"] == "partially_verified", "API named on the site")
    ok(not claims(rec, "features") and not claims(rec, "audience"), "no features / audience guessed without AI")
    ok(info["mismatches"] == [{"field": "pricing.type", "card": "paid", "evidence": "freemium"}],
       "the card's price model is compared with the evidence: %s" % info["mismatches"])
    ok(len(json.dumps(rec)) < 20000, "snippets, not pages (%d bytes)" % len(json.dumps(rec)))
    ok(all(s["primary"] and s["type"].startswith("official") for s in rec["sources"]), "official sources")
    ok({s["type"] for s in rec["sources"]} >= {"official_website", "official_pricing", "official_faq"}, "page kinds")
    ok("https://twitter.com/clipper" not in site.asked, "other sites are not crawled")
    # without a pricing page the home page decides; a trial alone is not a free plan
    site2 = Site({CLIP: (200, page("Clipper", "<p>Clipper Pro: $9/month. 14-day free trial.</p>",
                                   head='<meta name="description" content="Clipper makes Shorts from long videos.">'))})
    rec2 = E.new_record("creators", "clipper", at=AT)
    R.research_card(rec2, card, "creators", fetcher(site2), at=AT)
    valid(rec2)
    ok(one(rec2, "pricing.type")["value"] == "paid" and not claims(rec2, "pricing.free_plan"),
       "prices + trial, no free plan -> paid, partially verified")
    ok(not claims(rec2, "pricing.paid_from"), "the lowest price is only read from a pricing page")
    print("OK creators: facts with quotes, price model, free plan, trial, lowest price with terms, card compared")


KID = "https://moonbeds.example.com/"
GP = "https://play.google.com/store/apps/details?id=com.example.moon"


def kid_home(extra=""):
    return page("Moonbeds - bedtime stories",
                '<p>Bedtime stories for children aged 3-6 years. Completely free, no ads. Works offline.</p>'
                '<p>100%% safe for kids. Teaches empathy and calms anxiety.</p>'
                '<a href="%s">Get it on Google Play</a>%s' % (GP, extra),
                head='<link rel="alternate" hreflang="uk" href="/uk/"><link rel="alternate" hreflang="en" href="/">')


def test_tales_conflict_and_child_rules():
    gp = page("Moonbeds - Apps on Google Play", "<p>Moonbeds</p><p>Contains ads · In-app purchases</p>"
                                                "<p>Rated for 3+</p>")
    site = Site({KID: (200, kid_home()), GP: (200, gp)})
    rec = E.new_record("tales", "moonbeds", at=AT)
    card = {"id": "moonbeds", "name": "Moonbeds", "name_en": "Moonbeds", "url": KID, "type": "app",
            "ages": ["3-5", "5-7"], "langs": ["en", "uk"], "platforms": ["android"], "pricing": "free",
            "ads": False, "offline": False}
    info = R.research_card(rec, card, "tales", fetcher(site), at=AT)
    valid(rec)
    quotes_ok(rec)
    ok(rec["status"] == "research_conflict", "website vs store disagree -> research_conflict: %s" % rec["status"])
    fields = {c["field"]: c for c in rec["conflicts"] if not c["resolved_at"]}
    ok(set(fields) == {"ads", "pricing.type"}, "conflicts on ads and price model: %s" % sorted(fields))
    ok(sorted(json.dumps(v["value"]) for v in fields["ads"]["values"]) == ["false", "true"]
       and all(v["source_ids"] for v in fields["ads"]["values"]), "both values kept, each with its source")
    ok(all(c["status"] == "contradicted" for c in claims(rec, "ads")) and len(claims(rec, "ads")) == 2,
       "no value picked: both ads claims contradicted")
    ok(one(rec, "ages")["value"] == "3-6" and one(rec, "age_rating")["value"] == "3+",
       "stated age and age rating kept apart")
    ok("not the age" in one(rec, "age_rating")["notes"], "an age rating is not a target age")
    ok(one(rec, "langs")["value"] == ["en", "uk"] and one(rec, "langs")["status"] == "partially_verified",
       "interface languages, never stronger than partially verified")
    ok(one(rec, "platforms")["value"] == ["android", "web"], "platforms from the store link + website")
    ok(one(rec, "offline")["value"] is True, "offline as the developer states it")
    ok(not claims(rec, "safety") and not claims(rec, "skills"), "no safety / learning-outcome claims, ever")
    ok(one(rec, "license")["status"] == "unknown" and "not permission" in one(rec, "license")["notes"],
       "no licence found -> unknown, nothing may be copied")
    ok("not copied" in info["reuse"]["texts_images_fragments"], "reuse note")
    ok({m["field"] for m in info["mismatches"]} >= {"offline"}, "card offline=false vs the site: %s"
       % info["mismatches"])
    ok(any(s["type"] == "official_google_play" for s in rec["sources"]), "store listing linked from the site")
    print("OK tales: conflicts keep both values, age vs age rating, no safety claims, licence unknown -> no copying")


def test_age_never_from_name():
    url = "https://babyshark.example.com/"
    home = page("Baby Shark 3+ Stories for Kids 5", "<p>Baby Shark 3+ Stories for Kids 5 - songs and stories.</p>"
                "<p>Baby Shark 3+ Stories for Kids 5 is free and ad-free.</p>")
    site = Site({url: (200, home)})
    rec = E.new_record("tales", "baby-shark", at=AT)
    card = {"id": "baby-shark", "name": "Baby Shark 3+ Stories for Kids 5", "url": url, "type": "website",
            "ages": ["0-3"], "langs": ["en"], "platforms": ["web"], "pricing": "free"}
    info = R.research_card(rec, card, "tales", fetcher(site), at=AT)
    valid(rec)
    ok(not claims(rec, "ages"), "no age from the name: %s" % claims(rec, "ages"))
    ok(rec["status"] == "research_incomplete" and "ages" in info["unconfirmed"],
       "age unconfirmed -> research_incomplete (not published once the gate is on)")
    print("OK age: never read from the product name; unconfirmed age -> research_incomplete")


def test_weak_hints_are_not_errors():
    """Pilot (stage 13): Epic's home page has no store link in its HTML (it has apps) and WonderPath's markup says
    lang="ru" (it has a language switcher). Such hints never make the card "wrong"."""
    url = "https://storyapp.example.com/"
    home = page("StoryApp", "<p>StoryApp - bedtime stories for children.</p>", lang="ru")
    site = Site({url: (200, home)})
    rec = E.new_record("tales", "storyapp", at=AT)
    card = {"id": "storyapp", "name": "StoryApp", "url": url, "type": "app", "ages": ["3-5"], "langs": ["en", "uk", "ru"],
            "platforms": ["web", "ios", "android"], "pricing": "free"}
    info = R.research_card(rec, card, "tales", fetcher(site), at=AT)
    valid(rec)
    ok(one(rec, "type")["value"] == "website" and one(rec, "type")["status"] == "partially_verified",
       "no store link seen -> website, only partially: %s" % claims(rec, "type"))
    ok(info["mismatches"] == [], "weak hints are not card errors: %s" % info["mismatches"])
    weak = R.mismatches(rec, card, "tales", include_weak=True)
    ok({m["field"] for m in weak} == {"langs", "type"} and all(m["weak"] for m in weak), "kept as hints: %s" % weak)
    from core.quality import factcheck as FC
    idx = {"supported": {}}
    for c in rec["claims"]:
        if c["status"] in E.SUPPORTED:
            idx["supported"].setdefault(c["field"], []).append(c)
    rows = {r["field"]: r for r in FC.card_field_checks(rec, card, "tales", idx)}
    ok(rows["type"]["status"] == rows["langs"]["status"] == "UNVERIFIED" and not rows["type"]["critical"],
       "the Fact Checker says 'not confirmed', not 'contradicted': %s" % rows)
    # a store page (verified) still shows a real error
    card2 = dict(card, type="website")
    rec2 = E.new_record("tales", "storyapp", at=AT)
    store = "https://apps.apple.com/us/app/storyapp/id123456789"
    site2 = Site({store: (200, page("StoryApp on the App Store", "<p>StoryApp. Bedtime stories.</p>"))})
    R.research_card(rec2, dict(card2, url=store), "tales", fetcher(site2), at=AT)
    ok(any(m["field"] == "type" and not m.get("weak") for m in R.mismatches(rec2, dict(card2, url=store), "tales")),
       "a verified store address still contradicts type=website: %s" % claims(rec2, "type"))
    print("OK weak hints (markup language, no store link in HTML) are 'not confirmed', never 'the card is wrong'")


def test_age_span_quotes_both_ranges():
    """Pilot (stage 13): two age ranges far apart on one page - the shown span carries both quotes."""
    url = "https://robo.example.com/"
    filler = " ".join(["Robotics, coding and game design in small groups with a mentor."] * 8)
    home = page("RoboSchool", "<p>Robotics school for kids aged 8 to 16 in Kyiv.</p><p>%s</p>"
                "<p>Online courses for children aged 6-16.</p>" % filler)
    site = Site({url: (200, home)})
    rec = E.new_record("classes", "roboschool", at=AT)
    card = {"id": "roboschool", "name": "RoboSchool", "url": url, "subject": "coding", "learning_lang": "english"}
    R.research_card(rec, card, "classes", fetcher(site), at=AT)
    valid(rec)
    quotes_ok(rec)
    c = one(rec, "ages")
    texts = [sn["text"] for s in rec["sources"] for sn in s["snippets"] for e in c["evidence"]
             if e == "%s#%s" % (s["id"], sn["id"])]
    ok(c["value"] == "6-16" and len(c["evidence"]) == 2 and any("8 to 16" in t for t in texts)
       and any("6-16" in t for t in texts), "the span 6-16 is quoted with both sentences: %s %s" % (c, texts))
    print("OK an age span is quoted with its lowest and highest range")


def test_classes():
    url = "https://kodeschool.example.com/"
    home = page("KodeSchool", "<p>Онлайн-школа програмування для дітей від 6 до 12 років. Уроки проходять "
                "українською мовою.</p><p>Безкоштовний пробний урок!</p><p>Scratch, Python та шахи.</p>",
                head='<meta name="description" content="Онлайн-школа програмування для дітей.">', lang="uk")
    site = Site({url: (200, home)})
    rec = E.new_record("classes", "kodeschool", at=AT)
    card = {"id": "kodeschool", "name": "KodeSchool", "url": url, "subject": "math", "learning_lang": "ukrainian"}
    info = R.research_card(rec, card, "classes", fetcher(site), at=AT)
    valid(rec)
    quotes_ok(rec)
    ok(rec["status"] == "researched", "classes: name, url, subject, lesson language -> researched %s" % rec["status"])
    ok(one(rec, "subject")["value"] == ["chess", "coding"], "subjects named on the page")
    ll = one(rec, "learning_lang")
    ok(ll["value"] == "ukrainian" and ll["status"] == "verified", "the school's own statement of the language")
    ok(one(rec, "ages")["value"] == "6-12" and one(rec, "trial_lesson")["value"] is True, "ages, trial lesson")
    ok(info["mismatches"] == [{"field": "subject", "card": "math", "evidence": ["chess", "coding"]}],
       "card subject not on the site: %s" % info["mismatches"])
    # only the interface language known -> partially verified, low confidence
    site2 = Site({url: (200, page("KodeSchool", "<p>KodeSchool: coding for kids.</p>", lang="uk"))})
    rec2 = E.new_record("classes", "kodeschool", at=AT)
    R.research_card(rec2, card, "classes", fetcher(site2), at=AT)
    ok(one(rec2, "learning_lang")["confidence"] == "low", "a guess from the interface language is marked low")
    print("OK classes: subjects, lesson language, ages, trial lesson; a guess from the interface stays weak")


def test_no_free_plan():
    """'No free plan' / 'немає безкоштовного тарифу' is the opposite of a free plan (found in stage 5)."""
    url = "https://paidcut.example.com/"
    for body, free in (("<p>Pro $20/month. Start a 14-day free trial. No free plan.</p>", False),
                       ("<p>Pricing - no credit card needed. Free plan: 3 videos. Pro $9/month.</p>", True),
                       ("<p>Free plan is no longer available. Pro $9/month.</p>", False),
                       ("<p>Немає безкоштовного тарифу. Pro $9/month.</p>", False),
                       # the pilot (stage 13) found this on a real pricing page: the "No" answers another question
                       ("<p>Pro $24/month. Do I need to enter a credit card to try PaidCut? No, PaidCut's Free plan "
                        "includes everything you need.</p>", True)):
        site = Site({url: (200, page("PaidCut", "<p>PaidCut edits podcasts.</p><a href='/pricing'>Pricing</a>")),
                     url + "pricing": (200, page("Pricing - PaidCut", body))})
        rec = E.new_record("creators", "paidcut", at=AT)
        R.research_card(rec, {"id": "paidcut", "name": "PaidCut", "url": url}, "creators", fetcher(site), at=AT)
        valid(rec)
        ok(one(rec, "pricing.free_plan")["value"] is free, "%s -> free_plan %s: %s" % (body, free,
                                                                                       claims(rec, "pricing.free_plan")))
        ok(one(rec, "pricing.type")["value"] == ("freemium" if free else "paid"), "price model for %s" % body)
    print("OK 'no free plan' is read as no free plan; a free plan after another 'no' sentence is still one")


def test_never_forced():
    # robots.txt closes the pricing page: it is never requested
    site = Site({CLIP: (200, CLIP_HOME), CLIP + "robots.txt": (200, "User-agent: *\nDisallow: /pricing\n",
                                                               CLIP + "robots.txt", "text/plain"),
                 CLIP + "pricing": (200, CLIP_PRICING)})
    rec = E.new_record("creators", "clipper", at=AT)
    info = R.research_card(rec, {"id": "clipper", "name": "Clipper", "url": CLIP}, "creators", fetcher(site), at=AT)
    valid(rec)
    ok(CLIP + "pricing" not in site.asked and any("robots" in b["why"] for b in info["blocked"]),
       "robots.txt respected: %s" % site.asked)
    for status, word in ((403, "access denied"), (401, "access denied"), (451, "legal")):
        site = Site({CLIP: (status, "")})
        rec = E.new_record("creators", "clipper", at=AT)
        info = R.research_card(rec, {"id": "clipper", "name": "Clipper", "url": CLIP}, "creators", fetcher(site),
                               at=AT)
        valid(rec)
        ok(rec["status"] == "research_incomplete" and word in info["blocked"][0]["why"], "HTTP %d not bypassed" % status)
        ok(rec["sources"] and rec["sources"][0]["available"] is False, "the refusal is recorded as a source")
        ok(site.asked.count(CLIP) == 1, "no retry after %d" % status)
    captcha = page("Just a moment...", '<div class="cf-turnstile"></div><a href="/pricing">p</a>')
    for body, status, word in ((captcha, 200, "CAPTCHA"), ("", 429, "slow down")):
        site = Site({CLIP: (status, body), CLIP + "pricing": (200, CLIP_PRICING)})
        f = fetcher(site)
        rec = E.new_record("creators", "clipper", at=AT)
        info = R.research_card(rec, {"id": "clipper", "name": "Clipper", "url": CLIP}, "creators", f, at=AT)
        valid(rec)
        ok(word in info["blocked"][0]["why"] and CLIP + "pricing" not in site.asked, "%s: site left alone" % word)
        n = len(site.asked)
        ok(f.get(CLIP + "faq", "faq").blocked and len(site.asked) == n, "%s: no more requests to that site" % word)
    site = Site({CLIP: (200, page("Sign in", "<form>password</form>"), CLIP + "users/sign_in?next=/")})
    rec = E.new_record("creators", "clipper", at=AT)
    info = R.research_card(rec, {"id": "clipper", "name": "Clipper", "url": CLIP}, "creators", fetcher(site), at=AT)
    ok("login" in info["blocked"][0]["why"] and not claims(rec, "name"), "a login wall is not read")
    for bad in ("https://skazki.example.ru/", "https://shop.example.by/x"):
        site = Site({})
        rec = E.new_record("tales", "x", at=AT)
        info = R.research_card(rec, {"id": "x", "name": "X", "url": bad}, "tales", fetcher(site), at=AT)
        valid(rec)
        ok(site.asked == [] and not rec["sources"], ".ru / .by are never opened")
    site = Site({CLIP: (200, page("Clipper", "<p>Clipper</p>"), "https://clipper.example.ru/")})
    rec = E.new_record("creators", "clipper", at=AT)
    info = R.research_card(rec, {"id": "clipper", "name": "Clipper", "url": CLIP}, "creators", fetcher(site), at=AT)
    valid(rec)
    ok("never used" in info["blocked"][0]["why"], "a redirect to .ru is not read")
    site = Site({CLIP: (OSError("timed out"), "")})
    rec = E.new_record("creators", "clipper", at=AT)
    info = R.research_card(rec, {"id": "clipper", "name": "Clipper", "url": CLIP}, "creators", fetcher(site), at=AT)
    valid(rec)
    ok(rec["status"] == "research_incomplete", "no answer -> incomplete")
    # pause between requests to one site
    site = Site({CLIP: (200, CLIP_HOME), CLIP + "pricing": (200, CLIP_PRICING), CLIP + "faq": (200, page("F", "f"))})
    clock = Clock()
    f = fetcher(site, delay=2.0, clock=clock)
    R.research_card(E.new_record("creators", "clipper", at=AT), {"id": "clipper", "name": "Clipper", "url": CLIP},
                    "creators", f, at=AT)
    ok(len(clock.slept) == len(site.asked) - 1 and all(abs(s - 2.0) < 1e-9 for s in clock.slept),
       "2 s between requests to one site: %s for %d requests" % (clock.slept, len(site.asked)))
    print("OK limits: robots.txt, 401/403/451, 429, CAPTCHA, login, .ru/.by, no answer - never forced; pauses kept")


def test_recheck_history():
    site = Site({CLIP: (200, CLIP_HOME), CLIP + "pricing": (200, CLIP_PRICING)})
    card = {"id": "clipper", "name": "Clipper", "url": CLIP}
    rec = E.new_record("creators", "clipper", at=AT)
    R.research_card(rec, card, "creators", fetcher(site), at=AT)
    old = one(rec, "pricing.type")["claim_id"]
    # the free plan disappears from the pricing page
    site.pages[CLIP + "pricing"] = (200, page("Pricing", "<p>Pro $19/month. 7-day free trial.</p>"))
    R.research_card(rec, card, "creators", fetcher(site), at=AT2)
    valid(rec)
    ok(next(c for c in rec["claims"] if c["claim_id"] == old)["status"] == "outdated", "old price model outdated")
    ok(one(rec, "pricing.type", "partially_verified")["value"] == "paid", "new price model recorded")
    ok(one(rec, "pricing.free_plan")["status"] == "outdated", "free plan not found again -> outdated, not deleted")
    ev = [h["event"] for h in rec["history"]]
    ok("source_updated" in ev and "claim_changed" in ev, "history keeps the change: %s" % sorted(set(ev)))
    # a conflict closes by itself when the sources agree again; the orphaned value becomes outdated
    gp = page("Moonbeds - Apps on Google Play", "<p>Contains ads</p>")
    site = Site({KID: (200, kid_home()), GP: (200, gp)})
    kcard = {"id": "moonbeds", "name": "Moonbeds", "url": KID}
    rec = E.new_record("tales", "moonbeds", at=AT)
    R.research_card(rec, kcard, "tales", fetcher(site), at=AT)
    ok(any(c["field"] == "ads" and not c["resolved_at"] for c in rec["conflicts"]), "ads conflict opened")
    site.pages[GP] = (200, page("Moonbeds - Apps on Google Play", "<p>No ads in this app</p>"))
    R.research_card(rec, kcard, "tales", fetcher(site), at=AT2)
    valid(rec)
    c = next(c for c in rec["conflicts"] if c["field"] == "ads")
    ok(c["resolved_at"] and "now says false" in c["resolution"], "conflict resolved with the reason: %s" % c)
    ok(one(rec, "ads", "verified")["value"] is False and one(rec, "ads", "outdated")["value"] is True,
       "the agreed value verified, the old one outdated")
    # a second identical run changes nothing but the check time
    n = len(rec["history"])
    R.research_card(rec, kcard, "tales", fetcher(site), at=AT2)
    ok(len(rec["history"]) == n, "a repeated run adds no history noise (%d -> %d)" % (n, len(rec["history"])))
    print("OK re-check: changes go to history, old claims outdated (never deleted), agreeing sources close a conflict")


def test_licence_found():
    url = "https://openstories.example.org/"
    home = page("Open Stories", '<p>Open Stories for ages 4-8.</p><a href="https://creativecommons.org/licenses/'
                'by-nc/4.0/">CC BY-NC 4.0</a>')
    rec = E.new_record("tales", "open-stories", at=AT)
    info = R.research_card(rec, {"id": "open-stories", "name": "Open Stories", "url": url}, "tales",
                           fetcher(Site({url: (200, home)})), at=AT)
    valid(rec)
    ok(one(rec, "license")["value"] == "CC BY-NC 4.0" and "check its terms" in info["reuse"]["texts_images_fragments"],
       "licence from the site's own link: %s" % claims(rec, "license"))
    print("OK licence: a licence link is recorded; reuse still needs its terms")


def mini_repo():
    root = tempfile.mkdtemp()
    os.makedirs(os.path.join(root, "kids-directory"))
    os.makedirs(os.path.join(root, "core"))
    json.dump({"tools": [{"id": "clipper", "name": "Clipper", "url": CLIP, "pricing_type": "freemium"}]},
              open(os.path.join(root, "tools.json"), "w"))
    json.dump({"tales": [{"id": "moonbeds", "name": "Moonbeds", "url": KID}]},
              open(os.path.join(root, "kids-directory", "tales.json"), "w"))
    json.dump({"classes": []}, open(os.path.join(root, "kids-directory", "classes.json"), "w"))
    json.dump({"enabled": True, "research": {"delay_seconds": 0}}, open(os.path.join(root, "core", "quality.json"), "w"))
    return root


def test_run_and_cli():
    root = mini_repo()
    try:
        before = open(os.path.join(root, "tools.json")).read()
        site = Site({CLIP: (200, CLIP_HOME), CLIP + "pricing": (200, CLIP_PRICING)})
        cfg = R.load_config(root)["research"]
        s = R.run("creators", ["clipper", "ghost"], root, fetcher(site), cfg, TODAY)
        ok(s["statuses"] == {"researched": 1} and s["skipped"][0]["id"] == "ghost", "summary %s" % s)
        ok(open(os.path.join(root, "tools.json")).read() == before, "the card file is never changed")
        errors, _, n = E.validate_store(root, TODAY)
        ok(n == 1 and not errors, "the store validates: %s" % errors)
        rec = E.get_record("creators", "clipper", root)
        ok(rec["publication"] == "published" and rec["quality"]["research"]["engine"] == R.ENGINE, "record meta")
        # per-run limit and time budget
        cfg2 = dict(cfg, max_items_per_run=0)
        s = R.run("creators", ["clipper"], root, fetcher(site), cfg2, TODAY)
        ok(s["items"] == [] and "limit" in s["skipped"][0]["why"], "per-run limit")
        clock = Clock()
        s = R.run("creators", ["clipper"], root, fetcher(site, deadline=clock.t - 1, clock=clock), cfg, TODAY)
        ok(s["items"] == [] and "time budget" in s["skipped"][0]["why"], "time budget")
        # CLI, offline (as the daily-update tests use it)
        out = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "research.py"), "run",
                              "--catalog", "tales", "--missing", "--root", root, "--offline"],
                             capture_output=True, text=True)
        ok(out.returncode == 0 and "RESEARCH_SUMMARY" in out.stdout, "CLI runs: %s" % (out.stdout + out.stderr)[-800:])
        summary = json.loads(out.stdout.split("RESEARCH_SUMMARY ", 1)[1])
        ok(summary["statuses"] == {"research_incomplete": 1}, "offline -> incomplete: %s" % summary)
        ok(E.get_record("tales", "moonbeds", root)["status"] == "research_incomplete", "record written")
        # kill switch
        json.dump({"enabled": False}, open(os.path.join(root, "core", "quality.json"), "w"))
        shutil.rmtree(os.path.join(root, "quality"))
        out = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "research.py"), "run",
                              "--catalog", "tales", "--missing", "--root", root, "--offline"],
                             capture_output=True, text=True)
        ok(out.returncode == 0 and '"disabled": true' in out.stdout and not os.path.exists(os.path.join(root, "quality")),
           "enabled=false: nothing is read or written")
    finally:
        shutil.rmtree(root)
    print("OK run: records written and valid, card files untouched, limits, offline CLI, kill switch")


def test_never_crashes():
    rnd = random.Random(7)
    bits = ["<a href='/pricing'>", "<a href=\"https://play.google.com/store/apps/details?id=x.y\">", "</a>",
            "$", "0", "12", "/month", "free plan", "ages", "3-", "10", " years", "©", "2024", "Contains ads",
            "<html lang='zz-Q'>", "&#xFFFFFFF;", "&amp;", "<meta name=description content='", "'>", "\x00", "ї",
            "від 3 до 7 років", "creativecommons.org/licenses/", "<title>", "</title>", "Rated for 99+", "\ud7ff"]
    for i in range(300):
        body = "".join(rnd.choice(bits) for _ in range(rnd.randint(0, 60)))
        site = Site({CLIP: (rnd.choice([200, 200, 301, 403, 429, 500]), body), CLIP + "pricing": (200, body),
                     "https://play.google.com/store/apps/details?id=x.y": (200, body)})
        cat = rnd.choice(["creators", "tales", "classes"])
        rec = E.new_record(cat, "fuzz", at=AT)
        card = {"id": "fuzz", "name": rnd.choice(["Fuzz", "", "3+", "a"]), "url": CLIP, "ages": ["3-5"],
                "langs": ["en"], "pricing": "free", "pricing_type": "free", "subject": "math"}
        R.research_card(rec, card, cat, fetcher(site), at=AT)
        R.research_card(rec, card, cat, fetcher(site), at=AT2)
        errors, _ = E.validate_record(rec, today=TODAY)
        ok(not errors, "junk page %d (%s) -> a valid record: %s" % (i, cat, errors[:3]))
    print("OK fuzz: 300 junk pages, every record valid")


if __name__ == "__main__":
    test_creators()
    test_tales_conflict_and_child_rules()
    test_age_never_from_name()
    test_weak_hints_are_not_errors()
    test_age_span_quotes_both_ranges()
    test_classes()
    test_no_free_plan()
    test_never_forced()
    test_recheck_history()
    test_licence_found()
    test_run_and_cli()
    test_never_crashes()
    print("ALL OK")
