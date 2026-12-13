#!/usr/bin/env python3
"""Schedule watchdog: did every cron-job.org job really start its workflow during the last 24 hours?

Nothing here uses GitHub's own `schedule:` (it skips and delays runs). The watchdog runs inside the daily update
(daily_update.yml, started by cron-job.org) and reads the run lists through the GitHub API:
every slot of every job in JOBS (cron-job.org timetable, Europe/Kyiv) must have a run of its workflow
(event workflow_dispatch or schedule, not started by another workflow) created within MATCH minutes of the slot.
Missing slots go into the Telegram report with what to check in cron-job.org.

Who watches the watchdog: the daily update pings a dead man's switch (Healthchecks.io, secret HEALTHCHECKS_URL)
at the end of every scheduled run; when no ping arrives on time, Healthchecks.io itself sends the alert -
independent of GitHub and cron-job.org. See docs/cron-job.md.

    python3 core/watchdog.py [--hours 24] [--report FILE]
"""
import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

KYIV = ZoneInfo("Europe/Kyiv")
API = "https://api.github.com"
OWNER = "kostruband-blip"
MATCH_BEFORE = dt.timedelta(minutes=3)   # cron-job.org may fire a few seconds early
MATCH_AFTER = dt.timedelta(minutes=30)   # a dispatch queued late still counts
SETTLE = dt.timedelta(minutes=10)        # slots younger than this are not judged yet
BOT = "github-actions[bot]"              # runs started by other workflows do not prove the timetable works

# The cron-job.org timetable (docs/cron-job.md). Paused / optional jobs are not listed:
# new_catalog.yml (paused 12.12.2026), placements.yml (paid placements are off). daily_update.yml is not here either:
# the watchdog runs inside it (its own 24 h window never holds its slot) - Healthchecks.io watches it instead.
JOBS = [
    {"name": "Деплой сайтов", "repo": "creator-directory", "file": "vercel_deploy.yml", "cron": "23 */2 * * *"},
    {"name": "Outreach", "repo": "creator-directory", "file": "outreach.yml", "cron": "0 12 * * 4"},
    {"name": "Проверка каталогов", "repo": "creator-directory", "file": "catalog_review.yml", "cron": "41 8 * * 1"},
    {"name": "Поисковики", "repo": "creator-directory", "file": "search_engines.yml", "cron": "17 7 * * 1"},
    {"name": "Сводка сайтов", "repo": "creator-directory", "file": "weekly_summary.yml", "cron": "7 9 * * 1"},
    {"name": "Сказки: новое приложение", "repo": "Skazki", "file": "new_app.yml", "cron": "47 10 * * 2,5"},
]
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]


def _field(spec, lo, hi):
    """One cron field -> set of ints. Supports *, */n, a-b, a-b/n, a,b,c."""
    out = set()
    for part in spec.split(","):
        rng, _, step = part.partition("/")
        step = int(step) if step else 1
        if rng == "*":
            a, b = lo, hi
        elif "-" in rng:
            a, b = (int(x) for x in rng.split("-"))
        else:
            a = b = int(rng)
        out.update(range(a, b + 1, step))
    return out


def slots(cron, start, end, tz=KYIV):
    """Times (aware, tz) in (start, end] when a 5-field cron fires. Day of week: 0 or 7 = Sunday."""
    mi, ho, dom, mon, dow = cron.split()
    M, H, D, MO = _field(mi, 0, 59), _field(ho, 0, 23), _field(dom, 1, 31), _field(mon, 1, 12)
    W = {d % 7 for d in _field(dow, 0, 7)}
    t = start.astimezone(tz).replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
    end = end.astimezone(tz)
    out = []
    while t <= end:
        # cron weekday: 0 = Sunday; Python: 0 = Monday
        if t.minute in M and t.hour in H and t.month in MO and t.day in D and (t.weekday() + 1) % 7 in W:
            out.append(t)
        t += dt.timedelta(minutes=1)
    return out


