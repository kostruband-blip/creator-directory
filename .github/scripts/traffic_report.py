#!/usr/bin/env python3
"""Traffic summary of every catalog site: visitors, sources, outbound clicks, search engines.

    python3 .github/scripts/traffic_report.py --out report.md [--json data.json]

Sources (each one optional, a missing secret or an API error is written into the report):
  YANDEX_METRIKA_TOKEN    every counter the token sees: visits / users / pageviews for 7, 28 and 90 days,
                          traffic sources, search engines, countries, top pages, outbound link clicks
                          (Logs API hits with "link" = 1, i.e. clicks from a card to a company / school site);
  GOOGLE_SA_JSON          Google Search Console: impressions / clicks / position for 28 and 90 days per site;
  YANDEX_WEBMASTER_TOKEN  Yandex Webmaster: pages in the search, shows / clicks for the last weeks.
The numbers are private: the workflow encrypts the report (REPORT_PUBKEY) instead of printing it to the public log.
"""
import argparse
import collections
import csv
import datetime
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

METRIKA = "https://api-metrika.yandex.net"
YWM = "https://api.webmaster.yandex.net/v4"
GSC = "https://www.googleapis.com/webmasters/v3"
TODAY = datetime.date.today()
ERRORS = []


def day(n):
    return (TODAY - datetime.timedelta(days=n)).isoformat()


def http(method, url, headers=None, body=None, raw=False, timeout=90):
    data = None
    h = {"User-Agent": "catalog-traffic-report/1.0"}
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
    body = ""
    if isinstance(e, urllib.error.HTTPError):
        try:
            body = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        msg = "HTTP %s %s" % (e.code, body)
    else:
        msg = str(e)[:300]
    ERRORS.append("%s: %s" % (where, msg))
    print("::warning::%s: %s" % (where, msg.split("\n")[0][:200]), flush=True)
    return None


# ---------------------------------------------------------------- Yandex Metrika

class Metrika:
    def __init__(self, token):
        self.h = {"Authorization": "OAuth " + token}

    def get(self, path, **params):
        return http("GET", METRIKA + path + "?" + urllib.parse.urlencode(params, doseq=True), self.h)

    def counters(self):
        return self.get("/management/v1/counters", per_page=1000).get("counters", [])

    def totals(self, cid, d1):
        d = self.get("/stat/v1/data", ids=cid, date1=d1, date2="today", accuracy="full",
                     metrics="ym:s:visits,ym:s:users,ym:s:pageviews,ym:s:bounceRate,ym:s:avgVisitDurationSeconds,"
                             "ym:s:robotPercentage")
        t = d.get("totals") or [0] * 6
        return dict(zip(["visits", "users", "pageviews", "bounce", "duration", "robots"], [round(x, 1) for x in t]))

    def by(self, cid, d1, dim, limit=10, metric="ym:s:visits"):
        d = self.get("/stat/v1/data", ids=cid, date1=d1, date2="today", accuracy="full", metrics=metric,
                     dimensions=dim, limit=limit, sort="-" + metric)
        out = []
        for row in d.get("data", []):
            name = " / ".join(str(x.get("name") or x.get("id") or "-") for x in row["dimensions"])
            out.append([name, int(row["metrics"][0])])
        return out

    def outbound(self, cid, d1):
        """Outbound link clicks [(url, clicks)] from the Logs API (hits with link=1); d1..yesterday."""
        d2 = day(1)
        if d1 > d2:
            return []
        q = urllib.parse.urlencode({"date1": d1, "date2": d2, "source": "hits",
                                    "fields": "ym:pv:dateTime,ym:pv:URL,ym:pv:link,ym:pv:referer,ym:pv:clientID"})
        base = METRIKA + "/management/v1/counter/%s" % cid
        ev = http("GET", base + "/logrequests/evaluate?" + q, self.h).get("log_request_evaluation", {})
        if not ev.get("possible", True):
            raise RuntimeError("Logs API: request not possible %s" % ev)
        req = http("POST", base + "/logrequests?" + q, self.h)["log_request"]
        rid = req["request_id"]
        try:
            for _ in range(60):
                req = http("GET", base + "/logrequest/%s" % rid, self.h)["log_request"]
                if req["status"] == "processed":
                    break
                if req["status"] not in ("created", "awaiting_retry"):
                    raise RuntimeError("Logs API status %s" % req["status"])
                time.sleep(10)
            else:
                raise RuntimeError("Logs API: not processed in 10 minutes")
            clicks = collections.Counter()
            refs = collections.Counter()
            for part in req.get("parts", []):
                text = http("GET", base + "/logrequest/%s/part/%s/download" % (rid, part["part_number"]), self.h, raw=True)
                for row in csv.DictReader(io.StringIO(text), delimiter="\t"):
                    if row.get("ym:pv:link") == "1":
                        clicks[row.get("ym:pv:URL", "")] += 1
                        refs[row.get("ym:pv:referer", "")] += 1
            return clicks.most_common()
        finally:
            try:
                http("POST", base + "/logrequest/%s/clean" % rid, self.h)
            except Exception:
                pass


