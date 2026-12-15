#!/usr/bin/env python3
"""Own apps from the Skazki factory -> TaleNook (kids-directory/tales.json), on top with the "catalog pick" frame.

The Skazki repository (public) builds kids' apps in apps/<slug>/ (app.json: titles, tagline, age, content;
site.json: site_url, metrika_id). An app counts as published when its site.json has a Metrika counter (written by
the "Publish approved app" step) AND its site answers 200 with the app's title and that counter in the HTML. Every published app that
TaleNook does not list yet gets a card (featured, plan "top", like the other own products). The description is
built only from the app's own data (no Gemini, nothing invented).

Factory apps are learning games: they get "own": true and "section": "games" (TaleNook lists them on games/,
not among the fairy tales). At most build_site.OWN_TOP own products lead any list; --rank decides which: it reads
the Metrika visits of the last 30 days of every own product (counters from the Skazki site.json files, token
YANDEX_METRIKA_TOKEN) and writes kids-directory/own_rank.json {"order": [...]} when the order changes. Without
the token or any readable counter nothing changes (TaleNook: the order in tales.json, the newest game first).

Runs every day as the first step of "Daily catalog update" (daily_update.yml), before the rotation; the same
publishing checks as the daily update (core/daily_update.publish_checks "tales"); nothing changes when they fail.

    python3 core/own_apps.py --skazki /path/to/Skazki [--today YYYY-MM-DD] [--dry-run] [--report out.txt] [--rank]
"""
import argparse
import datetime
import glob
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import urlparse

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from core import daily_update as D  # noqa: E402

SKAZKI_GIT = "https://github.com/kostruband-blip/Skazki.git"
METRIKA_API = os.environ.get("METRIKA_API", "https://api-metrika.yandex.net").rstrip("/")
RANK_FILE = os.path.join("kids-directory", "own_rank.json")
AGES = [(0, 3), (3, 5), (5, 7), (7, 10)]
UA = "Mozilla/5.0 (compatible; TaleNookBot/1.0; +https://talenook.vercel.app/)"

# engine -> (content key, ru forms, uk forms, en singular/plural)
UNITS = {
    "quiz": ("questions", ("вопрос", "вопроса", "вопросов"), ("запитання", "запитання", "запитань"), ("question", "questions")),
    "reader": ("items", ("слово", "слова", "слов"), ("слово", "слова", "слів"), ("word", "words")),
    "trainer": ("cards", ("карточка", "карточки", "карточек"), ("картка", "картки", "карток"), ("card", "cards")),
    "missions": ("steps", ("шаг", "шага", "шагов"), ("крок", "кроки", "кроків"), ("step", "steps")),
}
GENERIC = (None, ("задание", "задания", "заданий"), ("завдання", "завдання", "завдань"), ("task", "tasks"))


def plural(n, forms):
    if n % 10 == 1 and n % 100 != 11:
        return forms[0]
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return forms[1]
    return forms[2]


def age_buckets(age):
    m = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", str(age or ""))
    if not m:
        return ["3-5", "5-7"]
    lo, hi = int(m.group(1)), int(m.group(2))
    out = ["%d-%d" % b for b in AGES if b[0] < hi and b[1] > lo]
    return out or ["3-5"]


