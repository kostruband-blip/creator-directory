#!/usr/bin/env python3
"""Tests for core/replenish.py (weekly replenishment) - offline: fake Gemini, fake link check, temp copies."""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import replenish as R  # noqa: E402

REPO = R.REPO
TODAY = "2026-12-10"


def ok(cond, msg):
    if not cond:
        raise SystemExit("FAIL: " + msg)


def desc(lang, extra=""):
    return {"en": "Photo magnets printed at the wedding, a stand and envelopes for guests are included. " + extra,
            "ru": "Печать фотомагнитов прямо на свадьбе, стенд и конверты для гостей входят в пакет.",
            "uk": "Друк фотомагнітів просто на весіллі, стенд і конверти для гостей входять у пакет."}[lang]


def vendor(name, url, **kw):
    v = {"name": name, "name_local": "", "cat": "magnets", "country": "UA", "city": "Kyiv", "city_ru": "Киев",
         "city_uk": "Київ", "url": url, "price": None, "price_level": 0,
         "desc_en": desc("en"), "desc_ru": desc("ru"), "desc_uk": desc("uk")}
    v.update(kw)
    return v


class FakeGemini:
    def __init__(self):
        self.prompts = []
        self.used = []

    def ask_json(self, prompt):
        self.prompts.append(prompt)
        if "wedding vendors" in prompt:
            code = prompt.split("country code ")[1][:2]
            if code != "UA":
                return {"vendors": [vendor("Magnet %s" % code, "https://magnet-%s.example.com/" % code.lower(),
                                           country=code, city="", city_ru="", city_uk="")]}
            return [
                vendor("Foto Magnit", "https://fotomagnit.example.com/?utm_source=x", name_local="Фото Магніт",
                       price={"amount": 2500, "currency": "UAH", "unit": ""}, price_level=1),
                vendor("Dnipro Booth", "https://dnipro-booth.example.com/", cat="booths", city="Dnipro",
                       city_ru="Днепр", city_uk="Дніпро", price={"amount": 9999, "currency": "UAH", "unit": "hour"},
                       price_level=2),
                vendor("Insta Only", "https://www.instagram.com/insta_only/"),
                vendor("Ru Site", "https://magnets.example.ru/"),
                vendor("Moscow Magnets", "https://moscow-magnets.example.com/", country="RU"),
                vendor("Bad Ukrainian", "https://bad-uk.example.com/", desc_uk="Печать фотомагнитов ы на свадьбе с конвертами."),
                vendor("Remember Again", "https://remember.com.ua/other/"),
                vendor("Dead Link", "https://dead.example.com/"),
                vendor("Fourth Good", "https://fourth.example.com/", city="Lviv"),
                vendor("Night Sky Pyro", "https://nowedding.example.com/", cat="shows"),
                vendor("Moved Away", "https://elsewhere.example.com/"),
                vendor("Cyrillic City", "https://cyr-city.example.com/", city="Київ"),
            ]
        if "fairy tales" in prompt:
            base = {"ages": ["3-5", "5-7"], "langs": ["uk"], "platforms": ["web"], "pricing": "free",
                    "price_en": "Free", "price_ru": "Бесплатно", "price_uk": "Безкоштовно", "ads": False,
                    "offline": False, "desc_en": "Ukrainian audio fairy tales for preschoolers, free to listen online.",
                    "desc_ru": "Украинские аудиосказки для дошкольников, можно слушать онлайн бесплатно.",
                    "desc_uk": "Українські аудіоказки для дошкільнят, можна слухати онлайн безкоштовно."}
            return [dict(base, name="Казкар", name_en="Kazkar", type="website", url="https://kazkar.example.com/"),
                    dict(base, name="Kazky Channel", name_en="Kazky Channel", type="youtube",
                         url="https://www.youtube.com/@kazkychannel"),
                    dict(base, name="Wrong Channel", name_en="Wrong Channel", type="website",
                         url="https://www.youtube.com/@wrongchannel"),
                    dict(base, name="Kazky TG", name_en="Kazky TG", type="telegram", url="https://t.me/kazkytg")]
        if "Online classes" in prompt:
            d = {"desc_en": "Live online coding lessons for kids aged 8-14 in small groups; the first trial lesson is free.",
                 "desc_ru": "Живые онлайн-уроки программирования для детей 8-14 лет в малых группах; пробный урок бесплатно.",
                 "desc_uk": "Живі онлайн-уроки програмування для дітей 8-14 років у малих групах; пробний урок безкоштовно."}
            return [dict(d, name="Kod Kids", name_local="Код Кідс", subject="coding", learning_lang="ukrainian",
                         url="https://kodkids.example.com/"),
                    dict(d, name="Chess Pals", subject="chess", learning_lang="english-lang", url="https://chesspals.example.com/"),
                    dict(d, name="Logika School", subject="coding", learning_lang="ukrainian", url="https://logika-new.example.com/"),
                    dict(d, name="Moscow Math", subject="math", learning_lang="bilingual", url="https://moscow-math.example.ru/"),
                    dict(d, name="All Right", subject="english", learning_lang="english-lang", url="https://allright.com/"),
                    dict(d, name="EnglishDom Kids", subject="english", learning_lang="bilingual",
                         url="https://www.englishdom.com/kids/"),
                    dict(d, name="Adult Only", subject="math", learning_lang="english-lang", url="https://adultonly.example.com/"),
                    dict(d, name="Odd Subject", subject="cooking", learning_lang="ukrainian", url="https://odd.example.com/"),
                    dict(d, name="Insta School", subject="art", learning_lang="ukrainian", url="https://www.instagram.com/insta_school/")]
        if "children's songs" in prompt:
            base = {"ages": ["0-3", "3-5"], "langs": ["uk"], "platforms": ["youtube"], "pricing": "free",
                    "price_en": "Free", "price_ru": "Бесплатно", "price_uk": "Безкоштовно", "ads": None,
                    "offline": False, "type": "youtube",
                    "desc_en": "Cheerful Ukrainian songs and lullabies for toddlers by their own authors, free on YouTube.",
                    "desc_ru": "Весёлые украинские песни и колыбельные для малышей от самих авторов, бесплатно на YouTube.",
                    "desc_uk": "Веселі українські пісні та колискові для малят від самих авторів, безкоштовно на YouTube."}
            return [dict(base, name="Пісеньки", name_en="Pisenky", url="https://www.youtube.com/@pisenky",
                         songs=["kids", "lullabies", "rap"]),
                    dict(base, name="No Kind", name_en="No Kind", url="https://www.youtube.com/@nokind"),
                    dict(base, name="Silent Channel", name_en="Silent Channel", url="https://www.youtube.com/@silentchannel",
                         songs=["kids"])]
        if "content factory" in prompt:
            d = {"desc_en": "Turns a long video into vertical clips with captions; free plan with a watermark, paid plans.",
                 "desc_ru": "Превращает длинное видео в вертикальные клипы с субтитрами; есть бесплатный тариф.",
                 "desc_uk": "Перетворює довге відео на вертикальні кліпи із субтитрами; є безкоштовний тариф."}
            return [dict(d, name="Clip One", url="https://clipone.example.com", stage="editing", price="freemium",
                         api=False, oss=False),
                    dict(d, name="Open Voice", url="https://openvoice.example.com", stage="voice", price="oss",
                         api=True, oss=False),
                    dict(d, name="Veto Me", url="https://vetome.example.com", stage="ideas", price="paid"),
                    dict(d, name="Bad Stage", url="https://badstage.example.com", stage="cooking", price="paid")]
        return []


