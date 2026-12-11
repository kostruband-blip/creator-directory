#!/usr/bin/env python3
"""Offline tests of CreatorDirectory on the core (repository root, build_site.py): python3 core/test_root_site.py

1. Monetization OFF (root site.json has no "monetization" block): the build reproduces the committed pages byte for
   byte and every address of the committed sitemap.xml still exists (the URLs must never change).
2. Monetization ON in a temp copy (affiliate links + paid placement + AdSense, no submissions):
   affiliate href + rel="sponsored nofollow noopener" on tool pages, collections and home cards; own products never
   wrapped; the paid tool comes right after our pinned tools with a Top pill; claim / submit boxes gone; disclosure line,
   AdSense in <head>, ads.txt, window.CD_MONEY for app.js.
3. Switched OFF again: everything returns to the committed output, ads.txt removed.
4. .github/scripts/placements.py knows the root catalog "creator-directory".
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT_FILES = ["build_site.py", "build_seo.py", "validate_tools.py", "tools.schema.json", "tools.json", "tool_details.json",
              "site.json", "i18n.json", "collections.json", "stacks.json", "index.html", "sitemap.xml", "robots.txt"]
ROOT_DIRS = ["core", "assets", "tools", "best", "stacks", "youtube-monetization-rules"]
OUTPUT = ("index.html", "sitemap.xml", "robots.txt", "tools", "best", "stacks", "youtube-monetization-rules", "assets/app.js")


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def copy_root():
    tmp = tempfile.mkdtemp()
    for f in ROOT_FILES:
        shutil.copy2(os.path.join(REPO, f), os.path.join(tmp, f))
    for d in ROOT_DIRS:
        shutil.copytree(os.path.join(REPO, d), os.path.join(tmp, d), ignore=shutil.ignore_patterns("__pycache__"))
    os.makedirs(os.path.join(tmp, "monetization"))
    return tmp


def tree(root):
    out = {}
    for name in OUTPUT:
        p = os.path.join(root, name)
        if os.path.isfile(p):
            out[name] = open(p, "rb").read()
            continue
        for dp, dn, fn in os.walk(p):
            for f in fn:
                fp = os.path.join(dp, f)
                out[os.path.relpath(fp, root)] = open(fp, "rb").read()
    return out


def build(root):
    env = dict(os.environ)
    env.pop("SITE_URL", None)
    r = subprocess.run([sys.executable, "build_seo.py"], cwd=root, capture_output=True, text=True, env=env)
    check(r.returncode == 0, "build failed:\n" + r.stdout + r.stderr)


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def link_to(page, href):
    m = re.search(r'href="%s" target="_blank" rel="([^"]+)"' % re.escape(href), page)
    return m.group(1) if m else None


def main():
    committed = tree(REPO)
    tmp = copy_root()
    try:
        # 1. off = committed output, all sitemap URLs exist
        build(tmp)
        got = tree(tmp)
        diff = sorted(k for k in set(got) | set(committed) if got.get(k) != committed.get(k))
        check(not diff, "monetization off: build differs from the committed pages: %s" % diff[:10])
        check(not os.path.exists(os.path.join(tmp, "ads.txt")), "ads.txt written while AdSense is off")
        site = json.load(open(os.path.join(REPO, "site.json")))["site_url"]
        locs = re.findall(r"<loc>([^<]+)</loc>", committed["sitemap.xml"].decode())
        check(len(locs) > 200, "sitemap too small")
        for loc in locs:
            path = loc[len(site):]
            if path in ("/", "/ru", "/uk"):
                continue  # vercel.json rewrites /ru and /uk to index.html
            check(os.path.isfile(os.path.join(tmp, path.strip("/"), "index.html")), "missing page for %s" % loc)
        print("off: identical to the committed pages, %d sitemap URLs present - OK" % len(locs))

        # 2. on
        tools = json.load(open(os.path.join(tmp, "tools.json")))["tools"]
        paid = next(t for t in tools if t["id"] == "pixelcut")  # thumbnails
        aff = next(t for t in tools if t["id"] == "zeemo")      # captions: affiliate link only
        own = next(t for t in tools if t["id"] == "koshorts-ai-studio")
        write_json(os.path.join(tmp, "monetization", "affiliates.json"), {"links": [
            {"domain": "zeemo.ai", "url": "https://aff.example/zeemo"},
            {"domain": "pixelcut.ai", "url": "https://aff.example/pixelcut"},
            {"domain": "koshorts.vercel.app", "url": "https://aff.example/never"}]})
        write_json(os.path.join(tmp, "monetization", "placements.json"), {"as_of": "2026-12-01", "placements": [
            {"catalog": "creator-directory", "id": paid["id"], "plan": "top", "until": "2026-12-31"},
            {"catalog": "wedding-directory", "id": aff["id"], "plan": "top", "until": "2026-12-31"}]})
        cfg = json.load(open(os.path.join(tmp, "site.json")))
        cfg["monetization"] = {"enabled": True, "affiliate": {"enabled": True}, "submissions": False,
                               "adsense": {"enabled": True, "client": "ca-pub-1234567890123456"},
                               "placements": {"enabled": True, "plans": {"top": {"pay": "https://pay.example/top?r={ref}"}}}}
        write_json(os.path.join(tmp, "site.json"), cfg)
        build(tmp)
        page = read(tmp, "tools/%s/index.html" % aff["id"])
        check(link_to(page, "https://aff.example/zeemo") == "sponsored nofollow noopener", "tool page: affiliate link")
        check('class="footer__disc"' in page, "tool page: disclosure line")
        check("pagead2.googlesyndication.com" in page, "tool page: AdSense in <head>")
        check('id="claimTitle"' not in page and 'id="submitTitle"' not in page, "tool page: claim/submit not removed")
        check('#submit">' not in page, "tool page: nav Submit link not removed")
        own_page = read(tmp, "tools/%s/index.html" % own["id"])
        check("aff.example/never" not in own_page, "own product wrapped in an affiliate link")
        check(link_to(own_page, own["url"]) is not None or own["url"] == own.get("tg"), "own product link missing")
        coll = read(tmp, "best/ai-youtube-thumbnails/index.html")
        ids = re.findall(r'<li class="rank__item"><article class="card[^"]*" id="([^"]+)"', coll)
        ours = {t["id"] for t in tools if t.get("pinned")} | {"koshorts-ai-studio"}
        n_pinned = next(i for i, x in enumerate(ids) if x not in ours)
        check(ids[n_pinned] == paid["id"], "collection: paid tool not right after pinned: %s" % ids[:6])
        check('pill--top">Top<' in coll, "collection: Top pill")
        check(link_to(coll, "https://aff.example/pixelcut") == "sponsored nofollow noopener", "collection: affiliate link")
        paid_ru = read(tmp, "tools/%s/ru/index.html" % paid["id"])
        check('pill--top">Топ<' in paid_ru, "tool page RU: Top pill")
        home = read(tmp, "index.html")
        check("window.CD_MONEY=" in home and "https://aff.example/zeemo" in home, "index.html: CD_MONEY")
        check('#submit,a[href$="#submit"]{display:none' in home, "index.html: submit section not hidden")
        check(link_to(home, "https://aff.example/zeemo") == "sponsored nofollow noopener", "index.html: prerendered card link")
        check(home.count("<!-- MONEY:START -->") == 1, "index.html: one MONEY block")
        check(read(tmp, "ads.txt") == "google.com, pub-1234567890123456, DIRECT, f08c47fec0942fa0\n", "ads.txt")
        build(tmp)
        check(read(tmp, "index.html") == home, "rebuild with monetization on is not stable")
        # paid profile with submissions: claim box gets the payment button with the client_reference
        cfg["monetization"]["submissions"] = True
        write_json(os.path.join(tmp, "site.json"), cfg)
        build(tmp)
        page = read(tmp, "tools/%s/index.html" % aff["id"])
        check('id="claimTitle"' in page and "https://pay.example/top?r=creator-directory%3Azeemo" in page,
              "claim box: payment link with ref creator-directory:<id>")
        print("on: affiliate links, paid placement, AdSense, ads.txt, passive profile - OK")

        # 3. off again
        shutil.copy2(os.path.join(REPO, "site.json"), os.path.join(tmp, "site.json"))
        build(tmp)
        got = tree(tmp)
        diff = sorted(k for k in set(got) | set(committed) if got.get(k) != committed.get(k))
        check(not diff, "off again: differs from the committed pages: %s" % diff[:10])
        check(not os.path.exists(os.path.join(tmp, "ads.txt")), "stale ads.txt left after switching AdSense off")
        print("off again: identical, ads.txt removed - OK")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 4. placements.py: the root catalog
    sys.path.insert(0, os.path.join(REPO, ".github", "scripts"))
    import placements
    check(placements.catalog_dir("creator-directory") == placements.REPO, "placements: root catalog dir")
    check(placements.catalog_cfg("creator-directory")["site_url"].startswith("https://"), "placements: root site.json")
    check(placements.item_exists("creator-directory", "zeemo"), "placements: root item")
    check(not placements.item_exists("creator-directory", "no-such-tool"), "placements: unknown root item")
    print("placements.py: root catalog creator-directory - OK")
    print("ALL OK")


if __name__ == "__main__":
    main()
