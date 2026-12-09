#!/usr/bin/env python3
"""How much of the Vercel Hobby deployment limit (100 per rolling 24 h, whole account) is used,
and when slots free up again, in Kyiv time.

Needs VERCEL_TOKEN (optional VERCEL_TEAM_ID). Counts every deployment of every project in the scope,
including previews and builds cancelled by the Ignored Build Step (they count toward the limit too).
Prints a ::notice:: annotation so the answer is visible on the run page.
"""
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vercel_catalog import ApiError, Vercel, known_projects  # noqa: E402

LIMIT = int(os.environ.get("VERCEL_DAILY_LIMIT", "100"))
WINDOW_MS = 24 * 3600 * 1000
KYIV = ZoneInfo("Europe/Kyiv")


def kyiv(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).astimezone(KYIV).strftime("%d.%m %H:%M")


def deployments_since(v, since_ms):
    out, until = [], None
    for _ in range(20):
        q = {"limit": "100", "since": str(since_ms)}
        if until:
            q["until"] = str(until)
        data = v.call("GET", "/v6/deployments", **q)
        batch = data.get("deployments", [])
        out += batch
        nxt = (data.get("pagination") or {}).get("next")
        if not batch or not nxt:
            break
        until = nxt
    seen, uniq = set(), []
    for d in out:
        if d.get("uid") not in seen:
            seen.add(d.get("uid"))
            uniq.append(d)
    return uniq


def main():
    token = os.environ.get("VERCEL_TOKEN", "").strip()
    if not token:
        print("::error::VERCEL_TOKEN is not set")
        return 1
    v = Vercel(token, os.environ.get("VERCEL_TEAM_ID", "").strip())
    v.resolve_scope(known_projects())
    now = int(time.time() * 1000)
    try:
        deps = deployments_since(v, now - WINDOW_MS)
    except ApiError as e:
        print("::error::Vercel API HTTP %s: %s" % (e.status, e.body))
        return 1
    times = sorted(d.get("createdAt") or d.get("created") or 0 for d in deps)
    n = len(times)
    by_project = Counter(d.get("name", "?") for d in deps)
    by_target = Counter((d.get("target") or "preview") for d in deps)
    lines = ["Сейчас %s (Киев). За последние 24 ч развёртываний: %d из %d." % (kyiv(now), n, LIMIT),
             "По проектам: " + ", ".join("%s %d" % kv for kv in by_project.most_common()),
             "Production %d, превью %d." % (by_target.get("production", 0), n - by_target.get("production", 0)),
             "Статусы: " + ", ".join("%s %d" % kv for kv in Counter((d.get("state") or d.get("readyState") or "?") for d in deps).most_common())]
    errs = sorted((d.get("createdAt") or 0) for d in deps if (d.get("state") or d.get("readyState")) == "ERROR")
    if errs:
        lines.append("ERROR: первая %s, последняя %s (Киев)." % (kyiv(errs[0]), kyiv(errs[-1])))
    ok = sorted((d.get("createdAt") or 0) for d in deps if (d.get("state") or d.get("readyState")) != "ERROR")
    if len(ok) >= LIMIT:
        lines.append("Если ERROR не считаются: первое свободное %s по Киеву." % kyiv(ok[len(ok) - LIMIT] + WINDOW_MS))
    lines.append("Источники: " + ", ".join("%s %d" % kv for kv in Counter(d.get("source") or "?" for d in deps).most_common()))
    recent = [d for d in deps if (d.get("createdAt") or d.get("created") or 0) >= now - 6 * 3600 * 1000]
    if recent:
        # who keeps creating deployments right now: project / state / target / source
        rows = Counter("%s %s %s %s" % (d.get("name", "?"), d.get("state") or d.get("readyState") or "?",
                                        d.get("target") or "preview", d.get("source") or "?") for d in recent)
        lines.append("За последние 6 ч (%d): " % len(recent) + ", ".join("%s ×%d" % kv for kv in rows.most_common(12)))
    hours = Counter(kyiv(t)[:8] + "00" for t in times)
    lines.append("По часам: " + ", ".join("%s %d" % kv for kv in sorted(hours.items())))
    if n >= LIMIT:
        # rolling window: the k-th oldest deployment leaves the window 24 h after it was created
        first = times[n - LIMIT] + WINDOW_MS
        lines.append("Лимит исчерпан. Первое свободное развёртывание: %s по Киеву." % kyiv(first))
        for free in (5, 10, 20):
            if n - LIMIT + free - 1 < n:
                lines.append("%d свободных: %s по Киеву." % (free, kyiv(times[n - LIMIT + free - 1] + WINDOW_MS)))
    else:
        lines.append("Свободно ещё %d развёртываний прямо сейчас." % (LIMIT - n))
        if times:
            lines.append("Самое старое из окна освободится %s по Киеву." % kyiv(times[0] + WINDOW_MS))
    for l in lines:
        print(l)
    print("::notice title=Лимит Vercel::" + "%0A".join(lines))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("\n".join("- " + l for l in lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
