#!/usr/bin/env python3
"""CreatorDirectory (the repository root) on the shared catalog core - step 8.

    python build_site.py            (python build_seo.py does the same)

Reads tools.json + tool_details.json + collections.json + site.json + i18n.json and writes:
  * index.html blocks between the markers: canonical/hreflang, JSON-LD, pre-rendered English cards (crawlers and
    no-JS), collection chips, ecosystem links; ?v=<hash> for app.js / styles.css;
  * /tools/<id>/, /tools/<id>/ru/, /tools/<id>/uk/          - one page per tool;
  * /best/, /best/<slug>/ (+ ru/ uk/)                       - collection pages with ranking + FAQ;
  * /stacks/, /stacks/<id>/ (+ ru/ uk/)                     - ready-made tool stacks (stacks.json);
  * /youtube-monetization-rules/ (+ ru/ uk/)                - YPP rules guide (i18n.json "guide");
  * sitemap.xml, robots.txt.
The page addresses are exactly the ones CreatorDirectory always had (the URL guard checks every pull request).
ContentFactory Hub moved in here in December 2026: its tools, stacks, collections and guide live on these pages, and
contentfactory-hub/vercel.json sends every old Hub address here with a permanent redirect.

From the core (core/site.py BaseSite, core/monetize.py) it takes what every catalog shares: site.json / i18n.json
loading, SITE_URL override, theme colour, and the monetization layer. With site.json "monetization" absent (Vercel
Hobby) every page is byte-identical to the old build; when it is on:
  * "Visit website" buttons use affiliate links (monetization/affiliates.json), rel="sponsored nofollow noopener";
  * paid placements (monetization/placements.json, catalog "creator-directory") move tools up with a Top / Fast-Track
    pill, and the claim box gets payment buttons;
  * AdSense / auto-affiliate scripts in <head>, the disclosure line in the footer, ads.txt;
  * profile "passive" (no submissions) removes the claim and "Submit your tool" boxes.
The home page grid is drawn by assets/app.js from /tools.json; the build passes it the affiliate links and plans in
window.CD_MONEY (only while monetization is on, so /tools.json stays the public, unchanged data file).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
from datetime import date

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.append(ROOT)
from core.html import esc as e  # noqa: E402
from core.monetize import PAID_PLANS, Monetization  # noqa: E402
from core.site import LANGS, BaseSite, lang_cookie_attr  # noqa: E402

CATALOG = "creator-directory"  # name in monetization/placements.json and the Vercel project
HOME = {"en": "/", "ru": "/ru", "uk": "/uk"}
OG_LOCALE = {"en": "en_US", "ru": "ru_RU", "uk": "uk_UA"}
PLAN_RANK = {"top": 0, "fast": 1}


def initials(name: str) -> str:
    parts = re.sub(r"[^A-Za-z0-9 ]", " ", name).split()
    return ((parts[0][0] if parts else "?") + (parts[1][0] if len(parts) > 1 else "")).upper()


def page_path(tool_id: str, lang: str) -> str:
    return f"/tools/{tool_id}/" + ("" if lang == "en" else f"{lang}/")


def coll_path(slug: str | None, lang: str) -> str:
    base = "/best/" + (f"{slug}/" if slug else "")
    return base + ("" if lang == "en" else f"{lang}/")


GUIDE = "youtube-monetization-rules"


def stacks_path(sid: str | None, lang: str) -> str:
    base = "/stacks/" + (f"{sid}/" if sid else "")
    return base + ("" if lang == "en" else f"{lang}/")


def guide_path(lang: str) -> str:
    return f"/{GUIDE}/" + ("" if lang == "en" else f"{lang}/")


def cats_of(tool: dict) -> list[str]:
    """Main category first, then optional extra_categories (the card shows up under all of them)."""
    return [tool["category"]] + [c for c in tool.get("extra_categories") or [] if c != tool["category"]]


def logo_of(tool: dict) -> str:
    return tool.get("logo") or initials(tool["name"])


def meta_description(text: str, limit: int = 158) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"


def first_sentence(text: str) -> str:
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return m.group(1) if m else text


def ld(data) -> str:
    """Compact JSON-LD; '</' must never appear raw inside a <script> block."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def replace_block(text: str, name: str, content: str) -> str:
    pattern = re.compile(rf"(<!-- {name}:START -->)(.*?)(\s*<!-- {name}:END -->)", re.S)
    if not pattern.search(text):
        raise SystemExit(f"Marker {name} not found in index.html")
    return pattern.sub(lambda m: m.group(1) + "\n" + content + m.group(3), text, count=1)


MONEY_BLOCK = re.compile(r"<!-- MONEY:START -->.*?<!-- MONEY:END -->\n", re.S)