def fake_open(url, name):
    if "pisenky" in url:
        return True, url, "", "<html>%s: дитячі пісні та колискові</html>" % name.lower()
    if "silentchannel" in url:
        return True, url, "", "<html>%s: cartoons</html>" % name.lower()
    if "adultonly" in url:
        return True, url, "", "<html>%s: online courses for professionals</html>" % name.lower()
    if "kodkids" in url or "chesspals" in url:
        return True, url, "", "<html>%s: online lessons for kids</html>" % name.lower()
    if "dead." in url:
        return False, url, "HTTP 404", ""
    if "fotomagnit" in url and name == "Foto Magnit":
        return False, url, "page does not mention Foto Magnit", ""
    if "nowedding" in url:
        return True, url, "", "<html>%s fireworks for new year</html>" % name.lower()
    if "elsewhere" in url:
        return True, "https://www.kvytky.org/error.php", "", "<html>%s весілля</html>" % name.lower()
    return True, url, "", "<html>%s ... весілля від 2 500 грн</html>" % name.lower()


def copy_repo(folders):
    root = tempfile.mkdtemp()
    for f in folders:
        shutil.copytree(os.path.join(REPO, f), os.path.join(root, f),
                        ignore=shutil.ignore_patterns("__pycache__"))
    return root


def test_helpers():
    c = R.catalog_cfg("wedwonders")
    w = R.week_countries(c, TODAY)
    ok(w[0] == "UA" and len(w) == 1 + c["per_week"] and len(set(w)) == len(w), "weekly countries %s" % w)
    ok(R.week_countries(c, "2026-12-17") != w, "the rotation changes every week")
    ok(R.week_countries(c, TODAY, "all") == c["countries"], "all countries")
    ok(R.week_countries(c, TODAY, "pl, ru,BY") == ["PL"], "RU / BY are never targeted")
    ok("RU" not in c["countries"] and "BY" not in c["countries"], "config has no RU / BY")
    ok(R.price_on_page(2500, "від 2 500 грн") and R.price_on_page(1200, "from €1,200") and
       not R.price_on_page(120, "1200 zł"), "price on page")
    ok(R.host_hits("www.instagram.com", R.SOCIAL) and R.host_hits("amazon.de", R.SHOPS) and
       not R.host_hits("myinstagramstudio.com", R.SOCIAL), "blocked hosts")
    ok(R.blocked_tld("shop.example.ru", [".ru"]) and not R.blocked_tld("example.rus.com", [".ru"]), "blocked tld")
    text = open(os.path.join(REPO, "wedding-directory", "i18n.json"), encoding="utf-8").read()
    out = R.add_places(text, {"ru": {"Dnipro": "Днепр"}, "uk": {"Dnipro": "Дніпро"}})
    d = json.loads(out)
    ok(d["ru"]["places"]["Dnipro"] == "Днепр" and d["uk"]["places"]["Dnipro"] == "Дніпро", "places added")
    ok(len(out.split("\n")) == len(text.split("\n")) + 2, "only two lines added, formatting kept")
    print("OK helpers: weekly countries, no RU/BY, price on page, blocked hosts, i18n places")


