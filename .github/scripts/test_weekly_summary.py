#!/usr/bin/env python3
"""weekly_summary.py: Metrika per-domain split (shared counter), sources, outbound clicks from the Logs API,
Google / Yandex totals, problems block, Telegram message splitting and the multipart document upload."""
import json
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import weekly_summary as W  # noqa: E402

CALLS = []


def check(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


def dim(i, n=None):
    return {"id": i, "name": n if n is not None else i}


def fake_http(method, url, headers=None, body=None, raw=False, timeout=90):
    CALLS.append((method, url))
    u = urllib.parse.urlsplit(url)
    q = urllib.parse.parse_qs(u.query)
    if u.path == "/management/v1/counters":
        return {"counters": [
            {"id": 1, "name": "CreatorDirectory", "site2": {"site": "creator-directory-chi.vercel.app"}, "code_status": "CS_OK"},
            {"id": 2, "name": "Маленький Герой", "site": "little-quest-hero.vercel.app", "code_status": "CS_ERR_UNKNOWN"}]}
    if u.path == "/stat/v1/data":
        cid, dims, d1 = q["ids"][0], q["dimensions"][0], q["date1"][0]
        week = d1 == W.WEEK[0]
        if cid == "2":
            return {"data": []}
        if dims == "ym:s:startURLDomain" and week:
            return {"data": [{"dimensions": [dim("creator-directory-chi.vercel.app")], "metrics": [10, 8, 30, 5.0]},
                             {"dimensions": [dim("koshorts.example")], "metrics": [40, 30, 90, 1.0]}]}
        if dims == "ym:s:startURLDomain":
            return {"data": [{"dimensions": [dim("creator-directory-chi.vercel.app")], "metrics": [20, 15]},
                             {"dimensions": [dim("koshorts.example")], "metrics": [30, 20]}]}
        if dims == "ym:s:startURLDomain,ym:s:lastTrafficSource":
            return {"data": [{"dimensions": [dim("koshorts.example"), dim("organic", "Переходы из поисковых систем")],
                              "metrics": [12]},
                             {"dimensions": [dim("koshorts.example"), dim("direct", "Прямые заходы")], "metrics": [28]}]}
        if dims == "ym:s:startURLDomain,ym:s:lastSearchEngineRoot":
            return {"data": [{"dimensions": [dim("koshorts.example"), dim("yandex", "Яндекс")], "metrics": [12]},
                             {"dimensions": [dim("creator-directory-chi.vercel.app"), dim(None, None)], "metrics": [10]}]}
        if dims == "ym:s:regionCountry":
            return {"data": [{"dimensions": [dim("187", "Украина")], "metrics": [33]}]}
        if dims == "ym:pv:URL":
            return {"data": [{"dimensions": [dim("https://koshorts.example/")], "metrics": [50]}]}
        raise AssertionError(url)
    if u.path.endswith("/logrequests/evaluate"):
        check(u.path.startswith("/management/v1/counter/1/"), "Logs API only for a counter with visits: " + url)
        return {"log_request_evaluation": {"possible": True}}
    if u.path.endswith("/logrequests"):
        return {"log_request": {"request_id": 77}}
    if u.path.endswith("/logrequest/77"):
        return {"log_request": {"status": "processed", "parts": [{"part_number": 0}]}}
    if u.path.endswith("/part/0/download"):
        return ("ym:pv:URL\tym:pv:link\tym:pv:referer\n"
                "https://www.opus.pro/?ref=x\t1\thttps://creator-directory-chi.vercel.app/ru/\n"
                "https://www.opus.pro/\t1\thttps://creator-directory-chi.vercel.app/\n"
                "https://creator-directory-chi.vercel.app/ru/\t0\t\n")
    if u.path.endswith("/clean"):
        return {}
    raise AssertionError(url)


def main():
    check(W.pct(15, 10) == "+50%" and W.pct(5, 10) == "-50%" and W.pct(3, 0) == "новое" and W.pct(0, 0) == "", "pct")
    check(W.host("https://www.Example.com/a") == "example.com" and W.host("sc-domain:talenook.app") == "talenook.app", "host")
    check(W.WEEK[1] < W.TODAY.isoformat() and W.SWEEK[1] < W.WEEK[1] and W.PREV[1] < W.WEEK[0], "periods")

    W.http = fake_http
    met = W.metrika_collect("tok", logs_wait=5)
    sites = met["sites"]
    cd, ko, lqh = sites["creator-directory-chi.vercel.app"], sites["koshorts.example"], sites["little-quest-hero.vercel.app"]
    check(cd["visits"] == 10 and cd["prev_visits"] == 20 and ko["visits"] == 40 and ko["prev_visits"] == 30,
          "a shared counter is split by domain")
    check(ko["search"] == 12 and ko["engines"]["Яндекс"] == 12 and not cd["engines"], "search visits and engines")
    check(cd["out"]["opus.pro"] == 2 and not ko["out"], "outbound clicks belong to the page they came from")
    check(lqh["visits"] == 0 and met["outbound_ok"] == ["1"], "counter without visits: no Logs API request")
    check(any(u.endswith("/logrequest/77/clean") for _, u in CALLS), "Logs API request is cleaned")

    data = {"metrika": met,
            "gsc": [{"site": "sc-domain:creator-directory-chi.vercel.app", "host": "creator-directory-chi.vercel.app",
                     "cur": {"impressions": 120, "clicks": 1, "position": 40.2},
                     "prev": {"impressions": 100, "clicks": 0, "position": 50.0}, "queries": [("ai <tools>", 30, 1)]}],
            "ywm": [{"host": "talenook.vercel.app", "verified": True, "searchable": 12,
                     "cur": {"shows": 5, "clicks": 1}, "prev": {"shows": 2, "clicks": 0}},
                    {"host": "wedwonders.vercel.app", "verified": True, "note": "Яндекс ещё не загрузил сайт"}],
            "health": {"creator-directory-chi.vercel.app": (200, ""), "little-quest-hero.vercel.app": (200, ""),
                       "talenook.vercel.app": (404, "NOT_FOUND")},
            "skipped": [], "skipped_keys": []}
    W.ERRORS[:] = []
    msg = W.message(data)
    check("<b>Всего:</b> 50 визитов (50)" in msg and "из поиска 12" in msg, "totals: " + msg)
    check("Переходы на сайты из каталогов:</b> 2" in msg and "opus.pro 2" in msg, "outbound line")
    check("↓ CreatorDirectory — 10 (20) · ↗2" in msg and "↑ koshorts.example — 40 (30) · 🔍12" in msg, "site lines: " + msg)
    check("Без визитов: Маленький Герой" in msg, "zero-visit sites grouped")
    check("показы 120 (100) +20%" in msg and "«ai &lt;tools&gt;»" in msg, "Google block is escaped: " + msg)
    check("страниц в поиске 12" in msg, "Yandex block")
    check("TaleNook не открывается: HTTP 404 NOT_FOUND" in msg, "broken site flagged")
    check("CreatorDirectory: визитов вдвое меньше (20 → 10)" in msg, "halved traffic flagged")
    check("Маленький Герой: 0 визитов две недели" in msg, "silent counter flagged")
    rep = W.report(data)
    check("Источники: Прямые заходы — 28; Переходы из поисковых систем — 12" in rep, "sources in the file")
    check("Переходы на сайты: opus.pro — 2" in rep and "40  https://koshorts.example/" not in rep and
          "50  https://koshorts.example/" in rep, "outbound + pages in the file")
    check("Яндекс ещё не загрузил сайт" in rep and "!!  TaleNook" in rep, "notes + health in the file")

    ok = {"metrika": {"counters": [], "sites": {}, "outbound_ok": []}, "health": {"a.vercel.app": (200, "")},
          "skipped": [], "skipped_keys": []}
    check("✅ Все сайты открываются" in W.message(ok), "all good line")

    parts = W.split_message("\n".join("строка %d " % i + "x" * 50 for i in range(300)), 1000)
    check(len(parts) > 10 and all(len(p) <= 1000 for p in parts) and "строка 299" in parts[-1], "split keeps lines")
    check(W.split_message("y" * 2500, 1000) == ["y" * 1000, "y" * 1000, "y" * 500], "split very long line")

    sent = []

    class Resp:
        def __init__(self, req):
            sent.append(req)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"ok": True}).encode()
    W.urllib.request.urlopen = lambda req, timeout=60: Resp(req)
    W.send("T", "42", msg, rep)
    check(sent[0].full_url.endswith("/botT/sendMessage") and b"parse_mode=HTML" in sent[0].data, "message sent as HTML")
    doc = sent[-1]
    check(doc.full_url.endswith("/sendDocument") and b'filename="svodka-' in doc.data and
          "СВОДКА САЙТОВ".encode() in doc.data and doc.headers["Content-type"].startswith("multipart/form-data"),
          "full report sent as a .txt document")
    print("OK: weekly summary collects, splits shared counters, flags problems and sends message + file")


if __name__ == "__main__":
    main()