def _get(url, token):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "watchdog",
                                               **({"Authorization": "Bearer " + token} if token else {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def fetch_runs(repo, file, since, token=""):
    """Runs of one workflow created since `since` (aware) -> list of (created_at aware UTC, event, actor)."""
    url = "%s/repos/%s/%s/actions/workflows/%s/runs?per_page=100&created=%%3E%%3D%s" % (
        API, OWNER, repo, file, since.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    try:
        data = _get(url, token)
    except urllib.error.HTTPError as e:
        if token and e.code in (401, 403, 404):  # the job token may not see another repo: public data needs none
            data = _get(url, "")
        else:
            raise
    out = []
    for r in data.get("workflow_runs", []):
        created = dt.datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
        out.append((created, r.get("event", ""), (r.get("triggering_actor") or r.get("actor") or {}).get("login", "")))
    return out


def check(now, hours=24, getter=fetch_runs, jobs=JOBS):
    """-> list of {"job", "expected": [slots], "missed": [slots], "error": str}."""
    start = now - dt.timedelta(hours=hours)
    res = []
    for j in jobs:
        expected = slots(j["cron"], start, now - SETTLE)
        item = {"job": j, "expected": expected, "missed": [], "error": ""}
        res.append(item)
        if not expected:
            continue
        try:
            runs = [c for c, ev, actor in getter(j["repo"], j["file"], expected[0] - MATCH_BEFORE)
                    if ev in ("workflow_dispatch", "schedule") and actor != BOT]
        except Exception as e:  # noqa: BLE001 - one unreadable list must not hide the others
            item["error"] = str(e)[:200]
            continue
        item["missed"] = [s for s in expected if not any(s - MATCH_BEFORE <= c <= s + MATCH_AFTER for c in runs)]
    return res


def _when(t):
    t = t.astimezone(KYIV)
    return "%s %s" % (WEEKDAYS[t.weekday()], t.strftime("%d.%m %H:%M"))


def report(res, hours=24):
    """Telegram HTML (Russian)."""
    checked = [r for r in res if r["expected"]]
    bad = [r for r in checked if r["missed"] or r["error"]]
    total = sum(len(r["expected"]) for r in checked)
    if not bad:
        return "🛡 <b>Сторож расписания</b> (за %d ч): все запуски по расписанию были — %d из %d (%s)." % (
            hours, total, total, ", ".join(r["job"]["name"] for r in checked) or "нет заданий в этом окне")
    lines = ["⚠ <b>Сторож расписания</b> (за %d ч): cron-job.org запустил не всё." % hours]
    for r in bad:
        j = r["job"]
        if r["error"]:
            lines.append("• %s (<code>%s</code>): не удалось проверить — %s" % (j["name"], j["file"], r["error"]))
            continue
        n, m = len(r["expected"]), len(r["missed"])
        shown = ", ".join(_when(s) for s in r["missed"][:4]) + (" и ещё %d" % (m - 4) if m > 4 else "")
        lines.append("• %s (<code>%s/%s</code>): не было %d из %d — %s" % (j["name"], j["repo"], j["file"], m, n, shown))
    ok = [r["job"]["name"] for r in checked if r not in bad]
    if ok:
        lines.append("Сработали: %s." % ", ".join(ok))
    lines.append("Проверьте эти задания в https://console.cron-job.org/jobs: включены ли (Enabled), какой ответ в "
                 "History (должен быть 204; 401 — токен истёк, 404 — опечатка в адресе или токен не видит репозиторий).")
    return "\n".join(lines)


def main(argv):
    ap = argparse.ArgumentParser(description="Did every cron-job.org job start its workflow?")
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--report", default="")
    a = ap.parse_args(argv)
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    res = check(dt.datetime.now(dt.timezone.utc), a.hours, getter=lambda r, f, s: fetch_runs(r, f, s, token))
    text = report(res, a.hours)
    print(text)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    missed = [r["job"]["file"] for r in res if r["missed"] or r["error"]]
    if missed:
        print("::warning::Schedule watchdog: missed or unchecked runs: %s" % ", ".join(missed))
    return 0  # a missed job is reported, it never fails the daily update


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