def metrika_report(token):
    m = Metrika(token)
    out = []
    for c in m.counters():
        cid = str(c["id"])
        site = (c.get("site2") or {}).get("site") or c.get("site") or ""
        created = (c.get("create_time") or "")[:10] or day(90)
        row = {"id": cid, "name": c.get("name", ""), "site": site, "created": created}
        d90 = max(created, day(90))
        try:
            row["d7"] = m.totals(cid, day(6))
            row["d28"] = m.totals(cid, day(27))
            row["all"] = m.totals(cid, d90)
            row["sources"] = m.by(cid, d90, "ym:s:lastTrafficSource")
            row["engines"] = m.by(cid, d90, "ym:s:lastSearchEngineRoot")
            row["countries"] = m.by(cid, d90, "ym:s:regionCountry", 8)
            row["referers"] = m.by(cid, d90, "ym:s:lastReferalSource", 8)
            row["pages"] = m.by(cid, d90, "ym:pv:URLPath", 10, "ym:pv:pageviews")
            row["daily"] = m.by(cid, day(13), "ym:s:date", 14)
        except Exception as e:
            err("Metrika %s %s" % (cid, site), e)
        try:
            row["outbound"] = m.outbound(cid, d90) if (row.get("all") or {}).get("visits") else []
        except Exception as e:
            row["outbound_error"] = str(e)[:200]
            err("Metrika outbound %s %s" % (cid, site), e)
        out.append(row)
        print("Metrika %s %s: %s" % (cid, site, "ok" if "all" in row else "error"), flush=True)
    return out


# ---------------------------------------------------------------- Google Search Console

def gsc_report(sa_json):
    from google.oauth2 import service_account
    from google.auth.transport.requests import Request
    creds = service_account.Credentials.from_service_account_info(
        json.loads(sa_json), scopes=["https://www.googleapis.com/auth/webmasters.readonly"])
    creds.refresh(Request())
    h = {"Authorization": "Bearer " + creds.token}
    out = []
    for s in http("GET", GSC + "/sites", h).get("siteEntry", []):
        url = s["siteUrl"]
        row = {"site": url, "level": s.get("permissionLevel")}
        try:
            for key, d1 in (("d28", day(30)), ("d90", day(92))):
                d = http("POST", GSC + "/sites/%s/searchAnalytics/query" % urllib.parse.quote(url, safe=""), h,
                         {"startDate": d1, "endDate": day(2), "dataState": "all"})
                r = (d.get("rows") or [{}])[0]
                row[key] = {"impressions": int(r.get("impressions", 0)), "clicks": int(r.get("clicks", 0)),
                            "position": round(r.get("position", 0), 1)}
            d = http("POST", GSC + "/sites/%s/searchAnalytics/query" % urllib.parse.quote(url, safe=""), h,
                     {"startDate": day(92), "endDate": day(2), "dimensions": ["query"], "rowLimit": 10, "dataState": "all"})
            row["queries"] = [[r["keys"][0], int(r["impressions"]), int(r["clicks"])] for r in d.get("rows", [])]
        except Exception as e:
            err("GSC %s" % url, e)
        out.append(row)
    return out


# ---------------------------------------------------------------- Yandex Webmaster

def ywm_report(token):
    h = {"Authorization": "OAuth " + token}
    uid = http("GET", YWM + "/user", h)["user_id"]
    out = []
    for host in http("GET", YWM + "/user/%s/hosts" % uid, h).get("hosts", []):
        hid = host["host_id"]
        row = {"site": host.get("unicode_host_url") or host.get("ascii_host_url"), "verified": host.get("verified")}
        if host.get("verified"):
            try:
                s = http("GET", YWM + "/user/%s/hosts/%s/summary" % (uid, hid), h)
                row["searchable"] = s.get("searchable_pages_count")
                row["excluded"] = s.get("excluded_pages_count")
                row["sqi"] = s.get("sqi")
                q = urllib.parse.urlencode({"query_indicator": ["TOTAL_SHOWS", "TOTAL_CLICKS"],
                                            "date_from": day(90), "date_to": day(1)}, doseq=True)
                hist = http("GET", YWM + "/user/%s/hosts/%s/search-queries/all/history?%s" % (uid, hid, q), h)
                ind = hist.get("indicators", {})
                row["shows"] = int(sum(p.get("value", 0) for p in ind.get("TOTAL_SHOWS", [])))
                row["clicks"] = int(sum(p.get("value", 0) for p in ind.get("TOTAL_CLICKS", [])))
            except Exception as e:
                err("Webmaster %s" % row["site"], e)
        out.append(row)
    return out


