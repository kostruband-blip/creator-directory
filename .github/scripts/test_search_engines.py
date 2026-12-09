"""Offline test for search_engines.py against fake Google, Yandex Webmaster, IndexNow and a fake site.

Run: python .github/scripts/test_search_engines.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import unquote, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = tempfile.mkdtemp(prefix="se-test-")
S = {"g_res": {}, "g_sitemaps": {}, "g_sites": set(), "y_hosts": {}, "y_state": {}, "y_sitemaps": {},
     "indexnow": [], "g_verify_calls": 0}


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj=None, raw=None):
        data = raw.encode() if raw is not None else (json.dumps(obj).encode() if obj is not None else b"")
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n)) if n else {}

    def site_file(self, url):
        """Serve http://host/s/<folder>/<file> from the fake repo ('root' = repo root)."""
        p = urlparse(url).path
        parts = p.split("/", 3)  # ['', 's', folder, file]
        folder = "" if parts[2] == "root" else parts[2]
        f = os.path.join(REPO, folder, parts[3])
        return open(f, encoding="utf-8").read() if os.path.isfile(f) else None

    def do_GET(self):
        p = self.path
        if p.startswith("/s/"):
            txt = self.site_file(p)
            return self.send(200, raw=txt) if txt is not None else self.send(404, raw="no")
        if p.startswith("/g/"):
            assert self.headers["Authorization"] == "Bearer test-google", self.headers["Authorization"]
        if p == "/g/sv/webResource":
            return self.send(200, {"items": list(S["g_res"].values())})
        if p.startswith("/g/sc/sites/") and p.endswith("/sitemaps"):
            site = unquote(p[len("/g/sc/sites/"):-len("/sitemaps")])
            return self.send(200, {"sitemap": [{"path": x} for x in S["g_sitemaps"].get(site, [])]})
        if p.startswith("/y/"):
            if self.headers["Authorization"] != "OAuth test-yandex":
                return self.send(401, {"error_code": "INVALID_OAUTH_TOKEN"})
        if p == "/y/user":
            return self.send(200, {"user_id": 7})
        if p == "/y/user/7/hosts":
            return self.send(200, {"hosts": [{"host_id": h, "ascii_host_url": u + "/"} for u, h in S["y_hosts"].items()]})
        if p.startswith("/y/user/7/hosts/"):
            hid, _, tail = unquote(p[len("/y/user/7/hosts/"):]).partition("/")
            if tail == "verification":
                return self.send(200, {"verification_uin": "uin" + str(abs(hash(hid)) % 1000), "verification_state": S["y_state"][hid]})
            if tail == "user-added-sitemaps":
                return self.send(200, {"sitemaps": [{"sitemap_url": x} for x in S["y_sitemaps"].get(hid, [])]})
        self.send(404, {"path": p})

    def do_POST(self):
        p, b = self.path, self.body()
        if p == "/indexnow":
            S["indexnow"].append(b)
            return self.send(202)
        if p == "/g/sv/token":
            ident = b["site"]["identifier"]
            return self.send(200, {"method": "FILE", "token": "google%04d.html" % (abs(hash(ident)) % 10000)})
        if p == "/g/sv/webResource?verificationMethod=FILE":
            S["g_verify_calls"] += 1
            ident = b["site"]["identifier"]
            name = "google%04d.html" % (abs(hash(ident)) % 10000)
            txt = self.site_file(ident + name)
            if txt != "google-site-verification: " + name:
                return self.send(400, {"error": "file missing"})
            rid = ident.replace(":", "%3A").replace("/", "%2F")
            S["g_res"][ident] = {"id": rid, "site": {"type": "SITE", "identifier": ident}, "owners": ["bot@sa.iam"]}
            return self.send(200, S["g_res"][ident])
        if p == "/y/user/7/hosts":
            url = b["host_url"]
            hid = "http:" + urlparse(url).netloc + ":" + url.rsplit("/", 1)[-1]
            S["y_hosts"][url], S["y_state"][hid] = hid, "NONE"
            return self.send(201, {"host_id": hid})
        if p.startswith("/y/user/7/hosts/"):
            hid, _, tail = unquote(p[len("/y/user/7/hosts/"):]).partition("/")
            if tail == "verification?verification_type=HTML_FILE":
                assert self.headers.get("Content-Length") == "0", "POST without body must send Content-Length: 0"
                uin = "uin" + str(abs(hash(hid)) % 1000)
                url = next(u for u, h in S["y_hosts"].items() if h == hid)
                ok = self.site_file(url + "/yandex_%s.html" % uin) or ""
                S["y_state"][hid] = "VERIFIED" if "Verification: " + uin in ok else "VERIFICATION_FAILED"
                return self.send(202, {"verification_state": "IN_PROGRESS"})
            if tail == "user-added-sitemaps":
                assert S["y_state"][hid] == "VERIFIED"
                S["y_sitemaps"].setdefault(hid, []).append(b["url"])
                return self.send(201, {"sitemap_id": "x"})
        self.send(404, {"path": p})

    def do_PUT(self):
        p, b = self.path, self.body()
        if p.startswith("/g/sv/webResource/"):
            rid = unquote(p[len("/g/sv/webResource/"):])
            res = next(r for r in S["g_res"].values() if r["id"] == rid)
            res["owners"] = b["owners"]
            return self.send(200, res)
        if p.startswith("/g/sc/sites/"):
            rest = p[len("/g/sc/sites/"):]
            if "/sitemaps/" in rest:
                site, sm = rest.split("/sitemaps/")
                site = unquote(site)
                assert site in S["g_sites"], "sitemap before sites.add"
                S["g_sitemaps"].setdefault(site, []).append(unquote(sm))
            else:
                site = unquote(rest)
                assert site in S["g_res"], "sites.add before verification"
                S["g_sites"].add(site)
            return self.send(204)
        self.send(404, {"path": p})


