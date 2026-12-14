#!/usr/bin/env python3
"""Weekly traffic summary of every site, sent privately to Telegram.

    python3 .github/scripts/weekly_summary.py [--dry-run] [--out DIR]

Collects (each source optional; a missing secret or an API error becomes a line in the summary):
  YANDEX_METRIKA_TOKEN    every counter the token sees: visits / visitors / pageviews of the last 7 days against the
                          7 days before, split by site domain (one counter can serve two sites), traffic sources,
                          search engines, countries, top pages and outbound clicks to partner sites (Logs API);
  GOOGLE_SA_JSON          Google Search Console: impressions / clicks / position / top queries per site;
  YANDEX_WEBMASTER_TOKEN  Yandex Webmaster: pages in the search, shows / clicks;
  (no secret)             every site is opened once: it must answer HTTP 200 without x-vercel-error.
Sends a short HTML message plus the full report as a .txt file to TELEGRAM_CHAT_ID (TELEGRAM_BOT_TOKEN).
The repository is public: numbers never go to the log, only counts of sites and error texts.
--dry-run writes message.html / report.txt into --out and sends nothing.
"""
import argparse
import collections
import csv
import datetime
import html
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

try:
    from zoneinfo import ZoneInfo
    TODAY = datetime.datetime.now(ZoneInfo("Europe/Kyiv")).date()
except Exception:  # pragma: no cover
    TODAY = datetime.date.today()

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
METRIKA = "https://api-metrika.yandex.net"
YWM = "https://api.webmaster.yandex.net/v4"
GSC = "https://www.googleapis.com/webmasters/v3"
TG_LIMIT = 3900
ERRORS = []

NAMES = {
    "creator-directory-chi.vercel.app": "CreatorDirectory",
    "contentfactoryhub.vercel.app": "ContentFactory Hub",
    "talenook.vercel.app": "TaleNook",
    "kiddolearn-online.vercel.app": "KiddoLearn",
    "wedwonders.vercel.app": "WedWonders",
    "lunnye-skazki.vercel.app": "Лунные сказки",
    "sonny-shepot.vercel.app": "Сонный Шёпот",
    "little-quest-hero.vercel.app": "Маленький Герой",
    "wonderpath-quest.vercel.app": "Тропа Чудес",
    "koshorts-hub.vercel.app": "Лендинг (профиль TikTok)",
}
# Yandex is blocked by Ukrainian providers (since 2017): browsers in Ukraine often cannot load mc.yandex.ru, so a site
# with the counter on the page may still show 0 visits. Such sites are listed calmly, not as a problem.
UA_NOTE = "код счётчика на сайте стоит; посетителей из Украины Метрика часто не видит (Яндекс там заблокирован)"
COUNTER_ON_PAGE = re.compile(r"""ym\(\s*['"]?(\d+)|tag\.js\?id=(\d+)|mc\.yandex\.\w+/watch/(\d+)""")


def day(n):
    return (TODAY - datetime.timedelta(days=n)).isoformat()


# Metrika: 7 full days up to yesterday. Search engines report with a 2-3 day delay, so their week ends 3 days ago.
WEEK = (day(7), day(1))
PREV = (day(14), day(8))
SWEEK = (day(9), day(3))
SPREV = (day(16), day(10))


def host(url):
    url = str(url or "").strip()
    if url.startswith("sc-domain:"):
        return url[len("sc-domain:"):].lower()
    if "//" not in url:
        url = "https://" + url
    h = urllib.parse.urlsplit(url).netloc.lower()
    return h[4:] if h.startswith("www.") else h


def name_of(h, fallback=""):
    return NAMES.get(h) or fallback or h


def short(d):
    return "%s.%s" % (d[8:10], d[5:7])


def span(p):
    return "%s–%s" % (short(p[0]), short(p[1]))


