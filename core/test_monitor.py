#!/usr/bin/env python3
"""Offline tests of Quality Monitoring (core/quality/monitor.py, stage 9 of docs/human-enrichment, spec 10):

    python3 core/test_monitor.py

What is due (spec 10.3: pricing more often than basics, stable facts on demand); a deep check through the Research
Engine records what changed (spec 10.2) and only the facts not found again need a new text; a dead site escalates
RECHECK -> person -> unpublish RECOMMENDED and never takes a page down (spec 10.6); TaleNook age / ads changes go to
a person; a redirect to .ru / .by; light checks of older cards without a record; page quality (spec 10.4); the
report numbers and the trend (spec 10.7); CLI, kill switch; cards never change; junk never crashes.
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
from core.quality import evidence as E  # noqa: E402
from core.quality import monitor as M  # noqa: E402
from core.quality import research as RS  # noqa: E402
from core import test_research as TR  # noqa: E402

T0 = "2026-12-16"
CFG = copy.deepcopy(M.DEFAULTS)
RCFG = dict(RS.DEFAULTS, delay_seconds=0)
CLI = [sys.executable, os.path.join(REPO, "core", "quality", "monitor.py")]


def ok(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


def plus(days):
    import datetime
    return (datetime.date.fromisoformat(T0) + datetime.timedelta(days=days)).isoformat()


def site():
    return TR.Site({TR.CLIP: (200, TR.CLIP_HOME), TR.CLIP + "pricing": (200, TR.CLIP_PRICING),
                    TR.CLIP + "faq": (200, TR.page("FAQ", "?"))})


def researched(root, s):
    out = RS.run("creators", ["clipper"], root, TR.fetcher(s), RCFG, T0)
    ok(out["items"], "fixture researched: %s" % out)
    return E.get_record("creators", "clipper", root)


def mon(root, s, day, cfg=None):
    return M.run("creators", root, TR.fetcher(s), cfg or CFG, RCFG, day)


def rec_of(root, cat="creators", iid="clipper"):
    return E.get_record(cat, iid, root)


def valid(rec, today):
    errors, _ = E.validate_record(rec, today=today)
    ok(not errors, "record valid: %s" % errors)


# ---------------------------------------------------------------- tests
def test_due():
    rec = E.new_record("creators", "x", at=T0 + "T09:00:00Z")
    rec["claims"] = [{"claim_id": "c1", "field": "pricing.type", "value": "freemium", "status": "verified",
                      "checked_at": T0 + "T09:00:00Z"},
                     {"claim_id": "c2", "field": "api", "value": True, "status": "verified",
                      "checked_at": T0 + "T09:00:00Z"},
                     {"claim_id": "c3", "field": "license", "value": "CC", "status": "verified",
                      "checked_at": "2020-01-01T00:00:00Z"},
                     {"claim_id": "c4", "field": "purpose", "value": "x", "status": "verified",
                      "checked_at": T0 + "T09:00:00Z"}]
    ok(M.due(rec, plus(1), CFG) == (0, []), "nothing due the next day")
    ok(M.due(rec, plus(7), CFG) == (3, ["pricing"]), "pricing every 7 days: %s" % (M.due(rec, plus(7), CFG),))
    ok(M.due(rec, plus(30), CFG) == (3, ["features", "pricing"]), "features every 30 days")
    ok("basics" in M.due(rec, plus(90), CFG)[1], "basics every 90 days")
    ok("stable" not in M.due(rec, plus(4000), CFG)[1], "a licence is never due by time (only when its page changes)")
    rec["quality"] = {"monitoring": {"action": "RECHECK_REQUIRED", "checked_at": T0 + "T12:00:00Z"}}
    ok("recheck" in M.due(rec, plus(1), CFG)[1], "a site that did not answer is asked again next time")
    for bad, why in (({"action": "DELETE"}, "action must be one of"), ({"unpublished": True}, "never takes a page down"),
                     ({"action": "UPDATE_REQUIRED", "changes": []}, "without the change"),
                     ({"failures": -1}, "failures")):
        r = copy.deepcopy(rec)
        r["quality"] = {"monitoring": dict({"action": "NO_ACTION", "checked_at": T0 + "T12:00:00Z", "changes": [],
                                            "failures": 0}, **bad)}
        errors, _ = E.validate_record(r, today=T0)
        ok(any(why in e for e in errors), "validator refuses %s: %s" % (bad, errors))
    print("OK due: pricing 7 / features 30 / basics 90 days, stable on demand, failed checks again (spec 10.3)")


def test_deep_changes():
    root = TR.mini_repo()
    try:
        s = site()
        researched(root, s)
        cards_before = open(os.path.join(root, "tools.json"), encoding="utf-8").read()
        out = mon(root, s, plus(1))
        ok(out["deep"] == [], "nothing due the next day: %s" % out["deep"])
        out = mon(root, s, plus(8))
        ok(len(out["deep"]) == 1 and out["deep"][0]["action"] == "NO_ACTION" and "pricing" in out["deep"][0]["due"],
           "unchanged site: no action: %s" % out["deep"])
        r = rec_of(root)
        valid(r, plus(8))
        ok(r["quality"]["monitoring"]["action"] == "NO_ACTION" and r["quality"]["monitoring"]["next_due"]["pricing"]
           == plus(15), "result stored with the next due dates: %s" % r["quality"]["monitoring"])
        # the free plan disappears: the page changed, its facts are not found again -> a new text is needed
        s.pages[TR.CLIP + "pricing"] = (200, TR.page("Pricing", "<p>Pro $19/month. 7-day free trial.</p>"))
        out = mon(root, s, plus(16))
        it = out["deep"][0]
        ok(it["action"] == "UPDATE_REQUIRED" and {"page_changed", "claim_outdated", "facts_changed"} <= set(it["kinds"]),
           "changed pricing page -> update required: %s" % it)
        r = rec_of(root)
        valid(r, plus(16))
        ok(any(h["event"] == "monitoring_check" for h in r["history"]) and
           any(h["event"] == "source_updated" for h in r["history"]), "the history keeps the change (spec 10.2)")
        ok(r["publication"] == "published" and open(os.path.join(root, "tools.json"), encoding="utf-8").read() ==
           cards_before, "cards and publication never change")
        ok(out["update_required"] == 1 and out["checked"] >= 1, "report numbers: %s" % out)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK deep check: unchanged -> no action; a changed page -> only the lost facts, update required; history")


def test_site_down_escalation():
    root = TR.mini_repo()
    try:
        s = site()
        researched(root, s)
        s.pages[TR.CLIP] = (OSError("connection refused"), "")
        acts = []
        for n in (8, 9, 10):
            out = mon(root, s, plus(n))
            acts.append(out["deep"][0]["action"] if out["deep"] else None)
            valid(rec_of(root), plus(n))
        ok(acts == ["RECHECK_REQUIRED", "HUMAN_REVIEW_REQUIRED", "UNPUBLISH_RECOMMENDED"],
           "dead site: recheck -> person -> unpublish recommended: %s" % acts)
        r = rec_of(root)
        ok(r["publication"] == "published" and r["quality"]["monitoring"]["failures"] == 3,
           "never taken down automatically (spec 10.6)")
        lines = M.report_lines(out)
        ok("рекомендовано снять" in lines[0] and "страницы не снимаются" in lines[0], "report: %s" % lines)
        s.pages[TR.CLIP] = (200, TR.CLIP_HOME)
        out = mon(root, s, plus(11))
        ok(out["deep"] and rec_of(root)["quality"]["monitoring"]["failures"] == 0 and
           "site_back" in out["deep"][0]["kinds"], "back online: failures reset: %s" % out["deep"])
        # a redirect to .ru is a recommendation to take the card down at once
        s.pages[TR.CLIP] = (200, TR.CLIP_HOME, "https://clipper.ru/")
        r = rec_of(root)
        r["quality"]["monitoring"]["action"] = "RECHECK_REQUIRED"
        E.save_record(r, root, today=plus(11))
        out = mon(root, s, plus(12))
        ok(out["deep"] and out["deep"][0]["action"] == "UNPUBLISH_RECOMMENDED", "redirect to .ru: %s" % out["deep"])
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK dead site: escalation by failures in a row, never unpublished, back online; .ru redirect")


def test_tales_child_change():
    root = TR.mini_repo()
    try:
        gp = TR.page("Moonbeds - Apps on Google Play", "<p>No ads in this app</p>")
        s = TR.Site({TR.KID: (200, TR.kid_home()), TR.GP: (200, gp)})
        RS.run("tales", ["moonbeds"], root, TR.fetcher(s), RCFG, T0)
        s.pages[TR.GP] = (200, TR.page("Moonbeds - Apps on Google Play", "<p>Contains ads</p>"))
        r = rec_of(root, "tales", "moonbeds")
        for c in r["claims"]:
            c["checked_at"] = "2026-01-01T00:00:00Z"
        E.save_record(r, root, today=T0)
        out = M.run("tales", root, TR.fetcher(s), CFG, RCFG, plus(31))
        it = out["deep"][0]
        ok(it["action"] == "HUMAN_REVIEW_REQUIRED" and ("child_fact_changed" in it["kinds"] or
                                                        "new_conflict" in it["kinds"]),
           "TaleNook: ads changed -> a person: %s" % it)
        valid(rec_of(root, "tales", "moonbeds"), plus(31))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK TaleNook: a change of ads / ages goes to a person")


def test_light_checks():
    root = TR.mini_repo()
    try:
        tools = json.load(open(os.path.join(root, "tools.json"), encoding="utf-8"))
        tools["tools"] += [{"id": "nopro", "name": "NoPro", "url": "https://nopro.example.com/"},
                           {"id": "moved", "name": "Moved", "url": "https://moved.example.com/"},
                           {"id": "guarded", "name": "Guarded", "url": "https://guarded.example.com/"}]
        json.dump(tools, open(os.path.join(root, "tools.json"), "w", encoding="utf-8"))
        s = TR.Site({"https://nopro.example.com/": (200, TR.page("NoPro", "<p>Video tool</p>")),
                     "https://moved.example.com/": (200, TR.page("Moved", "<p>x</p>"), "https://newname.example.org/"),
                     "https://guarded.example.com/": (403, "denied"), TR.CLIP: (200, TR.CLIP_HOME, TR.CLIP + "en/")})
        ok(not M.moved("https://x.com/", "https://app.x.com/en") and M.moved("https://x.co.uk/", "https://y.co.uk/")
           and not M.moved("https://www.x.co.uk/", "https://x.co.uk/"), "same site vs moved")
        out = mon(root, s, T0)
        got = {x["id"]: x["action"] for x in out["light"]}
        ok(got == {"clipper": "NO_ACTION", "nopro": "NO_ACTION", "moved": "UPDATE_REQUIRED",
                   "guarded": "RECHECK_REQUIRED"}, "light checks: %s" % got)
        st = M.load_state("creators", root)
        ok(st["light"]["guarded"]["failures"] == 0, "403 is not a dead site (not bypassed, not counted)")
        ok(not os.path.isdir(os.path.join(root, E.STORE, "creators")), "no records are created for older cards")
        out = mon(root, s, plus(1))
        ok({x["id"] for x in out["light"]} == {"moved", "guarded"}, "only the problem ones again the next day: %s"
           % out["light"])
        out = mon(root, s, plus(31))
        ok(len(out["light"]) == 4, "everything again after 30 days")
        out = mon(root, s, plus(31), dict(CFG, max_light_per_run=1))
        ok(len(out["light"]) <= 1, "per-run limit")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK light checks: address only, moved site, 403 not counted, no records created, interval, limit")


def test_pages_report_trend():
    root = TR.mini_repo()
    try:
        tools = json.load(open(os.path.join(root, "tools.json"), encoding="utf-8"))
        desc = "Turns long recorded videos into short vertical clips with captions for every social network"
        tools["tools"] = [dict(tools["tools"][0], desc_en=desc, desc_ru="Текст", desc_uk="Текст"),
                          {"id": "twin", "name": "Twin", "url": "https://twin.example.com/", "desc_en": desc}]
        json.dump(tools, open(os.path.join(root, "tools.json"), "w", encoding="utf-8"))
        pq = M.page_quality("creators", root, tools["tools"], CFG)
        ok(pq["duplicates"] and pq["duplicates"][0][:2] == ["clipper", "twin"], "near-duplicate descriptions")
        ok(pq["language_gaps"] == {"twin": ["ru", "uk"]}, "missing language versions: %s" % pq["language_gaps"])
        s = TR.Site({TR.CLIP: (200, TR.CLIP_HOME), "https://twin.example.com/": (200, TR.page("Twin", "x"))})
        out1 = mon(root, s, T0)
        ok(out1["duplicates"] == 1 and out1["language_gaps"] == 1, "numbers in the summary")
        out2 = mon(root, s, plus(1))
        ok(out2["new_page_issues"] == 0 and out2["trend"]["before"] and out2["trend"]["before"]["date"] == T0,
           "known page problems are not new; the trend keeps yesterday: %s" % out2["trend"])
        lines = M.report_lines(out2)
        ok(lines[0].startswith("🩺 Мониторинг качества") and any("похожих описаний" in x for x in lines),
           "report lines: %s" % lines)
        ok(M.report_lines({"disabled": True}) == [], "switched off -> no lines")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK pages: duplicates, language gaps, new vs known problems; report and trend (spec 10.4, 10.7)")


def test_cli_and_switch():
    root = TR.mini_repo()
    try:
        rep = os.path.join(root, "lines.txt")
        out = subprocess.run(CLI + ["run", "--catalog", "creators", "--offline", "--root", root, "--today", T0,
                                    "--report", rep], capture_output=True, text=True)
        ok(out.returncode == 0 and "MONITOR_SUMMARY" in out.stdout, "CLI: %s %s" % (out.stdout[-300:],
                                                                               out.stderr[-600:]))
        ok("Мониторинг качества" in open(rep, encoding="utf-8").read(), "report file written")
        out = subprocess.run(CLI + ["show", "creators", "clipper", "--root", root], capture_output=True, text=True)
        ok("address only" in out.stdout, "show: %s" % out.stdout)
        with open(os.path.join(root, "core", "quality.json"), "w", encoding="utf-8") as f:
            json.dump({"enabled": True, "monitoring": {"enabled": False}}, f)
        out = subprocess.run(CLI + ["run", "--catalog", "creators", "--offline", "--root", root], capture_output=True,
                             text=True)
        ok('"disabled": true' in out.stdout, "section switch")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK CLI: run (offline), report file, show, switch")


def test_never_crashes():
    rnd = random.Random(9)
    root = TR.mini_repo()
    try:
        base = researched(root, site())
        junk = [None, 1, "x", [], {}, [None, 1], [{"field": None, "checked_at": "bad"}], {"monitoring": None}]
        for _ in range(150):
            rec = copy.deepcopy(base)
            for k in rnd.sample(["claims", "sources", "conflicts", "quality", "checked_at"], 2):
                rec[k] = rnd.choice(junk)
            M.due(rec, plus(10), CFG)
            try:
                M.snapshot(rec)
            except (TypeError, AttributeError, ValueError):
                pass  # a damaged record is skipped by run() (and reported by the validator)
        path = os.path.join(root, E.STORE, "creators", "clipper.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write('{"item_id": "clipper", "claims": [null], "quality": 5}')
        out = mon(root, site(), plus(10))
        ok(isinstance(out, dict), "a damaged record never stops the run")
        with open(M.state_path("creators", root), "w", encoding="utf-8") as f:
            f.write("{broken")
        ok(isinstance(mon(root, site(), plus(11)), dict), "a broken state file is started again")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK never crashes: 150 damaged records, a damaged record in the store, a broken state file")


if __name__ == "__main__":
    test_due()
    test_deep_changes()
    test_site_down_escalation()
    test_tales_child_change()
    test_light_checks()
    test_pages_report_trend()
    test_cli_and_switch()
    test_never_crashes()
    print("ALL OK")
