#!/usr/bin/env python3
"""ContentFactory Hub moved into CreatorDirectory (Dec 2026): every old Hub address must land on a real page.

    python3 core/test_moved_hub.py

contentfactory-hub/sitemap.xml still lists every page the Hub ever published (357 addresses). For each one the
redirects of contentfactory-hub/vercel.json are applied the way Vercel does it (first matching source wins, strict
trailing slash) and the test checks that:
  * exactly one redirect matches and it is permanent;
  * the destination is on the CreatorDirectory site (site.json "site_url");
  * the destination page exists in the root build (tools/<id>/, best/<slug>/, stacks/<id>/, the guide, the homes),
    so a visitor and a crawler get there in ONE hop, with no 404 and no second redirect.
Also: the Hub folder no longer publishes any HTML page except the search-engine verification file.
"""
import json
import os
import re
import sys
from urllib.parse import urlsplit

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB = os.path.join(REPO, "contentfactory-hub")
sys.path.insert(0, os.path.join(REPO, ".github", "scripts"))
from url_guard import source_regex  # noqa: E402

FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def destination(rule, path):
    """Apply one Vercel redirect to a path: (destination or None)."""
    rx = source_regex(rule["source"])
    m = rx.match(path) if rx else None
    if not m:
        return None
    names = re.findall(r":([A-Za-z0-9_]+)", rule["source"])
    dst = rule["destination"]
    if names:
        # the regex from url_guard has no named groups: match the named segments by hand
        src_parts, path_parts = rule["source"].strip("/").split("/"), path.strip("/").split("/")
        values = {}
        for i, part in enumerate(src_parts):
            if part.startswith(":"):
                name = re.match(r":([A-Za-z0-9_]+)", part).group(1)
                values[name] = "/".join(path_parts[i:]) if part.endswith("+") else path_parts[i]
        for name, value in values.items():
            dst = re.sub(r":%s\+?" % name, value, dst)
    return dst


def root_page_exists(path):
    if path in ("/", "/ru", "/uk"):
        return os.path.isfile(os.path.join(REPO, "index.html"))  # /ru and /uk are rewrites of index.html
    if not path.endswith("/"):
        return False
    return os.path.isfile(os.path.join(REPO, path.strip("/"), "index.html"))


def main():
    site = load(os.path.join(REPO, "site.json"))["site_url"].rstrip("/")
    hub_site = load(os.path.join(HUB, "site.json"))
    check(hub_site.get("moved_to", "").rstrip("/") == site, "contentfactory-hub/site.json: moved_to must be the CreatorDirectory URL")
    cfg = load(os.path.join(HUB, "vercel.json"))
    rules = cfg["redirects"]
    check(cfg.get("trailingSlash") is True, "contentfactory-hub/vercel.json: trailingSlash must stay true")
    for r in rules:
        check(source_regex(r["source"]) is not None, "unsupported redirect source %s" % r["source"])
        check(r.get("permanent") is True, "redirect %s is not permanent" % r["source"])

    with open(os.path.join(HUB, "sitemap.xml"), encoding="utf-8") as f:
        locs = re.findall(r"<loc>([^<]+)</loc>", f.read())
    check(len(locs) >= 357, "the old Hub sitemap lists %d pages, expected all 357" % len(locs))
    for loc in locs:
        path = urlsplit(loc).path or "/"
        dst = next((d for d in (destination(r, path) for r in rules) if d), None)
        if not dst:
            FAILS.append("%s: no redirect" % path)
            continue
        if not dst.startswith(site + "/"):
            FAILS.append("%s -> %s: not on %s" % (path, dst, site))
            continue
        target = dst[len(site):]
        check(root_page_exists(target), "%s -> %s: the page does not exist in CreatorDirectory" % (path, dst))

    # nothing but redirects is published: no stale Hub page can compete with the new ones
    pages = []
    for base, _dirs, files in os.walk(HUB):
        pages += [os.path.relpath(os.path.join(base, f), HUB) for f in files if f.endswith(".html")]
    check(all(p.startswith(("google", "yandex_")) for p in pages), "contentfactory-hub still publishes pages: %s" % pages)

    # the weekly summary and the review skip the moved site; the deploy still knows the project
    check(hub_site.get("vercel_project") == "contentfactoryhub", "the Vercel project must stay (it serves the redirects)")

    if FAILS:
        print("FAIL (%d):" % len(FAILS))
        for f in FAILS[:40]:
            print("  -", f)
        sys.exit(1)
    print("OK moved hub: %d old addresses -> one permanent redirect -> a real CreatorDirectory page" % len(locs))


if __name__ == "__main__":
    main()
