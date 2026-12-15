#!/usr/bin/env python3
"""Tests for core/own_apps.py (Skazki factory apps -> TaleNook) - offline: fake Skazki checkout, fake site check.

    python3 core/test_own_apps.py
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import own_apps as O  # noqa: E402
from core.test_daily_update import clone, ok  # noqa: E402

TODAY = "2026-12-13"


def app(slug, engine="quiz", age="5-7", n=6, pro=True):
    key = O.UNITS[engine][0]
    a = {"slug": slug, "engine": engine, "age": age, "freeLevels": 4,
         "title": {"ru": "Кто это?", "uk": "Хто це?", "en": "Who Is It?"},
         "tagline": {"ru": "Викторина о животных", "uk": "Вікторина про тварин", "en": "An animal quiz"},
         key: [{} for _ in range(n)]}
    if pro:
        a["pro"] = {"text": {"ru": "Ещё вопросы и PDF-награды — в Telegram.", "uk": "Ще запитання і PDF-нагороди — у Telegram.",
                             "en": "More questions and PDF rewards wait in Telegram."}}
    return a


def skazki(apps):
    root = tempfile.mkdtemp()
    for slug, metrika, a in apps:
        d = os.path.join(root, "apps", slug)
        os.makedirs(d)
        json.dump({"site_url": "https://%s-app.vercel.app" % slug, "metrika_id": metrika}, open(d + "/site.json", "w"))
        json.dump(a, open(d + "/app.json", "w"), ensure_ascii=False)
    return root


def test_card():
    c = O.card("zooquiz", {"site_url": "https://zooquiz-app.vercel.app"}, app("zooquiz"), TODAY)
    ok(c["url"] == "https://zooquiz-app.vercel.app/" and c["featured"] and c["plan"] == "top", "own card on top")
    ok(c["own"] is True and c["section"] == "games", "own learning game")
    ok(c["type"] == "app" and c["ages"] == ["5-7"] and c["pricing"] == "freemium", "type / ages / pricing %s" % c)
    ok("6 вопросов" in c["desc_ru"] and "6 запитань" in c["desc_uk"] and "6 questions" in c["desc_en"], "counts")
    ok("Telegram" in c["desc_ru"] and "первые 4 бесплатно" in c["desc_ru"], "free levels + full version")
    ok(O.age_buckets("4-6") == ["3-5", "5-7"] and O.age_buckets("7-10") == ["7-10"] and O.age_buckets("") == ["3-5", "5-7"],
       "age buckets")
    ok(O.plural(1, ("шаг", "шага", "шагов")) == "шаг" and O.plural(3, ("шаг", "шага", "шагов")) == "шага"
       and O.plural(12, ("шаг", "шага", "шагов")) == "шагов", "plural")
    free = O.card("x", {"site_url": "https://x.vercel.app"}, app("x", engine="missions", pro=False), TODAY)
    ok(free["pricing"] == "free" and free["price_ru"] == "Бесплатно" and "6 шагов" in free["desc_ru"], "free app")
    print("OK card: own frame on top, counts in 3 languages, age buckets, free / freemium")


def test_sync():
    sk = skazki([("animalquiz", "123", app("animalquiz")),
                 ("draft", "", app("draft")),                 # not published yet (no Metrika counter)
                 ("offline", "456", app("offline")),          # published but the site is not up
                 ("lunnye-skazki", "789", app("lunnye-skazki"))])  # same id as an existing card, other site
    root = clone()
    seen = []

    def fake_live(url, titles, metrika):
        ok(metrika in ("123", "456", "789"), "the counter id is checked on the page")
        seen.append(url)
        return ("offline" not in url, "HTTP 404")
    try:
        rep = O.sync(sk, TODAY, repo=root, opener=fake_live)
        names = [c["id"] for c in rep["added"]]
        ok(sorted(names) == ["animalquiz", "talenook-lunnye-skazki"], "added %s (id clash renamed)" % names)
        ok(rep["problems"] == [], "checks pass: %s" % rep["problems"])
        ok(not any("draft" in u for u in seen), "unpublished apps are not even checked")
        ok(any("offline" in s and "404" in s for s in rep["skipped"]), "a dead site is skipped: %s" % rep["skipped"])
        data = json.load(open(os.path.join(root, "kids-directory", "tales.json"), encoding="utf-8"))
        new = next(x for x in data["tales"] if x["id"] == "animalquiz")
        ok(new["own"] and new["section"] == "games" and new["featured"] and new["plan"] == "top", "own learning game: %s" % new)
        ok(os.path.isfile(os.path.join(root, "kids-directory", "t", "animalquiz", "index.html")), "page built")
        games = open(os.path.join(root, "kids-directory", "ru", "games", "index.html"), encoding="utf-8").read()
        ok("/ru/t/animalquiz/" in games, "listed on the learning games page")
        # second day: nothing new (the host is already listed)
        rep2 = O.sync(sk, "2026-12-14", repo=root, opener=fake_live)
        ok([c["id"] for c in rep2["added"]] == [], "already listed apps are not added twice")
        text = O.report(rep, False, TODAY)
        ok("talenook.vercel.app/t/animalquiz/" in text and "Развивающие игры" in text, "report")
        ok(os.path.isfile(os.path.join(root, "quality", "evidence", "tales", "animalquiz.json")) and
           "🔎 Источники" in text, "own apps get an evidence record too (observe mode)")
    finally:
        shutil.rmtree(root)
        shutil.rmtree(sk)
    print("OK sync: only published + live apps, learning games section, id clash renamed, no doubles, report")


def test_live_counter():
    import io

    class Resp(io.BytesIO):
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    page = "<html><title>Кто это?</title><script>ym(123,'init',{})</script></html>"
    orig = O.urllib.request.build_opener

    class Op:
        def __init__(self, body):
            self.body = body

        def open(self, req, timeout=0):
            return Resp(self.body.encode())
    try:
        O.urllib.request.build_opener = lambda *a: Op(page)
        ok(O.live("https://x.vercel.app/", ["Кто это?"], "123") == (True, ""), "our page with our counter")
        ok(not O.live("https://x.vercel.app/", ["Кто это?"], "999")[0], "another counter = not our site")
        O.urllib.request.build_opener = lambda *a: Op("<html>SafeKids Social</html>")
        ok(not O.live("https://safekids-app.vercel.app/", ["SafeKids"], "123")[0], "a stranger's site with the same name")
    finally:
        O.urllib.request.build_opener = orig
    print("OK live: the Metrika counter on the page proves the site is ours")


def test_dry_run_and_bad():
    bad = app("broken")
    bad["tagline"]["uk"] = "Викторина ы"   # Russian letters in the Ukrainian text -> the validator stops it
    sk = skazki([("broken", "1", bad)])
    root = clone()
    try:
        rep = O.sync(sk, TODAY, repo=root, opener=lambda u, t, m: (True, ""))
        ok(rep["added"] and rep["problems"], "invalid card is stopped by the checks")
        ok(O.D.changed_files(root) == [], "nothing left behind: %s" % O.D.changed_files(root))
        sk2 = skazki([("animalquiz", "1", app("animalquiz"))])
        rep = O.sync(sk2, TODAY, repo=root, opener=lambda u, t, m: (True, ""), dry_run=True)
        ok(rep["added"] and not rep["problems"] and O.D.changed_files(root) == [], "dry run leaves nothing")
        shutil.rmtree(sk2)
    finally:
        shutil.rmtree(root)
        shutil.rmtree(sk)
    print("OK checks: an invalid card or a dry run leaves nothing")


def test_rank():
    """Metrika visits decide which own products lead; no readable counter = nothing changes."""
    root = clone()
    sk = tempfile.mkdtemp()
    try:
        data = json.load(open(os.path.join(root, "kids-directory", "tales.json"), encoding="utf-8"))
        own = [t for t in data["tales"] if t.get("own")]
        ok(len(own) >= 4, "own products are marked in tales.json")
        for t in own:  # a fake Skazki checkout: one counter per own site
            d = os.path.join(sk, "apps" if t.get("section") == "games" else "", t["id"])
            os.makedirs(d, exist_ok=True)
            json.dump({"site_url": t["url"], "metrika_id": str(1000 + own.index(t))}, open(os.path.join(d, "site.json"), "w"))
        rank_file = os.path.join(root, O.RANK_FILE)  # may already exist: the daily run writes it (live data)
        before = open(rank_file, encoding="utf-8").read() if os.path.exists(rank_file) else None
        ok(O.rank(sk, "tok", TODAY, repo=root, fetch=lambda tok, cid: None) is None, "no readable counter: no order")
        after = open(rank_file, encoding="utf-8").read() if os.path.exists(rank_file) else None
        ok(after == before, "no numbers: own_rank.json is not written or changed")
        last = own[-1]["id"]  # the least prominent product gets the most visits
        fake = lambda tok, cid: 500 if cid == str(1000 + len(own) - 1) else 3  # noqa: E731
        r = O.rank(sk, "tok", TODAY, repo=root, fetch=fake)
        ok(r["changed"] and r["order"][0] == last, "the most visited leads: %s" % r["order"][:3])
        ok(json.load(open(os.path.join(root, O.RANK_FILE)))["order"] == r["order"], "own_rank.json written")
        ok(not O.rank(sk, "tok", TODAY, repo=root, fetch=fake)["changed"], "same order = no change, no commit")
        ok("Метрике" in O.rank_report(r, {last: "X"}) and O.rank_report(dict(r, changed=False), {}) == "", "report only on change")
        # the site: the most visited own product is now among the two leaders of every list it belongs to
        import subprocess
        subprocess.run([sys.executable, "build_site.py"], cwd=os.path.join(root, "kids-directory"), check=True, capture_output=True)
        page = open(os.path.join(root, "kids-directory", "ru", "games" if own[-1].get("section") == "games" else "", "index.html"),
                    encoding="utf-8").read()
        ok(page.index("/ru/t/%s/" % last) < min(page.index("/ru/t/%s/" % t["id"]) for t in own if t["id"] != last
                                                 and t.get("section") == own[-1].get("section")), "leads on the site")
    finally:
        shutil.rmtree(root)
        shutil.rmtree(sk)
    print("OK rank: Metrika visits order the own products, unchanged order = no commit, no data = no change")


def test_own_cap():
    """At most OWN_TOP own products lead the tales catalog and each collection; games are not fairy tales."""
    import re
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "kids-directory")
    sys.path.insert(0, root)
    import build_site as B
    data = json.load(open(os.path.join(root, "tales.json"), encoding="utf-8"))["tales"]
    own = {t["id"] for t in data if t.get("own")}
    games = {t["id"] for t in data if t.get("section") == "games"}
    pages = [os.path.join(root, "ru", "index.html")] + [os.path.join(root, "best", c, "index.html") for c in os.listdir(os.path.join(root, "best"))]
    for p in pages:
        h = open(p, encoding="utf-8").read()
        if 'id="tales"' in h:
            h = h[h.index('id="tales"'):h.index('id="classes"')]
        ids = []
        for m in re.finditer(r'<h3 class="card__name"><a href="[^"]*/t/([^/"]+)/', h):
            if m.group(1) not in ids:
                ids.append(m.group(1))
        if not ids:
            continue
        lead = 0
        while lead < len(ids) and ids[lead] in own:
            lead += 1
        ok(lead <= B.OWN_TOP or lead == len(ids), "%s: %d own products in a row on top" % (p, lead))
        ok(not set(ids) & games, "%s: learning games are not among the fairy tales" % p)
    ok(os.path.isfile(os.path.join(root, "games", "index.html")) == bool(games), "games/ page")
    print("OK cap: at most %d own products lead each list, learning games in their own section" % B.OWN_TOP)


if __name__ == "__main__":
    test_card()
    test_sync()
    test_live_counter()
    test_dry_run_and_bad()
    test_rank()
    test_own_cap()
    print("ALL OK")