def http(method, url, headers=None, body=None, raw=False, timeout=90):
    data = None
    h = {"User-Agent": "weekly-site-summary/1.0"}
    h.update(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    elif method == "POST":
        data = b""
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        text = r.read().decode("utf-8", "replace")
    return text if raw else (json.loads(text) if text.strip() else {})


def err(where, e):
    if isinstance(e, urllib.error.HTTPError):
        try:
            body = e.read().decode("utf-8", "replace")[:200]
        except Exception:
            body = ""
        msg = "HTTP %s %s" % (e.code, body)
    else:
        msg = str(e)[:200]
    msg = " ".join(msg.split())
    ERRORS.append("%s: %s" % (where, msg))
    print("::warning::%s: %s" % (where, msg[:200]), flush=True)


def pct(cur, prev):
    if not prev:
        return "новое" if cur else ""
    d = round((cur - prev) * 100.0 / prev)
    return "%+d%%" % d


def arrow(cur, prev):
    if cur > prev:
        return "↑"
    if cur < prev:
        return "↓"
    return "="


# ---------------------------------------------------------------- Yandex Metrika

class Metrika:
    def __init__(self, token):
        self.h = {"Authorization": "OAuth " + token}

    def get(self, path, **params):
        return http("GET", METRIKA + path + "?" + urllib.parse.urlencode(params, doseq=True), self.h)

    def counters(self):
        return self.get("/management/v1/counters", per_page=1000).get("counters", [])

    def rows(self, cid, period, metrics, dims, limit=100, sort=None):
        q = dict(ids=cid, date1=period[0], date2=period[1], accuracy="full", lang="ru", metrics=",".join(metrics),
                 dimensions=",".join(dims), limit=limit)
        if sort:
            q["sort"] = sort
        out = []
        for r in self.get("/stat/v1/data", **q).get("data", []):
            out.append(([(x.get("id"), x.get("name")) for x in r["dimensions"]], r["metrics"]))
        return out

    def log_request(self, cid, period):
        q = urllib.parse.urlencode({"date1": period[0], "date2": period[1], "source": "hits",
                                    "fields": "ym:pv:URL,ym:pv:link,ym:pv:referer"})
        base = METRIKA + "/management/v1/counter/%s" % cid
        ev = http("GET", base + "/logrequests/evaluate?" + q, self.h).get("log_request_evaluation", {})
        if not ev.get("possible", True):
            raise RuntimeError("Logs API: запрос невозможен")
        return http("POST", base + "/logrequests?" + q, self.h)["log_request"]["request_id"]

    def log_poll(self, cid, rid):
        """None while processing, else list of (source page url, target url) outbound clicks."""
        base = METRIKA + "/management/v1/counter/%s" % cid
        req = http("GET", base + "/logrequest/%s" % rid, self.h)["log_request"]
        if req["status"] in ("created", "awaiting_retry"):
            return None
        if req["status"] != "processed":
            raise RuntimeError("Logs API status %s" % req["status"])
        out = []
        for part in req.get("parts", []):
            text = http("GET", base + "/logrequest/%s/part/%s/download" % (rid, part["part_number"]), self.h, raw=True)
            for row in csv.DictReader(io.StringIO(text), delimiter="\t"):
                if row.get("ym:pv:link") == "1":
                    out.append((row.get("ym:pv:referer", ""), row.get("ym:pv:URL", "")))
        return out

    def log_clean(self, cid, rid):
        try:
            http("POST", METRIKA + "/management/v1/counter/%s/logrequest/%s/clean" % (cid, rid), self.h)
        except Exception:
            pass


def new_site(h, counter):
    return {"host": h, "name": name_of(h), "counter": counter, "visits": 0, "users": 0, "pageviews": 0,
            "robots": 0.0, "prev_visits": 0, "prev_users": 0, "search": 0, "sources": collections.Counter(),
            "engines": collections.Counter(), "out": collections.Counter()}


def metrika_collect(token, logs_wait=900):
    m = Metrika(token)
    sites = {}
    counters = []
    for c in m.counters():
        cid = str(c["id"])
        main = host((c.get("site2") or {}).get("site") or c.get("site") or "")
        info = {"id": cid, "name": c.get("name", ""), "host": main, "code_status": c.get("code_status", ""),
                "countries": [], "pages": [], "error": ""}
        counters.append(info)
        try:
            for dims, met in m.rows(cid, WEEK, ["ym:s:visits", "ym:s:users", "ym:s:pageviews", "ym:s:robotPercentage"],
                                    ["ym:s:startURLDomain"]):
                h = host(dims[0][1] or dims[0][0]) or main
                s = sites.setdefault(h, new_site(h, cid))
                s["visits"] += int(met[0])
                s["users"] += int(met[1])
                s["pageviews"] += int(met[2])
                s["robots"] = round(met[3], 1)
            for dims, met in m.rows(cid, PREV, ["ym:s:visits", "ym:s:users"], ["ym:s:startURLDomain"]):
                h = host(dims[0][1] or dims[0][0]) or main
                s = sites.setdefault(h, new_site(h, cid))
                s["prev_visits"] += int(met[0])
                s["prev_users"] += int(met[1])
            for dims, met in m.rows(cid, WEEK, ["ym:s:visits"], ["ym:s:startURLDomain", "ym:s:lastTrafficSource"]):
                h = host(dims[0][1] or dims[0][0]) or main
                s = sites.setdefault(h, new_site(h, cid))
                s["sources"][dims[1][1] or dims[1][0] or "?"] += int(met[0])
                if dims[1][0] == "organic":
                    s["search"] += int(met[0])
            for dims, met in m.rows(cid, WEEK, ["ym:s:visits"], ["ym:s:startURLDomain", "ym:s:lastSearchEngineRoot"]):
                h = host(dims[0][1] or dims[0][0]) or main
                if dims[1][0] or dims[1][1]:
                    sites.setdefault(h, new_site(h, cid))["engines"][dims[1][1] or dims[1][0]] += int(met[0])
            info["countries"] = [(d[0][1] or d[0][0] or "?", int(v[0])) for d, v in
                                 m.rows(cid, WEEK, ["ym:s:visits"], ["ym:s:regionCountry"], 8, "-ym:s:visits")]
            info["pages"] = [(d[0][1] or d[0][0] or "?", int(v[0])) for d, v in
                             m.rows(cid, WEEK, ["ym:pv:pageviews"], ["ym:pv:URL"], 10, "-ym:pv:pageviews")]
        except Exception as e:
            info["error"] = "ошибка API"
            err("Метрика %s (%s)" % (cid, main), e)
        if main and main not in sites:
            sites[main] = new_site(main, cid)
    # outbound clicks: start every Logs API request first, then collect them together
    pending = {}
    for info in counters:
        if info["error"] or not any(s["visits"] for s in sites.values() if s["counter"] == info["id"]):
            continue
        try:
            pending[info["id"]] = m.log_request(info["id"], WEEK)
        except Exception as e:
            err("Метрика %s: переходы на сайты" % info["id"], e)
    deadline = time.time() + logs_wait
    outbound_ok = set()
    while pending and time.time() < deadline:
        for cid, rid in list(pending.items()):
            try:
                res = m.log_poll(cid, rid)
            except Exception as e:
                err("Метрика %s: переходы на сайты" % cid, e)
                m.log_clean(cid, rid)
                del pending[cid]
                continue
            if res is None:
                continue
            for ref, target in res:
                h = host(ref) or next((i["host"] for i in counters if i["id"] == cid), "")
                sites.setdefault(h, new_site(h, cid))["out"][host(target) or target] += 1
            outbound_ok.add(cid)
            m.log_clean(cid, rid)
            del pending[cid]
        if pending:
            time.sleep(10)
    for cid, rid in pending.items():
        ERRORS.append("Метрика %s: переходы на сайты не успели посчитаться" % cid)
        m.log_clean(cid, rid)
    print("Метрика: %d счётчиков, %d сайтов" % (len(counters), len(sites)), flush=True)
    return {"counters": counters, "sites": sites, "outbound_ok": sorted(outbound_ok)}


# ---------------------------------------------------------------- Google Search Console

def gsc_collect(sa_json):
    from google.oauth2 import service_account
    from google.auth.transport.requests import Request
    creds = service_account.Credentials.from_service_account_info(
        json.loads(sa_json), scopes=["https://www.googleapis.com/auth/webmasters.readonly"])
    creds.refresh(Request())
    h = {"Authorization": "Bearer " + creds.token}
    out = []
    for s in http("GET", GSC + "/sites", h).get("siteEntry", []):
        url = s["siteUrl"]
        row = {"site": url, "host": host(url)}
        q = GSC + "/sites/%s/searchAnalytics/query" % urllib.parse.quote(url, safe="")
        try:
            for key, p in (("cur", SWEEK), ("prev", SPREV)):
                r = (http("POST", q, h, {"startDate": p[0], "endDate": p[1], "dataState": "all"}).get("rows") or [{}])[0]
                row[key] = {"impressions": int(r.get("impressions", 0)), "clicks": int(r.get("clicks", 0)),
                            "position": round(r.get("position", 0), 1)}
            d = http("POST", q, h, {"startDate": SWEEK[0], "endDate": SWEEK[1], "dimensions": ["query"],
                                    "rowLimit": 5, "dataState": "all"})
            row["queries"] = [(r["keys"][0], int(r["impressions"]), int(r["clicks"])) for r in d.get("rows", [])]
        except Exception as e:
            err("Google %s" % row["host"], e)
        out.append(row)
    print("Google: %d сайтов" % len(out), flush=True)
    return out


# ---------------------------------------------------------------- Yandex Webmaster

def ywm_collect(token):
    h = {"Authorization": "OAuth " + token}
    uid = http("GET", YWM + "/user", h)["user_id"]
    out = []
    for hst in http("GET", YWM + "/user/%s/hosts" % uid, h).get("hosts", []):
        hid = hst["host_id"]
        row = {"host": host(hst.get("unicode_host_url") or hst.get("ascii_host_url")), "verified": hst.get("verified")}
        if hst.get("verified"):
            try:
                s = http("GET", YWM + "/user/%s/hosts/%s/summary" % (uid, hid), h)
                row["searchable"] = s.get("searchable_pages_count")
                row["sqi"] = s.get("sqi")
            except urllib.error.HTTPError as e:
                row["note"] = "Яндекс ещё не загрузил сайт" if e.code in (404, 409) else "ошибка %s" % e.code
            except Exception as e:
                err("Яндекс Вебмастер %s" % row["host"], e)
            try:
                q = urllib.parse.urlencode({"query_indicator": ["TOTAL_SHOWS", "TOTAL_CLICKS"],
                                            "date_from": SPREV[0], "date_to": SWEEK[1]}, doseq=True)
                ind = http("GET", YWM + "/user/%s/hosts/%s/search-queries/all/history?%s" % (uid, hid, q), h
                           ).get("indicators", {})

                def total(key, p):
                    return int(sum(x.get("value", 0) for x in ind.get(key, []) if p[0] <= str(x.get("date", ""))[:10] <= p[1]))
                row["cur"] = {"shows": total("TOTAL_SHOWS", SWEEK), "clicks": total("TOTAL_CLICKS", SWEEK)}
                row["prev"] = {"shows": total("TOTAL_SHOWS", SPREV), "clicks": total("TOTAL_CLICKS", SPREV)}
            except urllib.error.HTTPError as e:
                row.setdefault("note", "нет данных о показах (%s)" % e.code)
            except Exception as e:
                err("Яндекс Вебмастер %s" % row["host"], e)
        out.append(row)
    print("Яндекс Вебмастер: %d сайтов" % len(out), flush=True)
    return out


# ---------------------------------------------------------------- site health

def repo_sites():
    out = set()
    for d in [""] + sorted(os.listdir(ROOT)):
        p = os.path.join(ROOT, d, "site.json")
        if os.path.isfile(p):
            try:
                cfg = json.load(open(p, encoding="utf-8"))
            except (OSError, ValueError):
                continue
            u = cfg.get("site_url")
            if u and not cfg.get("moved_to"):  # a moved catalog only answers with redirects (e.g. ContentFactory Hub)
                out.add(host(u))
    return out


def moved_sites():
    """{old host: new host} for catalogs merged into another one (site.json "moved_to"): they must redirect there."""
    out = {}
    for d in sorted(os.listdir(ROOT)):
        p = os.path.join(ROOT, d, "site.json")
        if os.path.isfile(p):
            try:
                cfg = json.load(open(p, encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if cfg.get("site_url") and cfg.get("moved_to"):
                out[host(cfg["site_url"])] = host(cfg["moved_to"])
    return out


def health(hosts, moved=None, pages=None):
    """{host: (code, x-vercel-error)}. A merged catalog that redirects to its new home counts as 200 (moved there);
    `pages` (if given) gets the counter ids written on each home page."""
    moved = moved or {}
    out = {}
    for h in sorted(hosts):
        if not h or "." not in h:
            continue
        req = urllib.request.Request("https://%s/" % h, headers={"User-Agent": "weekly-site-summary/1.0"})

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        loc = ""
        try:
            with urllib.request.build_opener(NoRedirect).open(req, timeout=20) as r:
                code, xerr = r.status, r.headers.get("x-vercel-error", "")
                if pages is not None and code == 200:
                    body = r.read(600000).decode("utf-8", "replace")
                    pages[h] = {x for m in COUNTER_ON_PAGE.findall(body) for x in m if x}
        except urllib.error.HTTPError as e:
            code, xerr = e.code, e.headers.get("x-vercel-error", "") if e.headers else ""
            loc = (e.headers.get("Location", "") if e.headers else "") or ""
        except Exception as e:
            code, xerr = 0, str(e)[:80]
        if h in moved and code in (301, 302, 307, 308) and not xerr:
            target = host(urllib.parse.urljoin("https://%s/" % h, loc))
            code, xerr = (200, "") if target == moved[h] else (code, "ведёт на %s, а должен на %s" % (target or "?", moved[h]))
        out[h] = (code, xerr)
    bad = sum(1 for c, x in out.values() if c != 200 or x)
    print("Сайты: %d проверено, %d с проблемой" % (len(out), bad), flush=True)
    return out


# ---------------------------------------------------------------- report

def attention(data):
    items = []
    for h, (code, xerr) in sorted((data.get("health") or {}).items()):
        if code != 200 or xerr:
            items.append("%s не открывается: %s" % (name_of(h), ("HTTP %s %s" % (code, xerr)).strip() if code else xerr))
    met = data.get("metrika") or {}
    sites = met.get("sites", {})
    for s in sites.values():
        if s["prev_visits"] >= 10 and s["visits"] * 2 <= s["prev_visits"]:
            items.append("%s: визитов вдвое меньше (%d → %d)" % (s["name"], s["prev_visits"], s["visits"]))
    pages = data.get("pages") or {}
    for c in silent_counters(data):
        if c["id"] not in pages.get(c["host"], set()):
            items.append("%s: 0 визитов две недели, на главной нет кода счётчика %s" % (name_of(c["host"]), c["id"]))
    for e in ERRORS:
        items.append(e)
    return items


def silent_counters(data):
    """Counters of a working site with no visits for two weeks (merged catalogs only redirect: not counted)."""
    met = data.get("metrika") or {}
    sites = met.get("sites", {})
    up = {h for h, (c, x) in (data.get("health") or {}).items() if c == 200 and not x} - set(data.get("moved") or {})
    return [c for c in met.get("counters", []) if c["host"] in up and
            not any(s["visits"] or s["prev_visits"] for s in sites.values() if s["counter"] == c["id"])]


def code_on_page(data, h):
    """True / False when the home page was read, None when unknown."""
    met = data.get("metrika") or {}
    ids = {c["id"] for c in met.get("counters", []) if c["host"] == h} | \
          {s["counter"] for s in met.get("sites", {}).values() if s["host"] == h}
    pages = data.get("pages") or {}
    return bool(ids & pages[h]) if h in pages and ids else None


def message(data):
    E = html.escape
    L = ["<b>📊 Сводка сайтов за %s</b>" % span(WEEK), "<i>в скобках — прошлая неделя, %s</i>" % span(PREV), ""]
    met = data.get("metrika")
    if met:
        sites = sorted(met["sites"].values(), key=lambda s: (-s["visits"], -s["prev_visits"], s["name"]))
        tv = sum(s["visits"] for s in sites)
        tp = sum(s["prev_visits"] for s in sites)
        tu = sum(s["users"] for s in sites)
        ts = sum(s["search"] for s in sites)
        to = sum(sum(s["out"].values()) for s in sites)
        L.append("<b>Всего:</b> %d визитов (%d) %s, посетителей %d, из поиска %d" % (tv, tp, pct(tv, tp), tu, ts))
        L.append("<b>Переходы на сайты из каталогов:</b> %d" % to)
        L += ["", "<b>По сайтам</b> (визиты · из поиска · переходы)"]
        zero = []
        for s in sites:
            if not s["visits"] and not s["prev_visits"]:
                zero.append(s["name"])
                continue
            extra = " · 🔍%d" % s["search"] if s["search"] else ""
            outs = sum(s["out"].values())
            extra += " · ↗%d" % outs if outs else ""
            L.append("%s %s — %d (%d)%s" % (arrow(s["visits"], s["prev_visits"]), E(s["name"]), s["visits"],
                                           s["prev_visits"], extra))
        if zero:
            L.append("Без визитов: " + E(", ".join(zero)))
            zh = [s["host"] for s in sites if not s["visits"] and not s["prev_visits"]]
            if zh and all(code_on_page(data, h) for h in zh):
                L.append("<i>%s</i>" % E(UA_NOTE))
        top_out = collections.Counter()
        for s in sites:
            top_out.update(s["out"])
        if top_out:
            L.append("Куда переходили: " + E(", ".join("%s %d" % kv for kv in top_out.most_common(5))))
    elif "metrika" in data.get("skipped_keys", []):
        L.append("Метрика: нет секрета YANDEX_METRIKA_TOKEN")
    gsc = data.get("gsc")
    if gsc is not None:
        ci = sum((r.get("cur") or {}).get("impressions", 0) for r in gsc)
        pi = sum((r.get("prev") or {}).get("impressions", 0) for r in gsc)
        cc = sum((r.get("cur") or {}).get("clicks", 0) for r in gsc)
        pc = sum((r.get("prev") or {}).get("clicks", 0) for r in gsc)
        L += ["", "<b>Google</b> (%s): показы %d (%d) %s, клики %d (%d)" % (span(SWEEK), ci, pi, pct(ci, pi), cc, pc)]
        for r in sorted(gsc, key=lambda r: -(r.get("cur") or {}).get("impressions", 0))[:6]:
            c = r.get("cur") or {}
            if c.get("impressions"):
                q = (r.get("queries") or [None])[0]
                L.append("• %s — %d показов, %d кликов, позиция %s%s" % (
                    E(name_of(r["host"])), c["impressions"], c["clicks"], c["position"],
                    (" · «%s»" % E(q[0])) if q else ""))
    ywm = data.get("ywm")
    if ywm is not None:
        cs = sum((r.get("cur") or {}).get("shows", 0) for r in ywm)
        ps = sum((r.get("prev") or {}).get("shows", 0) for r in ywm)
        cc = sum((r.get("cur") or {}).get("clicks", 0) for r in ywm)
        pages = sum(r.get("searchable") or 0 for r in ywm)
        L += ["", "<b>Яндекс</b> (%s): показы %d (%d), клики %d; страниц в поиске %d" % (span(SWEEK), cs, ps, cc, pages)]
    att = attention(data)
    L += [""]
    if att:
        L.append("<b>⚠️ Требует внимания</b>")
        L += ["• " + E(a) for a in att[:10]]
        if len(att) > 10:
            L.append("• …ещё %d — в файле" % (len(att) - 10))
    else:
        L.append("✅ Все сайты открываются, ошибок нет")
    L += ["", "<i>Подробности по каждому сайту — в файле ниже.</i>"]
    return "\n".join(L)


def report(data):
    L = ["СВОДКА САЙТОВ", "Неделя: %s (прошлая: %s). Поиск: %s (прошлая: %s)." % (span(WEEK), span(PREV), span(SWEEK), span(SPREV)),
         "Составлено %s." % TODAY.isoformat(), ""]
    met = data.get("metrika")
    if met:
        L += ["=" * 40, "ЯНДЕКС МЕТРИКА", "=" * 40]
        for s in sorted(met["sites"].values(), key=lambda s: (-s["visits"], s["name"])):
            L += ["", "%s (%s), счётчик %s" % (s["name"], s["host"], s["counter"]),
                  "  Визиты: %d (прошлая неделя %d, %s)" % (s["visits"], s["prev_visits"], pct(s["visits"], s["prev_visits"]) or "="),
                  "  Посетители: %d (%d), просмотры: %d, роботы: %s%%" % (s["users"], s["prev_users"], s["pageviews"], s["robots"])]
            if s["sources"]:
                L.append("  Источники: " + "; ".join("%s — %d" % kv for kv in s["sources"].most_common()))
            if s["engines"]:
                L.append("  Поисковики: " + "; ".join("%s — %d" % kv for kv in s["engines"].most_common()))
            if s["out"]:
                L.append("  Переходы на сайты: " + "; ".join("%s — %d" % kv for kv in s["out"].most_common(20)))
        for c in met["counters"]:
            on = code_on_page(data, c["host"])
            L += ["", "Счётчик %s «%s» (%s): статус кода в Метрике %s%s%s" % (
                c["id"], c["name"], c["host"], c["code_status"] or "?",
                {True: ", код на главной есть", False: ", кода на главной НЕТ", None: ""}[on],
                ", " + c["error"] if c["error"] else "")]
            if c["countries"]:
                L.append("  Страны: " + "; ".join("%s — %d" % kv for kv in c["countries"]))
            if c["pages"]:
                L.append("  Популярные страницы:")
                L += ["    %d  %s" % (v, u) for u, v in c["pages"]]
        missing = [c["id"] for c in met["counters"] if c["id"] not in met["outbound_ok"]]
        L += ["", "Переходы на сайты посчитаны для счётчиков: %s%s" % (
            ", ".join(met["outbound_ok"]) or "нет",
            "; для остальных (%s) — нет визитов или ошибка" % ", ".join(missing) if missing else "")]
    gsc = data.get("gsc")
    if gsc is not None:
        L += ["", "=" * 40, "GOOGLE SEARCH CONSOLE (%s)" % span(SWEEK), "=" * 40]
        for r in sorted(gsc, key=lambda r: -(r.get("cur") or {}).get("impressions", 0)):
            c, p = r.get("cur") or {}, r.get("prev") or {}
            L += ["", "%s (%s)" % (name_of(r["host"]), r["site"]),
                  "  Показы %s (%s), клики %s (%s), позиция %s (%s)" % (
                      c.get("impressions", "?"), p.get("impressions", "?"), c.get("clicks", "?"), p.get("clicks", "?"),
                      c.get("position", "?"), p.get("position", "?"))]
            if r.get("queries"):
                L.append("  Запросы: " + "; ".join("«%s» %d/%d" % q for q in r["queries"]))
    ywm = data.get("ywm")
    if ywm is not None:
        L += ["", "=" * 40, "ЯНДЕКС ВЕБМАСТЕР (%s)" % span(SWEEK), "=" * 40]
        for r in ywm:
            c, p = r.get("cur") or {}, r.get("prev") or {}
            L.append("%s: подтверждён %s, страниц в поиске %s, ИКС %s, показы %s (%s), клики %s (%s)%s" % (
                name_of(r["host"]), "да" if r.get("verified") else "нет", r.get("searchable", "-"), r.get("sqi", "-"),
                c.get("shows", "-"), p.get("shows", "-"), c.get("clicks", "-"), p.get("clicks", "-"),
                " — " + r["note"] if r.get("note") else ""))
    hl = data.get("health")
    if hl:
        L += ["", "=" * 40, "ДОСТУПНОСТЬ САЙТОВ", "=" * 40]
        for h, (code, xerr) in sorted(hl.items()):
            moved = (data.get("moved") or {}).get(h)
            L.append("%s %s (%s): %s" % ("OK " if code == 200 and not xerr else "!! ", name_of(h), h,
                                         "переехал, перенаправляет на %s" % moved if moved and code == 200 and not xerr
                                         else ("HTTP %s %s" % (code, xerr)).strip()))
        if any(code_on_page(data, c["host"]) for c in silent_counters(data)):
            L += ["", "Без визитов, хотя " + UA_NOTE + ": " +
                  ", ".join(name_of(c["host"]) for c in silent_counters(data) if code_on_page(data, c["host"]))]
    if data.get("skipped"):
        L += ["", "Пропущено: " + "; ".join(data["skipped"])]
    if ERRORS:
        L += ["", "ОШИБКИ"] + ["  " + e for e in ERRORS]
    return "\n".join(L) + "\n"


def split_message(text, limit=TG_LIMIT):
    parts, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            if cur:
                parts.append(cur)
                cur = ""
            parts.append(line[:limit])
            line = line[limit:]
        if cur and len(cur) + 1 + len(line) > limit:
            parts.append(cur)
            cur = line
        else:
            cur = cur + "\n" + line if cur else line
    if cur:
        parts.append(cur)
    return parts


# ---------------------------------------------------------------- Telegram

def tg(token, method, fields, file=None):
    url = "https://api.telegram.org/bot%s/%s" % (token, method)
    if file is None:
        data = urllib.parse.urlencode(fields).encode()
        req = urllib.request.Request(url, data=data)
    else:
        b = uuid.uuid4().hex
        body = io.BytesIO()
        for k, v in fields.items():
            body.write(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (b, k, v)).encode())
        name, content = file
        body.write(("--%s\r\nContent-Disposition: form-data; name=\"document\"; filename=\"%s\"\r\n"
                    "Content-Type: text/plain; charset=utf-8\r\n\r\n" % (b, name)).encode())
        body.write(content.encode("utf-8"))
        body.write(("\r\n--%s--\r\n" % b).encode())
        req = urllib.request.Request(url, data=body.getvalue(),
                                     headers={"Content-Type": "multipart/form-data; boundary=" + b})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            res = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            res = json.loads(e.read().decode())
        except Exception:
            res = {"ok": False, "description": "HTTP %s" % e.code}
    if not res.get("ok"):
        raise RuntimeError("Telegram %s: %s" % (method, res.get("description", "?")))
    return res


def send(token, chat, msg, rep):
    for part in split_message(msg):
        tg(token, "sendMessage", {"chat_id": chat, "text": part, "parse_mode": "HTML",
                                  "disable_web_page_preview": "true"})
    tg(token, "sendDocument", {"chat_id": chat, "caption": "Полная сводка за %s" % span(WEEK)},
       ("svodka-%s.txt" % TODAY.isoformat(), rep))


def collect():
    data = {"skipped": [], "skipped_keys": []}
    for key, env, fn in (("metrika", "YANDEX_METRIKA_TOKEN", metrika_collect), ("gsc", "GOOGLE_SA_JSON", gsc_collect),
                         ("ywm", "YANDEX_WEBMASTER_TOKEN", ywm_collect)):
        val = os.environ.get(env, "").strip()
        if not val:
            data["skipped"].append("нет секрета %s" % env)
            data["skipped_keys"].append(key)
            continue
        try:
            data[key] = fn(val)
        except Exception as e:
            err({"metrika": "Метрика", "gsc": "Google", "ywm": "Яндекс Вебмастер"}[key], e)
    hosts = repo_sites() | set(NAMES)
    for c in (data.get("metrika") or {}).get("counters", []):
        if c["host"].endswith(".vercel.app"):
            hosts.add(c["host"])
    data["moved"] = moved_sites()
    data["pages"] = {}
    data["health"] = health(hosts | set(data["moved"]), data["moved"], data["pages"])
    return data


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", default=os.environ.get("RUNNER_TEMP", "."))
    a = ap.parse_args(argv)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not a.dry_run and not (token and chat):
        print("::error::Нет секретов TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID — сводку некуда отправить.")
        return 1
    data = collect()
    msg, rep = message(data), report(data)
    with open(os.path.join(a.out, "message.html"), "w", encoding="utf-8") as f:
        f.write(msg)
    with open(os.path.join(a.out, "report.txt"), "w", encoding="utf-8") as f:
        f.write(rep)
    if a.dry_run:
        print("Пробный запуск: сводка записана в %s, ничего не отправлено." % a.out)
        return 0
    try:
        send(token, chat, msg, rep)
    except Exception as e:
        print("::error::Сводка не отправлена: %s" % str(e)[:200])
        return 1
    print("::notice title=Сводка::Отправлена в Telegram за %s (ошибок источников: %d)" % (span(WEEK), len(ERRORS)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
