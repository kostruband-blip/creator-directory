#!/usr/bin/env python3
"""URL guard: a pull request must not remove a published page unless a redirect keeps its address alive.

    python3 .github/scripts/url_guard.py <base ref>        e.g. origin/main

Page addresses are built from ids/slugs (/t/<id>/, /v/<id>/, ...). Search engines and visitors already know
them, so renaming an id or deleting an item turns its pages into 404s. For every page (.html) a Vercel project
publishes (same rules as vercel_deploy.py: catalog folders and the repository root, minus .vercelignore) that
exists in <base ref> but not in HEAD, the project's vercel.json must have a redirect whose "source" matches it,
e.g. {"source": "/t/old-id/", "destination": "/t/new-id/", "permanent": true}
plus the same for /ru/t/old-id/ and /uk/t/old-id/. (Avoid "/:lang(ru|uk)?/..." -> "/:lang/...": for English the
destination becomes "//t/new-id/", which browsers read as another host.)
Matching is strict, like Vercel's: with "trailingSlash": true Vercel first sends /t/old-id to /t/old-id/ and only
then looks at "redirects", so a source without the final slash ("/t/old-id") never fires there and is rejected.
Exit code 1 lists the pages that would disappear and the redirect to add.
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vercel_deploy  # noqa: E402

ROOT = vercel_deploy.ROOT


def git(*args):
    return subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True, text=True)


def source_regex(src):
    """Vercel (path-to-regexp, strict) source -> regex: /:a, /:a?, /:a*, /:a+, /:a(re), /:a(re)? and (.*) groups.
    Like Vercel, a trailing slash is not optional: "/t/x" matches /t/x only, "/t/x/" matches /t/x/ only."""
    out, i = "", 0
    tok = re.compile(r"/:([A-Za-z0-9_]+)(\([^)]*\))?([?*+])?|:([A-Za-z0-9_]+)(\([^)]*\))?([*+])?|(\([^)]*\))|([^/:(]+|/)")
    for m in tok.finditer(src):
        if m.start() != i:
            return None
        i = m.end()
        if m.group(1):
            body = "(?:%s)" % m.group(2)[1:-1] if m.group(2) else "[^/]+"
            mod = m.group(3)
            seg = "[^/]+(?:/[^/]+)*" if not m.group(2) else "%s(?:/%s)*" % (body, body)
            out += {"?": "(?:/%s)?" % body, "*": "(?:/%s)?" % seg, "+": "/" + seg}.get(mod, "/" + body)
        elif m.group(4):
            body = "(?:%s)" % m.group(5)[1:-1] if m.group(5) else "[^/]+"
            out += {"*": ".*", "+": ".+"}.get(m.group(6), body)
        elif m.group(7):
            out += "(?:%s)" % m.group(7)[1:-1]
        else:
            out += re.escape(m.group(8))
    return re.compile("^%s$" % out) if i == len(src) else None


def vercel_config(folder):
    path = os.path.join(ROOT, folder, "vercel.json") if folder else os.path.join(ROOT, "vercel.json")
    try:
        cfg = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def trailing_slash(folder):
    return vercel_config(folder).get("trailingSlash") is True


def redirects(folder):
    cfg = vercel_config(folder)
    out = []
    for r in cfg.get("redirects", []) + cfg.get("rewrites", []):
        rx = source_regex(str(r.get("source", "")))
        if rx:
            out.append(rx)
    return out


def page_url(rel):
    """Path of a published file inside its project -> URL path."""
    if rel == "index.html":
        return "/"
    if rel.endswith("/index.html"):
        return "/" + rel[:-len("index.html")]
    return "/" + rel


def removed_pages(base):
    r = git("diff", "--name-only", "--no-renames", "--diff-filter=D", base, "HEAD")
    if r.returncode != 0:
        raise SystemExit("git diff failed: %s" % r.stderr.strip())
    files = [f for f in r.stdout.splitlines() if f.endswith(".html")]
    out = []
    for proj, folder, owns in vercel_deploy.project_list():
        for f in files:
            if owns(f):
                rel = f[len(folder) + 1:] if folder else f
                if re.match(r"^(google[0-9a-f]+|yandex_[0-9a-f]+)\.html$", rel):
                    out.append((proj, folder, page_url(rel), True))  # verification file: always an error
                else:
                    out.append((proj, folder, page_url(rel), False))
    return out


def covered(url, rxs, trailing):
    """Is the published page `url` (/t/x/) still reachable through a redirect or rewrite?
    trailingSlash true: every request arrives as /t/x/, so that exact form must match.
    Otherwise /t/x/ and /t/x are both live addresses of the page; a source matching either one is accepted."""
    forms = [url] if trailing or url == "/" else [url, url.rstrip("/")]
    return any(rx.match(f) for rx in rxs for f in forms)


def main(argv):
    if len(argv) != 1:
        print(__doc__)
        return 2
    problems = []
    cache = {}
    for proj, folder, url, verification in removed_pages(argv[0]):
        rxs = cache.setdefault(folder, redirects(folder))
        if verification:
            problems.append("%s: %s is a search engine verification file - it must stay" % (proj, url))
        elif not covered(url, rxs, trailing_slash(folder)):
            problems.append("%s: %s would become 404 - add to %s/vercel.json \"redirects\": "
                            "{\"source\": \"%s\", \"destination\": \"<new address>\", \"permanent\": true}"
                            % (proj, url, folder or ".", url))
    if problems:
        print("%d published page(s) would disappear:" % len(problems))
        for p in problems:
            print("  - " + p)
        print("Ids and slugs are page addresses: keep them, or redirect the old address to the new one.")
        return 1
    print("URL guard: no published page disappears without a redirect.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
