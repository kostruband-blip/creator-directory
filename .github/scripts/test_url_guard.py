#!/usr/bin/env python3
"""Offline tests for url_guard.py: python3 .github/scripts/test_url_guard.py

Builds a throwaway git repository (root site + one catalog), deletes pages and checks the guard:
removed page without redirect -> error; exact / pattern / all-languages redirects -> OK; ignored files and
unpublished catalogs do not count; verification files must stay.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def sh(cwd, *args):
    r = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True)
    check(r.returncode == 0, " ".join(args) + ": " + r.stderr)
    return r.stdout


def write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def guard(root):
    env = dict(os.environ)
    code = ("import sys; sys.path.insert(0, %r); import vercel_deploy; vercel_deploy.ROOT = %r; "
            "import url_guard; url_guard.ROOT = %r; sys.exit(url_guard.main(['base']))" % (HERE, root, root))
    r = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, env=env)
    return r.returncode, r.stdout + r.stderr


def main():
    sys.path.insert(0, HERE)
    import url_guard
    rx = url_guard.source_regex
    check(rx("/t/old/").match("/t/old/") and not rx("/t/old").match("/t/old/"), "strict trailing slash, like Vercel")
    check(rx("/:lang(ru|uk)?/t/old/").match("/ru/t/old/") and rx("/:lang(ru|uk)?/t/old/").match("/t/old/"), "optional lang")
    check(not rx("/:lang(ru|uk)?/t/old/").match("/de/t/old/"), "lang group limits values")
    check(rx("/t/:slug*/").match("/t/a/b/") and rx("/ua/:path+/").match("/ua/x/y/"), "wildcards")
    check(not rx("/ua/:path*").match("/ua/x/") and not rx("/ua/:path+/").match("/ua/"), "wildcards are strict too")
    check(rx("/old/(.*)").match("/old/x/y/") and not rx("/t/old").match("/t/older/"), "regex group; no prefix match")

    root = tempfile.mkdtemp()
    sh(root, "git", "init", "-q", "-b", "main")
    sh(root, "git", "config", "user.email", "t@t")
    sh(root, "git", "config", "user.name", "t")
    write(root, ".vercelignore", "docs\n/cat\n/draft\n")
    write(root, "index.html", "root")
    write(root, "tools/a/index.html", "a")
    write(root, "docs/x.html", "ignored")
    write(root, "cat/site.json", json.dumps({"site_url": "https://c.example", "vercel_project": "cat"}))
    write(root, "cat/vercel.json", json.dumps({"trailingSlash": True, "redirects": []}))
    for p in ("index.html", "t/one/index.html", "t/two/index.html", "ru/t/one/index.html", "uk/t/one/index.html",
              "google0123abcd.html"):
        write(root, "cat/" + p, p)
    write(root, "draft/site.json", json.dumps({"site_url": "https://d.example"}))  # not published yet
    write(root, "draft/t/x/index.html", "x")
    sh(root, "git", "add", "-A")
    sh(root, "git", "commit", "-qm", "base")
    sh(root, "git", "branch", "base")

    code, out = guard(root)
    check(code == 0, "nothing removed: " + out)

    for p in ("cat/t/one/index.html", "cat/ru/t/one/index.html", "cat/uk/t/one/index.html", "docs/x.html", "draft/t/x/index.html"):
        os.remove(os.path.join(root, p))
    sh(root, "git", "commit", "-qam", "remove one")
    code, out = guard(root)
    check(code == 1 and out.count("would become 404") == 3, "3 language pages of a removed item: " + out)
    check("docs/x.html" not in out and "/t/x/" not in out, "ignored files / unpublished catalogs do not count: " + out)

    write(root, "cat/vercel.json", json.dumps({"trailingSlash": True, "redirects": [
        {"source": "/:lang(ru|uk)?/t/one", "destination": "/:lang/t/two/", "permanent": True}]}))
    sh(root, "git", "commit", "-qam", "redirect without slash")
    code, out = guard(root)
    check(code == 1 and out.count("would become 404") == 3 and '"source": "/t/one/"' in out,
          "trailingSlash true: a source without the final slash never fires on Vercel: " + out)

    write(root, "cat/vercel.json", json.dumps({"trailingSlash": True, "redirects": [
        {"source": "/t/one/", "destination": "/t/two/", "permanent": True}]}))
    sh(root, "git", "commit", "-qam", "redirect en")
    code, out = guard(root)
    check(code == 1 and out.count("would become 404") == 2 and "/ru/t/one/" in out, "only EN redirected: " + out)

    write(root, "cat/vercel.json", json.dumps({"trailingSlash": True, "redirects": [
        {"source": "/:lang(ru|uk)?/t/one/", "destination": "/:lang/t/two/", "permanent": True}]}))
    sh(root, "git", "commit", "-qam", "redirect all")
    code, out = guard(root)
    check(code == 0, "all languages redirected: " + out)

    os.remove(os.path.join(root, "cat/google0123abcd.html"))
    os.remove(os.path.join(root, "tools/a/index.html"))
    sh(root, "git", "commit", "-qam", "remove more")
    code, out = guard(root)
    check(code == 1 and "verification file" in out and "creator-directory: /tools/a/" in out, "root page + verification: " + out)
    print("OK: url_guard catches removed pages, accepts redirects, ignores unpublished files")


if __name__ == "__main__":
    main()
