#!/usr/bin/env python3
"""Offline tests of core/watchdog.py: cron slots in Kyiv time, matching runs to slots, the Telegram text."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import watchdog as W  # noqa: E402

UTC = dt.timezone.utc


def ok(cond, msg):
    if not cond:
        print("FAIL: " + msg)
        sys.exit(1)


def kyiv(*a):
    return dt.datetime(*a, tzinfo=W.KYIV)


def test_slots():
    s = W.slots("23 */2 * * *", kyiv(2026, 12, 12, 10, 37), kyiv(2026, 12, 13, 10, 27))
    ok(len(s) == 12 and s[0] == kyiv(2026, 12, 12, 12, 23) and s[-1] == kyiv(2026, 12, 13, 10, 23), "every 2 h: %s" % s[:2])
    ok(s[0].astimezone(UTC).hour == 10, "Kyiv is UTC+2 in December")
    s = W.slots("47 10 * * 2,5", kyiv(2026, 12, 7, 0, 0), kyiv(2026, 12, 14, 0, 0))
    ok([x.strftime("%a %d") for x in s] == ["Tue 08", "Fri 11"], "Tue + Fri: %s" % s)
    s = W.slots("41 8 * * 1", kyiv(2026, 12, 13, 10, 37), kyiv(2026, 12, 14, 10, 27))
    ok(s == [kyiv(2026, 12, 14, 8, 41)], "Monday: %s" % s)
    ok(W.slots("0 12 * * 0", kyiv(2026, 12, 12), kyiv(2026, 12, 14)) == W.slots("0 12 * * 7", kyiv(2026, 12, 12),
                                                                                  kyiv(2026, 12, 14)), "0 = 7 = Sunday")
    s = W.slots("0 3 * * *", kyiv(2027, 3, 27, 12), kyiv(2027, 3, 29, 12))
    ok([x.astimezone(UTC).hour for x in s] == [1, 0], "summer time: 03:00 Kyiv = 01:00 then 00:00 UTC")
    print("OK slots: Kyiv time, steps, lists, Sundays, summer time")


def test_check_and_report():
    now = kyiv(2026, 12, 14, 10, 40).astimezone(UTC)
    runs = {
        # deploy: every slot but two; one run by the daily update bot does not count
        "vercel_deploy.yml": [(s.astimezone(UTC) + dt.timedelta(seconds=20), "workflow_dispatch", "kostruband-blip")
                              for s in W.slots("23 */2 * * *", now - dt.timedelta(hours=24), now - W.SETTLE)
                              if s.hour not in (2, 4)] + [(kyiv(2026, 12, 14, 4, 30).astimezone(UTC),
                                                          "workflow_dispatch", W.BOT)],
        # Monday catalog review: 40 minutes late = missed; a push run never counts
        "catalog_review.yml": [(kyiv(2026, 12, 14, 9, 21).astimezone(UTC), "workflow_dispatch", "kostruband-blip"),
                               (kyiv(2026, 12, 14, 8, 41).astimezone(UTC), "push", "kostruband-blip")],
        "search_engines.yml": [(kyiv(2026, 12, 14, 7, 16, 58).astimezone(UTC), "workflow_dispatch", "kostruband-blip")],
        "weekly_summary.yml": [(kyiv(2026, 12, 14, 9, 7, 30).astimezone(UTC), "workflow_dispatch", "kostruband-blip")],
    }

    def getter(repo, file, since):
        if repo == "Skazki":
            raise RuntimeError("HTTP Error 502")
        return [r for r in runs.get(file, []) if r[0] >= since]
    res = W.check(now, 24, getter)
    by = {r["job"]["file"]: r for r in res}
    ok(len(by["vercel_deploy.yml"]["expected"]) == 12, "12 deploy slots, the 10:23 slot is judged")
    ok([s.hour for s in by["vercel_deploy.yml"]["missed"]] == [2, 4], "two missed deploys, the bot run does not count")
    ok("daily_update.yml" not in by, "the daily update is watched by Healthchecks.io, not by itself")
    ok(len(by["catalog_review.yml"]["missed"]) == 1, "40 minutes late / a push run = missed")
    ok(by["search_engines.yml"]["missed"] == [] and by["weekly_summary.yml"]["missed"] == [], "on time")
    ok(by["outreach.yml"]["expected"] == [], "Thursday job: nothing to judge on Monday")
    ok(by["new_app.yml"]["expected"] == [] and not by["new_app.yml"]["error"], "Skazki: no slot since Sunday, not read")
    t = W.report(res)
    ok("Сторож расписания" in t and "не было 2 из 12" in t and "пн 14.12 02:23" in t and "cron-job.org" in t, t)
    ok("Проверка каталогов" in t and "Поисковики" in t.split("Сработали:")[1], t)
    ok("Outreach" not in t, "jobs without a slot are not mentioned")

    now = kyiv(2026, 12, 15, 11, 30).astimezone(UTC)  # Tuesday: the Skazki slot 10:47 is judged
    res = W.check(now, 24, getter, jobs=[j for j in W.JOBS if j["repo"] == "Skazki"])
    ok(res[0]["error"] and "не удалось проверить" in W.report(res), "an unreadable list is reported, not hidden")

    good = W.check(now, 24, lambda r, f, s: [(x.astimezone(UTC), "workflow_dispatch", "u") for x in
                                             W.slots(next(j["cron"] for j in W.JOBS if j["file"] == f), s, now)],
                   jobs=W.JOBS)
    t = W.report(good)
    ok(t.startswith("🛡") and "все запуски по расписанию были" in t, t)
    print("OK check: missed / late / bot / push runs, errors, all-good text")


if __name__ == "__main__":
    test_slots()
    test_check_and_report()
    print("ALL OK")
