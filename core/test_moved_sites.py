#!/usr/bin/env python3
"""Catalogs merged into another one (Dec 2026): every old address must land on a real page in ONE hop.

    python3 core/test_moved_sites.py

A moved catalog is a folder whose site.json has "moved_to" (ContentFactory Hub -> CreatorDirectory, KiddoLearn Online
-> TaleNook). Its sitemap.xml still lists every page it ever published. For each address the redirects of the folder's
vercel.json are applied the way Vercel does it (first matching source wins, strict trailing slash) and the test checks:
  * a redirect matches and it is permanent;
  * the destination is on the "moved_to" site;
  * the destination page exists in that catalog's build (no 404, no second redirect).
Also: the moved folder publishes no HTML page except the search-engine verification files, keeps its Vercel project,
and the test itself fails when a redirect is missing (self-check with a broken copy of the rules).
"""
import json
import os
import re
import sys
from urllib.parse import urlsplit

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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


def target_folder(moved_to):
    """Repository folder that builds the site at moved_to ("" = the root CreatorDirectory)."""
    if load(os.path.join(REPO, "site.json"))["site_url"].rstrip("/") == moved_to:
        return ""
    for d in sorted(os.listdir(REPO)):
        p = os.path.join(REPO, d, "site.json")
        if os.path.isfile(p) and load(p).get("site_url", "").rstrip("/") == moved_to and not load(p).get("moved_to"):
            return d
    return None


def page_exists(folder, path):
    base = os.path.join(REPO, folder)
    if folder == "" and path in ("/", "/ru", "/uk"):
        return os.path.isfile(os.path.join(base, "index.html"))  # root: /ru and /uk are rewrites of index.html
    return path.endswith("/") and os.path.isfile(os.path.join(base, path.strip("/"), "index.html"))


def check_moved(folder, rules=None):
    """Problems of one moved folder (empty list = every old address lands on a real page)."""
    fails = []
    root = os.path.join(REPO, folder)
    cfg_site = load(os.path.join(root, "site.json"))
    moved_to = cfg_site["moved_to"].rstrip("/")
    target = target_folder(moved_to)
    if target is None:
        return ["%s: moved_to %s is not built by any folder of this repository" % (folder, moved_to)]
    cfg = load(os.path.join(root, "vercel.json"))
    rules = cfg["redirects"] if rules is None else rules
    if cfg.get("trailingSlash") is not True:
        fails.append("%s/vercel.json: trailingSlash must stay true" % folder)
    for r in rules:
        if source_regex(r["source"]) is None:
            fails.append("%s: unsupported redirect source %s" % (folder, r["source"]))
        if r.get("permanent") is not True:
            fails.append("%s: redirect %s is not permanent" % (folder, r["source"]))
    with open(os.path.join(root, "sitemap.xml"), encoding="utf-8") as f:
        locs = re.findall(r"<loc>([^<]+)</loc>", f.read())
    if len(locs) < 50:
        fails.append("%s: the old sitemap lists only %d pages - keep the full sitemap of the moved site" % (folder, len(locs)))
    for loc in locs:
        path = urlsplit(loc).path or "/"
        dst = next((d for d in (destination(r, path) for r in rules) if d), None)
        if not dst:
            fails.append("%s %s: no redirect" % (folder, path))
        elif not dst.startswith(moved_to + "/"):
            fails.append("%s %s -> %s: not on %s" % (folder, path, dst, moved_to))
        elif not page_exists(target, dst[len(moved_to):]):
            fails.append("%s %s -> %s: the page does not exist" % (folder, path, dst))
    pages = []
    for base, _dirs, files in os.walk(root):
        pages += [os.path.relpath(os.path.join(base, f), root) for f in files if f.endswith(".html")]
    if not all(p.startswith(("google", "yandex_")) for p in pages):
        fails.append("%s still publishes pages: %s" % (folder, pages))
    if not cfg_site.get("vercel_project"):
        fails.append("%s: the Vercel project must stay (it serves the redirects)" % folder)
    if cfg_site.get("engine"):
        fails.append("%s: a moved folder is not built any more - remove \"engine\"" % folder)
    return fails, len(locs)


def moved_folders():
    out = []
    for d in sorted(os.listdir(REPO)):
        p = os.path.join(REPO, d, "site.json")
        if not d.startswith(".") and os.path.isfile(p) and load(p).get("moved_to"):
            out.append(d)
    return out


def main():
    folders = moved_folders()
    check({"contentfactory-hub", "kids-online-classes"} <= set(folders), "both merged catalogs are marked moved: %s" % folders)
    for folder in folders:
        res = check_moved(folder)
        if isinstance(res, list):
            FAILS.extend(res)
            continue
        fails, n = res
        FAILS.extend(fails)
        if not fails:
            print("OK %s: %d old addresses -> one permanent redirect -> a real page" % (folder, n))
            # self-check: dropping the last specific rule must be noticed
            rules = load(os.path.join(REPO, folder, "vercel.json"))["redirects"]
            broken = [r for r in rules if ":" not in r["source"]][1:] + [r for r in rules if ":" in r["source"]][1:]
            res2 = check_moved(folder, broken)
            check(isinstance(res2, tuple) and res2[0], "%s: the test does not notice missing redirects" % folder)
    if FAILS:
        print("FAIL (%d):" % len(FAILS))
        for f in FAILS[:40]:
            print("  -", f)
        sys.exit(1)
    print("ALL OK")


if __name__ == "__main__":
    main()
