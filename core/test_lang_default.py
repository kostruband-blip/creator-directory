"""Two decisions of 14.12.2026, checked on the committed sites:

1. Ukrainian by default for visitors from Ukraine (all catalogs + KoShorts Hub): each vercel.json has a geo redirect
   (x-vercel-ip-country = UA, no cd_lang cookie, temporary 307), and every language link stores the picked language in
   the cd_lang cookie so the redirect never overrides a manual choice. Where exactly requests land is checked with
   Vercel's own route compiler in core/test_lang_redirects.js.
2. TaleNook song collections: lullabies, kids' songs in Ukrainian, kids' songs in English, a "Songs" tag on the cards.

    python3 core/test_lang_default.py
"""
import json
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from core.site import LANG_COOKIE, lang_cookie_attr  # noqa: E402

SITES = (".", "kids-directory", "wedding-directory", "landing")


def ok(cond, msg):
    if not cond:
        raise SystemExit("FAIL: " + msg)


def read(*p):
    with open(os.path.join(REPO, *p), encoding="utf-8") as f:
        return f.read()


def test_geo_rules():
    for site in SITES:
        cfg = json.loads(read(site, "vercel.json"))
        geo = [r for r in cfg.get("redirects", []) if any(h.get("key") == "x-vercel-ip-country" for h in r.get("has", []))]
        ok(geo, "%s: no Ukraine redirect" % site)
        for r in geo:
            ok(r["has"] == [{"type": "header", "key": "x-vercel-ip-country", "value": "UA"}], "%s: only visitors from UA" % site)
            ok(r.get("missing") == [{"type": "cookie", "key": LANG_COOKIE}], "%s: a picked language must win" % site)
            ok(r.get("permanent") is False, "%s: the geo redirect must be temporary (307), never cached as 308" % site)
            ok("/uk/" in r["destination"] or r["destination"].endswith("/uk"), "%s: goes to the Ukrainian page" % site)
            ok(not re.search(r"\.well-known|/api", r["source"]), "%s: reserved paths untouched" % site)
        ok(cfg["redirects"].index(geo[0]) == len(cfg["redirects"]) - len(geo),
           "%s: geo rules come last, the exact redirects (old cards, /ua) win" % site)
        ok(any(r["source"] in ("/", "/:page(|index\\.html|kids\\.html|tools\\.html|wedding\\.html)")
               or r["source"].startswith("/:path((?!(?:uk|ru|ua)") for r in geo), "%s: the home page is covered" % site)
    print("OK geo redirects: UA without cd_lang -> Ukrainian, 307, last in the list, in all 4 sites")


LINK = re.compile(r'<a [^>]*hreflang="(en|ru|uk)"[^>]*>')


def test_cookie_links():
    pages = [("kids-directory", "index.html"), ("kids-directory", "uk", "t", "dytynstvo-tv", "index.html"),
             ("wedding-directory", "index.html"), ("tools", "opus-clip", "uk", "index.html"), ("best", "index.html"),
             ("landing", "index.html"), ("landing", "uk", "kids.html")]
    for p in pages:
        html = read(*p)
        links = [m for m in LINK.finditer(html) if "lang__btn" in m.group(0) or 'lang="' in m.group(0)]
        links = [m for m in links if "alternate" not in m.group(0)]
        ok(len(links) >= 3, "%s: language links found (%d)" % ("/".join(p), len(links)))
        for m in links:
            ok("document.cookie='%s=%s;path=/;max-age=31536000;samesite=lax'" % (LANG_COOKIE, m.group(1)) in m.group(0),
               "%s: the %s link stores the choice: %s" % ("/".join(p), m.group(1), m.group(0)[:160]))
    ok(lang_cookie_attr("uk") == ' onclick="document.cookie=\'cd_lang=uk;path=/;max-age=31536000;samesite=lax\'"', "attr")
    app = read("assets", "app.js")
    ok('document.cookie = "cd_lang=" + state.lang' in app, "CreatorDirectory home: the language buttons set the cookie")
    print("OK language links: every EN / RU / UK switch stores cd_lang (TaleNook, WedWonders, CreatorDirectory, KoShorts Hub)")


def test_song_collections():
    sys.path.insert(0, os.path.join(REPO, "kids-directory"))
    import validate_tales as V
    ok(V.validate() == [], "TaleNook valid")
    tales = json.loads(read("kids-directory", "tales.json"))["tales"]
    colls = {c["id"]: c for c in json.loads(read("kids-directory", "collections.json"))["collections"]}
    want = {"lullabies": {"songs": "lullabies"}, "ukrainian-kids-songs": {"songs": "any", "lang": "uk"},
            "english-kids-songs": {"songs": "any", "lang": "en"}}
    for cid, rule in want.items():
        ok(colls.get(cid, {}).get("rule") == rule, "collection %s" % cid)
        ok(sum(1 for t in tales if V.matches(t, rule)) >= 7, "%s has 7+ resources" % cid)
        for lang, pre in (("en", ""), ("ru", "ru/"), ("uk", "uk/")):
            ok(os.path.isfile(os.path.join(REPO, "kids-directory", pre, "best", cid, "index.html")), "%s page %s" % (cid, lang))
    ok(not [c for c in colls.values() if c["rule"].get("songs") and c["rule"].get("lang") == "ru"], "no Russian song collection")
    songs = [t for t in tales if t.get("songs")]
    ok(all(not t["url"].split("/")[2].endswith((".ru", ".by")) for t in songs), "no .ru / .by song links")
    names = {"uk": "Колискові для сну", "ru": "Колыбельные для сна", "en": "Lullabies for sleep"}
    for lang, pre in (("en", ""), ("ru", "ru/"), ("uk", "uk/")):
        page = read("kids-directory", pre, "best", "lullabies", "index.html") if pre else read("kids-directory", "best", "lullabies", "index.html")
        ok(names[lang] in page and page.count("flag--song") >= 8, "lullabies page %s: name + tag on every card" % lang)
        data = read("kids-directory", "assets", "data-%s.js" % lang)
        ok('"songsTag"' in data and '"songs": true' in data.replace('"songs":true', '"songs": true'), "data-%s.js: songs" % lang)
    home = read("kids-directory", "uk", "index.html")
    ok("Пісеньки" in home and "/uk/best/ukrainian-kids-songs/" in home, "Ukrainian home: tag + collection tile")
    js = read("kids-directory", "assets", "app.js")
    ok("T.songsTag" in js and 'svg("music")' in js, "app.js renders the tag and finds song cards by it")
    print("OK TaleNook songs: 3 collections in 3 languages, 'Songs' tag on cards and in the interactive list, no RU collection")


if __name__ == "__main__":
    test_geo_rules()
    test_cookie_links()
    test_song_collections()
    print("ALL OK")
