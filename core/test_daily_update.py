#!/usr/bin/env python3
"""Tests for core/daily_update.py (daily rotation + publishing checks) - offline, in a temporary git clone.

    python3 core/test_daily_update.py
"""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import daily_update as D  # noqa: E402

os.environ["QUALITY_RESEARCH_OFFLINE"] = "1"  # the Research Engine runs, but never touches the network here

REPO = D.REPO


def ok(cond, msg):
    if not cond:
        raise SystemExit("FAIL: " + msg)


def clone():
    root = tempfile.mkdtemp()
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", REPO, root], check=True)
    # the tests check the working tree as it is now (uncommitted edits included), not only the last commit
    for f in subprocess.run(["git", "ls-files", "-m", "-o", "--exclude-standard"], cwd=REPO, capture_output=True,
                            text=True).stdout.split():
        if os.path.isfile(os.path.join(REPO, f)):
            os.makedirs(os.path.dirname(os.path.join(root, f)) or root, exist_ok=True)
            shutil.copy2(os.path.join(REPO, f), os.path.join(root, f))
    for cmd in (["git", "add", "-A"], ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "wip",
                                       "--allow-empty"]):
        subprocess.run(cmd, cwd=root, check=True)
    return root


def test_rotation():
    days = [(datetime.date(2026, 12, 13) + datetime.timedelta(d)).isoformat() for d in range(9)]
    picked = [D.pick(d) for d in days]
    ok(all(picked[i] != picked[i + 1] for i in range(8)), "a different catalog every day: %s" % picked)
    ok(all(picked.count(c) == 3 for c in D.ROTATION), "each catalog every third day: %s" % picked)
    ok("wedwonders" not in D.CATALOGS and set(D.ROTATION) == {"creators", "tales", "classes"}, "WedWonders is not in")
    ok(D.pick(days[0], "classes") == "classes" and D.pick(days[0], "auto") == picked[0], "manual choice")
    try:
        D.pick(days[0], "wedwonders")
        ok(False, "unknown catalog must stop")
    except SystemExit as e:
        ok("unknown catalog" in str(e), "message")
    for c in D.CATALOGS.values():
        ok(5 <= c["count"] <= 8, "5-8 new entries a day")
    print("OK rotation: creators -> tales -> classes, one per day, WedWonders never, 5-8 entries")


