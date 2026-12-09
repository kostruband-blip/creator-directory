#!/usr/bin/env python3
"""Offline tests of the config-driven catalog engine (core/catalog.py): python3 core/test_catalog.py

1. core/example validates and builds: pages in 3 languages, collections, item pages, sitemap, assets, vercel.json.
2. Building twice gives the same files; only the 3 source files are needed (a catalog without code).
3. The validator catches typical mistakes (unknown field, bad value, missing translation, small collection, ...).
4. Monetization profiles work on config-driven catalogs (passive: no form, ads; paid: pay buttons).
5. --new creates a folder that validates; --all finds folders with "engine": "core".
6. If node + jsdom are available: core/test_catalog_js.js checks app.js against the prerendered pages.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(REPO)
from core import catalog  # noqa: E402

EXAMPLE = os.path.join(REPO, "core", "example")


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def tree(root):
    out = {}
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in fn:
            with open(os.path.join(dp, f), "rb") as fh:
                out[os.path.relpath(os.path.join(dp, f), root)] = fh.read()
    return out


def copy_example(tmp, name="demo"):
    dest = os.path.join(tmp, name)
    shutil.copytree(EXAMPLE, dest)
    return dest


def edit(folder, name, fn):
    p = os.path.join(folder, name)
    data = json.loads(read(p))
    fn(data)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def build(folder):
    r = subprocess.run([sys.executable, os.path.join(REPO, "core", "catalog.py"), folder], capture_output=True, text=True)
    check(r.returncode == 0, "build failed:\n" + r.stdout + r.stderr)
    return r.stdout


def build_tests(tmp):
    d = copy_example(tmp)
    check(sorted(os.listdir(d)) == ["i18n.json", "items.json", "site.json"], "the example is only three files")
    out = build(d)
    check("8 items, 3 collections" in out, out)
    items = json.loads(read(os.path.join(d, "items.json")))["items"]
    for lang, pre in (("en", ""), ("ru", "ru/"), ("uk", "uk/")):
        home = read(os.path.join(d, pre + "index.html"))
        check('<html lang="%s">' % lang in home, lang + ": html lang")
        check(home.count('<article class="card') == len(items), lang + ": every item has a card on the home page")
        check('hreflang="x-default"' in home and 'id="applyDlg"' in home and 'id="add"' in home, lang + ": hreflang + form")
        for x in items:
            check(os.path.isfile(os.path.join(d, pre + "t", x["id"], "index.html")), "%s: item page %s" % (lang, x["id"]))
        for c in ("learn-to-code-free", "with-certificate", "completely-free"):
            check(os.path.isfile(os.path.join(d, pre + "best", c, "index.html")), "%s: collection %s" % (lang, c))
    en = read(os.path.join(d, "index.html"))
    check(not re.search("[\u0400-\u04ff]", en), "EN home page is Latin only")
    check('"@type": "FAQPage"' in en, "FAQ JSON-LD from i18n faq")
    check(en.index("/t/khan-academy/") < en.index("/t/codecademy/"), "featured item first")
    page = read(os.path.join(d, "t", "freecodecamp", "index.html"))
    check("<dt>Format</dt><dd>Practice</dd>" in page and "<dt>Certificate</dt><dd>Yes</dd>" in page, "item facts from fields")
    check('<dt>Cost</dt><dd>Free</dd>' in page and 'href="/best/learn-to-code-free/"' in page, "text field fact + collection link")
    check('"@type": "WebSite"' in page and '"url": "https://www.freecodecamp.org/"' in page, "item JSON-LD uses schema_type")
    check("<title>freeCodeCamp: Practice</title>" in page, "item title from tTitle {name}: {cat}")
    ru = read(os.path.join(d, "ru", "t", "freecodecamp", "index.html"))
    check("<dt>Сертификат</dt><dd>Да</dd>" in ru and "Интерактивная программа" in ru, "RU item page")
    coll = read(os.path.join(d, "best", "with-certificate", "index.html"))
    n_cert = sum(1 for x in items if x["certificate"])
    check(coll.count('<article class="card') == n_cert, "collection = items matching its rule")
    sm = read(os.path.join(d, "sitemap.xml"))
    check(sm.count("<url>") == 3 * (1 + 3 + len(items)), "sitemap: every page in 3 languages")
    check(read(os.path.join(d, "robots.txt")).endswith("Sitemap: https://example-catalog.vercel.app/sitemap.xml\n"), "robots.txt")
    check(read(os.path.join(d, "assets", "app.js")) == read(os.path.join(REPO, "core", "assets", "app.js")), "shared app.js copied")
    check("#1f6f54" in read(os.path.join(d, "assets", "favicon.svg")), "favicon in the theme colour")
    check("<style>:root{--accent:#1f6f54;" in en, "theme CSS variables")
    vj = json.loads(read(os.path.join(d, "vercel.json")))
    check(vj["git"]["deploymentEnabled"] is False and vj["trailingSlash"] is True, "vercel.json: Git deployments off")
    data = read(os.path.join(d, "assets", "data-en.js"))
    check(data.startswith("/* generated by build_site.py - do not edit */\nwindow.CAT="), "data-en.js")
    before = tree(d)
    build(d)
    check(tree(d) == before, "building twice gives identical files")
    # removed item -> its pages disappear (generated folders are wiped)
    edit(d, "items.json", lambda x: x["items"].pop())
    build(d)
    check(not os.path.exists(os.path.join(d, "t", "codecademy")), "pages of a removed item are deleted")
    print("example catalog: build, pages, facts, collections, sitemap, assets, idempotent: OK")
    return d


def validator_tests(tmp):
    cases = [
        ("items.json", lambda x: x["items"][0].update(color="red"), "unknown fields ['color']"),
        ("items.json", lambda x: x["items"][0].update(type="book"), "type must be one of"),
        ("items.json", lambda x: x["items"][0].update(subjects=[]), "subjects must be a non-empty list"),
        ("items.json", lambda x: x["items"][0].update(certificate="yes"), "certificate must be true, false or null"),
        ("items.json", lambda x: x["items"][0].pop("price_ru"), "price_en / _ru / _uk"),
        ("items.json", lambda x: x["items"][0].update(name="Хан Академия"), "must not contain Cyrillic"),
        ("items.json", lambda x: x["items"][1].update(id=x["items"][0]["id"]), "duplicate id"),
        ("items.json", lambda x: x["items"][1].update(url="http://x.example/"), "url must start with https://"),
        ("items.json", lambda x: x["items"][0].update(desc_uk="Короткий опис, але з ы для перевірки мови тексту"), "Russian-only letters"),
        ("items.json", lambda x: x["items"][0].update(plan="vip"), "plan must be free / fast / top"),
        ("i18n.json", lambda x: x["ru"]["fields"]["type"]["values"].pop("app"), "fields.type.values missing ['app']"),
        ("i18n.json", lambda x: x["uk"]["collections"].pop("with-certificate"), "collections.with-certificate needs name"),
        ("i18n.json", lambda x: x["en"].update(heroSub="Каталог"), "English texts must not contain Cyrillic"),
        ("i18n.json", lambda x: x["en"].pop("brand"), "missing text 'brand'"),
        ("site.json", lambda x: x["collections"].append({"id": "lang-apps", "rule": {"subjects": "languages"}}), "need 3+"),
        ("site.json", lambda x: x["collections"].append({"id": "bad", "rule": {"price": "x"}}), "text fields cannot be used"),
        ("site.json", lambda x: x["fields"][2].update(filter="chips"), "only one field can use filter"),
        ("site.json", lambda x: x["fields"][0].update(kind="number"), "kind must be one of"),
        ("site.json", lambda x: x["fields"].append({"id": "name", "kind": "text"}), "id must be lowercase"),
        ("site.json", lambda x: x["items"].update(path="assets"), "items.path"),
        ("site.json", lambda x: x.update(engine="custom"), '"engine" must be "core"'),
        ("site.json", lambda x: x.update(colour="red"), "unknown keys ['colour']"),
    ]
    for i, (name, fn, want) in enumerate(cases):
        d = copy_example(tmp, "bad%d" % i)
        edit(d, name, fn)
        errors = catalog.validate(d)
        check(any(want in e for e in errors), "validator must report '%s', got %s" % (want, errors[:3]))
        r = subprocess.run([sys.executable, os.path.join(REPO, "core", "catalog.py"), d], capture_output=True, text=True)
        check(r.returncode == 1 and not os.path.exists(os.path.join(d, "index.html")), "invalid data must not build (%s)" % want)
    check(catalog.validate(EXAMPLE) == [], "core/example is valid")
    print("validator: %d kinds of mistakes caught, nothing built from invalid data: OK" % len(cases))


def money_tests(tmp):
    d = copy_example(tmp, "passive")
    edit(d, "site.json", lambda x: x.update(monetization={"enabled": True, "profile": "passive",
                                                          "adsense": {"client": "ca-pub-1234567890123456"}}))
    build(d)
    for rel in ("index.html", "ru/index.html", "t/edx/index.html", "best/completely-free/index.html"):
        page = read(os.path.join(d, rel))
        for mark in ('id="applyDlg"', 'id="add"', 'class="nav__cta"', 'class="claim"', "?apply="):
            check(mark not in page, "passive %s: %s must be removed" % (rel, mark))
        check("adsbygoogle.js?client=ca-pub-1234567890123456" in page, "passive %s: AdSense" % rel)
    check(os.path.isfile(os.path.join(d, "ads.txt")), "passive: ads.txt")

    d = copy_example(tmp, "paid")
    edit(d, "site.json", lambda x: x.update(monetization={"enabled": True, "profile": "paid", "placements": {
        "plans": {"top": {"pay": "https://pay.example/top?ref={ref}"}}}}))
    build(d)
    page = read(os.path.join(d, "t", "edx", "index.html"))
    check('href="https://pay.example/top?ref=paid%3Aedx"' in page and "apply=top" in page, "paid: pay button + claim top")
    home = read(os.path.join(d, "index.html"))
    check(home.count('class="tier') >= 3 and "Catalog leader" in home, "paid: three plans on the home page")
    print("monetization profiles on a config-driven catalog: OK")


def cli_tests(tmp):
    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    check(catalog.new_catalog("pet-shelters", repo) == 0, "--new")
    d = os.path.join(repo, "pet-shelters")
    cfg = json.loads(read(os.path.join(d, "site.json")))
    check(cfg["site_url"] == "https://pet-shelters.vercel.app" and cfg["vercel_names"] == ["pet-shelters"], "--new site.json")
    check("vercel_project" not in cfg, "--new: not published yet (publish_catalogs.yml does it after the merge)")
    check(catalog.validate(d) == [], "--new folder validates")
    check(catalog.core_catalogs(repo) == ["pet-shelters"], "--all finds config-driven catalogs")
    try:
        catalog.new_catalog("Bad Name", repo)
        check(False, "bad folder name must fail")
    except SystemExit:
        pass
    check(catalog.core_catalogs(REPO) == [] or all(catalog.validate(os.path.join(REPO, c)) == [] for c in catalog.core_catalogs(REPO)),
          "config-driven catalogs in the repository are valid")
    print("--new / --all: OK")


def js_tests(built):
    node = shutil.which("node")
    if not node:
        print("SKIP: node not found, app.js browser test not run")
        return
    r = subprocess.run([node, os.path.join(REPO, "core", "test_catalog_js.js"), built], capture_output=True, text=True)
    check(r.returncode == 0, "app.js test failed:\n" + r.stdout + r.stderr)
    print(r.stdout.strip())


if __name__ == "__main__":
    tmp = tempfile.mkdtemp()
    try:
        validator_tests(tmp)
        money_tests(tmp)
        cli_tests(tmp)
        built = os.path.join(tmp, "js")
        shutil.copytree(EXAMPLE, built)
        build(built)
        js_tests(built)
        build_tests(tmp)
    finally:
        shutil.rmtree(tmp)
    print("OK: all checks passed")
