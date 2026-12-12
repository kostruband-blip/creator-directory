#!/usr/bin/env python3
"""Entries without a link ("url": "") in every catalog: python3 core/test_request_button.py

In a temp copy of the repository one entry of each catalog loses its link. Then:
  - the catalog's validator accepts it;
  - the entry's own page and the home cards show "Request on Telegram" / "Запросить в Telegram" / "Запитати в Telegram"
    that opens https://t.me/remtex_shorts_ai_bot?start=req-<entry id> (rel="noopener", no affiliate wrapping);
  - no page carries an empty href or "url": "" in its JSON-LD;
  - the data for app.js marks the entry ("req"), so the filtered cards show the same button.
Covered: CreatorDirectory (root, ContentFactory Hub moved into it), WedWonders, TaleNook (tales + online classes, KiddoLearn
moved into it) and the config-driven core catalogs (core/example while no live catalog uses the engine).
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from core.monetize import REQUEST_LABEL, Monetization  # noqa: E402

BOT = "https://t.me/remtex_shorts_ai_bot?start=req-"
FAILS = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def run(cwd, *cmd):
    """(exit code, output tail shown only on failure)."""
    r = subprocess.run([sys.executable] + list(cmd), cwd=cwd, capture_output=True, text=True)
    return r.returncode, "" if r.returncode == 0 else "\n" + (r.stdout + r.stderr)[-600:]


def drop_link(path, key, pick):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    rows = data[key] if isinstance(data, dict) else data
    item = next(x for x in rows if pick(x))
    item["url"] = ""
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return item["id"]


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def page_checks(name, pages, iid):
    for lang, path in pages:
        html = read(path)
        check(BOT + iid in html, "%s: %s page links to the bot with start=req-%s" % (name, lang, iid))
        check(REQUEST_LABEL[lang] in html, "%s: %s page says %s" % (name, lang, REQUEST_LABEL[lang]))
        check('href=""' not in html and '"url": ""' not in html and '"url":""' not in html,
              "%s: %s page has no empty link or JSON-LD url" % (name, lang))


def unit():
    m = Monetization({}, "x")
    item = {"id": "my-tool", "url": ""}
    check(m.is_request(item) and not m.is_request({"id": "a", "url": "https://a.com"}), "unit: empty url = on request")
    check(m.outbound(item, "noopener nofollow") == (BOT + "my-tool", "noopener"), "unit: request link + rel=noopener")
    check(m.data_fields(item, "ru") == {"go": BOT + "my-tool", "rel": "noopener", "req": "Запросить в Telegram"},
          "unit: data for app.js carries the button text")
    check(m.data_fields({"id": "a", "url": "https://a.com"}) == {}, "unit: ordinary entries keep the data unchanged")
    check(m.visit_label({"id": "a", "url": "https://a.com"}, "uk", "Відкрити") == "Відкрити", "unit: ordinary label kept")
    own = Monetization({"request_url": "https://t.me/other_bot?start=hi"}, "x")
    check(own.outbound(item, "x")[0] == "https://t.me/other_bot?start=hi", "unit: site.json request_url with a query is kept")
    mail = Monetization({"request_url": "mailto:me@example.com"}, "x")
    check(mail.request_link(item) == "mailto:me@example.com", "unit: a non-Telegram request_url is used as it is")


def main():
    unit()
    tmp = tempfile.mkdtemp(prefix="reqbtn-")
    try:
        repo = os.path.join(tmp, "repo")
        shutil.copytree(REPO, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", "node_modules", ".vercel"))

        # CreatorDirectory (root): a tool without a Telegram button, not one of ours
        iid = drop_link(os.path.join(repo, "tools.json"), "tools",
                        lambda t: not t.get("tg") and not t.get("pinned") and not t.get("featured")
                        and "vercel.app" not in t["url"])
        code, out = run(repo, "validate_tools.py")
        check(code == 0, "root: validator accepts an empty url" + out)
        code, out = run(repo, "build_site.py")
        check(code == 0, "root: build works" + out)
        page_checks("root", [("en", os.path.join(repo, "tools", iid, "index.html")),
                             ("ru", os.path.join(repo, "tools", iid, "ru", "index.html")),
                             ("uk", os.path.join(repo, "tools", iid, "uk", "index.html"))], iid)
        home = read(os.path.join(repo, "index.html"))
        money = re.search(r"window\.CD_MONEY=(\{.*?\});</script>", home)
        row = json.loads(money.group(1)).get(iid, {}) if money else {}
        check(row == {"go": BOT + iid, "rel": "noopener", "req": 1}, "root: window.CD_MONEY marks the entry for app.js")

        # WedWonders, TaleNook: own generators + validators
        for folder, data, key, validator in (("wedding-directory", "vendors.json", "vendors", "validate_vendors.py"),
                                             ("kids-directory", "tales.json", "tales", "validate_tales.py")):
            cwd = os.path.join(repo, folder)
            iid = drop_link(os.path.join(cwd, data), key, lambda x: not x.get("own") and not x.get("featured"))
            code, out = run(cwd, validator)
            check(code == 0, "%s: validator accepts an empty url%s" % (folder, out))
            code, out = run(cwd, "build_site.py")
            check(code == 0, "%s: build works%s" % (folder, out))
            pages = []
            for lang, pre in (("en", ""), ("ru", "ru/"), ("uk", "uk/")):
                hits = [p for p in glob.glob(os.path.join(cwd, pre + "*", iid, "index.html"))]
                check(len(hits) == 1, "%s: %s page of the entry found" % (folder, lang))
                pages += [(lang, h) for h in hits[:1]]
            page_checks(folder, pages, iid)
            for lang in ("en", "ru", "uk"):
                js = read(os.path.join(cwd, "assets", "data-%s.js" % lang))
                check(BOT + iid in js and REQUEST_LABEL[lang] in js, "%s: data-%s.js carries the request button" % (folder, lang))

        # TaleNook online classes (classes.json, ex-KiddoLearn): own page + home block + /classes/ list
        cwd = os.path.join(repo, "kids-directory")
        iid = drop_link(os.path.join(cwd, "classes.json"), "classes", lambda x: not x.get("featured"))
        code, out = run(cwd, "validate_tales.py")
        check(code == 0, "TaleNook classes: validator accepts an empty url%s" % out)
        code, out = run(cwd, "build_site.py")
        check(code == 0, "TaleNook classes: build works%s" % out)
        page_checks("TaleNook classes", [(l, os.path.join(cwd, pre, "classes", iid, "index.html"))
                                         for l, pre in (("en", ""), ("ru", "ru"), ("uk", "uk"))], iid)
        page_checks("TaleNook classes list", [(l, os.path.join(cwd, pre, "classes", "index.html"))
                                              for l, pre in (("en", ""), ("ru", "ru"), ("uk", "uk"))], iid)

        # config-driven core catalogs (KiddoLearn moved into TaleNook: while none is live, the example catalog)
        sys.path.insert(0, repo)
        from core.catalog import core_catalogs
        for folder in core_catalogs(repo) or [os.path.join("core", "example")]:
            cwd = os.path.join(repo, folder)
            with open(os.path.join(cwd, "site.json"), encoding="utf-8") as f:
                it = json.load(f)["items"]
            iid = drop_link(os.path.join(cwd, it["file"]), "items", lambda x: not x.get("own") and not x.get("featured"))
            code, out = run(repo, "core/catalog.py", folder)
            check(code == 0, "%s: core validates and builds with an empty url%s" % (folder, out))
            page_checks(folder, [("en", os.path.join(cwd, it["path"], iid, "index.html")),
                                 ("ru", os.path.join(cwd, "ru", it["path"], iid, "index.html")),
                                 ("uk", os.path.join(cwd, "uk", it["path"], iid, "index.html"))], iid)
            js = read(os.path.join(cwd, "assets", "data-ru.js"))
            check(BOT + iid in js and REQUEST_LABEL["ru"] in js, "%s: data-ru.js carries the request button" % folder)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if FAILS:
        print("\n%d check(s) failed" % len(FAILS))
        return 1
    print("\nOK: entries without a link get the Telegram request button in every catalog")
    return 0


if __name__ == "__main__":
    sys.exit(main())