class Site(BaseSite):
    THEME_COLOR = "#0b0d12"
    GENERATED_DIRS = ("tools", "best", "stacks", GUIDE)

    def __init__(self, root=ROOT):
        super().__init__(root)
        self.money = Monetization(self.cfg, CATALOG)
        cfg = self.cfg
        self.flagship = cfg["flagship"]
        self.bot = cfg["bot"]
        self.youtube_case = cfg["youtube_case"]
        self.own_hosts = tuple(cfg["own_hosts"])
        self.ecosystem = [(x["name"], x["url"]) for x in cfg["ecosystem"]]
        self.max_alts = int(cfg.get("max_alternatives", 6))
        self.T = {l: self.i18n[l]["page"] for l in LANGS}
        self.CT = {l: self.i18n[l]["coll"] for l in LANGS}
        self.collections = self.load("collections.json")["collections"]
        self.cat_to_slug = {c["filter"][1]: c["slug"] for c in self.collections if c["filter"][0] == "cat"}
        self.stacks = self.load("stacks.json")["stacks"]
        self.ST = {l: self.i18n[l]["stacks"] for l in LANGS}
        self.G = {l: self.i18n[l]["guide"] for l in LANGS}
        path = os.path.join(root, "tool_details.json")
        self.details = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
        from validate_tools import load_catalog
        self.data = load_catalog()
        raw = self.data["tools"]
        order = {t["id"]: i for i, t in enumerate(raw)}
        # pinned (our products) first, then paid Top / Fast-Track (only while placements are on), featured, file order
        self.tools = sorted(raw, key=lambda t: (not t.get("pinned", False), PLAN_RANK.get(self.plan(t), 2),
                                                not t.get("featured", False), order[t["id"]]))
        self.css_v = self.asset_hash("styles.css")
        self.files = {}

    # ---------- helpers ----------
    def asset_hash(self, name: str) -> str:
        with open(os.path.join(self.root, "assets", name), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:10]

    def is_own(self, url: str) -> bool:
        return any(h in url for h in self.own_hosts)

    def rel_for(self, url: str) -> str:
        return "noopener" if self.is_own(url) else "noopener nofollow"

    def visit(self, t: dict) -> tuple[str, str]:
        """(href, rel) of the "Visit website" link: the affiliate link while monetization is on, else the tool URL."""
        return self.money.outbound(dict(t, own=True) if self.is_own(t["url"]) else t, self.rel_for(t["url"]))

    @staticmethod
    def has_visit(t: dict) -> bool:
        """Show the main site button: a link that is not the Telegram one, or no link and no Telegram button at all
        ("url": "" = on request: the button opens the request bot, core/monetize.py)."""
        return t["url"] != t.get("tg") if t["url"] else not t.get("tg")

    def plan(self, t: dict) -> str:
        return self.money.plan(t)

    def plan_pill(self, t: dict, lang: str) -> str:
        p = self.plan(t)
        if p not in PAID_PLANS:
            return ""
        return f'<span class="pill pill--badge pill--{p}">{e(self.T[lang]["plan_" + p])}</span>'

    def category_link(self, cat: str, lang: str) -> str:
        """Category landing page (/best/<slug>/) - a real indexable URL instead of ?cat=."""
        return coll_path(self.cat_to_slug[cat], lang)

    def case_label(self, tool: dict, lang: str) -> str:
        return tool.get(f"case_{lang}") or self.T[lang]["case"]

    def case_html(self, tool: dict, lang: str) -> str:
        """Case plaque: a link when case_study is set, otherwise a plain callout (case_<lang> text only)."""
        icon = '<span class="i i-play" aria-hidden="true"></span>'
        if tool.get("case_study"):
            return (f'<a class="case-link" href="{e(tool["case_study"])}" target="_blank" rel="noopener">'
                    f'{icon} {e(self.case_label(tool, lang))}</a>')
        if tool.get(f"case_{lang}"):
            return f'<p class="case-link case-link--static">{icon} {e(tool[f"case_{lang}"])}</p>'
        return ""

    def tg_label(self, tool: dict, lang: str) -> str:
        return self.T[lang]["order_tg" if tool.get("tg_cta") == "order" else "open_tg"]

    # ---------- tool page pieces ----------
    def details_html(self, tool: dict, lang: str) -> str:
        info = self.details.get(tool["id"])
        if not info or lang not in info:
            return ""
        x = info[lang]
        url = info.get("cta_url") or tool.get("tg") or tool["url"]
        steps = "".join(
            f'<li class="steps__item"><span class="steps__num" aria-hidden="true">{i}</span><p>{e(step)}</p></li>'
            for i, step in enumerate(x.get("steps", []), 1))
        stats = "".join(
            f'<div class="stat"><p class="stat__num">{e(num)}</p><p class="stat__text">{e(text)}</p></div>'
            for num, text in x.get("stats", []))
        plans = []
        last = len(x.get("plans", [])) - 1
        for i, pl in enumerate(x.get("plans", [])):
            if pl.get("accent"):
                cls, btn, ribbon = " tier--accent", "btn--primary", f'<p class="tier__ribbon">{e(x.get("popular", ""))}</p>'
            elif i == last:
                cls, btn, ribbon = " tier--gold", "btn--gold", ""
            else:
                cls, btn, ribbon = "", "btn--ghost", ""
            items = "".join(f"<li>{e(it)}</li>" for it in pl.get("items", []))
            plans.append(
                f'<article class="tier{cls}">{ribbon}<h3 class="tier__name">{e(pl["name"])}</h3>'
                f'<p class="tier__price">{e(pl["price"])} <span class="tier__note">{e(pl.get("note", ""))}</span></p>'
                f'<ul class="tier__list">{items}</ul>'
                f'<a class="btn {btn} tier__cta" href="{e(pl.get("url") or url)}" target="_blank" rel="noopener">{e(pl["cta"])}</a></article>')
        out = []
        if steps:
            out.append(f"""
    <section class="how" aria-labelledby="howTitle">
      <h2 id="howTitle" class="tool-h2">{e(x["how_title"])}</h2>
      <ol class="steps">{steps}</ol>
    </section>""")
        if stats:
            out.append(f"""
    <section class="why" aria-labelledby="whyTitle">
      <h2 id="whyTitle" class="tool-h2">{e(x["why_title"])}</h2>
      <div class="stats">{stats}</div>
    </section>""")
        if plans:
            note = f'<p class="tiers__pay">{e(x["plans_note"])}</p>' if x.get("plans_note") else ""
            out.append(f"""
    <section class="plans" aria-labelledby="plansTitle">
      <h2 id="plansTitle" class="tool-h2">{e(x["plans_title"])}</h2>
      <div class="tiers">{"".join(plans)}</div>
      {note}
    </section>""")
        return "".join(out)

    def in_stacks_html(self, tool: dict, lang: str) -> str:
        stacks = self.stacks_with(tool["id"])
        if not stacks:
            return ""
        return f"""
    <section aria-labelledby="stacksTitle">
      <h2 id="stacksTitle" class="tool-h2">{e(self.T[lang]["in_stacks"])}</h2>
      <div class="chips">{self.stack_chips(stacks, lang)}</div>
    </section>
"""

    def tip_html(self, text: str, lang: str) -> str:
        """Monetization note (YouTube Partner Program rules) with a link to the guide."""
        return f"""
    <section class="promo promo--tip" aria-labelledby="tipTitle">
      <div>
        <h2 id="tipTitle">{e(self.T[lang]["tip_title"])}</h2>
        <p>{e(text)}</p>
      </div>
      <div class="promo__actions">
        <a class="btn btn--ghost" href="{guide_path(lang)}">{e(self.T[lang]["guide"])} <span class="i i-arrow" aria-hidden="true"></span></a>
      </div>
    </section>"""

    def cross_promo(self, tool: dict, lang: str) -> str:
        """Promo blocks of our other products (tool_details.json -> promote_on) for internal linking."""
        out = []
        for pid, info in self.details.items():
            if pid == tool["id"] or tool["id"] not in info.get("promote_on", []) or lang not in info:
                continue
            x = info[lang]
            tg = info.get("cta_url")
            tg_btn = (f'<a class="btn btn--tg" href="{e(tg)}" target="_blank" rel="noopener">{e(self.T[lang]["order_tg"])}</a>'
                      if tg else "")
            out.append(f"""
    <section class="promo promo--xsell" aria-labelledby="xpromo-{e(pid)}">
      <div>
        <h2 id="xpromo-{e(pid)}">{e(x["promo_title"])}</h2>
        <p>{e(x["promo_text"])}</p>
      </div>
      <div class="promo__actions">
        <a class="btn btn--gold" href="{page_path(pid, lang)}">{e(x["promo_btn"])}</a>
        {tg_btn}
      </div>
    </section>""")
        return "".join(out)

    def submit_promo(self, lang: str) -> str:
        if not self.money.submissions:
            return ""
        d = self.T[lang]
        return f"""
    <section class="promo promo--submit" aria-labelledby="submitTitle">
      <div>
        <h2 id="submitTitle">{e(d["submit_title"])}</h2>
        <p>{e(d["submit_text"])}</p>
      </div>
      <div class="promo__actions">
        <a class="btn btn--primary" href="{HOME[lang]}#submit">{e(d["submit_btn"])}</a>
      </div>
    </section>"""

    def eco_link(self, name: str, url: str, lang: str) -> str:
        if url.startswith("/tools/"):
            return f'<a href="{page_path(url.strip("/").split("/")[1], lang)}">{e(name)}</a>'
        return f'<a href="{e(url)}" target="_blank" rel="noopener">{e(name)}</a>'

    def ecosystem_html(self, lang: str) -> str:
        links = " · ".join(self.eco_link(n, u, lang) for n, u in self.ecosystem)
        return f'<p class="footer__eco"><span>{e(self.T[lang]["eco"])}</span> {links}</p>'

    def badge_snippet(self, tool: dict) -> str:
        return (f'<a href="{self.site_url}{page_path(tool["id"], "en")}" target="_blank" rel="noopener">'
                f'<img src="{self.site_url}/assets/badge-featured.svg" alt="Featured on CreatorDirectory" width="220" height="54" /></a>')

    def metrika(self) -> str:
        mid = e(self.cfg.get("metrika_id", ""))
        if not mid:
            return ""
        return f"""<!-- Yandex.Metrika counter -->
<script type="text/javascript">
   (function(m,e,t,r,i,k,a){{m[i]=m[i]||function(){{(m[i].a=m[i].a||[]).push(arguments)}};
   m[i].l=1*new Date();k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)}})
   (window, document, "script", "https://mc.yandex.ru/metrika/tag.js", "ym");
   ym({mid}, "init", {{ clickmap:true, trackLinks:true, accurateTrackBounce:true, webvisor:true }});
</script>
<noscript><div><img src="https://mc.yandex.ru/watch/{mid}" style="position:absolute; left:-9999px;" alt="" /></div></noscript>
<!-- /Yandex.Metrika counter -->
"""

    def page_shell(self, *, lang: str, title: str, desc: str, path_for, jsonld: str, body: str, items=(),
                   main_class: str = "tool-page") -> str:
        """Common <head>, header and footer for every generated page."""
        d = self.T[lang]
        site = self.site_url
        url_self = site + path_for(lang)
        home = HOME[lang]
        alternates = "\n".join(
            f'  <link rel="alternate" hreflang="{l}" href="{site}{path_for(l)}" />' for l in LANGS
        ) + f'\n  <link rel="alternate" hreflang="x-default" href="{site}{path_for("en")}" />'
        og_alt = "\n".join(f'  <meta property="og:locale:alternate" content="{OG_LOCALE[l]}" />' for l in LANGS if l != lang)
        current = ' aria-current="page"'
        lang_switch = "".join(
            f'<a class="lang__btn" href="{path_for(l)}" hreflang="{l}" lang="{l}"'
            f'{current if l == lang else ""}{lang_cookie_attr(l)}>{"UA" if l == "uk" else l.upper()}</a>'
            for l in LANGS
        )
        best = "/best/" + ("" if lang == "en" else lang + "/")
        money_head = self.money.adsense_head()
        submit_link = f'<a href="{home}#submit">{e(d["submit"])}</a>' if self.money.submissions else ""
        disclosure = (f'\n      <p class="footer__disc">{e(d["affiliateNote"])}</p>'
                      if self.money.uses_affiliates(items) else "")
        return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{e(title)}</title>
  <meta name="description" content="{e(desc)}" />
  <meta name="robots" content="index, follow, max-image-preview:large" />
  <meta name="theme-color" content="{e(self.theme_color)}" />
  <link rel="canonical" href="{url_self}" />
{alternates}
  <meta property="og:type" content="website" />
  <meta property="og:site_name" content="CreatorDirectory" />
  <meta property="og:title" content="{e(title)}" />
  <meta property="og:description" content="{e(desc)}" />
  <meta property="og:url" content="{url_self}" />
  <meta property="og:image" content="{site}/assets/og.png" />
  <meta property="og:locale" content="{OG_LOCALE[lang]}" />
{og_alt}
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:image" content="{site}/assets/og.png" />
  <link rel="icon" href="/assets/favicon.svg" type="image/svg+xml" />
  <link rel="stylesheet" href="/assets/styles.css?v={self.css_v}" />{self.theme_style().rstrip()}
  <script type="application/ld+json">{jsonld}</script>
  <script>try{{localStorage.setItem("cd_lang","{lang}")}}catch(e){{}}</script>
{self.metrika()}{money_head + chr(10) if money_head else ""}</head>
<body>
  <a class="skip-link" href="#main">{e(d["skip"])}</a>
  <header class="header">
    <div class="container header__inner">
      <a class="logo" href="{home}" aria-label="CreatorDirectory">
        <span class="logo__mark" aria-hidden="true"><span class="i i-play" aria-hidden="true"></span></span>
        <span>Creator<b>Directory</b></span>
      </a>
      <nav class="nav" aria-label="Main">
        <a href="{home}#catalog">{e(d["catalog"])}</a>
        <a href="{best}">{e(d["collections"])}</a>
        <a href="{stacks_path(None, lang)}">{e(d["stacks"])}</a>
        {submit_link}
      </nav>
      <div class="lang" role="group" aria-label="Language">{lang_switch}</div>
    </div>
  </header>

  <main id="main" class="container {main_class}">
{body}
  </main>

  <footer class="footer">
    <div class="container footer__inner">
      <p>&copy; 2026 CreatorDirectory. {e(d["rights"])}</p>
      <p class="footer__case"><a href="{self.youtube_case}" target="_blank" rel="noopener" class="footer__yt"><span class="i i-play" aria-hidden="true"></span> {e(d["case"])}</a></p>
      <p>{e(d["powered"])} <a href="https://koshorts.vercel.app" target="_blank" rel="noopener">KoShorts AI Studio</a></p>
      <p><a href="{guide_path(lang)}">{e(self.G[lang]["h1"])}</a></p>
      {self.ecosystem_html(lang)}{disclosure}
    </div>
  </footer>
