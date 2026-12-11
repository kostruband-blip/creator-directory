#!/usr/bin/env python3
"""Day 60 / day 90 review of the catalogs by Google Search Console data (step 7).

    python3 core/review.py                 # report only
    python3 core/review.py --apply         # also switch day-60 failures to noindex and rebuild them
    options: --today YYYY-MM-DD  --report FILE

For every published site (CreatorDirectory + every folder with "vercel_project") it reads impressions and clicks
of the last "window_days" (28) days from Search Console (secret GOOGLE_SA_JSON, the same service account that
registered the sites) and the publication date (site.json "factory.published", else the commit that added
"vercel_project" to site.json).

Decisions are made ONLY for factory catalogs (site.json has "factory"); the hand-made catalogs are just reported:
  * younger than 60 days                                 -> growing, nothing to do;
  * day 60-89 and fewer than day60_min_impressions       -> noindex: site.json "noindex": true, the pages get
                                                            <meta name="robots" content="noindex"> (the "Catalog
                                                            review" workflow opens a pull request with it);
  * day 90+ and (noindex, or fewer than day90_min_impressions and fewer than day90_min_clicks)
                                                         -> merge into a related catalog or remove (a person
                                                            decides; the URL guard requires redirects);
  * otherwise                                            -> keep.
No Search Console data (no secret, site not verified, API error) -> no decision, never a noindex.
Speed-up gate: when at least 5 of the first 10 factory catalogs reached day 60 and at least "speedup_share" of them
have impressions, the report recommends publishing more than 1-2 catalogs per week.
Thresholds: core/factory/config.json "review".
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)  # run as a script: core/html.py must not shadow the stdlib html module
import argparse  # noqa: E402
import datetime  # noqa: E402
import json  # noqa: E402
import subprocess  # noqa: E402
from urllib.parse import quote  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.append(REPO)
from core import catalog  # noqa: E402

ROOT_SITE = (os.environ.get("SITE_URL") or "https://creator-directory-chi.vercel.app").rstrip("/")
LAG_DAYS = 3  # Search Console data of the last 2-3 days is incomplete


def published_on(folder, cfg, repo=REPO):
    """Publication date (datetime.date) of a catalog folder, None if unknown."""
    d = (cfg.get("factory") or {}).get("published")
    if d and catalog.DATE.match(str(d)):
        return datetime.date.fromisoformat(d)
    if not cfg.get("vercel_project"):
        return None
    r = subprocess.run(["git", "log", "--reverse", "--format=%as", "-S", '"vercel_project"', "--",
                        os.path.join(folder, "site.json")], cwd=repo, capture_output=True, text=True)
    dates = [x for x in r.stdout.split() if catalog.DATE.match(x)]
    return datetime.date.fromisoformat(dates[0]) if r.returncode == 0 and dates else None


def sites(repo=REPO):
    """[{folder, url, cfg, published, factory}] of the published sites; the root first."""
    out = [{"folder": "", "name": "creator-directory", "url": ROOT_SITE, "cfg": {}, "published": None, "factory": False}]
    for d in sorted(os.listdir(repo)):
        path = os.path.join(repo, d, "site.json")
        if d.startswith(".") or not os.path.isfile(path):
            continue
        try:
            cfg = catalog.load_json(path)
        except ValueError:
            continue
        if not cfg.get("vercel_project") or not str(cfg.get("site_url", "")).startswith("https://"):
            continue
        if cfg.get("moved_to"):  # moved into another catalog: only redirects left, nothing to review
            continue
        out.append({"folder": d, "name": d, "url": cfg["site_url"].rstrip("/"), "cfg": cfg,
                    "published": published_on(d, cfg, repo), "factory": isinstance(cfg.get("factory"), dict)})
    return out


def published_in_last(days, repo=REPO, today=None):
    today = today or datetime.date.today()
    try:
        return sum(1 for s in sites(repo) if s["published"] and (today - s["published"]).days < days)
    except OSError:
        return None


def gsc_fetcher():
    """fetch(site_url, start, end) -> (impressions, clicks), or None without GOOGLE_SA_JSON."""
    sa = os.environ.get("GOOGLE_SA_JSON", "").strip()
    if not sa and not os.environ.get("GOOGLE_TEST_BEARER"):
        return None
    sys.path.insert(0, os.path.join(REPO, ".github", "scripts"))
    import search_engines as se
    g = se.Google(sa)

    def fetch(url, start, end):
        site = quote(url.rstrip("/") + "/", safe="")
        _, data = se.http("POST", se.GSC + "/sites/%s/searchAnalytics/query" % site,
                          {"startDate": start, "endDate": end, "dataState": "all"}, g.headers())
        rows = (data or {}).get("rows") or [] if isinstance(data, dict) else []
        return (int(rows[0].get("impressions", 0)), int(rows[0].get("clicks", 0))) if rows else (0, 0)
    return fetch


def decide(site, age, data, rc):
    """(decision, action) - action is "noindex" or ""."""
    if not site["factory"]:
        return "hand-made catalog: report only", ""
    if age is None:
        return "publication date unknown", ""
    if age < 60:
        return "growing (day %d of 60)" % age, ""
    if data is None:
        return "no Search Console data: no decision", ""
    imp, clicks = data
    noindex = bool(site["cfg"].get("noindex"))
    if age >= 90:
        if noindex or (imp < rc["day90_min_impressions"] and clicks < rc["day90_min_clicks"]):
            return "day 90: merge into a related catalog or remove", ""
        return "keep", ""
    if noindex:
        return "noindex since %s, decision on day 90" % (site["cfg"].get("factory") or {}).get("noindex_since", "?"), ""
    if imp < rc["day60_min_impressions"]:
        return "day 60: fewer than %d impressions -> noindex" % rc["day60_min_impressions"], "noindex"
    return "keep", ""


def speed_gate(rows, rc):
    fac = sorted((r for r in rows if r["site"]["factory"] and r["site"]["published"]),
                 key=lambda r: r["site"]["published"])[:10]
    ripe = [r for r in fac if r["age"] is not None and r["age"] >= 60 and r["data"] is not None]
    if len(ripe) < 5:
        return "too early: %d of the first factory catalogs reached day 60 with data (5 needed). Keep 1-2 per week." % len(ripe)
    hit = sum(1 for r in ripe if r["data"][0] > 0)
    if hit >= rc["speedup_share"] * len(ripe):
        return "%d of %d first catalogs have impressions by day 60: you can speed up to 3-5 per week." % (hit, len(ripe))
    return "%d of %d first catalogs have impressions by day 60: keep 1-2 per week, improve topics first." % (hit, len(ripe))


def apply_noindex(site, today, repo=REPO):
    path = os.path.join(repo, site["folder"], "site.json")
    cfg = catalog.load_json(path)
    cfg["noindex"] = True
    cfg.setdefault("factory", {})["noindex_since"] = today.isoformat()
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    return catalog.run(os.path.join(repo, site["folder"]))


def review(today=None, fetch=None, apply=False, repo=REPO, rc=None):
    today = today or datetime.date.today()
    rc = rc or catalog.load_json(os.path.join(REPO, "core", "factory", "config.json"))["review"]
    end = today - datetime.timedelta(days=LAG_DAYS)
    start = end - datetime.timedelta(days=int(rc["window_days"]) - 1)
    rows = []
    for s in sites(repo):
        age = (today - s["published"]).days if s["published"] else None
        data, err = None, ""
        if fetch:
            try:
                data = fetch(s["url"], start.isoformat(), end.isoformat())
            except Exception as e:  # one site must not stop the review
                err = str(e)[:160]
        decision, action = decide(s, age, data, rc)
        rows.append({"site": s, "age": age, "data": data, "error": err, "decision": decision, "action": action})
    changed = []
    if apply:
        for r in rows:
            if r["action"] == "noindex" and apply_noindex(r["site"], today, repo) == 0:
                changed.append(r["site"]["folder"])
    return {"rows": rows, "changed": changed, "gate": speed_gate(rows, rc), "start": start, "end": end,
            "has_data": fetch is not None}


def report_md(res):
    out = ["## Catalog review: Search Console %s - %s" % (res["start"], res["end"])]
    if not res["has_data"]:
        out.append("No GOOGLE_SA_JSON secret: ages only, no decisions.")
    out.append("\n| Site | Day | Impressions | Clicks | Decision |\n|---|---|---|---|---|")
    for r in res["rows"]:
        s = r["site"]
        imp, clicks = r["data"] if r["data"] else ("—", "—")
        out.append("| [%s](%s) | %s | %s | %s | %s%s |" % (
            s["name"], s["url"], r["age"] if r["age"] is not None else "—", imp, clicks, r["decision"],
            " (error: %s)" % r["error"] if r["error"] else ""))
    out.append("\n**Speed:** %s" % res["gate"])
    if res["changed"]:
        out.append("\n**Switched to noindex:** %s" % ", ".join(res["changed"]))
    return "\n".join(out) + "\n"


def main(argv):
    ap = argparse.ArgumentParser(description="Day 60 / 90 catalog review by Search Console data")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--today", default="")
    ap.add_argument("--report", default="")
    a = ap.parse_args(argv)
    today = datetime.date.fromisoformat(a.today) if a.today else None
    res = review(today, gsc_fetcher(), a.apply)
    md = report_md(res)
    print(md)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(md)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write("changed=%s\nfolders=%s\n" % ("true" if res["changed"] else "false", " ".join(res["changed"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