def test_wedding():
    root = copy_repo(["wedding-directory"])
    try:
        ad = R.make("wedwonders", TODAY, "UA,PL", repo=root)
        before = len(ad.items)
        g = FakeGemini()
        rep = R.run(ad, g, 5, opener=fake_open)
        names = [x["name"] for x in rep["added"]]
        ok(names == ["Foto Magnit", "Dnipro Booth", "Fourth Good", "Cyrillic City", "Magnet PL"], "added %s" % names)
        ok(rep["added"][3]["city"] == "", "a city written in Cyrillic is left out")
        rej = " ".join(rep["rejected"])
        ok("Insta Only" in rej and "Ru Site" in rej and "Dead Link" in rej, "rejected: %s" % rej)
        ok("Night Sky Pyro: the page does not mention weddings" in rej, "a page without weddings is rejected")
        ok("Moved Away: ends on an error page" in rej, "a redirect to an error page is rejected")
        drop = " ".join(rep["dropped"])
        ok("Moscow Magnets" in drop and "Bad Ukrainian" in drop, "dropped: %s" % drop)
        ok("Remember Again" not in rej + drop and "Remember Again" not in names, "known site skipped")
        data = json.load(open(os.path.join(root, "wedding-directory", "vendors.json"), encoding="utf-8"))
        ok(len(data["vendors"]) == before + 5 and data["updated"] == TODAY, "vendors.json saved")
        fm = next(v for v in data["vendors"] if v["name"] == "Foto Magnit")
        ok(fm["url"] == "https://fotomagnit.example.com/" and fm["price"]["amount"] == 2500 and fm["price_level"] == 1,
           "utm removed, price found on the page kept: %s" % fm)
        ok(list(fm) == R.load_module(os.path.join(root, "wedding-directory"), "validate_vendors").REQUIRED,
           "key order of vendors.json")
        db = next(v for v in data["vendors"] if v["name"] == "Dnipro Booth")
        ok(db["price"] is None and db["price_level"] == 0, "price not on the page -> on request")
        ok(any("not found on the page" in n for n in rep["notes"]), "note about the price")
        pl = next(v for v in data["vendors"] if v["name"] == "Magnet PL")
        ok(pl["country"] == "PL" and pl["city"] == "", "PL vendor")
        i18n = json.load(open(os.path.join(root, "wedding-directory", "i18n.json"), encoding="utf-8"))
        ok(i18n["uk"]["places"]["Dnipro"] == "Дніпро", "new city translated")
        ok(os.path.exists(os.path.join(root, "wedding-directory", "v", fm["id"], "index.html")), "site rebuilt")
        ru = open(os.path.join(root, "wedding-directory", "ru", "index.html"), encoding="utf-8").read()
        en = open(os.path.join(root, "wedding-directory", "index.html"), encoding="utf-8").read()
        import re
        ru_c = re.findall(r'data-country="(\w+)"', ru)
        ok(set(ru_c[:16]) == {"UA"}, "RU page starts with Ukrainian vendors: %s" % ru_c[:20])
        ok(re.findall(r'data-country="(\w+)"', en)[0] != "UA", "EN order unchanged")
        ok(any('code PL' in p for p in g.prompts) and any('code UA' in p for p in g.prompts), "both countries asked")
        md = R.report_md("wedwonders", ad, rep, 5)
        ok("+5" in md and "UA, PL" in md, "report")
        # dry run: nothing written, i18n restored
        ad2 = R.make("wedwonders", TODAY, "UA", repo=root)
        snap = open(ad2.path, encoding="utf-8").read(), open(ad2.i18n_path, encoding="utf-8").read()
        R.run(ad2, FakeGemini(), 2, opener=lambda u, n: (True, u, "", "<html>%s</html>" % n.lower()), dry_run=True)
        ok((open(ad2.path, encoding="utf-8").read(), open(ad2.i18n_path, encoding="utf-8").read()) == snap,
           "dry run writes nothing")
    finally:
        shutil.rmtree(root)
    print("OK wedwonders: country targeting, own-site / RU / BY / dead-link rejection, price check, places, build, RU order")