</body>
</html>
"""

    # ---------- tool pages ----------
    def alternatives(self, tool: dict) -> list[dict]:
        """KoShorts first (unless it is this page), then other pinned tools, then same-category tools (featured first)."""
        tools = self.data["tools"]
        flagship = next((t for t in tools if t["id"] == self.flagship), None)
        pinned = [t for t in tools if t.get("pinned") and t["id"] not in (tool["id"], self.flagship)]
        skip = {tool["id"], self.flagship} | {t["id"] for t in pinned}
        mine = set(cats_of(tool))
        same = [t for t in tools if mine & set(cats_of(t)) and t["id"] not in skip]
        same.sort(key=lambda t: (PLAN_RANK.get(self.plan(t), 2), not t.get("featured", False), tools.index(t)))
        result = ([flagship] if flagship and tool["id"] != self.flagship else []) + pinned + same
        return result[:self.max_alts]

    def brief_card(self, a: dict, lang: str, heading: str = "h3") -> str:
        """Small card: logo, name, pills, first sentence, Details (alternatives, stacks)."""
        d = self.T[lang]
        flagship = a["id"] == self.flagship or bool(a.get("pinned"))
        featured_pill = ('<span class="pill pill--featured"><span class="i i-star" aria-hidden="true"></span> '
                         + e(d["featured"]) + "</span>")
        return (
            f'<article class="card{" card--featured" if flagship else ""}">'
            f'<div class="card__top"><div class="card__logo" aria-hidden="true">{e(logo_of(a))}</div>'
            f'<div class="card__head"><{heading} class="card__title"><a href="{page_path(a["id"], lang)}">{e(a["name"])}</a></{heading}>'
            f'<div class="card__meta">{featured_pill if flagship else ""}{self.plan_pill(a, lang)}'
            f'<span class="pill pill--{a["pricing_type"]}">{e(d["price"][a["pricing_type"]])}</span></div></div></div>'
            f'<p class="card__desc">{e(first_sentence(a[f"desc_{lang}"]))}</p>'
            f'<div class="card__actions"><a class="btn {"btn--gold" if flagship else "btn--ghost"}" href="{page_path(a["id"], lang)}">{e(d["details"])}</a></div>'
            f"</article>"
        )

    def stacks_with(self, tool_id: str) -> list[dict]:
        return [s for s in self.stacks if any(tool_id in ids for ids in s["steps"].values())]

    def stack_chips(self, stacks: list[dict], lang: str) -> str:
        return "".join(f'<a class="chip chip--link" href="{stacks_path(s["id"], lang)}">{e(s["name_" + lang])}</a>' for s in stacks)

    def tool_jsonld(self, tool: dict, lang: str) -> str:
        d, site = self.T[lang], self.site_url
        offer = {"@type": "Offer", "priceCurrency": "USD", "description": tool[f"pricing_{lang}"]}
        if tool["pricing_type"] in ("free", "freemium"):
            offer["price"] = "0"
        data = [
            {
                "@context": "https://schema.org",
                "@type": "SoftwareApplication",
                "name": tool["name"],
                "url": tool["url"] or site + page_path(tool["id"], lang),
                "description": tool[f"desc_{lang}"],
                "applicationCategory": "MultimediaApplication",
                "operatingSystem": "Web, Telegram" if tool.get("tg") else "Web",
                "keywords": ", ".join(tool["tags"]),
                "inLanguage": lang,
                "offers": offer,
            },
            {
                "@context": "https://schema.org",
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": d["home"], "item": site + HOME[lang]},
                    {"@type": "ListItem", "position": 2, "name": d["cat"][tool["category"]],
                     "item": site + self.category_link(tool["category"], lang)},
                    {"@type": "ListItem", "position": 3, "name": tool["name"], "item": site + page_path(tool["id"], lang)},
                ],
            },
        ]
        return ld(data)

    def pay_buttons(self, tool: dict, lang: str) -> str:
        out = ""
        for p in ("top", "fast"):
            url = self.money.pay_link(p, tool["id"])
            if url:
                out += f'<a class="btn btn--gold" href="{e(url)}" target="_blank" rel="nofollow noopener">{e(self.T[lang]["pay_" + p])}</a>'
        return out

    def tool_page(self, tool: dict, lang: str) -> str:
        d = self.T[lang]
        name, cat = tool["name"], tool["category"]
        home = HOME[lang]
        cat_url = self.category_link(cat, lang)
        title = d["title"].format(name=name)
        desc = meta_description(f"{name}: {tool[f'desc_{lang}']}")

        pills = []
        if tool.get("featured"):
            pills.append(f'<span class="pill pill--featured"><span class="i i-star" aria-hidden="true"></span> {e(d["featured"])}</span>')
        pills.append(self.plan_pill(tool, lang))
        if tool.get(f"badge_{lang}"):
            pills.append(f'<span class="pill pill--badge">{e(tool[f"badge_{lang}"])}</span>')
        for c in cats_of(tool):
            pills.append(f'<a class="pill pill--link" href="{self.category_link(c, lang)}">{e(d["cat"][c])}</a>')
        pills.append(f'<span class="pill pill--{tool["pricing_type"]}">{e(d["price"][tool["pricing_type"]])}</span>')

        actions = []
        if tool.get("tg"):
            actions.append(f'<a class="btn btn--tg" href="{e(tool["tg"])}" target="_blank" rel="noopener">{e(self.tg_label(tool, lang))}</a>')
        if self.has_visit(tool):
            cls = "btn--gold" if tool.get("featured") else "btn--primary"
            href, rel = self.visit(tool)
            actions.append(f'<a class="btn {cls}" href="{e(href)}" target="_blank" rel="{rel}">{e(self.money.visit_label(tool, lang, d["visit"]))} <span class="i i-arrow" aria-hidden="true"></span></a>')
        case = self.case_html(tool, lang)

        facts = [
            (d["f_cat"], ", ".join(f'<a href="{self.category_link(c, lang)}">{e(d["cat"][c])}</a>' for c in cats_of(tool))),
            (d["f_model"], e(d["price"][tool["pricing_type"]])),
            (d["f_price"], e(tool[f"pricing_{lang}"])),
            (d["f_tg"], f'<a href="{e(tool["tg"])}" target="_blank" rel="noopener">{e(tool["tg"].replace("https://", ""))}</a>'
             if tool.get("tg") else e(d["no"])),
            (d["f_added"], e(tool["added_at"])),
        ]
        facts[-1:-1] = [(d[f"f_{flag}"], e(d["yes"])) for flag in ("api", "oss") if tool.get(flag)]
        facts_html = "".join(f"<div><dt>{e(k)}</dt><dd>{v}</dd></div>" for k, v in facts)
        tags_html = "".join(f'<span class="tag">#{e(t)}</span>' for t in tool["tags"])

        alt_cards = [self.brief_card(a, lang) for a in self.alternatives(tool)]
        intro = d["alts_intro"].format(cat=d["cat"][cat])
        if tool["id"] != self.flagship:
            intro += " " + d["alts_pick"]

        start = "cd_" + re.sub(r"[^A-Za-z0-9_-]", "", tool["id"])[:60]
        claim = "" if self.is_own(tool["url"]) or not self.money.submissions else f"""
    <section class="promo promo--claim" aria-labelledby="claimTitle">
      <div>
        <h2 id="claimTitle">{e(d["claim_title"].format(name=name))}</h2>
        <p>{e(d["claim_text"])}</p>
      </div>
      <div class="promo__actions">
        <a class="btn btn--tg" href="{self.bot}?start=claim_{re.sub(r"[^A-Za-z0-9_-]", "", tool["id"])[:57]}" target="_blank" rel="noopener">{e(d["claim_btn"])}</a>{self.pay_buttons(tool, lang)}
      </div>
      <details class="badge-embed">
        <summary>{e(d["badge_title"])}</summary>
        <p>{e(d["badge_text"].format(name=name))}</p>
        <img src="/assets/badge-featured.svg" alt="Featured on CreatorDirectory" width="220" height="54" loading="lazy" />
        <textarea readonly rows="3" aria-label="{e(d["badge_title"])}" onfocus="this.select()">{e(self.badge_snippet(tool))}</textarea>
      </details>
    </section>"""
        cta = "" if tool["id"] == self.flagship else f"""
    <section class="promo" aria-labelledby="promoTitle">
      <div>
        <h2 id="promoTitle">{e(d["cta_title"])}</h2>
        <p>{e(d["cta_text"])}</p>
      </div>
      <div class="promo__actions">
        <a class="btn btn--gold" href="{self.bot}?start={start}" target="_blank" rel="noopener">{e(d["cta_btn"])}</a>
        <a class="case-link" href="{self.youtube_case}" target="_blank" rel="noopener"><span class="i i-play" aria-hidden="true"></span> {e(d["case"])}</a>
      </div>
    </section>"""

        body = f"""
    <nav class="crumbs" aria-label="Breadcrumb">
      <a href="{home}">{e(d["home"])}</a> <span aria-hidden="true">&rsaquo;</span>
      <a href="{cat_url}">{e(d["cat"][cat])}</a> <span aria-hidden="true">&rsaquo;</span>
      <span aria-current="page">{e(name)}</span>
    </nav>

    <article class="tool-hero card{" card--featured" if tool.get("featured") else ""}">
      <div class="card__top">
        <div class="card__logo card__logo--lg" aria-hidden="true">{e(logo_of(tool))}</div>
        <div class="card__head">
          <h1 class="tool-hero__title">{e(name)}</h1>
          <div class="card__meta">{"".join(pills)}</div>
        </div>
      </div>
      <p class="tool-hero__lead">{e(tool[f"desc_{lang}"])}</p>
      {case}
      <div class="card__actions">{"".join(actions)}</div>
    </article>
{self.details_html(tool, lang)}

    <section class="facts" aria-labelledby="factsTitle">
      <h2 id="factsTitle" class="tool-h2">{e(d["facts"])}</h2>
      <dl class="facts__list">{facts_html}</dl>
      <h3 class="facts__tags-title">{e(d["tags"])}</h3>
      <div class="tags">{tags_html}</div>
    </section>
{self.in_stacks_html(tool, lang)}{self.cross_promo(tool, lang)}
{cta}
    <section class="alts" aria-labelledby="altsTitle">
      <h2 id="altsTitle" class="tool-h2">{e(d["alts"].format(name=name))}</h2>
      <p class="alts__intro">{e(intro)}</p>
      <div class="grid">{"".join(alt_cards)}</div>
      <p class="alts__more"><a href="{cat_url}">{e(d["all_tools"].format(cat=d["cat"][cat]))} <span class="i i-arrow" aria-hidden="true"></span></a></p>
    </section>