def test_report():
    added = [{"id": "kod-kids", "name": "Kod Kids", "url": "https://kodkids.example.com/"}]
    t = D.report("classes", added, [], [], False, "2026-12-13")
    ok("https://talenook.vercel.app/classes/kod-kids/" in t and "убрать" in t and "Kod Kids" in t, "report lists pages")
    t = D.report("classes", added, ["validate_tales.py failed: <x>"], [], False, "2026-12-13")
    ok("ничего не опубликовано" in t and "&lt;x&gt;" in t, "failed checks are reported, HTML escaped")
    t = D.report("tales", [], [], ["Gemini paused"], False, "2026-12-13")
    ok("Новых проверенных карточек сегодня нет" in t and "Gemini paused" in t, "empty day")
    s = {"items": [{"id": "kod-kids", "name": "Kod Kids", "status": "research_incomplete", "unconfirmed": ["ages"],
                    "mismatches": [{"field": "pricing.type", "card": "free", "evidence": "freemium"}]},
                   {"id": "b", "name": "B<b>", "status": "research_conflict", "unconfirmed": [], "mismatches": []},
                   {"id": "c", "name": "C", "status": "researched", "unconfirmed": [], "mismatches": []}],
         "skipped": [], "statuses": {"research_incomplete": 1, "research_conflict": 1, "researched": 1}}
    lines = D.research_lines(s)
    ok("подтверждено 1 из 3" in lines[0] and "режим наблюдения" in lines[0] and "противоречат — 1" in lines[0],
       "research summary line: %s" % lines)
    ok(any("Kod Kids" in l and "цена: в карточке «free», в источниках «freemium»" in l and "возраст" in l
           for l in lines), "card vs sources, unconfirmed fields: %s" % lines)
    ok(not any(l.strip("– ").startswith("C:") for l in lines), "a researched card without differences: no line")
    t = D.report("classes", added, [], [], False, "2026-12-13", lines)
    ok("🔎 Источники" in t and "B&lt;b&gt;" in t, "research lines go into the report, HTML escaped")
    t = D.report("classes", added, ["x failed"], [], False, "2026-12-13", lines)
    ok("🔎" not in t, "nothing published -> no research lines")
    ok(D.research_lines({"disabled": True}) == [], "switched off -> no lines")
    e = {"items": [{"id": "a", "name": "A", "status": "enriched", "problems": []},
                   {"id": "b", "name": "B", "status": "enrichment_review",
                    "problems": ["features.1 (en): the number 50 is not in the cited facts",
                                 "ru summary: the numbers differ from the English text (1 vs 2)"]}],
         "skipped": [{"id": "c", "why": "Gemini unavailable: every text cell is paused"},
                     {"id": "d", "why": "status research_incomplete - only researched cards get a text"}],
         "statuses": {"enriched": 1, "enrichment_review": 1}}
    el = D.enrich_lines(e)
    ok("готово 1" in el[0] and "проверку человеком — 1" in el[0] and "ждут следующего запуска — 1 (Gemini на паузе)"
       in el[0] and "не выводятся" in el[0], "enrichment summary line: %s" % el)
    ok(any("B:" in l and "число не из фактов" in l and "перевод меняет числа" in l for l in el), "review reasons: %s" % el)
    ok(D.enrich_lines({"items": [], "skipped": [{"id": "d", "why": "status research_incomplete"}]}) == [],
       "nothing to write -> no line")
    f = {"items": [{"id": "a", "name": "A", "status": "fact_check_passed", "kinds": [], "human": []},
                   {"id": "b", "name": "B", "status": "fact_check_failed", "kinds": ["number", "wrong_free"],
                    "human": []},
                   {"id": "c", "name": "C", "status": "fact_check_human_review", "kinds": [], "human": ["age"]}],
         "skipped": [{"id": "d", "why": "over the per-run limit (next run)"}],
         "statuses": {"fact_check_passed": 1, "fact_check_failed": 1, "fact_check_human_review": 1}}
    fl = D.factcheck_lines(f)
    ok("проверено 3" in fl[0] and "без замечаний 1" in fl[0] and "не прошли — 1" in fl[0] and "решает человек — 1"
       in fl[0] and "ждут следующего запуска — 1" in fl[0], "fact check summary line: %s" % fl)
    ok(any("B:" in l and "число не из источника" in l and "бесплатный тариф" in l for l in fl) and
       any("C:" in l and "возраст" in l for l in fl), "reasons in Russian: %s" % fl)
    ok(D.factcheck_lines({"disabled": True}) == [], "switched off -> no line")
    sl = D.seo_lines({"items": [{"id": "a", "name": "A", "status": "seo_passed", "kinds": []},
                                {"id": "b", "name": "B", "status": "seo_failed", "kinds": ["near_duplicate", "noindex"]},
                                {"id": "c", "name": "C", "status": "seo_warning", "kinds": []}],
                      "statuses": {"seo_passed": 1, "seo_failed": 1, "seo_warning": 1}})
    ok("проверено 3" in sl[0] and "без замечаний 1" in sl[0] and "не прошли — 1" in sl[0] and "с замечаниями — 1"
       in sl[0], "seo summary line: %s" % sl)
    ok(len(sl) == 2 and "почти копия" in sl[1] and "закрыта от поиска" in sl[1], "seo reasons in Russian: %s" % sl)
    ok(D.seo_lines({"disabled": True}) == [] and D.seo_lines({"items": []}) == [], "nothing reviewed -> no line")
    ql = D.quality_lines({"items": [{"id": "a", "name": "A", "decision": "APPROVE", "may_publish": True, "kinds": []},
                                    {"id": "b", "name": "B", "decision": "REJECT", "may_publish": False,
                                     "kinds": ["duplicate"]},
                                    {"id": "c", "name": "C", "decision": "INSUFFICIENT_DATA", "may_publish": False,
                                     "kinds": ["no_text"]}],
                          "decisions": {"APPROVE": 1, "REJECT": 1, "INSUFFICIENT_DATA": 1}, "enforced": False})
    ok("одобрено — 1" in ql[0] and "отклонено — 1" in ql[0] and "мало данных — 1" in ql[0] and "наблюдение" in ql[0]
       and "не были бы опубликованы: 2" in ql[0], "quality line: %s" % ql)
    ok("обработано 3, успешно 1, с проблемами 2, ждут человека 0" in ql[0], "the summary counts (spec 12.6): %s" % ql)
    ok(len(ql) == 3 and "копия другой карточки" in ql[1] and "текст ещё не написан" in ql[2], "reasons: %s" % ql)
    ok(D.quality_lines({"disabled": True}) == [], "switched off -> no line")
    print("OK report: pages, removal hint, failed checks, empty day, research lines")