def host(url):
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def published(skazki):
    """[(slug, site.json, app.json)] of apps that went through the publish step (Metrika counter set)."""
    out = []
    for site_path in sorted(glob.glob(os.path.join(skazki, "apps", "*", "site.json"))):
        folder = os.path.dirname(site_path)
        try:
            site = json.load(open(site_path, encoding="utf-8"))
            app = json.load(open(os.path.join(folder, "app.json"), encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if str(site.get("metrika_id") or "").strip() and str(site.get("site_url") or "").startswith("https://"):
            out.append((os.path.basename(folder), site, app))
    return out


def clip(s, n=460):
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0].rstrip(",;:—-") + "…"


def card(slug, site, app, today):
    t, tag, pro = app.get("title", {}), app.get("tagline", {}), (app.get("pro") or {}).get("text", {})
    key, ru, uk, en = UNITS.get(app.get("engine"), GENERIC)
    n = len(app.get(key) or []) if key else 0
    free = int(app.get("freeLevels") or 0)
    age = str(app.get("age") or "").replace(" ", "")
    parts = {
        "ru": ["%s. Для детей %s лет" % (tag.get("ru", "").rstrip("."), age)],
        "uk": ["%s. Для дітей %s років" % (tag.get("uk", "").rstrip("."), age)],
        "en": ["%s. For kids aged %s" % (tag.get("en", "").rstrip("."), age)],
    }
    if n:
        parts["ru"][0] += ": %d %s" % (n, plural(n, ru))
        parts["uk"][0] += ": %d %s" % (n, plural(n, uk))
        parts["en"][0] += ": %d %s" % (n, en[0] if n == 1 else en[1])
    if free:
        parts["ru"][0] += ", первые %d бесплатно, без рекламы и регистрации." % free
        parts["uk"][0] += ", перші %d безкоштовно, без реклами та реєстрації." % free
        parts["en"][0] += ", the first %d free, no ads, no sign-up." % free
    else:
        parts["ru"][0] += ", без рекламы и регистрации."
        parts["uk"][0] += ", без реклами та реєстрації."
        parts["en"][0] += ", no ads, no sign-up."
    for lang in ("ru", "uk", "en"):
        if pro.get(lang):
            parts[lang].append(pro[lang])
    paid = bool(app.get("pro"))
    return {
        "id": slug,
        "name": t.get("ru") or t.get("en") or slug,
        "name_en": t.get("en") or slug,
        "type": "app",
        "ages": age_buckets(age),
        "langs": ["ru", "uk", "en"],
        "platforms": ["web"],
        "pricing": "freemium" if paid else "free",
        "price_en": "Free levels, full version in Telegram" if paid else "Free",
        "price_ru": "Бесплатные уровни, полная версия — в Telegram" if paid else "Бесплатно",
        "price_uk": "Безкоштовні рівні, повна версія — у Telegram" if paid else "Безкоштовно",
        "ads": False,
        "offline": False,
        "url": site["site_url"].rstrip("/") + "/",
        "desc_en": clip(" ".join(parts["en"])),
        "desc_ru": clip(" ".join(parts["ru"])),
        "desc_uk": clip(" ".join(parts["uk"])),
        "featured": True,
        "plan": "top",
        "added_at": today,
        "own": True,
        "section": "games",
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def live(url, titles, metrika_id=""):
    """(ok, why): the site answers 200 itself (no redirect, no Vercel error), shows one of the titles and carries
    the app's own Metrika counter (rendered into the HTML by appkit/metrika.tsx). The counter proves the site is
    ours: a *.vercel.app name from site.json can belong to somebody else (safekids-app.vercel.app does)."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ru,uk;q=0.9,en;q=0.8"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=25) as r:
            if r.headers.get("x-vercel-error"):
                return False, "Vercel error %s" % r.headers.get("x-vercel-error")
            body = r.read(600000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return False, "HTTP %s" % e.code
    except Exception as e:  # noqa: BLE001 - any network problem = not live yet
        return False, "not reachable (%s)" % str(e)[:80]
    low = body.lower()
    if metrika_id and not re.search(r"ym\(\s*%s\s*," % re.escape(str(metrika_id)), body):
        return False, "the page has no Metrika counter %s (not our site or not deployed yet)" % metrika_id
    if not any(t and t.lower() in low for t in titles):
        return False, "the page does not show the app title"
    return True, ""


def sync(skazki, today, repo=REPO, opener=live, dry_run=False):
    """-> report {added, skipped, problems}. Leaves the changes only when they may go live (not in a dry run)."""
    rep = {"added": [], "skipped": [], "problems": []}
    path = os.path.join(repo, "kids-directory", "tales.json")
    data = json.load(open(path, encoding="utf-8"))
    classes = json.load(open(os.path.join(repo, "kids-directory", "classes.json"), encoding="utf-8"))["classes"]
    ids = {x["id"] for x in data["tales"]} | {x["id"] for x in classes}
    hosts = {host(x.get("url") or "") for x in data["tales"] + classes} - {""}
    for slug, site, app in published(skazki):
        c = card(slug, site, app, today)
        if host(c["url"]) in hosts:
            continue  # already listed (also after a rename of the card)
        if c["id"] in ids:
            c["id"] = "talenook-" + slug
            if c["id"] in ids:
                rep["skipped"].append("%s: the id is taken" % slug)
                continue
        ok, why = opener(c["url"], [v for v in (app.get("title") or {}).values() if isinstance(v, str)],
                         str(site.get("metrika_id")).strip())
        if not ok:
            rep["skipped"].append("%s: %s — %s" % (c["name"], c["url"], why))
            continue
        data["tales"].append(c)  # the place on the site comes from build_site (games/ + own_rank.json), not from here
        ids.add(c["id"])
        hosts.add(host(c["url"]))
        rep["added"].append(c)
    if not rep["added"]:
        return rep
    data["updated"] = today
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    rep["research"] = D.research("tales", [c["id"] for c in rep["added"]], repo)  # observe mode: report only
    rep["problems"] = D.publish_checks("tales", repo)
    if rep["problems"] or dry_run:
        D.discard("tales", repo)
    return rep


def counters(skazki):
    """{host: Metrika counter id} of every Skazki site (apps/<slug>/site.json and the top-level sites: web/, lullaby/...)."""
    out = {}
    for path in glob.glob(os.path.join(skazki, "*", "site.json")) + glob.glob(os.path.join(skazki, "apps", "*", "site.json")):
        try:
            site = json.load(open(path, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        cid = str(site.get("metrika_id") or "").strip()
        if cid.isdigit() and host(str(site.get("site_url") or "")):
            out[host(site["site_url"])] = cid
    return out


def visits(token, cid):
    """Visits of the last 30 days of one counter, or None when the token cannot read it."""
    q = urllib.parse.urlencode({"ids": cid, "metrics": "ym:s:visits", "date1": "30daysAgo", "date2": "today"})
    req = urllib.request.Request(METRIKA_API + "/stat/v1/data?" + q, headers={"Authorization": "OAuth " + token, "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return int((json.load(r).get("totals") or [0])[0])
    except Exception:  # noqa: BLE001 - no access / network: this product simply has no number today
        return None


def rank(skazki, token, today, repo=REPO, fetch=visits):
    """Order the own products by Metrika visits (then the newest) -> {"order", "visits", "changed"} or None when no
    counter could be read (own_rank.json stays as it is)."""
    tales = json.load(open(os.path.join(repo, "kids-directory", "tales.json"), encoding="utf-8"))["tales"]
    own = [t for t in tales if t.get("own")]
    cmap = counters(skazki)
    seen = {}
    for t in own:
        cid = cmap.get(host(t.get("url") or ""))
        n = fetch(token, cid) if cid and token else None
        if n is not None:
            seen[t["id"]] = n
    if not seen:
        return None
    index = {t["id"]: i for i, t in enumerate(own)}
    newest_game = lambda t: -int(t["added_at"].replace("-", "")) if t.get("section") == "games" else 0  # noqa: E731
    order = [t["id"] for t in sorted(own, key=lambda t: (-seen.get(t["id"], 0), newest_game(t), index[t["id"]]))]
    path = os.path.join(repo, RANK_FILE)
    try:
        old = json.load(open(path, encoding="utf-8")).get("order")
    except (OSError, ValueError, AttributeError):
        old = None
    changed = old != order
    if changed:
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps({"order": order, "source": "Yandex Metrika visits, last 30 days (core/own_apps.py --rank)",
                                "updated": today}, indent=2, ensure_ascii=False) + "\n")
    return {"order": order, "visits": seen, "changed": changed}


def report(rep, dry_run, today):
    if not rep["added"] and not rep["problems"]:
        return ""
    site = D.CATALOGS["tales"]["site"]
    lines = ["<b>Свои приложения → TaleNook</b> (%s)" % today]
    if dry_run:
        lines.append("Пробный запуск: ничего не сохранено. Было бы добавлено:")
    elif rep["problems"]:
        lines.append("Найдено %d, но проверка перед публикацией не прошла — ничего не опубликовано:" % len(rep["added"]))
        lines += ["  – %s" % D.esc(p[:300]) for p in rep["problems"][:5]]
    else:
        lines.append("Добавлено в раздел «Развивающие игры» (рамка «Выбор каталога»): %d" % len(rep["added"]))
    if not rep["problems"]:
        for c in rep["added"]:
            lines.append("• <b>%s</b> — %s\n  в каталоге: %s/t/%s/" % (D.esc(c["name"]), c["url"], site, c["id"]))
        lines += [D.esc(str(n)[:300]) for n in rep.get("research", [])[:6]]
    return "\n".join(lines)


def rank_report(r, names):
    """Telegram lines about a new order of the own products (only when it changed)."""
    if not r or not r["changed"]:
        return ""
    top = ", ".join("%s (%d)" % (D.esc(names.get(i, i)), r["visits"].get(i, 0)) for i in r["order"][:3])
    return ("<b>Ваши продукты: новый порядок по Метрике</b> (визиты за 30 дней)\n"
            "Первыми в списках и подборках TaleNook теперь: %s." % top)


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skazki", required=True, help="checkout of the Skazki repository")
    ap.add_argument("--today", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--report", default="")
    ap.add_argument("--rank", action="store_true", help="order the own products by Metrika visits (YANDEX_METRIKA_TOKEN)")
    a = ap.parse_args(argv)
    today = a.today or datetime.datetime.now(D.KYIV).date().isoformat()
    extra = ""
    if a.rank and not a.dry_run:  # first, on a clean tree: a failing check throws away only the new order
        token = os.environ.get("YANDEX_METRIKA_TOKEN", "").strip()
        r = rank(a.skazki, token, today) if token else None
        if not token:
            print("rank: YANDEX_METRIKA_TOKEN is not set, the newest own products lead")
        elif r is None:
            print("rank: the token cannot read any counter of the own products, the order stays")
        elif not r["changed"]:
            print("rank: the order by visits did not change")
        else:
            problems = D.publish_checks("tales")
            if problems:
                print("rank: the checks failed, the order stays: %s" % "; ".join(problems)[:500])
                D.discard("tales")
            else:
                tales = json.load(open(os.path.join(REPO, "kids-directory", "tales.json"), encoding="utf-8"))["tales"]
                extra = rank_report(r, {t["id"]: t["name"] for t in tales})
    rep = sync(a.skazki, today, dry_run=a.dry_run)
    for s in rep["skipped"]:
        print("skipped: " + s)
    text = report(rep, a.dry_run, today)
    if extra and not rep["problems"]:  # a failed sync discards the whole catalog, the new order with it
        text = (text + "\n\n" + extra).strip()
    print(text or "Own apps: nothing new is published in Skazki.")
    if a.report and text:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    ready = bool(rep["added"]) and not rep["problems"] and not a.dry_run
    gout = os.environ.get("GITHUB_OUTPUT")
    if gout:
        with open(gout, "a", encoding="utf-8") as f:
            f.write("ready=%d\nadded=%d\nnames=%s\n" % (int(ready), len(rep["added"]),
                                                       ", ".join(c["name_en"] for c in rep["added"])[:200]))
    if text and os.environ.get("GITHUB_ACTIONS"):
        plain = re.sub(r"<[^>]+>", "", text)
        print("::notice title=Own apps::" + plain[:3000].replace("%", "%25").replace("\n", "%0A"))
    return 1 if rep["problems"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
