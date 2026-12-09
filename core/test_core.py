#!/usr/bin/env python3
"""Offline tests for core/ (stdlib only): python3 core/test_core.py

1. Unit tests of core.monetize (affiliate matching, overrides, placements with expiry, payment links, master switch).
2. Builds copies of the real catalogs in a temp folder:
   - monetization OFF (no block in site.json) -> output identical to the committed pages;
   - monetization ON with sample monetization/*.json -> affiliate href + rel="sponsored", paid "top" first,
     own products never wrapped, assets/data-<lang>.js carries go/rel for app.js.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from core.monetize import AFFILIATE_REL, Monetization, host_of  # noqa: E402

CATALOGS = ["kids-directory", "wedding-directory", "contentfactory-hub"]


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def unit_tests():
    d = tempfile.mkdtemp()
    write_json(os.path.join(d, "affiliates.json"), {"links": [
        {"domain": "elevenlabs.io", "url": "https://try.elevenlabs.io/aff"},
        {"domain": "shop.example.com", "url": "https://aff.example/shop"}]})
    write_json(os.path.join(d, "placements.json"), {"as_of": "2026-12-10", "placements": [
        {"catalog": "wed", "id": "a", "plan": "top", "until": "2027-01-10"},
        {"catalog": "wed", "id": "b", "plan": "top", "until": "2026-12-09"},      # expired
        {"catalog": "kids", "id": "c", "plan": "top", "until": "2027-01-10"},     # other catalog
        {"catalog": "wed", "id": "d", "plan": "vip", "until": "2027-01-10"}]})    # unknown plan
    on = {"monetization": {"enabled": True, "affiliate": {"enabled": True},
                           "placements": {"enabled": True, "plans": {"top": {"pay": "https://pay.example/top?ref={ref}"}}}}}

    check(host_of("https://WWW.Example.com:8080/x") == "example.com", "host_of strips www and port")

    off = Monetization({}, "wed", d)
    item = {"id": "x", "url": "https://elevenlabs.io/", "plan": "fast"}
    check(off.outbound(item, "noopener nofollow") == ("https://elevenlabs.io/", "noopener nofollow"), "off: plain link")
    check(off.plan(item) == "fast" and off.data_fields(item) == {} and off.pay_link("top", "x") is None, "off: data decides")
    half = Monetization({"monetization": {"affiliate": {"enabled": True}}}, "wed", d)
    check(half.affiliate_url(item) is None, "master switch off -> no affiliate even if affiliate.enabled")

    m = Monetization(on, "wed", d)
    check(m.outbound({"url": "https://app.elevenlabs.io/x"}, "r") == ("https://try.elevenlabs.io/aff", AFFILIATE_REL), "subdomain match")
    check(m.outbound({"url": "https://www.elevenlabs.io/"}, "r")[0] == "https://try.elevenlabs.io/aff", "www match")
    check(m.affiliate_url({"url": "https://example.com/"}) is None, "parent of a listed subdomain does not match")
    check(m.affiliate_url({"url": "https://io/"}) is None, "bare TLD never matches")
    check(m.affiliate_url({"url": "https://elevenlabs.io/", "affiliate": False}) is None, "opt-out")
    check(m.affiliate_url({"url": "https://elevenlabs.io/", "own": True}) is None, "own products are never wrapped")
    check(m.affiliate_url({"url": "https://other.dev/", "affiliate_url": "https://manual/aff"}) == "https://manual/aff", "manual override")
    check(m.data_fields({"url": "https://elevenlabs.io/"}) == {"go": "https://try.elevenlabs.io/aff", "rel": AFFILIATE_REL}, "data fields")
    check(m.uses_affiliates([{"url": "https://x.dev/"}, {"url": "https://elevenlabs.io/"}]), "disclosure needed")
    check(m.plan({"id": "a"}) == "top", "active placement")
    check(m.plan({"id": "b", "plan": "top"}) == "free", "expired placement and data-file plan ignored")
    check(m.plan({"id": "c"}) == "free" and m.plan({"id": "d"}) == "free", "other catalog / unknown plan ignored")
    check(m.plan({"id": "own", "plan": "top", "featured": True}) == "top", "pinned leader keeps top")
    check(m.pay_link("top", "vendor 1") == "https://pay.example/top?ref=wed%3Avendor%201", "pay link ref is url-encoded")
    check(m.pay_link("fast", "x") is None, "no link for a plan without a pay template")
    shutil.rmtree(d)
    print("unit tests: OK")


def build(repo, cat):
    r = subprocess.run([sys.executable, "build_site.py"], cwd=os.path.join(repo, cat), capture_output=True, text=True)
    check(r.returncode == 0, "%s build failed:\n%s%s" % (cat, r.stdout, r.stderr))


def copy_repo():
    tmp = tempfile.mkdtemp()
    shutil.copytree(os.path.join(REPO, "core"), os.path.join(tmp, "core"), ignore=shutil.ignore_patterns("__pycache__"))
    for cat in CATALOGS:
        shutil.copytree(os.path.join(REPO, cat), os.path.join(tmp, cat), ignore=shutil.ignore_patterns("__pycache__"))
    return tmp


def tree(root):
    out = {}
    for dp, dn, fn in os.walk(root):
        dn[:] = [x for x in dn if x != "__pycache__"]
        for f in fn:
            p = os.path.join(dp, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = fh.read()
    return out


def build_tests():
    tmp = copy_repo()
    try:
        # monetization OFF: identical to the committed output
        for cat in CATALOGS:
            build(tmp, cat)
            a, b = tree(os.path.join(REPO, cat)), tree(os.path.join(tmp, cat))
            diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
            check(not diff, "%s: monetization off must not change output, differs: %s" % (cat, diff[:5]))
        print("monetization off: output identical for %s" % ", ".join(CATALOGS))

        # monetization ON
        write_json(os.path.join(tmp, "monetization", "affiliates.json"), {"links": [
            {"domain": "elevenlabs.io", "url": "https://try.elevenlabs.io/TEST"},
            {"domain": "creator-studio-ai-psi.vercel.app", "url": "https://should-not-be-used/own"},
            {"domain": "printbarut.com", "url": "https://aff.example/printbar"}]})
        write_json(os.path.join(tmp, "monetization", "placements.json"), {"as_of": "2026-12-10", "placements": [
            {"catalog": "wedding-directory", "id": "big-mirror-balls", "plan": "top", "until": "2027-01-10"}]})
        for cat in ("wedding-directory", "contentfactory-hub"):
            p = os.path.join(tmp, cat, "site.json")
            cfg = json.loads(read(p))
            cfg["monetization"] = {"enabled": True, "affiliate": {"enabled": True}, "placements": {"enabled": True}}
            write_json(p, cfg)
            build(tmp, cat)

        hub = os.path.join(tmp, "contentfactory-hub")
        page = read(os.path.join(hub, "t", "elevenlabs", "index.html"))
        check('href="https://try.elevenlabs.io/TEST" target="_blank" rel="%s"' % AFFILIATE_REL in page, "hub tool page: affiliate CTA")
        check('"url": "https://elevenlabs.io/"' in page, "JSON-LD keeps the real URL")
        home = read(os.path.join(hub, "index.html"))
        check('href="https://try.elevenlabs.io/TEST"' in home, "hub home card: affiliate link")
        check("should-not-be-used" not in home, "hub: own products are not wrapped")
        data = read(os.path.join(hub, "assets", "data-en.js"))
        check('"url":"https://elevenlabs.io/","desc"' in data and '"go":"https://try.elevenlabs.io/TEST","rel":"%s"' % AFFILIATE_REL in data,
              "hub data-en.js: url kept, go/rel added")

        wed = os.path.join(tmp, "wedding-directory")
        home = read(os.path.join(wed, "index.html"))
        grid = home[home.index('id="grid"'):]
        check(grid.index('href="/v/big-mirror-balls/"') < grid.index('href="/v/the-print-bar/"'), "wedding: paid top vendor sorted first")
        first_card = grid[:grid.index("</article>")]
        check("card--top" in first_card and "big-mirror-balls" in first_card, "wedding: paid vendor has the top card")
        check('href="https://aff.example/printbar" target="_blank" rel="%s"' % AFFILIATE_REL in home, "wedding: affiliate card link")
        data = json.loads(read(os.path.join(wed, "assets", "data-en.js")).split("window.WD=", 1)[1].rstrip(";\n"))
        top = [v for v in data["vendors"] if v["id"] == "big-mirror-balls"][0]
        check(top["plan"] == "top" and data["vendors"][0]["id"] == "big-mirror-balls", "wedding data-en.js: plan top, first")
        print("monetization on: affiliate links, rel=sponsored, paid top placement, data-*.js fields: OK")
        full_tests(tmp)
    finally:
        shutil.rmtree(tmp)


FULL = {"enabled": True, "affiliate": {"enabled": True}, "own_prices": True,
        "placements": {"enabled": True, "plans": {"top": {"pay": "https://pay.example/top?ref={ref}"},
                                                  "fast": {"pay": "https://pay.example/fast?ref={ref}"}}},
        "adsense": {"enabled": True, "client": "ca-pub-1234567890123456"}}
THEME = {"color": "#123456", "vars": {"--accent": "#2f6f5e", "--accent-hover": "#245a4c"}}


def set_cfg(repo, cat, monetization=None, theme=None):
    p = os.path.join(repo, cat, "site.json")
    cfg = json.loads(read(p))
    for k, v in (("monetization", monetization), ("theme", theme)):
        if v is None:
            cfg.pop(k, None)
        else:
            cfg[k] = v
    write_json(p, cfg)


def full_tests(tmp):
    """Everything on (step 4): paid plan texts, pay buttons, own prices, AdSense, theme, affiliate disclosure."""
    for cat in CATALOGS:
        set_cfg(tmp, cat, FULL, THEME)
        build(tmp, cat)
        root = os.path.join(tmp, cat)
        home = read(os.path.join(root, "index.html"))
        check('<meta name="theme-color" content="#123456">' in home, cat + ": theme color from site.json")
        check("<style>:root{--accent:#2f6f5e;--accent-hover:#245a4c}</style>" in home, cat + ": theme CSS variables")
        check("adsbygoogle.js?client=ca-pub-1234567890123456" in home, cat + ": AdSense script")
        check(read(os.path.join(root, "ads.txt")) == "google.com, pub-1234567890123456, DIRECT, f08c47fec0942fa0\n", cat + ": ads.txt")
        check(home.count('class="tier') >= 3 and "tiers--single" not in home, cat + ": free + paid tiers on the home page")
        i18n = json.loads(read(os.path.join(root, "i18n.json")))
        check(i18n["en"]["paid"]["payNote"].split("(")[0].strip()[:30] in home, cat + ": paid payNote text")
        data = read(os.path.join(root, "assets", "data-en.js"))
        check('"id":"top"' in data and '"paid":{"plans"' not in data, cat + ": data-en.js has the paid plans, not the raw 'paid' block")
        for l in ("en", "ru", "uk"):
            check(i18n[l]["affiliateNote"] not in read(os.path.join(root, (l + "/" if l != "en" else "") + "index.html")) or cat != "kids-directory",
                  "kids: no affiliate links -> no disclosure line")
    # wedding: one affiliate vendor (printbarut.com from the earlier test data) -> disclosure; pay buttons on vendor pages
    wed = os.path.join(tmp, "wedding-directory")
    home = read(os.path.join(wed, "index.html"))
    check(json.loads(read(os.path.join(wed, "i18n.json")))["en"]["affiliateNote"] in home, "wedding: affiliate disclosure in the footer")
    page = read(os.path.join(wed, "v", "the-print-bar", "index.html"))
    check('href="/?apply=top&amp;claim=the-print-bar#add"' in page or 'href="/?apply=top&claim=the-print-bar#add"' in page, "wedding: claim link preselects top")
    check('href="https://pay.example/top?ref=wedding-directory%3Athe-print-bar"' in page, "wedding: top pay button with ref")
    check('href="https://pay.example/fast?ref=wedding-directory%3Athe-print-bar"' in page, "wedding: fast pay button with ref")
    # hub: own products show their commercial prices/links, never pay buttons or affiliate links
    hub = os.path.join(tmp, "contentfactory-hub")
    page = read(os.path.join(hub, "t", "koshorts", "index.html"))
    check("Creator $9 or Studio $29" in page and "claim__pay" not in page, "hub: KoShorts price restored, no pay buttons on own product")
    page = read(os.path.join(hub, "t", "contentfactory-ai", "index.html"))
    check('href="https://koshorts.vercel.app/#pricing"' in page, "hub: own product commercial url")
    check("claim__pay" in read(os.path.join(hub, "t", "elevenlabs", "index.html")), "hub: pay buttons on third-party tools")
    # kids: the pinned leader keeps "top" while paid placements are on
    kids = read(os.path.join(tmp, "kids-directory", "index.html"))
    grid = kids[kids.index('id="grid"'):]
    check(grid.index("/t/lunnye-skazki/") < grid.index("/t/storynory/"), "kids: pinned leader stays first")
    # switching AdSense off removes ads.txt; switching everything off restores the committed pages
    for cat in CATALOGS:
        shutil.copy(os.path.join(REPO, cat, "site.json"), os.path.join(tmp, cat, "site.json"))
        build(tmp, cat)
        check(not os.path.exists(os.path.join(tmp, cat, "ads.txt")), cat + ": ads.txt removed when AdSense is off")
    shutil.rmtree(os.path.join(tmp, "monetization"))
    for cat in CATALOGS:
        build(tmp, cat)
        a, b = tree(os.path.join(REPO, cat)), tree(os.path.join(tmp, cat))
        diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        check(not diff, "%s: back to off must give the committed pages, differs: %s" % (cat, diff[:5]))
    print("everything on (paid texts, pay buttons, own prices, AdSense, theme, disclosure) and back off: OK")


if __name__ == "__main__":
    unit_tests()
    build_tests()
    print("OK: all checks passed")
