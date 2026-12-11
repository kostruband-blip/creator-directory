#!/usr/bin/env python3
"""Landing checks: pages up to date, texts verbatim, no "AI"/"ИИ" in visible text, no external requests,
no .ru/.by links, every relative link resolves, product buttons open in a new tab, Metrika only with an id."""
import html.parser
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_site as B  # noqa: E402

PAGES = [p + n + ".html" for p in ("", "uk/", "en/") for n in ("index", "kids", "tools", "wedding")]


def check(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


class Page(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text, self.attrs_text, self.links, self.srcs, self.skip = [], [], [], [], 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        for k in ("alt", "title", "aria-label"):
            if a.get(k):
                self.attrs_text.append(a[k])
        if tag == "meta" and a.get("content") and (a.get("name") == "description" or (a.get("property") or "").startswith("og:")):
            self.attrs_text.append(a["content"])
        if tag == "a" and "href" in a:
            self.links.append(a)
        if a.get("src"):
            self.srcs.append(a["src"])
        if tag == "link" and a.get("href") and a.get("rel") not in ("canonical", "alternate"):
            self.srcs.append(a["href"])

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.text.append(data)


def parse(path):
    p = Page()
    p.feed(open(path, encoding="utf-8").read())
    return p


def main():
    check(B.main(["--check"]) == 0, "committed pages match a fresh build (cd landing && python3 build_site.py)")
    c = B.load("content.json")
    cfg = B.load("site.json")
    products = [p for s in c["sections"].values() for g in s["groups"] for p in g["products"]]
    allowed = {B.tagged(p["url"], k) for k, s in c["sections"].items() for g in s["groups"] for p in g["products"] if p["url"]}
    allowed |= {c["youtube"]["url"], c["youtube"]["subscribe_url"]}
    allowed |= {B.tagged(p["request_url"], k) for k, s in c["sections"].items() for g in s["groups"] for p in g["products"] if p.get("request_url")}
    for rel_path in PAGES:
        path = os.path.join(HERE, rel_path)
        check(os.path.isfile(path), "page exists: " + rel_path)
        pg = parse(path)
        visible = " ".join(pg.text + pg.attrs_text)
        check(not re.search(r"\bAI\b", visible) and "ИИ" not in visible, "no AI / ИИ in visible text: " + rel_path)
        check("t.me" not in visible and "remtex_shorts" not in visible, "bot address is not printed: " + rel_path)
        metrika_pixel = "https://mc.yandex.ru/watch/%s" % cfg.get("metrika_id")  # the only allowed outside request
        for s in pg.srcs:
            check(s.startswith("data:") or s == metrika_pixel or not re.match(r"^(https?:)?//", s),
                  "no external file requests: %s %s" % (rel_path, s))
        for a in pg.links:
            href = a["href"]
            if re.match(r"^https?://", href):
                check(href in allowed, "external link comes from content.json: %s %s" % (rel_path, href))
                check(not re.search(r"\.(ru|by)(/|$|\?)", href.split("?")[0] + "/"), ".ru/.by link: " + href)
                check(a.get("target") == "_blank" and a.get("rel") == "noopener", "product link opens in a new tab: " + href)
            else:
                target = os.path.normpath(os.path.join(os.path.dirname(path), href))
                check(os.path.isfile(target), "relative link resolves: %s -> %s" % (rel_path, href))
        raw = open(path, encoding="utf-8").read()
        check(raw.count('href="https://www.youtube.com/@rem-tex"') == 1 and "sub_confirmation=1" in raw
              and raw.index('class="yt"') < raw.index("<main"), "YouTube bar first on every page: " + rel_path)
        check(("mc.yandex" in raw) == bool(cfg.get("metrika_id")), "Metrika only with metrika_id: " + rel_path)
    home_ru = open(os.path.join(HERE, "index.html"), encoding="utf-8").read()
    for phrase in ("Квесты, сказки на ночь и истории с заданиями. Открываются в браузере — ставить ничего не нужно.",
                   "Инструменты для YouTube и Shorts", "Свадебные проекты →", 'href="kids.html"', 'href="tools.html"',
                   'href="wedding.html"', 'href="uk/index.html"', 'href="en/index.html"'):
        check(phrase in home_ru, "ru home has: " + phrase)
    uk_tools = open(os.path.join(HERE, "uk/tools.html"), encoding="utf-8").read()
    check('href="index.html"' in uk_tools and 'href="../tools.html"' in uk_tools and 'href="../en/tools.html"' in uk_tools and "← Усі напрямки" in uk_tools,
          "uk section links back and across languages")
    tools_ru = open(os.path.join(HERE, "tools.html"), encoding="utf-8").read()
    bare = B.card({"name": "X", "color": "#336699", "url": "", "status": "on_request", "caption": {"ru": "x"}}, "ru", c["ui"]["ru"], "tools")
    check("По запросу" in bare and "<a " not in bare, "product without any link: «По запросу», no button")
    check('href="https://t.me/remtex_shorts_ai_bot?start=scheduler"' in tools_ru, "Scheduler request opens the bot with start=scheduler")
    check("Запросить в Telegram" in tools_ru and "По запросу" not in tools_ru, "YouTube Scheduler has a request button (ru)")
    check("https://t.me/remtex_shorts_ai_bot" in tools_ru and "utm_source" not in tools_ru.split("t.me/remtex_shorts_ai_bot")[1][:5],
          "Telegram link without utm tags")
    kids_ru = open(os.path.join(HERE, "kids.html"), encoding="utf-8").read()
    for p in products:
        if p["url"]:
            check(B.tagged(p["url"], "x").split("?")[0] in open(os.path.join(HERE, "en/kids.html"), encoding="utf-8").read()
                  + open(os.path.join(HERE, "en/tools.html"), encoding="utf-8").read()
                  + open(os.path.join(HERE, "en/wedding.html"), encoding="utf-8").read(), "product link present: " + p["name"])
    check("utm_source=landing&amp;utm_medium=referral&amp;utm_campaign=kids" in kids_ru, "kids links carry utm tags")
    check("Полные версии видео — на YouTube" in home_ru and "Смотреть на YouTube" in home_ru and "Подписаться" in home_ru,
          "YouTube bar texts (ru)")
    check("utm_" not in home_ru.split('class="yt"')[1].split("</header>")[0], "YouTube links without utm tags")
    check(B.text_on("#f59e0b") == "#0c0d18" and B.text_on("#2f3b6e") == "#ffffff", "button text contrast")
    snippet = B.metrika("123")
    check("k.src=r" in snippet and "https://mc.yandex.ru/metrika/tag.js" in snippet and "webvisor:false" in snippet
          and "trackLinks:true" in snippet, "Metrika loader actually loads tag.js")
    check(B.metrika("") == "" and B.metrika("abc") == "", "no Metrika without a numeric id")
    print("OK: landing pages (%d) up to date, texts, links, no external requests, no AI wording" % len(PAGES))


if __name__ == "__main__":
    main()