def test_tales():
    root = copy_repo(["kids-directory"])
    try:
        ad = R.make("talenook", TODAY, repo=root)
        before = len(json.load(open(ad.path, encoding="utf-8"))["tales"])
        rep = R.run(ad, FakeGemini(), 6, opener=fake_open)
        names = [x["name"] for x in rep["added"] if not x.get("songs")]  # song rounds: test_tale_songs
        ok(names == ["Казкар", "Kazky Channel", "Kazky TG"], "tales added %s" % names)
        ok(any("Wrong Channel" in r for r in rep["rejected"]), "a YouTube link is only for type youtube")
        new = next(x for x in rep["added"] if x["name"] == "Казкар")
        ok(new["id"] == "kazkar" and new["plan"] == "free" and new["added_at"] == TODAY, "tale fields")
        data = json.load(open(ad.path, encoding="utf-8"))
        ok(len(data["tales"]) == before + len(rep["added"]) and data["tales"][-1]["id"] == rep["added"][-1]["id"]
           and "kazky-tg" in {x["id"] for x in data["tales"]}, "tales.json saved")
        site = open(os.path.join(root, "kids-directory", "uk", "index.html"), encoding="utf-8").read()
        ok("Казкар" in site or "kazkar" in site, "site rebuilt with the new tale")
    finally:
        shutil.rmtree(root)
    print("OK talenook: Cyrillic names + Latin name_en, channel links only for channel types")