{claim}
{self.submit_promo(lang)}"""
        return self.page_shell(lang=lang, title=title, desc=desc, path_for=lambda l: page_path(tool["id"], l),
                               jsonld=self.tool_jsonld(tool, lang), body=body, items=[tool])

    # ---------- collections ----------
    def plural(self, n: int, lang: str) -> str:
        """'52 сервиса', '11 сервисов', '1 tool'."""
        one, few, many = self.CT[lang]["tools_n"]
        if lang == "en":
            return f"{n} {one if n == 1 else few}"
        if n % 10 == 1 and n % 100 != 11:
            return f"{n} {one}"
        if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
            return f"{n} {few}"
        return f"{n} {many}"

    @staticmethod
    def matches(tool: dict, flt) -> bool:
        kind, val = flt
        if kind == "flag":  # ["flag", "api"] / ["flag", "oss"]
            return bool(tool.get(val))
        return val in cats_of(tool) if kind == "cat" else tool["pricing_type"] in val

    def items_for(self, coll: dict) -> list[dict]:
        """KoShorts first, then our other pinned tools that fit, then paid Top / Fast-Track, featured, file order."""
        tools = self.tools
        flagship = [t for t in tools if t["id"] == self.flagship]
        rest = [t for t in tools if t["id"] != self.flagship and self.matches(t, coll["filter"])]
        rest.sort(key=lambda t: (not t.get("pinned", False), PLAN_RANK.get(self.plan(t), 2),
                                 not t.get("featured", False), tools.index(t)))
        return flagship + rest

    @staticmethod
    def name_list(items: list[dict], limit: int = 8) -> str:
        names = [t["name"] for t in items]
        return ", ".join(names[:limit]) + (" …" if len(names) > limit else "")

    def faq(self, coll: dict, items: list[dict], lang: str) -> list[tuple[str, str]]:
        d = self.CT[lang]
        relevant = [t for t in items if self.matches(t, coll["filter"])]
        out = []
        free = [t for t in items if t["pricing_type"] in ("free", "freemium")]
        if coll["filter"][0] == "cat":
            out.append((d["q_free"], d["a_free"].format(list=self.name_list(free)) if free else d["a_free_none"]))
        tg = [t for t in items if t.get("tg")]
        if tg:
            out.append((d["q_tg"], d["a_tg"].format(list=self.name_list(tg))))
        start = relevant[0] if relevant else items[0]
        out.append((d["q_start"], d["a_start"].format(name=start["name"], why=first_sentence(start[f"desc_{lang}"]))))
        out.append((d["q_count"], d["a_count"].format(tools=self.plural(len(items), lang))))
        return [(q, a.replace("….", "…")) for q, a in out]

    def rank_card(self, t: dict, i: int, lang: str) -> str:
        d = self.T[lang]
        hl = t["id"] == self.flagship or bool(t.get("pinned"))
        pills = []
        if hl:
            pills.append(f'<span class="pill pill--featured"><span class="i i-star" aria-hidden="true"></span> {e(d["featured"])}</span>')
        pills.append(self.plan_pill(t, lang))
        if t.get(f"badge_{lang}"):
            pills.append(f'<span class="pill pill--badge">{e(t[f"badge_{lang}"])}</span>')
        for c in cats_of(t):
            pills.append(f'<span class="pill">{e(d["cat"][c])}</span>')
        pills.append(f'<span class="pill pill--{t["pricing_type"]}">{e(d["price"][t["pricing_type"]])}</span>')
        actions = [f'<a class="btn {"btn--gold" if hl else "btn--primary"}" href="{page_path(t["id"], lang)}">{e(d["details"])}</a>']
        if t.get("tg"):
            actions.append(f'<a class="btn btn--tg" href="{e(t["tg"])}" target="_blank" rel="noopener">{e(self.tg_label(t, lang))}</a>')
        if self.has_visit(t):
            href, rel = self.visit(t)
            actions.append(f'<a class="btn btn--ghost" href="{e(href)}" target="_blank" rel="{rel}">{e(self.money.visit_label(t, lang, d["visit"]))} <span class="i i-arrow" aria-hidden="true"></span></a>')
        return (
            f'<li class="rank__item"><article class="card{" card--featured" if hl else ""}" id="{e(t["id"])}">'
            f'<div class="card__top"><div class="rank__num" aria-hidden="true">{i}</div>'
            f'<div class="card__head"><h3 class="card__title"><a href="{page_path(t["id"], lang)}">{e(t["name"])}</a></h3>'
            f'<div class="card__meta">{"".join(pills)}</div></div></div>'
            f'<p class="card__desc">{e(t[f"desc_{lang}"])}</p>'
            f'<p class="card__price"><strong>{e(d["f_price"])}:</strong> {e(t[f"pricing_{lang}"])}</p>'
            f'<div class="card__actions">{"".join(actions)}</div></article></li>'
        )

    def collection_links(self, lang: str, exclude: str | None = None) -> str:
        return "".join(
            f'<a class="chip chip--link" href="{coll_path(c["slug"], lang)}">{e(c[lang]["label"])}'
            f' <span class="chip__count">{e(self.plural(len(self.items_for(c)), lang))}</span></a>'
            for c in self.collections if c["slug"] != exclude
        )

    def collection_page(self, coll: dict, lang: str) -> str:
        d, c, site = self.CT[lang], coll[lang], self.site_url
        items = self.items_for(coll)
        url_self = site + coll_path(coll["slug"], lang)
        qa = self.faq(coll, items, lang)
        jsonld = [
            {"@context": "https://schema.org", "@type": "ItemList", "name": c["h1"], "numberOfItems": len(items),
             "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": t["name"],
                                  "url": site + page_path(t["id"], lang)} for i, t in enumerate(items)]},
            {"@context": "https://schema.org", "@type": "FAQPage",
             "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in qa]},
            {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": self.T[lang]["home"], "item": site + HOME[lang]},
                {"@type": "ListItem", "position": 2, "name": d["collections"], "item": site + coll_path(None, lang)},
                {"@type": "ListItem", "position": 3, "name": c["label"], "item": url_self}]},
        ]
        faq_html = "".join(f"<details><summary>{e(q)}</summary><p>{e(a)}</p></details>" for q, a in qa)
        body = f"""
    <nav class="crumbs" aria-label="Breadcrumb">
      <a href="{HOME[lang]}">{e(self.T[lang]["home"])}</a> <span aria-hidden="true">&rsaquo;</span>
      <a href="{coll_path(None, lang)}">{e(d["collections"])}</a> <span aria-hidden="true">&rsaquo;</span>
      <span aria-current="page">{e(c["label"])}</span>
    </nav>
    <header class="coll-hero">
      <h1 class="tool-hero__title">{e(c["h1"])}</h1>
      <p class="tool-hero__lead">{e(c["intro"])}</p>
      <p class="coll-hero__meta">{e(self.plural(len(items), lang))} · {e(d["updated"].format(date=self.updated))}</p>
    </header>
{self.tip_html(c["tip"], lang) if c.get("tip") else ""}
    <section aria-labelledby="rankTitle">
      <h2 id="rankTitle" class="visually-hidden">{e(d["rank_title"])}</h2>
      <ol class="rank grid">{"".join(self.rank_card(t, i + 1, lang) for i, t in enumerate(items))}</ol>
    </section>
    <section class="container faq faq--inline" aria-labelledby="faqTitle">
      <h2 id="faqTitle" class="tool-h2">{e(d["faq"])}</h2>
      {faq_html}
    </section>
    <section aria-labelledby="moreTitle">
      <h2 id="moreTitle" class="tool-h2">{e(d["more"])}</h2>
      <div class="chips">{self.collection_links(lang, exclude=coll["slug"])}</div>
    </section>
{self.submit_promo(lang)}"""
        return self.page_shell(lang=lang, title=c["title"], desc=meta_description(c["intro"]),
                               path_for=lambda l: coll_path(coll["slug"], l), jsonld=ld(jsonld), body=body, items=items)

    def hub_page(self, lang: str) -> str:
        d = self.CT[lang]
        cards = "".join(
            f'<article class="card"><h2 class="card__title"><a href="{coll_path(c["slug"], lang)}">{e(c[lang]["h1"])}</a></h2>'
            f'<p class="card__desc">{e(c[lang]["intro"])}</p>'
            f'<div class="card__actions"><a class="btn btn--primary" href="{coll_path(c["slug"], lang)}">'
            f'{e(self.plural(len(self.items_for(c)), lang))} <span class="i i-arrow" aria-hidden="true"></span></a></div></article>'
            for c in self.collections
        )
        jsonld = {"@context": "https://schema.org", "@type": "ItemList", "name": d["hub_h1"],
                  "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": c[lang]["h1"],
                                       "url": self.site_url + coll_path(c["slug"], lang)} for i, c in enumerate(self.collections)]}
        body = f"""
    <nav class="crumbs" aria-label="Breadcrumb">
      <a href="{HOME[lang]}">{e(self.T[lang]["home"])}</a> <span aria-hidden="true">&rsaquo;</span>
      <span aria-current="page">{e(d["collections"])}</span>
    </nav>
    <header class="coll-hero">
      <h1 class="tool-hero__title">{e(d["hub_h1"])}</h1>
      <p class="tool-hero__lead">{e(d["hub_intro"])}</p>
    </header>
    <div class="grid">{cards}</div>
{self.submit_promo(lang)}"""
        return self.page_shell(lang=lang, title=d["hub_title"], desc=meta_description(d["hub_intro"]),
                               path_for=lambda l: coll_path(None, l), jsonld=ld(jsonld), body=body)

    # ---------- stacks + guide (moved here from ContentFactory Hub) ----------
    def stack_tools(self, stack: dict) -> list[dict]:
        by_id = {t["id"]: t for t in self.data["tools"]}
        return [by_id[i] for ids in stack["steps"].values() for i in ids if i in by_id]

    def guide_card(self, lang: str) -> str:
        return (f'<article class="card"><h2 class="card__title"><a href="{guide_path(lang)}">{e(self.G[lang]["h1"])}</a></h2>'
                f'<p class="card__desc">{e(self.ST[lang]["guide_text"])}</p>'
                f'<div class="card__actions"><a class="btn btn--ghost" href="{guide_path(lang)}">{e(self.T[lang]["guide"])} '
                f'<span class="i i-arrow" aria-hidden="true"></span></a></div></article>')

    def stacks_hub_page(self, lang: str) -> str:
        S, site = self.ST[lang], self.site_url
        cards = "".join(
            f'<article class="card"><h2 class="card__title"><a href="{stacks_path(x["id"], lang)}">{e(x["name_" + lang])}</a></h2>'
            f'<p class="card__desc">{e(x["intro_" + lang])}</p>'
            f'<p class="card__price"><strong>{e(S["budget"])}:</strong> {e(x["budget_" + lang])}</p>'
            f'<div class="card__actions"><a class="btn btn--primary" href="{stacks_path(x["id"], lang)}">{e(S["open"])} '
            f'<span class="i i-arrow" aria-hidden="true"></span></a></div></article>'
            for x in self.stacks)
        jsonld = [
            {"@context": "https://schema.org", "@type": "ItemList", "name": S["hub_h1"],
             "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": x["name_" + lang],
                                  "url": site + stacks_path(x["id"], lang)} for i, x in enumerate(self.stacks)]},
            {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": self.T[lang]["home"], "item": site + HOME[lang]},
                {"@type": "ListItem", "position": 2, "name": self.T[lang]["stacks"], "item": site + stacks_path(None, lang)}]},
        ]
        body = f"""
    <nav class="crumbs" aria-label="Breadcrumb">
      <a href="{HOME[lang]}">{e(self.T[lang]["home"])}</a> <span aria-hidden="true">&rsaquo;</span>
      <span aria-current="page">{e(self.T[lang]["stacks"])}</span>
    </nav>
    <header class="coll-hero">
      <h1 class="tool-hero__title">{e(S["hub_h1"])}</h1>
      <p class="tool-hero__lead">{e(S["hub_intro"])}</p>
    </header>
    <div class="grid">{cards}{self.guide_card(lang)}</div>
{self.submit_promo(lang)}"""
        return self.page_shell(lang=lang, title=S["hub_title"], desc=meta_description(S["hub_intro"]),
                               path_for=lambda l: stacks_path(None, l), jsonld=ld(jsonld), body=body)

    def stack_page(self, stack: dict, lang: str) -> str:
        S, d, site = self.ST[lang], self.T[lang], self.site_url
        name = stack["name_" + lang]
        by_id = {t["id"]: t for t in self.data["tools"]}
        steps = []
        for i, (cat, ids) in enumerate(stack["steps"].items(), 1):
            tools = [by_id[x] for x in ids if x in by_id]
            if not tools:
                continue
            steps.append(f"""
      <h3 class="tool-h2"><span aria-hidden="true">{i}.</span> <a href="{self.category_link(cat, lang)}">{e(d["cat"][cat])}</a></h3>
      <div class="grid">{"".join(self.brief_card(t, lang, "h4") for t in tools)}</div>""")
        items = self.stack_tools(stack)
        others = [x for x in self.stacks if x["id"] != stack["id"]]
        jsonld = [
            {"@context": "https://schema.org", "@type": "ItemList", "name": name, "numberOfItems": len(items),
             "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": t["name"],
                                  "url": site + page_path(t["id"], lang)} for i, t in enumerate(items)]},
            {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": d["home"], "item": site + HOME[lang]},
                {"@type": "ListItem", "position": 2, "name": d["stacks"], "item": site + stacks_path(None, lang)},
                {"@type": "ListItem", "position": 3, "name": name, "item": site + stacks_path(stack["id"], lang)}]},
        ]
        body = f"""
    <nav class="crumbs" aria-label="Breadcrumb">
      <a href="{HOME[lang]}">{e(d["home"])}</a> <span aria-hidden="true">&rsaquo;</span>
      <a href="{stacks_path(None, lang)}">{e(d["stacks"])}</a> <span aria-hidden="true">&rsaquo;</span>
      <span aria-current="page">{e(name)}</span>
    </nav>
    <header class="coll-hero">
      <h1 class="tool-hero__title">{e(name)}</h1>
      <p class="tool-hero__lead">{e(stack["intro_" + lang])}</p>
      <p class="coll-hero__meta"><strong>{e(S["budget"])}:</strong> {e(stack["budget_" + lang])} · {e(self.plural(len(items), lang))}</p>
    </header>
    <section aria-labelledby="stepsTitle">
      <h2 id="stepsTitle" class="tool-h2">{e(S["steps"])}</h2>{"".join(steps)}
    </section>
    <section aria-labelledby="moreTitle">
      <h2 id="moreTitle" class="tool-h2">{e(S["other"])}</h2>
      <div class="chips">{self.stack_chips(others, lang)}<a class="chip chip--link" href="{guide_path(lang)}">{e(self.G[lang]["h1"])}</a></div>
    </section>
{self.submit_promo(lang)}"""
        return self.page_shell(lang=lang, title=S["title"].format(name=name), desc=meta_description(stack["intro_" + lang]),
                               path_for=lambda l: stacks_path(stack["id"], l), jsonld=ld(jsonld), body=body, items=items)

    def guide_page(self, lang: str) -> str:
        G, d, site = self.G[lang], self.T[lang], self.site_url
        sections = "".join(f'<section><h2 class="tool-h2">{e(h)}</h2><p>{e(text)}</p></section>' for h, text in G["sections"])
        sources = "".join(f'<li><a href="{e(u)}" target="_blank" rel="noopener">{e(n)}</a></li>' for n, u in G["sources"])
        cats = "".join(f'<a class="chip chip--link" href="{coll_path(c["slug"], lang)}">{e(c[lang]["label"])}</a>'
                       for c in self.collections if c["filter"][0] == "cat")
        jsonld = [
            {"@context": "https://schema.org", "@type": "Article", "headline": G["h1"], "description": G["metaDesc"],
             "inLanguage": lang, "dateModified": self.updated, "mainEntityOfPage": site + guide_path(lang),
             "author": {"@type": "Organization", "name": "CreatorDirectory"}},
            {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": d["home"], "item": site + HOME[lang]},
                {"@type": "ListItem", "position": 2, "name": G["h1"], "item": site + guide_path(lang)}]},
        ]
        body = f"""
    <nav class="crumbs" aria-label="Breadcrumb">
      <a href="{HOME[lang]}">{e(d["home"])}</a> <span aria-hidden="true">&rsaquo;</span>
      <span aria-current="page">{e(d["guide"])}</span>
    </nav>
    <header class="coll-hero">
      <h1 class="tool-hero__title">{e(G["h1"])}</h1>
      <p class="tool-hero__lead">{e(G["lead"])}</p>
    </header>
    <article class="facts guide">
      {sections}
      <section><h2 class="tool-h2">{e(G["sourcesTitle"])}</h2><ul>{sources}</ul><p>{e(G["checked"])}</p></section>
    </article>
    <section aria-labelledby="moreTitle">
      <h2 id="moreTitle" class="tool-h2">{e(self.CT[lang]["more"])}</h2>
      <div class="chips">{cats}<a class="chip chip--link" href="{stacks_path(None, lang)}">{e(self.ST[lang]["hub_h1"])}</a></div>
    </section>"""
        return self.page_shell(lang=lang, title=G["title"], desc=meta_description(G["metaDesc"]),
                               path_for=guide_path, jsonld=ld(jsonld), body=body)

    # ---------- home page (index.html blocks) ----------
    def card_html(self, t: dict) -> str:
        d = self.T["en"]
        meta = []
        if t.get("featured"):
            meta.append('<span class="pill pill--featured"><span class="i i-star" aria-hidden="true"></span> Featured</span>')
        meta.append(self.plan_pill(t, "en"))
        if t.get("badge_en"):
            meta.append(f'<span class="pill pill--badge">{e(t["badge_en"])}</span>')
        for c in cats_of(t):
            meta.append(f'<span class="pill">{e(d["cat"][c])}</span>')
        meta.append(f'<span class="pill pill--{e(t["pricing_type"])}">{e(d["price"][t["pricing_type"]])}</span>')
        tags = "".join(f'<span class="tag">#{e(tag)}</span>' for tag in t["tags"])
        actions = []
        if t.get("tg"):
            actions.append(f'<a class="btn btn--tg" href="{e(t["tg"])}" target="_blank" rel="noopener">{e(self.tg_label(t, "en"))}</a>')
        if self.has_visit(t):
            cls = "btn--gold" if t.get("featured") else "btn--ghost"
            href, rel = self.visit(t)
            actions.append(f'<a class="btn {cls}" href="{e(href)}" target="_blank" rel="{rel}">{e(self.money.visit_label(t, "en", "Visit website"))} <span class="i i-arrow" aria-hidden="true"></span></a>')
        actions.append(f'<a class="btn btn--link" href="/tools/{e(t["id"])}/">Details</a>')
        case = self.case_html(t, "en")
        return (
            f'<article class="card{" card--featured" if t.get("featured") else ""}" id="{e(t["id"])}">'
            f'<div class="card__top"><div class="card__logo" aria-hidden="true">{e(logo_of(t))}</div>'
            f'<div class="card__head"><h3 class="card__title"><a href="/tools/{e(t["id"])}/">{e(t["name"])}</a></h3>'
            f'<div class="card__meta">{"".join(meta)}</div></div></div>'
            f'<p class="card__desc">{e(t["desc_en"])}</p>'
            f'<p class="card__price"><strong>Price:</strong> {e(t["pricing_en"])}</p>'
            f'<div class="tags">{tags}</div>{case}'
            f'<div class="card__actions">{"".join(actions)}</div></article>'
        )

    def home_jsonld(self) -> str:
        site = self.site_url
        data = [
            {
                "@context": "https://schema.org",
                "@type": "WebSite",
                "name": "CreatorDirectory",
                "url": site + "/",
                "inLanguage": ["en", "ru", "uk"],
                "potentialAction": {
                    "@type": "SearchAction",
                    "target": site + "/?q={search_term_string}",
                    "query-input": "required name=search_term_string",
                },
            },
            {
                "@context": "https://schema.org",
                "@type": "ItemList",
                "name": "Best AI tools and Telegram bots for video creators",
                "numberOfItems": len(self.tools),
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": i + 1,
                        "url": f"{site}/#{t['id']}",
                        "item": {
                            "@type": "SoftwareApplication",
                            "name": t["name"],
                            "url": t["url"] or f"{site}/#{t['id']}",
                            "description": t["desc_en"],
                            "applicationCategory": "MultimediaApplication",
                            "operatingSystem": "Web, Telegram" if t.get("tg") else "Web",
                            "keywords": ", ".join(t["tags"]),
                            "offers": {
                                "@type": "Offer",
                                "price": "0",
                                "priceCurrency": "USD",
                                "description": t["pricing_en"],
                            } if t["pricing_type"] in ("free", "freemium") else {
                                "@type": "Offer",
                                "priceCurrency": "USD",
                                "description": t["pricing_en"],
                            },
                        },
                    }
                    for i, t in enumerate(self.tools)
                ],
            },
        ]
        return ld(data)

    def head_tags(self) -> str:
        site = self.site_url
        lines = [f'<link rel="canonical" href="{site}/" />']
        for lang, path in HOME.items():
            href = site + ("/" if path == "/" else path)
            lines.append(f'<link rel="alternate" hreflang="{lang}" href="{href}" />')
        lines += [
            f'<link rel="alternate" hreflang="x-default" href="{site}/" />',
            f'<meta property="og:url" content="{site}/" />',
            f'<meta property="og:image" content="{site}/assets/og.png" />',
            f'<meta name="twitter:image" content="{site}/assets/og.png" />',
        ]
        return "\n".join("  " + l for l in lines)

    def collections_block(self) -> str:
        """Links to /best/<slug>/ on the home page. app.js swaps label + URL for RU/UA."""
        return "\n".join(
            f'          <a class="chip chip--link" href="/best/{c["slug"]}/" data-col="{c["slug"]}">{e(c["en"]["label"])}</a>'
            for c in self.collections)

    def ecosystem_block(self) -> str:
        def link(n: str, u: str) -> str:
            if u.startswith("/tools/"):  # internal page; app.js swaps in the /ru/ or /uk/ version
                return f'        <a href="{e(u)}" data-tool="{e(u.strip("/").split("/")[1])}">{e(n)}</a>'
            return f'        <a href="{e(u)}" target="_blank" rel="noopener">{e(n)}</a>'
        return "\n".join(link(n, u) for n, u in self.ecosystem)

    def money_block(self) -> str:
        """<head> additions while monetization is on: ad / auto-affiliate scripts and window.CD_MONEY for app.js."""
        data = {}
        for t in self.tools:
            href, rel = self.visit(t)
            row = {}
            if href != t["url"]:
                row.update(go=href, rel=rel)
            if self.money.is_request(t):
                row["req"] = 1  # app.js: "Request on Telegram" instead of "Visit website"
            if self.plan(t) in PAID_PLANS:
                row["plan"] = self.plan(t)
            if row:
                data[t["id"]] = row
        head = self.money.adsense_head()
        # profile "passive": no submissions - hide the home page "Submit your tool" section and its links
        hide = "" if self.money.submissions else '<style>#submit,a[href$="#submit"]{display:none!important}</style>'
        if not data and not head and not hide:
            return ""
        js = "<script>window.CD_MONEY=%s;</script>" % ld(data) if data else ""
        return "<!-- MONEY:START -->%s%s%s<!-- MONEY:END -->\n" % (head, hide, js)

    def update_app_js(self) -> None:
        """RU/UA labels of the collections live in app.js (index.html must stay Cyrillic-free)."""
        path = os.path.join(self.root, "assets", "app.js")
        labels = {l: {c["slug"]: c[l]["label"] for c in self.collections} for l in LANGS}
        js = "  var COLLECTION_LABELS = " + json.dumps(labels, ensure_ascii=False) + ";"
        text = open(path, encoding="utf-8").read()
        pattern = re.compile(r"(/\* COLLECTIONS:START \*/)(.*?)(/\* COLLECTIONS:END \*/)", re.S)
        if not pattern.search(text):
            raise SystemExit("Marker COLLECTIONS not found in assets/app.js")
        new = pattern.sub(lambda m: m.group(1) + "\n" + js + "\n  " + m.group(3), text, count=1)
        if new != text:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)

    def bust_asset_cache(self, text: str) -> str:
        """/assets/app.js -> /assets/app.js?v=<content hash> so browsers never run stale JS/CSS."""
        for name in ("app.js", "styles.css"):
            text = re.sub(rf'/assets/{re.escape(name)}(\?v=[0-9a-f]+)?"', f'/assets/{name}?v={self.asset_hash(name)}"', text)
        return text

    def index_html(self) -> str:
        path = os.path.join(self.root, "index.html")
        text = open(path, encoding="utf-8").read()
        text = replace_block(text, "SEO:HEAD", self.head_tags())
        text = replace_block(text, "SEO:JSONLD", f'  <script type="application/ld+json">{self.home_jsonld()}</script>')
        text = replace_block(text, "PRERENDER", "\n".join("        " + self.card_html(t) for t in self.tools))
        text = replace_block(text, "COLLECTIONS", self.collections_block())
        text = replace_block(text, "ECOSYSTEM", self.ecosystem_block())
        text = MONEY_BLOCK.sub("", text)
        money = self.money_block()
        if money:
            text = text.replace("</head>", money + "</head>", 1)
        return self.bust_asset_cache(text)

    # ---------- sitemap ----------
    def sitemap_group(self, paths: list[str], lastmod: str, freq: str, prio: str) -> list[str]:
        """One <url> per language, each listing all hreflang alternates. paths = [en, ru, uk]."""
        site = self.site_url
        alts = "".join(
            f'\n    <xhtml:link rel="alternate" hreflang="{l}" href="{site}{p}"/>' for l, p in zip(LANGS, paths)
        ) + f'\n    <xhtml:link rel="alternate" hreflang="x-default" href="{site}{paths[0]}"/>'
        return [
            f"  <url>\n    <loc>{site}{p}</loc>{alts}\n    <lastmod>{lastmod}</lastmod>\n"
            f"    <changefreq>{freq}</changefreq>\n    <priority>{prio if i == 0 else f'{float(prio) - 0.1:.1f}'}</priority>\n  </url>"
            for i, p in enumerate(paths)
        ]

    def sitemap_xml(self, groups: list[list[str]]) -> str:
        urls = self.sitemap_group(["/", "/ru", "/uk"], self.updated, "daily", "1.0")
        for group in groups:
            urls += self.sitemap_group(group, self.updated, "weekly", "0.9")
        for t in self.tools:
            lastmod = t["added_at"] if t["added_at"] > self.updated else self.updated
            urls += self.sitemap_group([page_path(t["id"], l) for l in LANGS], lastmod, "monthly", "0.7")
        return ('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">\n'
                + "\n".join(urls) + "\n</urlset>\n")

    # ---------- build ----------
    def build(self) -> tuple[int, int]:
        self.updated = self.data.get("updated_at") or date.today().isoformat()
        self.update_app_js()
        self.files["index.html"] = self.index_html()
        n_tools = 0
        for tool in self.tools:
            for lang in LANGS:
                self.files[page_path(tool["id"], lang).strip("/") + "/index.html"] = self.tool_page(tool, lang)
                n_tools += 1
        groups = []
        for slug in [None] + [c["slug"] for c in self.collections]:
            coll = next((c for c in self.collections if c["slug"] == slug), None)
            group = []
            for lang in LANGS:
                rel = coll_path(slug, lang)
                self.files[rel.strip("/") + "/index.html"] = self.hub_page(lang) if coll is None else self.collection_page(coll, lang)
                group.append(rel)
            groups.append(group)
        pages = [(lambda l: stacks_path(None, l), self.stacks_hub_page), (guide_path, self.guide_page)]
        pages += [(lambda l, x=x: stacks_path(x["id"], l), lambda l, x=x: self.stack_page(x, l)) for x in self.stacks]
        for path_for, render in pages:
            group = []
            for lang in LANGS:
                self.files[path_for(lang).strip("/") + "/index.html"] = render(lang)
                group.append(path_for(lang))
            groups.append(group)
        self.files["sitemap.xml"] = self.sitemap_xml(groups)
        self.files["robots.txt"] = f"User-agent: *\nAllow: /\n\nSitemap: {self.site_url}/sitemap.xml\n"
        ads = self.money.ads_txt()
        if ads:
            self.files["ads.txt"] = ads
        elif os.path.isfile(os.path.join(self.root, "ads.txt")):
            os.remove(os.path.join(self.root, "ads.txt"))  # AdSense switched off: no stale ads.txt
        for d in self.GENERATED_DIRS:
            shutil.rmtree(os.path.join(self.root, d), ignore_errors=True)
        for rel, content in self.files.items():
            path = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
        return n_tools, sum(len(g) for g in groups)


def main() -> None:
    site = Site()
    pages, colls = site.build()
    print(f"SEO layer rebuilt for {len(site.tools)} tools, {pages} tool pages, {colls} collection pages ({site.site_url})")


if __name__ == "__main__":
    main()
