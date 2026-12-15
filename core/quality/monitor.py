#!/usr/bin/env python3
"""Quality Monitoring (stage 9 of docs/human-enrichment, spec section 10): published cards are checked again.

A card's quality is not permanent: prices change, sites move, sources disappear. Every daily run checks a few
cards of the day's catalog (no schedule of its own - spec 10.3: no competing timetable):

  deep check   cards WITH an Evidence Record whose facts are due (spec 10.3: pricing every 7 days, features every
               30, basics every 90, stable facts like a licence only when their page changed). The Research Engine
               (stage 3, the same rules, robots.txt, pauses, never bypasses logins / CAPTCHA) reads the official
               pages again; what changed is compared field by field (spec 10.2: date, HTTP status, final address,
               checksum, key snippets, last confirmation; a changed page does not make every fact wrong - only the
               facts that are not found again are marked outdated, and only they need a new text).
  light check  cards WITHOUT a record (the older catalog): only the official address - status and final address,
               once every 30 days, round robin. No record is created for them (old cards: report first).
  pages        every built card page of the catalog (spec 10.4): technical problems (the SEO Reviewer's page check),
               near-duplicate descriptions, missing language versions; new problems are told apart from known ones.

Actions (spec 10.6): NO_ACTION, RECHECK_REQUIRED, UPDATE_REQUIRED, HUMAN_REVIEW_REQUIRED, UNPUBLISH_RECOMMENDED.
Nothing is taken down automatically: UNPUBLISH_RECOMMENDED is a recommendation in the report for a person. Search
Console data stay with the existing weekly summary and catalog review (spec 10.5: an unindexed page is not "bad").
Results: quality.monitoring in the Evidence Record; quality/monitor/<catalog>.json for the light checks, the page
problems and the quality trend (spec 10.7). Cards and pages never change here.

    python3 core/quality/monitor.py run --catalog tales [--report lines.txt] [--today 2026-12-20] [--offline]
    python3 core/quality/monitor.py show tales moonbeds
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)  # never shadow the stdlib with core/ modules

import argparse  # noqa: E402
import datetime  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import time  # noqa: E402
from urllib.parse import urlsplit  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from core.quality import evidence as E  # noqa: E402
from core.quality import research as RS  # noqa: E402

MONITOR_VERSION = "monitor-1"
STATE_DIR = os.path.join("quality", "monitor")
DEFAULTS = {"enabled": True, "max_deep_per_run": 3, "max_light_per_run": 10,
            "intervals_days": {"pricing": 7, "features": 30, "basics": 90, "stable": None},
            "light_interval_days": 30, "human_after_failures": 2, "unpublish_after_failures": 3,
            "time_budget_seconds": 240, "keep_results": 5, "keep_trend": 30, "duplicate_threshold": 0.6,
            "stale_source_days": 90}
PRICING = ("pricing", "trial_lesson", "iap")
FEATURES = ("api", "offline", "platforms", "ads", "langs", "age_rating", "ages")
STABLE = ("license",)
WEIGHT = {"pricing": 3, "features": 2, "basics": 1, "stable": 0}
CHILD = ("ages", "age_rating", "ads", "iap")  # TaleNook: a change here goes to a person
ACTION_RU = {"NO_ACTION": "без изменений", "RECHECK_REQUIRED": "проверить ещё раз",
             "UPDATE_REQUIRED": "нужно обновить", "HUMAN_REVIEW_REQUIRED": "решает человек",
             "UNPUBLISH_RECOMMENDED": "рекомендовано снять (решает человек)"}
CHANGE_RU = {"source_unavailable": "источник недоступен", "source_back": "источник снова доступен", "site_back": "сайт снова отвечает",
             "page_changed": "страница источника изменилась", "url_moved": "сайт переехал на другой адрес",
             "excluded_redirect": "сайт ведёт на .ru / .by", "claim_changed": "факт изменился",
             "claim_outdated": "факт больше не находится", "new_conflict": "новое противоречие источников",
             "facts_changed": "факты изменились — текст устарел", "card_differs": "карточка расходится с источниками",
             "not_checked": "не удалось проверить (robots.txt / лимит)", "site_down": "официальный сайт не отвечает",
             "child_fact_changed": "изменились возраст / реклама / покупки"}


def log(msg):
    print(msg, flush=True)


def load_config(root=REPO):
    try:
        with open(os.path.join(root, "core", "quality.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    c = dict(DEFAULTS, **(cfg.get("monitoring") or {}))
    c["intervals_days"] = dict(DEFAULTS["intervals_days"], **(c.get("intervals_days") or {}))
    rc = dict(RS.DEFAULTS, **(cfg.get("research") or {}))
    return bool(cfg.get("enabled")), c, rc


def D(x):
    return x if isinstance(x, dict) else {}


def L(x):
    return [v for v in x if isinstance(v, dict)] if isinstance(x, list) else []


def day(ts):
    try:
        return datetime.date.fromisoformat(str(ts)[:10])
    except ValueError:
        return None


def host(url):
    h = (urlsplit(str(url or "")).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def site_of(url):
    """The registrable part of the address (app.x.com and x.com are one site; x.co.uk keeps three labels)."""
    parts = host(url).split(".")
    n = 3 if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "net", "gov", "edu", "ac") and \
        len(parts[-1]) == 2 else 2
    return ".".join(parts[-n:])


def moved(url, final):
    return bool(final) and bool(host(final)) and bool(host(url)) and site_of(final) != site_of(url)


def field_class(field):
    f = str(field or "")
    if f.startswith(PRICING):
        return "pricing"
    if f in FEATURES:
        return "features"
    if f in STABLE:
        return "stable"
    return "basics"


# ---------------------------------------------------------------- what is due (spec 10.3)
def due(rec, today, cfg):
    """-> (priority, [classes due]). A fact is due when its last confirmation is older than its class interval."""
    t = day(today)
    classes = set()
    for c in L(rec.get("claims")):
        if c.get("status") == "outdated":
            continue
        cls = field_class(c.get("field"))
        iv = cfg["intervals_days"].get(cls)
        d = day(c.get("checked_at"))
        if iv is not None and t and (d is None or (t - d).days >= int(iv)):
            classes.add(cls)
    if not L(rec.get("claims")):
        d = day(rec.get("checked_at"))
        if t and (d is None or (t - d).days >= int(cfg["intervals_days"]["basics"] or 90)):
            classes.add("basics")
    mon = D(D(rec.get("quality")).get("monitoring"))
    if mon.get("action") in ("RECHECK_REQUIRED", "HUMAN_REVIEW_REQUIRED", "UNPUBLISH_RECOMMENDED") and t and \
            (day(mon.get("checked_at")) is None or (t - day(mon.get("checked_at"))).days >= 1):
        classes.add("recheck")  # a site that did not answer is asked again on the next run of its catalog
    pr = max([WEIGHT.get(c, 3) for c in classes] or [0])
    return pr, sorted(classes)


# ---------------------------------------------------------------- deep check (spec 10.1, 10.2)
def snapshot(rec):
    return {"sources": {s.get("id"): {k: s.get(k) for k in ("http_status", "available", "content_sha256", "final_url",
                                                            "url", "primary")} for s in L(rec.get("sources"))},
            "claims": {c.get("claim_id"): {k: c.get(k) for k in ("field", "value", "status")}
                       for c in L(rec.get("claims"))},
            "conflicts": {(c.get("field"), json.dumps(c.get("values"), sort_keys=True, default=str))
                          for c in L(rec.get("conflicts")) if not c.get("resolved_at")},
            "fact_hash": E.fact_hash(rec)}


def compare(before, rec, card, catalog, info):
    """-> [changes] between the snapshot and the record after the Research Engine read the pages again."""
    out = []
    after = snapshot(rec)
    for sid, s in after["sources"].items():
        o = before["sources"].get(sid)
        if not o:
            continue
        if o["available"] and not s["available"]:
            out.append({"kind": "source_unavailable", "target": sid, "old": o["http_status"], "new": s["http_status"]})
        elif not o["available"] and s["available"]:
            out.append({"kind": "source_back", "target": sid, "new": s["http_status"]})
        if o["content_sha256"] and s["content_sha256"] and o["content_sha256"] != s["content_sha256"]:
            out.append({"kind": "page_changed", "target": sid, "url": s["url"]})
    for cid, c in after["claims"].items():
        o = before["claims"].get(cid)
        if o and o["status"] != c["status"]:
            kind = "claim_outdated" if c["status"] == "outdated" else "claim_changed"
            out.append({"kind": kind, "target": c["field"], "old": o["status"], "new": c["status"]})
            if catalog == "tales" and c["field"] in CHILD:
                out.append({"kind": "child_fact_changed", "target": c["field"], "old": o["value"], "new": c["value"]})
        elif not o and before["claims"]:
            out.append({"kind": "claim_changed", "target": c["field"], "new": c["value"]})
            if catalog == "tales" and c["field"] in CHILD:
                out.append({"kind": "child_fact_changed", "target": c["field"], "new": c["value"]})
    for f, v in sorted(after["conflicts"] - before["conflicts"]):
        out.append({"kind": "new_conflict", "target": f, "new": json.loads(v)})
    if after["fact_hash"] != before["fact_hash"] and before["claims"]:
        out.append({"kind": "facts_changed", "target": rec.get("item_id")})
    for m in info.get("mismatches") or []:
        out.append({"kind": "card_differs", "target": m.get("field"), "old": m.get("card"), "new": m.get("evidence")})
    home = (info.get("pages") or [{}])[0]
    final = next((s.get("final_url") for s in L(rec.get("sources")) if s.get("url") == card.get("url")), None)
    if final and E.url_problem(final):
        out.append({"kind": "excluded_redirect", "target": final})
    elif moved(card.get("url"), final):
        out.append({"kind": "url_moved", "target": card.get("url"), "new": final})
    if not home.get("read") and "never used" in str(home.get("why") or ""):
        out.append({"kind": "excluded_redirect", "target": home.get("final") or card.get("url")})
    elif not home.get("read"):
        why = str(home.get("why") or "")
        blocked = any(x in why for x in ("robots.txt", "time budget", "slow down", "CAPTCHA", "login", "paywall"))
        out.append({"kind": "not_checked" if blocked else "site_down", "target": card.get("url"),
                    "new": home.get("status"), "why": why[:160]})
    return out


def action_for(changes, failures, catalog, cfg):
    kinds = {c["kind"] for c in changes}
    if "excluded_redirect" in kinds or failures >= int(cfg["unpublish_after_failures"]):
        return "UNPUBLISH_RECOMMENDED"
    if kinds & {"new_conflict", "child_fact_changed"} or failures >= int(cfg["human_after_failures"]):
        return "HUMAN_REVIEW_REQUIRED"
    if kinds & {"facts_changed", "card_differs", "url_moved", "claim_outdated"}:
        return "UPDATE_REQUIRED"
    if kinds & {"site_down", "not_checked", "source_unavailable"}:
        return "RECHECK_REQUIRED"
    return "NO_ACTION"


def save_result(rec, catalog, at, action, changes, failures, cfg, classes, kind="deep"):
    q = rec.setdefault("quality", {})
    old = D(q.get("monitoring"))
    prev = ([{k: old.get(k) for k in ("action", "checked_at")}] + L(old.get("previous")))[:int(cfg["keep_results"])] \
        if old.get("action") else []
    t = day(at)
    nxt = {}
    for cls, iv in cfg["intervals_days"].items():
        if iv is not None and t:
            nxt[cls] = (t + datetime.timedelta(days=int(iv))).isoformat()
    q["monitoring"] = {"monitor_version": MONITOR_VERSION, "checked_at": at, "kind": kind, "action": action,
                       "changes": changes[:30], "failures": failures, "due": classes, "next_due": nxt,
                       "previous": prev}
    if action != "NO_ACTION" and action != old.get("action"):
        E._log(rec, "monitoring_check", rec["item_id"], old={"action": old.get("action")}, new={"action": action},
               reason="Quality Monitoring (%s): %s" % (MONITOR_VERSION, ", ".join(sorted({c["kind"] for c in changes}))),
               at=at)


class HomeOnce:
    """The fetcher with the home page already read (the Research Engine does not ask for it twice)."""

    def __init__(self, fetcher, url, page):
        self.f, self.url, self.page = fetcher, url, page

    def get(self, url, kind):
        return self.page if url == self.url and kind == "home" else self.f.get(url, kind)

    def __getattr__(self, name):
        return getattr(self.f, name)


def monitor_card(rec, card, catalog, fetcher, at, cfg, rcfg, classes=()):
    """-> (action, changes). The official home page first: when it answers, the Research Engine reads the pages
    again and the record keeps every change. When it does not, the facts and sources are NOT touched (a site that
    is down for a day says nothing about its prices): the failure is counted in quality.monitoring."""
    before = snapshot(rec)
    old = D(D(rec.get("quality")).get("monitoring"))
    url = card.get("url") or ""
    home = fetcher.get(url, "home")
    if home.ok:
        info = RS.research_card(rec, card, catalog, HomeOnce(fetcher, url, home),
                                int(rcfg.get("max_pages_per_item", 6)), at=at)
    else:
        info = {"pages": [{"url": url, "status": home.status, "read": False, "why": home.blocked or home.reason,
                           "final": home.final_url}],
                "mismatches": []}
        # the sources stay as they are: in the Evidence Store an unavailable source makes its facts outdated,
        # and one failed visit is not a reason for that. The failure is counted in quality.monitoring; a person
        # decides after unpublish_after_failures (a full research run then writes the sources down).
    changes = compare(before, rec, card, catalog, info)
    if home.ok and int(old.get("failures") or 0):
        changes.append({"kind": "site_back", "target": url, "old": old.get("failures")})
    kinds = {c["kind"] for c in changes}
    failures = int(old.get("failures") or 0) + 1 if "site_down" in kinds else 0 if "not_checked" not in kinds \
        else int(old.get("failures") or 0)
    action = action_for(changes, failures, catalog, cfg)
    save_result(rec, catalog, at, action, changes, failures, cfg, list(classes))
    return action, changes


# ---------------------------------------------------------------- light check (older cards without a record)
def light_check(card, fetcher, old, at, cfg):
    page = fetcher.get(card.get("url") or "", "home")
    changes = []
    if page.ok:
        if E.url_problem(page.final_url):
            changes.append({"kind": "excluded_redirect", "target": page.final_url})
        elif moved(card.get("url"), page.final_url):
            changes.append({"kind": "url_moved", "target": card.get("url"), "new": page.final_url})
        failures = 0
    else:
        why = str(page.blocked or page.reason or "")
        blocked = bool(page.blocked) and "redirects to an address that is never used" not in why or \
            why.startswith("not an HTML page")
        if "redirects to an address that is never used" in why:
            changes.append({"kind": "excluded_redirect", "target": page.final_url})
        changes.append({"kind": "not_checked" if blocked else "site_down", "target": card.get("url"),
                        "new": page.status, "why": why[:160]})
        failures = int(D(old).get("failures") or 0) + (0 if blocked else 1)
    action = action_for(changes, failures, None, cfg)
    return {"checked_at": at, "http_status": page.status, "final_url": page.final_url, "ok": page.ok,
            "failures": failures, "action": action, "changes": changes}


# ---------------------------------------------------------------- page quality (spec 10.4)
def shingles(text, k=3):
    w = re.findall(r"\w+", str(text or "").lower())
    return {" ".join(w[i:i + k]) for i in range(max(0, len(w) - k + 1))}


def page_quality(catalog, root, cards, cfg):
    from core.quality import seo as S  # late: only the page part of the SEO Reviewer is used
    try:
        issues = S.pages_report(catalog, root)
    except Exception as e:  # noqa: BLE001 - a broken page check is reported, never stops the monitoring
        issues = {"*": ["page check failed: %s" % str(e)[:160]]}
    dups = []
    sh = [(c.get("id"), shingles(c.get("desc_en"))) for c in cards if c.get("id")]
    sh = [(i, s) for i, s in sh if len(s) >= 6]
    for a in range(len(sh)):
        for b in range(a + 1, len(sh)):
            inter = len(sh[a][1] & sh[b][1])
            if inter:
                j = inter / float(len(sh[a][1] | sh[b][1]))
                if j >= float(cfg["duplicate_threshold"]):
                    dups.append([sh[a][0], sh[b][0], round(j, 2)])
    gaps = {}
    for c in cards:
        miss = [lang for lang in ("en", "ru", "uk") if not str(c.get("desc_" + lang) or "").strip()]
        if c.get("id") and miss:
            gaps[c["id"]] = miss
    return {"issues": issues, "duplicates": dups[:50], "language_gaps": gaps}


# ---------------------------------------------------------------- state file
def state_path(catalog, root):
    return os.path.join(root, STATE_DIR, "%s.json" % catalog)


def load_state(catalog, root):
    try:
        with open(state_path(catalog, root), encoding="utf-8") as f:
            s = json.load(f)
        if isinstance(s, dict):
            return s
    except (OSError, ValueError):
        pass
    return {}


def save_state(catalog, root, st):
    p = state_path(catalog, root)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(json.dumps(st, indent=2, ensure_ascii=False, sort_keys=True) + "\n")


# ---------------------------------------------------------------- one run
def run(catalog, root=REPO, fetcher=None, cfg=None, rcfg=None, today=None):
    on, c, rc = load_config(root)
    cfg, rcfg = cfg or c, rcfg or rc
    at = today + "T12:00:00Z" if today else E.now_ts()  # --today: tests and re-runs of a given day
    today = at[:10]
    cards = [x for x in RS.cards(catalog, root) if isinstance(x, dict) and x.get("id")]
    by_id = {x["id"]: x for x in cards}
    fetcher = fetcher or RS.Fetcher(delay=rcfg["delay_seconds"], timeout=rcfg["timeout_seconds"],
                                    max_bytes=rcfg["max_bytes"],
                                    deadline=time.monotonic() + float(cfg["time_budget_seconds"]))
    st = load_state(catalog, root)
    st.update(schema_version=1, catalog=catalog, monitor_version=MONITOR_VERSION)
    summary = {"catalog": catalog, "monitor_version": MONITOR_VERSION, "checked_at": at, "deep": [], "light": [],
               "skipped": [], "actions": {}}
    # records: deep check of the due ones, most urgent first
    d = os.path.join(root, E.STORE, catalog)
    recs = {}
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        try:
            rec = E.load_record(os.path.join(d, n))
        except (OSError, ValueError):
            continue
        if rec.get("item_id") in by_id:
            recs[rec["item_id"]] = rec
    queue = []
    for iid, rec in recs.items():
        try:
            pr, classes = due(rec, today, cfg)
        except Exception:  # noqa: BLE001 - a damaged record is not monitored, the validator reports it
            continue
        if classes:
            queue.append((-pr, str(D(D(rec.get("quality")).get("monitoring")).get("checked_at") or ""), iid, classes))
    queue.sort()
    for _, _, iid, classes in queue[:int(cfg["max_deep_per_run"])]:
        if fetcher.out_of_time():
            summary["skipped"].append({"id": iid, "why": "time budget of this run is used up"})
            continue
        rec = recs[iid]
        try:
            action, changes = monitor_card(rec, by_id[iid], catalog, fetcher, at, cfg, rcfg, classes)
            E.save_record(rec, root, today=today)
        except Exception as e:  # noqa: BLE001 - one card never stops the others
            summary["skipped"].append({"id": iid, "why": "monitoring failed: %s" % str(e)[:200]})
            continue
        summary["actions"][action] = summary["actions"].get(action, 0) + 1
        summary["deep"].append({"id": iid, "name": by_id[iid].get("name_en") or by_id[iid].get("name"),
                                "action": action, "due": classes, "kinds": sorted({x["kind"] for x in changes})})
        log("%s/%s (deep, %s): %s %s" % (catalog, iid, ",".join(classes), action,
                                         ", ".join(sorted({x["kind"] for x in changes}))))
    summary["skipped"] += [{"id": q[2], "why": "over the per-run limit (next run)"}
                           for q in queue[int(cfg["max_deep_per_run"]):]]
    # older cards without a record: the official address only, oldest check first
    light = D(st.get("light"))
    light = {k: v for k, v in light.items() if k in by_id and k not in recs}
    t = day(today)
    cand = []
    for x in cards:
        if x["id"] in recs:
            continue
        last = day(D(light.get(x["id"])).get("checked_at"))
        failing = D(light.get(x["id"])).get("action") not in (None, "NO_ACTION")
        if last is None or (t - last).days >= int(cfg["light_interval_days"]) or (failing and (t - last).days >= 1):
            cand.append((last.isoformat() if last else "", x["id"]))
    cand.sort()
    for _, iid in cand[:int(cfg["max_light_per_run"])]:
        if fetcher.out_of_time():
            break
        try:
            r = light_check(by_id[iid], fetcher, light.get(iid), at, cfg)
        except Exception as e:  # noqa: BLE001
            summary["skipped"].append({"id": iid, "why": "light check failed: %s" % str(e)[:200]})
            continue
        light[iid] = r
        summary["actions"][r["action"]] = summary["actions"].get(r["action"], 0) + 1
        summary["light"].append({"id": iid, "name": by_id[iid].get("name_en") or by_id[iid].get("name"),
                                 "action": r["action"], "kinds": sorted({x["kind"] for x in r["changes"]})})
    st["light"] = light
    # pages of the catalog
    pq = page_quality(catalog, root, cards, cfg)
    known = D(D(st.get("pages")).get("issues"))
    pq["new_issues"] = sorted(k for k in pq["issues"] if k not in known)
    pq["checked_at"] = at
    st["pages"] = pq
    # the numbers of spec 10.7 and the trend
    now_recs = [E.get_record(catalog, i, root) or recs[i] for i in recs]
    scores = [D(D(D(r.get("quality")).get("controller")).get("score")).get("total") for r in now_recs]
    scores = [s for s in scores if isinstance(s, (int, float)) and not isinstance(s, bool)]
    stale_days = int(cfg["stale_source_days"])
    stale = sum(1 for r in now_recs for s in L(r.get("sources"))
                if day(s.get("last_checked_at")) and t and (t - day(s["last_checked_at"])).days >= stale_days)
    conflicts = sum(1 for r in now_recs for c in L(r.get("conflicts")) if not c.get("resolved_at"))
    problems = sum(1 for r in now_recs if D(D(r.get("quality")).get("monitoring")).get("action")
                   not in (None, "NO_ACTION")) + sum(1 for v in light.values() if v.get("action") != "NO_ACTION")
    point = {"date": today, "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
             "problem_cards": problems, "pages_with_issues": len(pq["issues"]), "duplicates": len(pq["duplicates"])}
    trend = [p for p in L(st.get("trend")) if p.get("date") != today] + [point]
    st["trend"] = trend[-int(cfg["keep_trend"]):]
    before = st["trend"][-2] if len(st["trend"]) > 1 else None
    summary.update(checked=len(summary["deep"]) + len(summary["light"]), stale_sources=stale, conflicts=conflicts,
                   changes=sum(len(x["kinds"]) for x in summary["deep"] + summary["light"] if x["action"] != "NO_ACTION"),
                   problem_cards=problems, update_required=summary["actions"].get("UPDATE_REQUIRED", 0),
                   human=summary["actions"].get("HUMAN_REVIEW_REQUIRED", 0),
                   unpublish=summary["actions"].get("UNPUBLISH_RECOMMENDED", 0),
                   pages_with_issues=len(pq["issues"]), new_page_issues=len(pq["new_issues"]),
                   duplicates=len(pq["duplicates"]), language_gaps=len(pq["language_gaps"]),
                   trend={"now": point, "before": before}, records=len(recs), cards=len(cards))
    save_state(catalog, root, st)
    return summary


def report_lines(s):
    """Telegram lines (spec 10.7). Russian, short; numbers of cards only, never traffic."""
    if s.get("disabled"):
        return []
    a = s.get("actions", {})
    head = "🩺 Мониторинг качества (только отчёт, страницы не снимаются): проверено %d (подробно %d, адрес %d)" % (
        s.get("checked", 0), len(s.get("deep", [])), len(s.get("light", [])))
    parts = ["%s — %d" % (ACTION_RU[k], a[k]) for k in ("UPDATE_REQUIRED", "HUMAN_REVIEW_REQUIRED",
                                                       "UNPUBLISH_RECOMMENDED", "RECHECK_REQUIRED") if a.get(k)]
    head += (": " + ", ".join(parts) if parts else ", без проблем") + "."
    lines = [head]
    extra = []
    if s.get("conflicts"):
        extra.append("противоречий источников — %d" % s["conflicts"])
    if s.get("stale_sources"):
        extra.append("источников старше %s дн. — %d" % (DEFAULTS["stale_source_days"], s["stale_sources"]))
    if s.get("new_page_issues"):
        extra.append("новых проблем страниц — %d (всего страниц с проблемами %d)" % (s["new_page_issues"],
                                                                                   s["pages_with_issues"]))
    if s.get("duplicates"):
        extra.append("похожих описаний — %d" % s["duplicates"])
    tr = s.get("trend") or {}
    now, before = D(tr.get("now")), D(tr.get("before"))
    if now.get("avg_score") is not None:
        extra.append("средняя оценка %s%s" % (now["avg_score"], " (было %s)" % before["avg_score"]
                                              if before.get("avg_score") is not None else ""))
    if extra:
        lines.append("  " + "; ".join(extra) + ".")
    for it in [x for x in s.get("deep", []) + s.get("light", []) if x["action"] != "NO_ACTION"][:3]:
        lines.append("  – %s: %s (%s)" % (it.get("name") or it["id"], ACTION_RU[it["action"]],
                                          ", ".join(CHANGE_RU.get(k, k) for k in it["kinds"][:3])))
    return lines


def show(catalog, iid, root=REPO):
    rec = E.get_record(catalog, iid, root)
    mon = D(D((rec or {}).get("quality")).get("monitoring"))
    if mon:
        print("%s/%s: %s (%s, %s), failures in a row %s" % (catalog, iid, mon.get("action"), mon.get("kind"),
                                                           mon.get("checked_at"), mon.get("failures")))
        for c in L(mon.get("changes")):
            print("  %s %s: %s -> %s" % (c.get("kind"), c.get("target"), c.get("old"), c.get("new")))
        print("  next due: %s" % json.dumps(mon.get("next_due"), ensure_ascii=False))
        return 0
    light = D(D(load_state(catalog, root).get("light")).get(iid))
    if light:
        print("%s/%s (address only): %s, HTTP %s, %s" % (catalog, iid, light.get("action"), light.get("http_status"),
                                                        light.get("checked_at")))
        return 0
    print("%s/%s: not monitored yet" % (catalog, iid))
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--catalog", required=True, choices=sorted(E.CATALOGS))
    r.add_argument("--today", default="")
    r.add_argument("--report", default="", help="write the Telegram lines here")
    r.add_argument("--offline", action="store_true", help="no network (tests)")
    r.add_argument("--root", default=REPO)
    s = sub.add_parser("show")
    s.add_argument("catalog", choices=sorted(E.CATALOGS))
    s.add_argument("item_id")
    s.add_argument("--root", default=REPO)
    a = ap.parse_args(argv)
    if a.cmd == "show":
        return show(a.catalog, a.item_id, a.root)
    on, cfg, rcfg = load_config(a.root)
    from core.quality import pipeline as P
    if not on or not cfg.get("enabled", True) or not P.stage_on(P.load(a.root), "monitoring"):
        print("quality monitoring: switched off in core/quality.json")
        print("MONITOR_SUMMARY " + json.dumps({"catalog": a.catalog, "disabled": True}))
        return 0
    offline = a.offline or os.environ.get("QUALITY_RESEARCH_OFFLINE") == "1"
    fetcher = RS.Fetcher(opener=RS.offline_opener if offline else RS.live_opener,
                         delay=0 if offline else rcfg["delay_seconds"], timeout=rcfg["timeout_seconds"],
                         max_bytes=rcfg["max_bytes"], deadline=time.monotonic() + float(cfg["time_budget_seconds"]))
    s = run(a.catalog, a.root, fetcher, cfg, rcfg, a.today or None)
    print("MONITOR_SUMMARY " + json.dumps({k: v for k, v in s.items()}, ensure_ascii=False))
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            text = "\n".join(report_lines(s))  # Telegram HTML: names are escaped
            f.write(text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") + "\n" if text else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
