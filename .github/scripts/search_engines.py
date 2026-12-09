#!/usr/bin/env python3
"""Search engines for every published catalog: IndexNow, Google Search Console, Yandex Webmaster.

A published catalog is a top-level folder whose site.json has "vercel_project" and "site_url".
The repository root (CreatorDirectory, SITE_URL) is included for Google / Yandex registration;
its IndexNow pings stay in indexnow_submit.py / indexnow.yml.

    python search_engines.py prepare              # IndexNow key files + Google / Yandex verification files
    python search_engines.py register --wait 600  # verify sites, add the owner, add sitemaps
    python search_engines.py indexnow --since SHA # ping IndexNow with pages changed since SHA
    python search_engines.py indexnow --all       # ping IndexNow with every sitemap URL

Optional secrets (a missing one simply skips that engine):
    GOOGLE_SA_JSON          service account key (JSON) with Search Console API + Site Verification API enabled
    GSC_OWNER_EMAIL         your Google account; it becomes an owner, so the sites show up in your Search Console
    YANDEX_WEBMASTER_TOKEN  OAuth token with webmaster:hostinfo + webmaster:verify

prepare writes files only; the workflow commits them, Vercel deploys, then register waits until
the files are live and asks Google / Yandex to check them. Every step is idempotent.
Never fails the workflow because of one site: problems are reported and the next site is processed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlparse

ROOT = os.path.abspath(os.environ.get("REPO_ROOT", os.path.join(os.path.dirname(__file__), "..", "..")))
ROOT_SITE = (os.environ.get("SITE_URL") or "https://creator-directory-chi.vercel.app").rstrip("/")
INDEXNOW = os.environ.get("INDEXNOW_ENDPOINT", "https://api.indexnow.org/indexnow")
GSV = os.environ.get("GOOGLE_SV_API", "https://www.googleapis.com/siteVerification/v1").rstrip("/")
GSC = os.environ.get("GOOGLE_SC_API", "https://www.googleapis.com/webmasters/v3").rstrip("/")
YWM = os.environ.get("YANDEX_WEBMASTER_API", "https://api.webmaster.yandex.net/v4").rstrip("/")
POLL = float(os.environ.get("POLL_SECONDS", "15"))
INDEXNOW_RETRIES = int(os.environ.get("INDEXNOW_RETRIES", "4"))
INDEXNOW_RETRY_WAIT = float(os.environ.get("INDEXNOW_RETRY_WAIT", "60"))
MAX_URLS = 10000
GOOGLE_SCOPES = ["https://www.googleapis.com/auth/siteverification", "https://www.googleapis.com/auth/webmasters"]

REPORT: list[str] = []
WRITTEN: list[str] = []


def note(msg: str, warn: bool = False) -> None:
    """Print and keep for the Telegram / step summary report."""
    print(("::warning::" if warn else "") + msg, flush=True)
    REPORT.append(("⚠️ " if warn else "") + msg)


class HttpError(Exception):
    def __init__(self, status: int, body: str, where: str = ""):
        super().__init__("HTTP %s: %s" % (status, body[:300]))
        self.status = status
        self.body = body
        self.where = where  # "POST /verification" etc., for the report


RETRY_5XX = [float(x) for x in os.environ.get("RETRY_5XX", "5,20").split(",") if x]


def http(method: str, url: str, body=None, headers: dict | None = None, timeout: float = 60):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    if data is None and method in ("POST", "PUT", "PATCH"):
        data = b""  # sends Content-Length: 0; without it some API gateways wait for a body and answer 504
    h = {"Accept": "application/json", "User-Agent": "catalog-search-engines/1.0"}
    h.update(headers or {})
    if body is not None:
        h["Content-Type"] = "application/json; charset=utf-8"
    for attempt in range(len(RETRY_5XX) + 1):
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                status = resp.status
            break
        except urllib.error.HTTPError as exc:
            tail = "/".join(urlparse(url).path.rstrip("/").split("/")[-1:])
            err = HttpError(exc.code, exc.read().decode("utf-8", "replace"), "%s …/%s" % (method, tail))
            if exc.code >= 500 and attempt < len(RETRY_5XX):
                print("  %s %s -> HTTP %s, retry in %ss" % (method, url.split("?")[0], exc.code, RETRY_5XX[attempt]), flush=True)
                time.sleep(RETRY_5XX[attempt])
                continue
            raise err from None
    text = raw.strip()
    if text.startswith("{") or text.startswith("["):
        try:
            return status, json.loads(text)
        except ValueError:
            pass
    return status, raw


# ---------------------------------------------------------------- sites and files

def find_sites(only: str = "", with_root: bool = True) -> list[dict]:
    out = []
    if with_root and only in ("", "."):
        out.append({"folder": "", "name": "creator-directory", "url": ROOT_SITE})
    if only == ".":
        return out
    for d in sorted(os.listdir(ROOT)):
        path = os.path.join(ROOT, d, "site.json")
        if d.startswith(".") or not os.path.isfile(path) or (only and only != d):
            continue
        try:
            cfg = json.load(open(path, encoding="utf-8"))
        except ValueError as exc:
            note("%s: site.json не читается (%s)" % (d, exc), warn=True)
            continue
        url = (cfg.get("site_url") or "").strip().rstrip("/")
        if cfg.get("vercel_project") and url.startswith(("https://", "http://")):
            out.append({"folder": d, "name": d, "url": url})
    return out


def fpath(site: dict, name: str) -> str:
    return os.path.join(ROOT, site["folder"], name)


def write_file(site: dict, name: str, content: str) -> bool:
    """Create or fix a verification file. Returns True when the file changed."""
    p = fpath(site, name)
    if os.path.isfile(p) and open(p, encoding="utf-8").read() == content:
        return False
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    WRITTEN.append(os.path.relpath(p, ROOT))
    return True


def file_is_live(url: str, expect: str) -> bool:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "catalog-search-engines/1.0", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status == 200 and expect in resp.read().decode("utf-8", "replace")
    except Exception:
        return False


def wait_live(url: str, expect: str, deadline: float) -> bool:
    while True:
        if file_is_live(url, expect):
            return True
        if time.time() >= deadline:
            return False
        print("  waiting for %s to go live…" % url, flush=True)
        time.sleep(min(POLL, max(1.0, deadline - time.time())))


def sitemap_urls(site: dict) -> list[str]:
    p = fpath(site, "sitemap.xml")
    if not os.path.isfile(p):
        return []
    return re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", open(p, encoding="utf-8").read())


# ---------------------------------------------------------------- IndexNow

def find_key(site: dict) -> str:
    d = fpath(site, "")
    for f in sorted(os.listdir(d)):
        m = re.fullmatch(r"([0-9a-f]{32})\.txt", f)
        if m and open(os.path.join(d, f), encoding="utf-8").read().strip() == m.group(1):
            return m.group(1)
    return ""


def ensure_key(site: dict) -> str:
    key = find_key(site)
    if not key:
        key = secrets.token_hex(16)
        write_file(site, key + ".txt", key)
        note("%s: создан ключ IndexNow %s.txt" % (site["name"], key))
    return key


def changed_urls(site: dict, since: str) -> list[str]:
    locs = sitemap_urls(site)
    by_path = {}
    for u in locs:
        p = urlparse(u).path or "/"
        by_path[p] = u
        by_path[p.rstrip("/") or "/"] = u
    try:
        out = subprocess.run(["git", "diff", "--name-only", "%s..HEAD" % since, "--", site["folder"] or "."],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (subprocess.CalledProcessError, OSError) as exc:
        print("git diff failed (%s); sending the whole sitemap of %s" % (getattr(exc, "stderr", exc), site["name"]))
        return locs
    urls: list[str] = []
    prefix = site["folder"] + "/" if site["folder"] else ""
    for line in out.splitlines():
        rel = line.strip()[len(prefix):]
        if not rel.endswith("index.html"):
            continue
        p = "/" + rel[: -len("index.html")]
        u = by_path.get(p) or by_path.get(p.rstrip("/") or "/")
        if u and u not in urls:
            urls.append(u)
    return urls


def indexnow_submit(site: dict, key: str, urls: list[str]) -> bool:
    host = urlparse(site["url"]).netloc
    ok = True
    for i in range(0, len(urls), MAX_URLS):
        chunk = urls[i:i + MAX_URLS]
        payload = {"host": host, "key": key, "keyLocation": "%s/%s.txt" % (site["url"], key), "urlList": chunk}
        print("IndexNow: %d URL(s) for %s" % (len(chunk), host), flush=True)
        for attempt in range(1, INDEXNOW_RETRIES + 1):
            try:
                status, _ = http("POST", INDEXNOW, payload)
                print("  HTTP %s (200/202 = accepted)" % status)
                break
            except HttpError as exc:
                if exc.status in (403, 429) and attempt < INDEXNOW_RETRIES:
                    print("  HTTP %s, retry %d/%d in %ss (key file not live yet?)" % (exc.status, attempt, INDEXNOW_RETRIES - 1, INDEXNOW_RETRY_WAIT))
                    time.sleep(INDEXNOW_RETRY_WAIT)
                    continue
                note("%s: IndexNow HTTP %s" % (site["name"], exc.status), warn=True)
                ok = False
                break
            except Exception as exc:  # network problems must not break the pipeline
                note("%s: IndexNow не ответил (%s)" % (site["name"], exc), warn=True)
                ok = False
                break
    return ok


def cmd_indexnow(args) -> None:
    for site in find_sites(args.folder, with_root=False):
        key = find_key(site)
        if not key:
            print("%s: no IndexNow key file yet, run 'prepare' first" % site["name"])
            continue
        urls = sitemap_urls(site) if args.all else changed_urls(site, args.since)
        if not urls:
            print("%s: no page changes" % site["name"])
            continue
        if args.dry_run:
            print("%s: would send %d URL(s): %s" % (site["name"], len(urls), ", ".join(urls[:5])))
            continue
        if indexnow_submit(site, key, urls) and args.all:
            note("%s: IndexNow — отправлено страниц: %d" % (site["name"], len(urls)))


# ---------------------------------------------------------------- Google

class Google:
    def __init__(self, sa_json: str, owner: str = ""):
        self.owner = owner.strip().lower()
        self.test_bearer = os.environ.get("GOOGLE_TEST_BEARER", "")
        self.creds = None
        if not self.test_bearer:
            from google.oauth2 import service_account  # pip install google-auth requests
            self.creds = service_account.Credentials.from_service_account_info(json.loads(sa_json), scopes=GOOGLE_SCOPES)
        self._resources = None

    def headers(self) -> dict:
        if self.test_bearer:
            return {"Authorization": "Bearer " + self.test_bearer}
        if not self.creds.valid:
            from google.auth.transport.requests import Request
            self.creds.refresh(Request())
        return {"Authorization": "Bearer " + self.creds.token}

    def call(self, method, url, body=None):
        return http(method, url, body, self.headers())[1]

    def resources(self) -> dict:
        if self._resources is None:
            items = (self.call("GET", GSV + "/webResource") or {}).get("items", [])
            self._resources = {i["site"]["identifier"]: i for i in items if i.get("site", {}).get("type") == "SITE"}
        return self._resources

    def token(self, url: str) -> str:
        body = {"site": {"type": "SITE", "identifier": url}, "verificationMethod": "FILE"}
        return self.call("POST", GSV + "/token", body)["token"]

    def prepare(self, site: dict) -> None:
        url = site["url"] + "/"
        if url in self.resources():
            return
        name = self.token(url)
        if write_file(site, name, "google-site-verification: %s" % name):
            note("%s: Google — создан файл подтверждения %s" % (site["name"], name))

    def register(self, site: dict, deadline: float) -> None:
        url = site["url"] + "/"
        res = self.resources().get(url)
        if not res:
            name = self.token(url)
            if not os.path.isfile(fpath(site, name)):
                note("%s: Google — файла %s нет в репозитории, запустите workflow ещё раз" % (site["name"], name), warn=True)
                return
            if not wait_live(url + name, "google-site-verification", deadline):
                note("%s: Google — файл %s ещё не на сайте, проверка будет при следующем запуске" % (site["name"], name), warn=True)
                return
            res = self.call("POST", GSV + "/webResource?verificationMethod=FILE", {"site": {"type": "SITE", "identifier": url}})
            self.resources()[url] = res
            note("%s: Google — сайт подтверждён" % site["name"])
        owners = [o.lower() for o in res.get("owners", [])]
        if self.owner and self.owner not in owners:
            body = {"site": res["site"], "owners": res.get("owners", []) + [self.owner]}
            rid = res.get("id") or quote(url, safe="")
            try:
                res = self.call("PUT", GSV + "/webResource/" + quote(rid, safe=""), body)
            except HttpError as exc:
                if exc.status != 404:
                    raise
                res = self.call("PUT", GSV + "/webResource/" + rid, body)
            self.resources()[url] = res
            note("%s: Google — %s добавлен владельцем" % (site["name"], self.owner))
        site_id = quote(url, safe="")
        http("PUT", GSC + "/sites/" + site_id, None, self.headers())
        sitemap = site["url"] + "/sitemap.xml"
        listed = [s.get("path") for s in (self.call("GET", GSC + "/sites/%s/sitemaps" % site_id) or {}).get("sitemap", [])]
        if sitemap not in listed:
            http("PUT", GSC + "/sites/%s/sitemaps/%s" % (site_id, quote(sitemap, safe="")), None, self.headers())
            note("%s: Google — отправлена карта сайта" % site["name"])


# ---------------------------------------------------------------- Yandex Webmaster

def yandex_html(uin: str) -> str:
    return ('<html>\n<head>\n<meta http-equiv="Content-Type" content="text/html; charset=UTF-8">\n</head>\n'
            '<body>Verification: %s</body>\n</html>\n' % uin)


class Yandex:
    def __init__(self, token: str, fallback: bool = False):
        self.fallback = fallback
        self.h = {"Authorization": "OAuth " + token.strip()}
        self.uid = None
        self._hosts = None

    def call(self, method, path, body=None):
        return http(method, YWM + path, body, self.h)[1]

    def user(self) -> str:
        if self.uid is None:
            self.uid = str(self.call("GET", "/user")["user_id"])
        return self.uid

    def hosts(self) -> dict:
        if self._hosts is None:
            items = (self.call("GET", "/user/%s/hosts" % self.user()) or {}).get("hosts", [])
            self._hosts = {(h.get("ascii_host_url") or "").rstrip("/"): h["host_id"] for h in items}
        return self._hosts

    def host(self, url: str, site_name: str) -> str:
        hid = self.hosts().get(url)
        if hid:
            return hid
        try:
            hid = self.call("POST", "/user/%s/hosts" % self.user(), {"host_url": url})["host_id"]
            note("%s: Яндекс — сайт добавлен в Вебмастер" % site_name)
        except HttpError as exc:
            if exc.status != 409:
                raise
            self._hosts = None
            hid = self.hosts().get(url)
            if not hid:
                raise
        self.hosts()[url] = hid
        return hid

    def path(self, hid: str, tail: str = "") -> str:
        return "/user/%s/hosts/%s%s" % (self.user(), quote(hid, safe=""), tail)

    def verification(self, hid: str) -> dict:
        return self.call("GET", self.path(hid, "/verification"))

    def prepare(self, site: dict) -> None:
        v = self.verification(self.host(site["url"], site["name"]))
        if v.get("verification_state") == "VERIFIED":
            return
        name = "yandex_%s.html" % v["verification_uin"]
        if write_file(site, name, yandex_html(v["verification_uin"])):
            note("%s: Яндекс — создан файл подтверждения %s" % (site["name"], name))

    def register(self, site: dict, deadline: float) -> None:
        hid = self.host(site["url"], site["name"])
        v = self.verification(hid)
        if v.get("verification_state") != "VERIFIED":
            uin = v["verification_uin"]
            name = "yandex_%s.html" % uin
            if not os.path.isfile(fpath(site, name)):
                note("%s: Яндекс — файла %s нет в репозитории, запустите workflow ещё раз" % (site["name"], name), warn=True)
                return
            if not wait_live("%s/%s" % (site["url"], name), "Verification: " + uin, deadline):
                note("%s: Яндекс — файл %s ещё не на сайте, проверка будет при следующем запуске" % (site["name"], name), warn=True)
                return
            if v.get("verification_state") != "IN_PROGRESS":
                try:
                    self.call("POST", self.path(hid, "/verification?verification_type=HTML_FILE"))
                except HttpError as exc:
                    if exc.status < 500:
                        raise
                    # the check may still run on Yandex's side after a gateway timeout: look at the state below
                    print("  verification request: HTTP %s, checking the state anyway" % exc.status, flush=True)
            v = {}
            for _ in range(12):
                v = self.verification(hid)
                if v.get("verification_state") not in ("IN_PROGRESS", "NONE"):
                    break
                time.sleep(min(POLL, 10))
            state = v.get("verification_state")
            if state != "VERIFIED":
                fail = v.get("fail_info") or {}
                why = " (%s: %s)" % (fail.get("reason", ""), fail.get("message", "")) if fail else ""
                note("%s: Яндекс — проверка прав: %s%s, повторю при следующем запуске" % (site["name"], state, why), warn=True)
                return
            note("%s: Яндекс — права подтверждены" % site["name"])
        sitemap = site["url"] + "/sitemap.xml"
        listed = [s.get("sitemap_url") for s in (self.call("GET", self.path(hid, "/user-added-sitemaps")) or {}).get("sitemaps", [])]
        if sitemap not in listed:
            try:
                self.call("POST", self.path(hid, "/user-added-sitemaps"), {"url": sitemap})
                note("%s: Яндекс — отправлена карта сайта" % site["name"])
            except HttpError as exc:
                if exc.status >= 500:
                    # Yandex switched the Sitemap tool to read-only (Dec 2026) and asks to list sitemaps in
                    # robots.txt, which every catalog already does. Not worth a warning every week.
                    print("  %s: Yandex sitemap API unavailable (HTTP %s); robots.txt has the sitemap" % (site["name"], exc.status))
                elif exc.status != 409:  # 409 = already added
                    raise


# ---------------------------------------------------------------- commands

def engines() -> list:
    out = []
    sa = os.environ.get("GOOGLE_SA_JSON", "").strip()
    if sa or os.environ.get("GOOGLE_TEST_BEARER"):
        try:
            out.append(("Google", Google(sa, os.environ.get("GSC_OWNER_EMAIL", ""))))
            if not os.environ.get("GSC_OWNER_EMAIL", "").strip():
                note("Google: секрет GSC_OWNER_EMAIL не задан — сайты не появятся в вашем Search Console", warn=True)
        except Exception as exc:
            note("Google: ключ GOOGLE_SA_JSON не подходит (%s)" % exc, warn=True)
    else:
        print("Google: secret GOOGLE_SA_JSON is not set, skipped")
    ytok = os.environ.get("YANDEX_WEBMASTER_TOKEN", "").strip()
    mtok = os.environ.get("YANDEX_METRIKA_TOKEN", "").strip()
    if ytok:
        print("::notice::Яндекс.Вебмастер: используется секрет YANDEX_WEBMASTER_TOKEN")
        out.append(("Яндекс", Yandex(ytok)))
    elif mtok:
        # one OAuth app can hold Metrika and Webmaster rights; try the Metrika token before giving up
        print("::notice::Яндекс.Вебмастер: YANDEX_WEBMASTER_TOKEN не задан, пробую YANDEX_METRIKA_TOKEN")
        out.append(("Яндекс", Yandex(mtok, fallback=True)))
    else:
        print("::notice::Яндекс.Вебмастер: секрет YANDEX_WEBMASTER_TOKEN не задан — пропущено")
    if not (sa or os.environ.get("GOOGLE_TEST_BEARER")):
        print("::notice::Google: секрет GOOGLE_SA_JSON не задан — пропущено")
    return out


def explain(engine: str, exc: Exception) -> str:
    if isinstance(exc, HttpError):
        if exc.status == 401:
            return "токен недействителен или истёк — получите новый (docs/search-engines.md)"
        if exc.status == 403:
            return "нет доступа (HTTP 403): проверьте, что API включены и у токена есть нужные права — %s" % exc.body[:160]
        return "HTTP %s на %s: %s" % (exc.status, exc.where, exc.body[:200] or "(пустой ответ; сервис временно недоступен, повторю при следующем запуске)")
    return str(exc)[:200]


def run_engines(sites: list[dict], action: str, deadline: float = 0) -> None:
    for engine_name, eng in engines():
        for site in sites:
            try:
                if action == "prepare":
                    eng.prepare(site)
                else:
                    eng.register(site, deadline)
            except Exception as exc:
                denied = isinstance(exc, HttpError) and exc.status in (401, 403)
                if denied and getattr(eng, "fallback", False):
                    note("Яндекс: у токена YANDEX_METRIKA_TOKEN нет прав Вебмастера (HTTP %s). Нужен отдельный секрет "
                         "YANDEX_WEBMASTER_TOKEN с webmaster:hostinfo + webmaster:verify (docs/search-engines.md)" % exc.status, warn=True)
                    break
                note("%s: %s — %s" % (site["name"], engine_name, explain(engine_name, exc)), warn=True)
                if isinstance(exc, HttpError) and exc.status == 401:
                    break  # the same token fails for every site


def cmd_prepare(args) -> None:
    sites = find_sites(args.folder)
    for site in sites:
        if site["folder"]:
            ensure_key(site)
    if not args.keys_only:
        run_engines(sites, "prepare")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write("changed=%s\n" % ("true" if WRITTEN else "false"))
    print("files written: %s" % (", ".join(WRITTEN) or "none"))


def cmd_register(args) -> None:
    run_engines(find_sites(args.folder), "register", time.time() + args.wait)


def finish() -> None:
    path = os.environ.get("REPORT_FILE")
    if path:
        with open(path, "a", encoding="utf-8") as fh:  # several commands share one report per run
            fh.write("".join(r + "\n" for r in REPORT))
    if REPORT and os.environ.get("GITHUB_ACTIONS"):
        # one annotation with the whole report: readable from the run page and the check-runs API
        msg = "%0A".join(r.replace("%", "%25").replace("\r", "").replace("\n", " ") for r in REPORT)
        print("::notice title=Итог шага::" + msg)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and REPORT:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("\n".join("- " + r for r in REPORT) + "\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--folder", default="")
    p.add_argument("--keys-only", action="store_true", help="only IndexNow key files, no Google / Yandex")
    r = sub.add_parser("register")
    r.add_argument("--folder", default="")
    r.add_argument("--wait", type=float, default=600, help="seconds to wait for verification files to go live")
    i = sub.add_parser("indexnow")
    i.add_argument("--folder", default="")
    g = i.add_mutually_exclusive_group(required=True)
    g.add_argument("--since")
    g.add_argument("--all", action="store_true")
    i.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    args.folder = (args.folder or "").strip().strip("/")
    if args.cmd == "indexnow" and args.since and set(args.since) == {"0"}:
        args.since, args.all = None, True
    try:
        {"prepare": cmd_prepare, "register": cmd_register, "indexnow": cmd_indexnow}[args.cmd](args)
    finally:
        finish()
    return 0


if __name__ == "__main__":
    sys.exit(main())