# ---------------------------------------------------------------- report

def md(data):
    L = ["# Сводка каталогов — %s" % TODAY.isoformat(), ""]
    met = data.get("metrika")
    if met is not None:
        L += ["## Яндекс Метрика", "",
              "| Счётчик | Сайт | С | Визиты 7д | 28д | Всего | Посетители всего | Просмотры | Отказы % | Роботы % | Переходы на сайты |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in sorted(met, key=lambda r: -(r.get("all") or {}).get("visits", 0)):
            a = r.get("all") or {}
            L.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                r["id"], r["site"], r["created"], (r.get("d7") or {}).get("visits", "?"),
                (r.get("d28") or {}).get("visits", "?"), a.get("visits", "?"), a.get("users", "?"),
                a.get("pageviews", "?"), a.get("bounce", "?"), a.get("robots", "?"),
                sum(n for _, n in r.get("outbound", [])) if "outbound_error" not in r else "ошибка"))
        for r in met:
            if not (r.get("all") or {}).get("visits"):
                continue
            L += ["", "### %s (%s)" % (r["site"], r["id"])]
            for key, title in (("sources", "Источники"), ("engines", "Поисковики"), ("countries", "Страны"),
                               ("referers", "Ссылающиеся сайты"), ("pages", "Страницы (просмотры)"),
                               ("daily", "По дням (14 дн.)")):
                if r.get(key):
                    L.append("- **%s:** %s" % (title, "; ".join("%s — %s" % (n, v) for n, v in r[key])))
            if r.get("outbound"):
                L.append("- **Переходы на внешние сайты:** %s" % "; ".join("%s — %s" % (u, n) for u, n in r["outbound"][:25]))
            elif "outbound_error" in r:
                L.append("- **Переходы на внешние сайты:** ошибка Logs API: %s" % r["outbound_error"])
            else:
                L.append("- **Переходы на внешние сайты:** 0")
    gsc = data.get("gsc")
    if gsc is not None:
        L += ["", "## Google Search Console", "", "| Сайт | Показы 28д | Клики 28д | Показы 90д | Клики 90д | Позиция | Запросы |",
              "|---|---|---|---|---|---|---|"]
        for r in sorted(gsc, key=lambda r: -(r.get("d90") or {}).get("impressions", 0)):
            a, b = r.get("d28") or {}, r.get("d90") or {}
            L.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                r["site"], a.get("impressions", "?"), a.get("clicks", "?"), b.get("impressions", "?"),
                b.get("clicks", "?"), b.get("position", "?"),
                "; ".join("%s (%s/%s)" % tuple(q) for q in r.get("queries", [])[:6])))
    ywm = data.get("ywm")
    if ywm is not None:
        L += ["", "## Яндекс Вебмастер", "", "| Сайт | Подтверждён | В поиске | Исключено | ИКС | Показы 90д | Клики 90д |",
              "|---|---|---|---|---|---|---|"]
        for r in ywm:
            L.append("| %s | %s | %s | %s | %s | %s | %s |" % (r["site"], r.get("verified"), r.get("searchable", "-"),
                     r.get("excluded", "-"), r.get("sqi", "-"), r.get("shows", "-"), r.get("clicks", "-")))
    if data.get("skipped"):
        L += ["", "Пропущено: " + "; ".join(data["skipped"])]
    if ERRORS:
        L += ["", "## Ошибки", ""] + ["- " + e.replace("\n", " ") for e in ERRORS]
    return "\n".join(L) + "\n"


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    data = {"date": TODAY.isoformat(), "skipped": []}
    for key, env, fn in (("metrika", "YANDEX_METRIKA_TOKEN", metrika_report), ("gsc", "GOOGLE_SA_JSON", gsc_report),
                         ("ywm", "YANDEX_WEBMASTER_TOKEN", ywm_report)):
        val = os.environ.get(env, "").strip()
        if not val:
            data["skipped"].append("%s: нет секрета %s" % (key, env))
            continue
        try:
            data[key] = fn(val)
        except Exception as e:
            err(key, e)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(md(data))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(dict(data, errors=ERRORS), f, ensure_ascii=False, indent=1)
    print("Report: %d Metrika counters, %d GSC sites, %d Webmaster hosts, %d errors" % (
        len(data.get("metrika") or []), len(data.get("gsc") or []), len(data.get("ywm") or []), len(ERRORS)))


if __name__ == "__main__":
    main(sys.argv[1:])