def test_tale_songs():
    """TaleNook song rounds (14.12.2026): every other round asks for kids' songs / lullabies; cards get a songs tag."""
    root = copy_repo(["kids-directory"])
    try:
        ad = R.make("talenook", TODAY, repo=root)
        ok(ad.c.get("songs_focus"), "songs_focus configured for TaleNook")
        kinds = ["songs" if c.get("songs") else "tales" for c in ad.rounds(5)]
        ok(len(set(kinds[0::2])) == 1 and len(set(kinds[1::2])) == 1 and kinds[0] != kinds[1], "rounds alternate %s" % kinds)
        other = R.make("talenook", "2026-12-11", repo=root)
        ok(("songs" in other.rounds(2)[0]) != ("songs" in ad.rounds(2)[0]), "the next day starts with the other kind")
        ok(R.make("talenook", TODAY, cfg={"defaults": R.load_config()["defaults"], "catalogs": {"talenook": dict(
            R.load_config()["catalogs"]["talenook"], songs_focus="")}}, repo=root).rounds(3) == [{}] * 5,
           "without songs_focus every round is about fairy tales")
        g = FakeGemini()
        rep = R.run(ad, g, 6, opener=fake_open)
        names = [x["name"] for x in rep["added"]]
        ok("Пісеньки" in names and {"Казкар", "Kazky Channel", "Kazky TG"} <= set(names), "songs and tales added %s" % names)
        song = next(x for x in rep["added"] if x["name"] == "Пісеньки")
        ok(song["songs"] == ["lullabies", "kids"], "song kinds kept in order, unknown kinds dropped: %s" % song["songs"])
        ok(not any("songs" in x for x in rep["added"] if x["name"] != "Пісеньки"), "tale rounds add no songs tag")
        ok(any("No Kind" in d and "song kind" in d for d in rep["dropped"]), "a song card needs a kind: %s" % rep["dropped"])
        ok(any("Silent Channel" in r and "songs" in r for r in rep["rejected"]), "the page must mention songs")
        p = next(x for x in g.prompts if "children's songs" in x)
        ok("Russia or Belarus" in p and "re-uploads" in p and '"songs"' in p, "song prompt rules")
        V = R.load_module(os.path.join(root, "kids-directory"), "validate_tales")
        ok(V.validate() == [], "TaleNook still valid")
        uk = open(os.path.join(root, "kids-directory", "uk", "best", "ukrainian-kids-songs", "index.html"), encoding="utf-8").read()
        ok("/uk/t/pisenky/" in uk and "flag--song" in uk, "the new song card is in the Ukrainian songs collection with the tag")
    finally:
        shutil.rmtree(root)
    print("OK talenook songs: alternating rounds, song kinds, page must mention songs, collection + tag")


def test_strict_checks():
    ok(R.name_in_text(["Fotobudka z Klasa"], "<p>Fotobudka z Klasą</p>"), "accents ignored")
    ok(R.name_in_text(["Pin Video 360"], "<title>PIN-VIDEO 360</title>"), "words of the name")
    ok(R.name_in_text(["Foto Magnit", "Фото Магніт"], "<h1>фото магніт</h1>"), "local name")
    ok(not R.name_in_text(["Art Studio"], "<p>art and design</p>"), "every word of the name is needed")
    ok(not R.same_site("https://flashbox.com.ua/", "https://www.kvytky.org/", ["Flashbox"]), "another site")
    ok(R.same_site("https://farba.kiev.ua/", "https://farba.ua/", ["Farba"]), "same brand, new domain")
    ok(not R.name_in_text(["Pyro Show"], "<p>fireworks</p>"), "name only in the domain is not enough")
    print("OK strict checks: name written on the page, redirects to other sites, accents")


def test_classes():
    root = copy_repo(["kids-directory"])
    try:
        ad = R.make("classes", TODAY, repo=root)
        counts = {s: sum(1 for x in ad.data["classes"] if x["subject"] == s) for s in ad.weak_subjects()}
        ok(counts[ad.weak_subjects()[0]] == min(counts.values()), "the subject with the fewest schools is asked first: %s" % counts)
        before = len(json.load(open(ad.path, encoding="utf-8"))["classes"])
        g = FakeGemini()
        rep = R.run(ad, g, 5, opener=fake_open)
        names = [x["name"] for x in rep["added"]]
        ok(names == ["Kod Kids", "Chess Pals"], "classes added %s" % names)
        ok("Algorithmics / Logika" in g.prompts[0], "prompt names the Russian-founded schools to avoid")
        ok(any("Logika" in d and "Russia" in d for d in rep["dropped"]), "a Logika rebrand is never added: %s" % rep["dropped"])
        ok(any("Moscow Math" in r for r in rep["rejected"]), ".ru site rejected")
        ok({d.split(":")[0] for d in rep["dropped"] if "excluded by the owner" in d} == {"All Right", "EnglishDom Kids"}
           and not {"All Right", "EnglishDom Kids"} & set(names) and "AllRight or Englishdom" in g.prompts[0],
           "AllRight and Englishdom are never added: %s" % rep["dropped"])
        V = R.load_module(os.path.join(root, "kids-directory"), "validate_tales")
        ok(V.excluded("All-Right School", "") == "allright" and V.excluded("x", "https://englishdom.com/") == "englishdom"
           and V.excluded("Олрайт", "") == "олрайт" and not V.excluded("Bright Kids", "https://brightkids.example.com/"),
           "excluded brands are caught in any spelling, similar names are not")
        ok(any("Adult Only" in r and "children" in r for r in rep["rejected"]), "the page must be about children")
        ok(any("Odd Subject" in d for d in rep["dropped"]) and any("Insta School" in r for r in rep["rejected"]), "subject / social")
        new = rep["added"][0]
        ok(set(new) == {"id", "name", "url", "subject", "learning_lang", "desc_en", "desc_ru", "desc_uk", "added_at"}
           and new["id"] == "kod-kids", "class fields %s" % new)
        data = json.load(open(ad.path, encoding="utf-8"))
        ok(len(data["classes"]) == before + 2 and data["updated"] == TODAY, "classes.json saved")
        ok(os.path.isfile(os.path.join(root, "kids-directory", "uk", "classes", "kod-kids", "index.html")), "class page built")
        ok(R.load_module(os.path.join(root, "kids-directory"), "validate_tales").validate() == [], "TaleNook still valid")
    finally:
        shutil.rmtree(root)
    print("OK classes: weakest subjects first, Russian-founded schools / .ru / adult-only pages rejected, pages built")