def add_class(root):
    p = os.path.join(root, "kids-directory", "classes.json")
    d = json.load(open(p, encoding="utf-8"))
    d["classes"].append({"id": "kod-kids-test", "name": "Kod Kids", "url": "https://kodkids.example.com/",
                         "subject": "coding", "learning_lang": "ukrainian",
                         "desc_en": "Live online coding lessons for kids aged 8-14 in small groups; trial lesson free.",
                         "desc_ru": "Живые онлайн-уроки программирования для детей 8-14 лет в малых группах.",
                         "desc_uk": "Живі онлайн-уроки програмування для дітей 8-14 років у малих групах.",
                         "added_at": "2026-12-13"})
    open(p, "w", encoding="utf-8").write(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
    subprocess.run([sys.executable, "build_site.py"], cwd=os.path.join(root, "kids-directory"), check=True,
                   capture_output=True)


def test_publish_checks():
    root = clone()
    try:
        ok(D.publish_checks("classes", root) == [], "an unchanged catalog passes: %s" % D.publish_checks("classes", root))
        add_class(root)
        probs = D.publish_checks("classes", root)
        ok(probs == [], "a valid new class passes every check: %s" % probs)
        ok(os.path.isfile(os.path.join(root, "kids-directory", "uk", "classes", "kod-kids-test", "index.html")), "page")
        # a file outside the catalog changed -> not published
        with open(os.path.join(root, "tools.json"), "a", encoding="utf-8") as f:
            f.write("\n")
        ok(any("outside the catalog" in p for p in D.publish_checks("classes", root)), "stray file stops publishing")
        subprocess.run(["git", "checkout", "--", "tools.json"], cwd=root, check=True)
        # a broken entry -> the validator stops it
        p = os.path.join(root, "kids-directory", "classes.json")
        d = json.load(open(p, encoding="utf-8"))
        d["classes"][-1]["subject"] = "cooking"
        open(p, "w", encoding="utf-8").write(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
        ok(any("validate_tales" in p for p in D.publish_checks("classes", root)), "validator failure stops publishing")
        # a deleted page -> stopped
        D.discard("classes", root)
        os.remove(os.path.join(root, "kids-directory", "uk", "classes", "goiteens", "index.html"))
        probs = D.publish_checks("classes", root)
        ok(any("disappear" in p for p in probs) or any("second build" in p for p in probs), "deleted page: %s" % probs)
        D.discard("classes", root)
        ok(D.changed_files(root) == [], "discard restores the catalog: %s" % D.changed_files(root))
    finally:
        shutil.rmtree(root)
    print("OK publishing checks: valid entry passes; stray files, validator errors, lost pages stop it; discard")


def test_creators_paths():
    root = clone()
    try:
        p = os.path.join(root, "tools.json")
        d = json.load(open(p, encoding="utf-8"))
        t = dict(d["tools"][-1], id="daily-test-tool", name="Daily Test Tool", url="https://dailytest.example.com/")
        d["tools"].append(t)
        open(p, "w", encoding="utf-8").write(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
        subprocess.run([sys.executable, "build_site.py"], cwd=root, check=True, capture_output=True)
        stray = [f for f in D.changed_files(root) if not f.startswith(D.CATALOGS["creators"]["paths"])]
        ok(stray == [], "a CreatorDirectory build only touches its own files: %s" % stray)
        ok(os.path.isfile(os.path.join(root, "tools", "daily-test-tool", "index.html")), "tool page built")
        probs = D.publish_checks("creators", root)
        ok(probs == [], "a valid new tool passes: %s" % probs)
    finally:
        shutil.rmtree(root)
    print("OK creators: the build touches only CreatorDirectory files and passes the checks")


FAKE_ADD = r"""
import json, sys
p = "kids-directory/classes.json"
d = json.load(open(p, encoding="utf-8"))
d["classes"].append({"id": "fake-school", "name": "Fake School", "url": "https://fakeschool.example.com/",
    "subject": sys.argv[1], "learning_lang": "ukrainian",
    "desc_en": "Live online coding lessons for kids aged 8-14 in small groups; trial lesson free.",
    "desc_ru": "Живые онлайн-уроки программирования для детей 8-14 лет в малых группах.",
    "desc_uk": "Живі онлайн-уроки програмування для дітей 8-14 років у малих групах.", "added_at": "2026-12-13"})
open(p, "w", encoding="utf-8").write(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
import subprocess; subprocess.run([sys.executable, "build_site.py"], cwd="kids-directory", check=True)
"""


def test_run_end_to_end():
    root = clone()
    saved = D.CATALOGS["classes"]["cmd"]
    try:
        D.CATALOGS["classes"]["cmd"] = [D.PY, "-c", FAKE_ADD, "coding"]
        old = os.environ.get("SITE_URL")
        os.environ["SITE_URL"] = "https://creator-directory-chi.vercel.app"  # as in daily_update.yml
        try:
            added, probs, warns = D.run("classes", 5, "2026-12-13", repo=root)
        finally:
            if old is None:
                os.environ.pop("SITE_URL")
            else:
                os.environ["SITE_URL"] = old
        ok([x["id"] for x in added] == ["fake-school"] and probs == [], "added and ready: %s %s" % (added, probs))
        ok("kids-directory/classes.json" in D.changed_files(root), "changes stay for the commit")
        ok("quality/evidence/classes/fake-school.json" in D.changed_files(root),
           "the new card's evidence record is written and allowed by the publishing checks")
        rec = json.load(open(os.path.join(root, "quality", "evidence", "classes", "fake-school.json"), encoding="utf-8"))
        ok(rec["status"] == "research_incomplete" and rec["publication"] == "published",
           "offline: nothing confirmed, the card is still published (observe mode): %s" % rec["status"])
        code, out = D.sh([D.PY, "core/quality/evidence.py", "check"], ".", root, "classes")
        ok(code == 0, "the store validates after the run: %s" % out[-500:])
        html = open(os.path.join(root, "kids-directory", "index.html"), encoding="utf-8").read()
        ok('canonical" href="https://talenook.vercel.app/' in html and "creator-directory-chi" not in html,
           "the workflow's SITE_URL (CreatorDirectory) never leaks into TaleNook pages")
        subprocess.run(["git", "checkout", "-q", "--", "."], cwd=root)
        subprocess.run(["git", "clean", "-fdq"], cwd=root)
        D.CATALOGS["classes"]["cmd"] = [D.PY, "-c", FAKE_ADD.replace("check=True", "check=False"), "cooking"]
        added, probs, warns = D.run("classes", 5, "2026-12-13", repo=root)
        ok(added and probs and D.changed_files(root) == [],
           "invalid entry: nothing left to publish, its evidence record removed too %s" % probs)
        D.CATALOGS["classes"]["cmd"] = [D.PY, "-c", FAKE_ADD, "coding"]
        notes = []
        added, probs, warns = D.run("classes", 5, "2026-12-13", dry_run=True, repo=root, notes=notes)
        ok([x["id"] for x in added] == ["fake-school"] and probs == [], "dry run goes the whole way %s" % probs)
        ok(notes and "подтверждено 0 из 1" in notes[0], "research lines collected: %s" % notes)
        ok(D.changed_files(root) == [], "dry run leaves nothing")
        t = D.report("classes", added, probs, warns, True, "2026-12-13")
        ok("Пробный запуск" in t and "Fake School" in t and "убрать" not in t, "dry-run report lists the entries")
        # kill switch: core/quality.json enabled=false -> no research, no record, no lines
        qp = os.path.join(root, "core", "quality.json")
        q = json.load(open(qp, encoding="utf-8"))
        open(qp, "w", encoding="utf-8").write(json.dumps(dict(q, enabled=False), indent=2) + "\n")
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "off"], cwd=root)
        notes = []
        added, probs, warns = D.run("classes", 5, "2026-12-13", repo=root, notes=notes)
        ok(added and not probs and notes == [] and not any(f.startswith("quality/") for f in D.changed_files(root)),
           "enabled=false: the daily update works exactly as before")
    finally:
        D.CATALOGS["classes"]["cmd"] = saved
        shutil.rmtree(root)
    print("OK run: a checked entry stays for the commit (with its evidence record); a failed check or a dry run "
          "leaves nothing; the kill switch")


if __name__ == "__main__":
    test_rotation()
    test_report()
    test_publish_checks()
    test_creators_paths()
    test_run_end_to_end()
    print("ALL OK")