def run(args, **env):
    e = dict(os.environ, REPO_ROOT=REPO, POLL_SECONDS="0.2", INDEXNOW_RETRY_WAIT="0", **env)
    for k in ("GOOGLE_SA_JSON", "GSC_OWNER_EMAIL", "YANDEX_WEBMASTER_TOKEN", "YANDEX_METRIKA_TOKEN", "GOOGLE_TEST_BEARER", "GITHUB_OUTPUT"):
        if k not in env:
            e.pop(k, None)
    r = subprocess.run([sys.executable, os.path.join(HERE, "search_engines.py")] + args, env=e,
                       capture_output=True, text=True, timeout=120)
    print(r.stdout + r.stderr)
    assert r.returncode == 0, r.returncode
    return r.stdout


def main():
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_port
    os.makedirs(os.path.join(REPO, "pets"))
    os.makedirs(os.path.join(REPO, "draft"))
    pets = base + "/s/pets"
    json.dump({"site_url": pets, "vercel_project": "pets"}, open(os.path.join(REPO, "pets", "site.json"), "w"))
    json.dump({"site_url": ""}, open(os.path.join(REPO, "draft", "site.json"), "w"))  # not published: skipped
    open(os.path.join(REPO, "pets", "sitemap.xml"), "w").write(
        "<urlset><url><loc>%s/</loc></url><url><loc>%s/ru/</loc></url></urlset>" % (pets, pets))
    open(os.path.join(REPO, "sitemap.xml"), "w").write("<urlset></urlset>")
    env = dict(SITE_URL=base + "/s/root", INDEXNOW_ENDPOINT=base + "/indexnow", GOOGLE_SV_API=base + "/g/sv",
               GOOGLE_SC_API=base + "/g/sc", YANDEX_WEBMASTER_API=base + "/y")

    # 1. no secrets: only the IndexNow key, nothing else
    out = run(["prepare"], **env)
    keys = [f for f in os.listdir(os.path.join(REPO, "pets")) if f.endswith(".txt")]
    assert len(keys) == 1 and "GOOGLE_SA_JSON is not set" in out, keys
    assert not [f for f in os.listdir(REPO) if f.endswith(".txt")], "root keeps its own IndexNow setup"

    # 2. prepare with both engines: verification files for root and pets
    secrets = dict(env, GOOGLE_TEST_BEARER="test-google", GSC_OWNER_EMAIL="Me@Gmail.com", YANDEX_WEBMASTER_TOKEN="test-yandex")
    gh_out = os.path.join(REPO, "gh_output")
    run(["prepare"], GITHUB_OUTPUT=gh_out, **secrets)
    assert "changed=true" in open(gh_out).read()
    for d in ("", "pets"):
        files = os.listdir(os.path.join(REPO, d))
        assert any(f.startswith("google") and f.endswith(".html") for f in files), files
        assert any(f.startswith("yandex_") for f in files), files
    assert len(S["y_hosts"]) == 2
    assert not os.path.exists(os.path.join(REPO, "draft", "google")), "draft must be skipped"

    # 3. register: verify, add owner, add site, sitemaps
    out = run(["register", "--wait", "5"], **secrets)
    for u in (base + "/s/root/", pets + "/"):
        assert u in S["g_sites"], S["g_sites"]
        assert "me@gmail.com" in S["g_res"][u]["owners"], S["g_res"][u]
        assert S["g_sitemaps"][u] == [u + "sitemap.xml"], S["g_sitemaps"]
    assert all(v == "VERIFIED" for v in S["y_state"].values()), S["y_state"]
    assert sorted(sum(S["y_sitemaps"].values(), [])) == sorted([base + "/s/root/sitemap.xml", pets + "/sitemap.xml"])
    assert "Google — сайт подтверждён" in out and "Яндекс — права подтверждены" in out

    # 4. second run is a no-op
    calls = S["g_verify_calls"]
    gh_out2 = os.path.join(REPO, "gh_output2")
    run(["prepare"], GITHUB_OUTPUT=gh_out2, **secrets)
    assert "changed=false" in open(gh_out2).read()
    report = os.path.join(REPO, "report.txt")
    run(["register", "--wait", "1"], REPORT_FILE=report, **secrets)
    assert open(report).read() == "", open(report).read()
    assert S["g_verify_calls"] == calls
    assert sum(len(v) for v in S["y_sitemaps"].values()) == 2

    # 5. IndexNow: every sitemap URL of the published catalog only
    run(["indexnow", "--all"], **env)
    assert len(S["indexnow"]) == 1 and S["indexnow"][0]["urlList"] == [pets + "/", pets + "/ru/"], S["indexnow"]
    assert S["indexnow"][0]["key"] + ".txt" == keys[0]

    # 6. a bad Yandex token is reported once and does not fail the run
    os.remove(report)
    out = run(["register", "--wait", "1"], REPORT_FILE=report, **dict(env, YANDEX_WEBMASTER_TOKEN="bad"))
    assert open(report).read().count("токен недействителен") == 1, open(report).read()

    # 7. fallback: a Metrika-only token is reported once with a clear hint
    os.remove(report)
    run(["register", "--wait", "1"], REPORT_FILE=report, **dict(env, YANDEX_METRIKA_TOKEN="metrika-only"))
    txt = open(report).read()
    assert txt.count("нет прав Вебмастера") == 1, txt

    # 8. fallback: a Metrika token that also has Webmaster rights works
    os.remove(report)
    run(["register", "--wait", "1"], REPORT_FILE=report, **dict(env, YANDEX_METRIKA_TOKEN="test-yandex"))
    assert "⚠️" not in open(report).read(), open(report).read()

    srv.shutdown()
    shutil.rmtree(REPO, ignore_errors=True)
    print("OK: search_engines.py passed all offline checks")


if __name__ == "__main__":
    main()
