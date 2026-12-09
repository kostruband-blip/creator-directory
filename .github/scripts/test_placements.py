#!/usr/bin/env python3
"""Offline tests for placements.py: python3 .github/scripts/test_placements.py

Runs the script on a temp copy of core/ + two catalogs (REPO_ROOT points there):
add -> extend -> expire, validation errors, no write when nothing changed, rebuild only where placements are on.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO, ".github", "scripts", "placements.py")


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def run(tmp, *args):
    env = dict(os.environ, REPO_ROOT=tmp, GITHUB_OUTPUT=os.path.join(tmp, "out.txt"))
    for k in ("ACTION", "CATALOG", "ITEM", "PLAN", "DAYS", "SOURCE", "TODAY"):
        env.pop(k, None)
    open(env["GITHUB_OUTPUT"], "w").close()
    r = subprocess.run([sys.executable, SCRIPT] + list(args), env=env, capture_output=True, text=True)
    with open(env["GITHUB_OUTPUT"]) as f:
        out = dict(line.split("=", 1) for line in f.read().splitlines() if "=" in line)
    return r, out


def placements(tmp):
    with open(os.path.join(tmp, "monetization", "placements.json"), encoding="utf-8") as f:
        return json.load(f)


def main():
    tmp = tempfile.mkdtemp()
    try:
        shutil.copytree(os.path.join(REPO, "core"), os.path.join(tmp, "core"), ignore=shutil.ignore_patterns("__pycache__"))
        for cat in ("wedding-directory", "kids-directory"):
            shutil.copytree(os.path.join(REPO, cat), os.path.join(tmp, cat), ignore=shutil.ignore_patterns("__pycache__"))
        p = os.path.join(tmp, "wedding-directory", "site.json")
        with open(p, encoding="utf-8") as f:
            cfg = json.load(f)
        cfg["monetization"] = {"enabled": True, "profile": "paid"}
        with open(p, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        wed_home = os.path.join(tmp, "wedding-directory", "index.html")
        kids_home = os.path.join(tmp, "kids-directory", "index.html")
        kids_before = open(kids_home, encoding="utf-8").read()

        common = ["--catalog", "wedding-directory", "--item", "big-mirror-balls", "--today", "2026-12-10"]
        r, out = run(tmp, "add", *common, "--days", "30", "--source", "wayforpay:A1")
        check(r.returncode == 0, "add failed: " + r.stdout + r.stderr)
        data = placements(tmp)
        check(data == {"as_of": "2026-12-10", "placements": [{"catalog": "wedding-directory", "id": "big-mirror-balls",
              "plan": "top", "until": "2027-01-09", "source": "wayforpay:A1"}]}, "add writes the entry: %s" % data)
        check(out.get("changed") == "true" and "rebuilt" in out.get("summary", ""), "add: changed + rebuilt")
        home = open(wed_home, encoding="utf-8").read()
        grid = home[home.index('id="grid"'):]
        check("big-mirror-balls" in grid[:grid.index("</article>")] and "card--top" in grid[:grid.index("</article>")],
              "wedding rebuilt: paid vendor is the first, top card")

        r, out = run(tmp, "add", *common[:4], "--today", "2026-12-20", "--days", "30", "--source", "wayforpay:A2")
        check(placements(tmp)["placements"][0]["until"] == "2027-02-08", "paying again extends from the current end")

        r, out = run(tmp, "add", "--catalog", "kids-directory", "--item", "storynory", "--today", "2026-12-20", "--days", "5")
        check(r.returncode == 0 and "pages not changed" in out["summary"], "kids: stored, placements off -> no rebuild")
        check(open(kids_home, encoding="utf-8").read() == kids_before, "kids pages untouched")

        for bad, why in ((["--item", "no-such-vendor"], "unknown item"), (["--plan", "vip"], "unknown plan"),
                         (["--days", "0"], "days range"), (["--catalog", "../etc"], "bad catalog")):
            args = {"--catalog": "wedding-directory", "--item": "big-mirror-balls", "--plan": "top", "--days": "30"}
            args[bad[0]] = bad[1]
            r, _ = run(tmp, "add", *sum(([k, v] for k, v in args.items()), []))
            check(r.returncode != 0, why + " must fail")

        before = open(os.path.join(tmp, "monetization", "placements.json")).read()
        r, out = run(tmp, "expire", "--today", "2026-12-21")
        check(out["changed"] == "false" and open(os.path.join(tmp, "monetization", "placements.json")).read() == before,
              "nothing expired -> file not rewritten (no daily commit)")

        r, out = run(tmp, "expire", "--today", "2026-12-26")
        data = placements(tmp)
        check([x["id"] for x in data["placements"]] == ["big-mirror-balls"] and data["as_of"] == "2026-12-26",
              "kids entry (until 2026-12-25) expired, as_of moved: %s" % data)
        check(out["changed"] == "true" and "expired" in out["summary"], "expire reports the change")

        r, out = run(tmp, "remove", *common[:4], "--today", "2026-12-27")
        check(placements(tmp)["placements"] == [] and "removed" in out["summary"], "remove")
        home = open(wed_home, encoding="utf-8").read()
        grid = home[home.index('id="grid"'):]
        check("card--top" not in grid[:grid.index("</article>")] or "big-mirror-balls" not in grid[:grid.index("</article>")],
              "wedding rebuilt without the paid card")
        # config-driven catalog (no build_site.py): rebuilt with core/catalog.py
        demo = os.path.join(tmp, "demo-catalog")
        shutil.copytree(os.path.join(REPO, "core", "example"), demo)
        with open(os.path.join(demo, "site.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        cfg["monetization"] = {"enabled": True, "profile": "paid"}
        with open(os.path.join(demo, "site.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        r, out = run(tmp, "add", "--catalog", "demo-catalog", "--item", "edx", "--today", "2026-12-27", "--days", "30")
        check(r.returncode == 0 and "demo-catalog: rebuilt" in out["summary"], "config-driven catalog rebuilt: " + r.stdout + r.stderr)
        home = open(os.path.join(demo, "index.html"), encoding="utf-8").read()
        grid = home[home.index('id="grid"'):]
        check("/t/edx/" in grid[:grid.index("</article>")] and "card--top" in grid[:grid.index("</article>")],
              "config-driven catalog: paid item first with the top card")
        print("OK: placements add/extend/expire/remove, validation, rebuild only where placements are on")
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
