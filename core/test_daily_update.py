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
    print("OK report: pages, removal hint, failed checks, empty day")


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
        html = open(os.path.join(root, "kids-directory", "index.html"), encoding="utf-8").read()
        ok('canonical" href="https://talenook.vercel.app/' in html and "creator-directory-chi" not in html,
           "the workflow's SITE_URL (CreatorDirectory) never leaks into TaleNook pages")
        subprocess.run(["git", "checkout", "-q", "--", "."], cwd=root)
        subprocess.run(["git", "clean", "-fdq"], cwd=root)
        D.CATALOGS["classes"]["cmd"] = [D.PY, "-c", FAKE_ADD.replace("check=True", "check=False"), "cooking"]
        added, probs, warns = D.run("classes", 5, "2026-12-13", repo=root)
        ok(added and probs and D.changed_files(root) == [], "invalid entry: nothing left to publish %s" % probs)
        D.CATALOGS["classes"]["cmd"] = [D.PY, "-c", FAKE_ADD, "coding"]
        added, probs, warns = D.run("classes", 5, "2026-12-13", dry_run=True, repo=root)
        ok([x["id"] for x in added] == ["fake-school"] and probs == [], "dry run goes the whole way %s" % probs)
        ok(D.changed_files(root) == [], "dry run leaves nothing")
        t = D.report("classes", added, probs, warns, True, "2026-12-13")
        ok("Пробный запуск" in t and "Fake School" in t and "убрать" not in t, "dry-run report lists the entries")
    finally:
        D.CATALOGS["classes"]["cmd"] = saved
        shutil.rmtree(root)
    print("OK run: a checked entry stays for the commit; a failed check or a dry run leaves nothing")


if __name__ == "__main__":
    test_rotation()
    test_report()
    test_publish_checks()
    test_creators_paths()
    test_run_end_to_end()
    print("ALL OK")