def test_gemini_down():
    root = copy_repo(["kids-directory"])
    try:
        ad = R.make("talenook", TODAY, repo=root)

        class Down:
            used = []

            def ask_json(self, p):
                raise RuntimeError("every text cell is paused; the first one resumes at 2026-12-11 08:00 UTC")
        snap = open(ad.path, encoding="utf-8").read()
        rep = R.run(ad, Down(), 5, opener=fake_open)
        ok(not rep["added"] and len(rep["warnings"]) == 1, "stops after the first 'paused' answer")
        ok(open(ad.path, encoding="utf-8").read() == snap, "nothing written")
    finally:
        shutil.rmtree(root)
    print("OK Gemini paused: one warning, nothing written")


def test_root_auto_update():
    """CreatorDirectory (root tools.json): auto_update_directory.py now asks the core/gemini.py ring."""
    import auto_update_directory as A
    calls = []

    class G:
        used = ["gemini-test"]

        def generate(self, prompt, **kw):
            calls.append(prompt)
            return json.dumps([{"name": "Clipzilla Test", "category": "shorts", "pricing_type": "freemium",
                                "pricing_en": "Free plan; Pro from $9/mo", "pricing_ru": "Бесплатно; Pro от $9/мес",
                                "pricing_uk": "Безкоштовно; Pro від $9/міс",
                                "desc_en": "Cuts long videos into vertical clips with captions for Shorts, Reels and TikTok creators.",
                                "desc_ru": "Нарезает длинные видео на вертикальные клипы с субтитрами для Shorts, Reels и TikTok.",
                                "desc_uk": "Нарізає довгі відео на вертикальні кліпи із субтитрами для Shorts, Reels і TikTok.",
                                "tags": ["shorts", "clips", "captions"], "url": "https://clipzilla-test.example.com", "tg": ""}])
    A._GEMINI = G()
    old = A.check_url
    A.check_url = lambda url, name="": (True, url)
    try:
        added, rejected = A.run(1, "any", dry_run=True)
    finally:
        A.check_url, A._GEMINI = old, None
    ok(len(calls) == 1 and [t["name"] for t in added] == ["Clipzilla Test"], "root auto-update: %s %s" % (added, rejected))
    ok(not hasattr(A, "DEFAULT_MODELS"), "no static model list any more")
    ok("Russia or Belarus" in calls[0] and "- money:" in calls[0], "prompt: RU/BY excluded, the ContentFactory Hub categories explained")

    class G2(G):
        def generate(self, prompt, **kw):
            item = json.loads(G.generate(self, prompt))[0]
            return json.dumps([dict(item, name="Blocked Test", url="https://blocked-test.ru/")])
    A._GEMINI = G2()
    A.check_url = lambda url, name="": (True, url)
    try:
        added, rejected = A.run(1, "any", dry_run=True)
    finally:
        A.check_url, A._GEMINI = old, None
    ok(not added and any("blocked domain" in r for r in rejected), "a .ru site is never added: %s" % rejected)
    print("OK CreatorDirectory auto-update: core/gemini.py ring, factory link check, dry run")


if __name__ == "__main__":
    test_helpers()
    test_strict_checks()
    test_wedding()
    test_tales()
    test_tale_songs()
    test_classes()
    test_gemini_down()
    test_root_auto_update()
    print("ALL OK")
