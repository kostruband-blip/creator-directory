#!/usr/bin/env python3
"""
Static SEO pages for every tool, in 3 languages:

    /tools/<id>/        English
    /tools/<id>/ru/     Russian
    /tools/<id>/uk/     Ukrainian

Each page: own <title>/description, canonical + hreflang, JSON-LD (SoftwareApplication +
BreadcrumbList), key facts, "Alternatives to <tool>" (KoShorts first) and CTAs.
Called from build_seo.py — the whole ./tools/ directory is regenerated on every build.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "tools"
LANGS = ("en", "ru", "uk")
HOME = {"en": "/", "ru": "/ru", "uk": "/uk"}
OG_LOCALE = {"en": "en_US", "ru": "ru_RU", "uk": "uk_UA"}
BOT = "https://t.me/remtex_shorts_ai_bot"
YOUTUBE_CASE = "https://www.youtube.com/@rem-tex"
FLAGSHIP_ID = "koshorts-ai-studio"
MAX_ALTERNATIVES = 6
# Our own projects: links to them are dofollow (no rel=nofollow) and they appear in the footer block.
OWN_HOSTS = ("koshorts.vercel.app", "creator-studio-ai-psi.vercel.app", "creator-directory-chi.vercel.app")
ECOSYSTEM = [
    ("KoShorts AI Studio", "https://koshorts.vercel.app/"),
    ("ContentFactory AI", "/tools/contentfactory-ai/"),  # internal page: localized per language
    ("NicheRadar AI", "https://creator-studio-ai-psi.vercel.app/"),
    ("Thumbnail & Title Lab", "https://creator-studio-ai-psi.vercel.app/thumbnails"),
    ("Content Repurposer", "https://creator-studio-ai-psi.vercel.app/repurpose"),
    ("@remtex_shorts_ai_bot", BOT),
]

T = {
    "en": {
        "title": "{name} — Pricing, Features and Alternatives | CreatorDirectory",
        "home": "Home", "catalog": "Catalog", "submit": "Submit Tool", "skip": "Skip to content",
        "cat": {"shorts": "Shorts & Clips", "captions": "Captions", "dubbing": "AI Dubbing & Voice",
                "thumbnails": "Thumbnails", "analytics": "Analytics", "telegram": "Telegram Tools"},
        "price": {"free": "Free", "freemium": "Freemium", "paid": "Paid"},
        "facts": "Key facts", "f_cat": "Category", "f_model": "Pricing model", "f_price": "Price",
        "f_tg": "Telegram bot", "f_added": "Added to catalog", "yes": "Yes", "no": "No",
        "tags": "Tags", "visit": "Visit website", "open_tg": "Open in Telegram", "order_tg": "Order in Telegram", "featured": "Featured",
        "alts": "Alternatives to {name}",
        "alts_intro": "Other {cat} tools for YouTube, TikTok, Reels and Telegram creators.",
        "alts_pick": "Our pick for turning long YouTube videos into Shorts is KoShorts AI Studio.",
        "details": "Details", "all_tools": "Browse all {cat}",
        "cta_title": "Turn long videos into Shorts in under 6 minutes",
        "cta_text": "KoShorts AI Studio works right inside Telegram: send a YouTube link up to 60 minutes and get 9:16 Shorts with word-by-word captions. 10 videos free, no card required.",
        "cta_btn": "Try KoShorts free",
        "submit_title": "Own an AI tool or Telegram bot?",
        "submit_text": "List it in CreatorDirectory for free, get published in 24 hours or take a Top-3 Featured spot.",
        "submit_btn": "Submit your tool",
        "case": "Live Case Study: 100% automated Shorts workflow",
        "rights": "All rights reserved.", "powered": "Powered by",
        "eco": "Our tools for creators:", "collections": "Collections",
        "badge_title": "Add the \u201cFeatured on CreatorDirectory\u201d badge to your site",
        "claim_title": "Are you the maker of {name}?",
        "claim_text": "Claim this listing in our Telegram bot: fix the description or pricing, get the badge code, or move up with Fast-Track and Top-3.",
        "claim_btn": "Claim this listing",
        "badge_text": "Paste this code on your website to show that {name} is featured on CreatorDirectory.",
    },
    "ru": {
        "title": "{name} — цены, возможности и альтернативы | CreatorDirectory",
        "home": "Главная", "catalog": "Каталог", "submit": "Добавить сервис", "skip": "Перейти к содержимому",
        "cat": {"shorts": "Shorts и клипы", "captions": "Субтитры", "dubbing": "ИИ-дубляж и голос",
                "thumbnails": "Превью", "analytics": "Аналитика", "telegram": "Инструменты Telegram"},
        "price": {"free": "Бесплатно", "freemium": "Условно-бесплатно", "paid": "Платно"},
        "facts": "Коротко о сервисе", "f_cat": "Категория", "f_model": "Модель оплаты", "f_price": "Цена",
        "f_tg": "Telegram-бот", "f_added": "Добавлен в каталог", "yes": "Есть", "no": "Нет",
        "tags": "Теги", "visit": "Перейти на сайт", "open_tg": "Открыть в Telegram", "order_tg": "Заказать в Telegram", "featured": "Закреплено",
        "alts": "Альтернативы {name}",
        "alts_intro": "Другие сервисы в категории «{cat}» для авторов YouTube, TikTok, Reels и Telegram.",
        "alts_pick": "Наш выбор для нарезки длинных YouTube-видео в Shorts — KoShorts AI Studio.",
        "details": "Подробнее", "all_tools": "Все сервисы: {cat}",
        "cta_title": "Превратите длинное видео в Shorts меньше чем за 6 минут",
        "cta_text": "KoShorts AI Studio работает прямо в Telegram: отправьте ссылку на YouTube-видео до 60 минут и получите Shorts 9:16 с пословными субтитрами. 10 видео бесплатно, без карты.",
        "cta_btn": "Попробовать KoShorts бесплатно",
        "submit_title": "У вас есть ИИ-сервис или Telegram-бот?",
        "submit_text": "Разместите его в CreatorDirectory бесплатно, опубликуйте за 24 часа или займите место в ТОП-3.",
        "submit_btn": "Добавить сервис",
        "case": "Живой кейс: Shorts на 100% на автомате",
        "rights": "Все права защищены.", "powered": "Работает на",
        "eco": "Наши инструменты для авторов:", "collections": "Подборки",
        "badge_title": "Бейдж «Featured on CreatorDirectory» для вашего сайта",
        "claim_title": "Вы автор сервиса {name}?",
        "claim_text": "Подтвердите карточку в нашем Telegram-боте: исправьте описание или цену, получите код бейджа или поднимитесь выше с Fast-Track и ТОП-3.",
        "claim_btn": "Это мой сервис",
        "badge_text": "Вставьте этот код на свой сайт, чтобы показать, что {name} есть в CreatorDirectory.",
    },
    "uk": {
        "title": "{name} — ціни, можливості та альтернативи | CreatorDirectory",
        "home": "Головна", "catalog": "Каталог", "submit": "Додати сервіс", "skip": "Перейти до вмісту",
        "cat": {"shorts": "Shorts і кліпи", "captions": "Субтитри", "dubbing": "ШІ-дубляж і голос",
                "thumbnails": "Прев'ю", "analytics": "Аналітика", "telegram": "Інструменти Telegram"},
        "price": {"free": "Безкоштовно", "freemium": "Умовно безкоштовно", "paid": "Платно"},
        "facts": "Коротко про сервіс", "f_cat": "Категорія", "f_model": "Модель оплати", "f_price": "Ціна",
        "f_tg": "Telegram-бот", "f_added": "Додано до каталогу", "yes": "Є", "no": "Немає",
        "tags": "Теги", "visit": "Перейти на сайт", "open_tg": "Відкрити в Telegram", "order_tg": "Замовити в Telegram", "featured": "Закріплено",
        "alts": "Альтернативи {name}",
        "alts_intro": "Інші сервіси в категорії «{cat}» для авторів YouTube, TikTok, Reels і Telegram.",
        "alts_pick": "Наш вибір для нарізки довгих YouTube-відео в Shorts — KoShorts AI Studio.",
        "details": "Детальніше", "all_tools": "Усі сервіси: {cat}",
        "cta_title": "Перетворіть довге відео на Shorts менш ніж за 6 хвилин",
        "cta_text": "KoShorts AI Studio працює просто в Telegram: надішліть посилання на YouTube-відео до 60 хвилин і отримайте Shorts 9:16 з пословними субтитрами. 10 відео безкоштовно, без картки.",
        "cta_btn": "Спробувати KoShorts безкоштовно",
        "submit_title": "Маєте ШІ-сервіс або Telegram-бота?",
        "submit_text": "Розмістіть його в CreatorDirectory безкоштовно, опублікуйте за 24 години або займіть місце в ТОП-3.",
        "submit_btn": "Додати сервіс",
        "case": "Живий кейс: Shorts на 100% на автоматі",
        "rights": "Усі права захищені.", "powered": "Працює на",
        "eco": "Наші інструменти для авторів:", "collections": "Добірки",
        "badge_title": "Бейдж «Featured on CreatorDirectory» для вашого сайту",
        "claim_title": "Ви автор сервісу {name}?",
        "claim_text": "Підтвердьте картку в нашому Telegram-боті: виправте опис чи ціну, отримайте код бейджа або підніміться вище з Fast-Track і ТОП-3.",
        "claim_btn": "Це мій сервіс",
        "badge_text": "Вставте цей код на свій сайт, щоб показати, що {name} є в CreatorDirectory.",
    },
}


def e(s) -> str:
    return html.escape(str(s), quote=True)


def initials(name: str) -> str:
    parts = re.sub(r"[^A-Za-z0-9 ]", " ", name).split()
    return ((parts[0][0] if parts else "?") + (parts[1][0] if len(parts) > 1 else "")).upper()


def page_path(tool_id: str, lang: str) -> str:
    return f"/tools/{tool_id}/" + ("" if lang == "en" else f"{lang}/")


def is_own(url: str) -> bool:
    return any(h in url for h in OWN_HOSTS)


def rel_for(url: str) -> str:
    return "noopener" if is_own(url) else "noopener nofollow"


def category_link(cat: str, lang: str) -> str:
    """Category landing page (/best/<slug>/) — a real indexable URL instead of ?cat=."""
    import build_collections
    return build_collections.coll_path(build_collections.CAT_TO_SLUG[cat], lang)


def cats_of(tool: dict) -> list[str]:
    """Main category first, then optional extra_categories (the card shows up under all of them)."""
    return [tool["category"]] + [c for c in tool.get("extra_categories") or [] if c != tool["category"]]


def logo_of(tool: dict) -> str:
    return tool.get("logo") or initials(tool["name"])


def case_html(tool: dict, lang: str) -> str:
    """Case plaque: a link when case_study is set, otherwise a plain callout (case_<lang> text only)."""
    icon = '<span class="i i-play" aria-hidden="true"></span>'
    if tool.get("case_study"):
        return (f'<a class="case-link" href="{e(tool["case_study"])}" target="_blank" rel="noopener">'
                f'{icon} {e(case_label(tool, lang))}</a>')
    if tool.get(f"case_{lang}"):
        return f'<p class="case-link case-link--static">{icon} {e(tool[f"case_{lang}"])}</p>'
    return ""


def case_label(tool: dict, lang: str) -> str:
    return tool.get(f"case_{lang}") or T[lang]["case"]


def tg_label(tool: dict, lang: str) -> str:
    return T[lang]["order_tg" if tool.get("tg_cta") == "order" else "open_tg"]


DETAILS_PATH = ROOT / "tool_details.json"
_details_cache: dict | None = None


def load_details() -> dict:
    """Extra sections for the tool page (how it works, numbers, plans) — see tool_details.json."""
    global _details_cache
    if _details_cache is None:
        _details_cache = json.loads(DETAILS_PATH.read_text(encoding="utf-8")) if DETAILS_PATH.exists() else {}
    return _details_cache


def details_html(tool: dict, lang: str) -> str:
    info = load_details().get(tool["id"])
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


def cross_promo(tool: dict, lang: str) -> str:
    """Promo blocks of our other products (tool_details.json -> promote_on) for internal linking."""
    out = []
    for pid, info in load_details().items():
        if pid == tool["id"] or tool["id"] not in info.get("promote_on", []) or lang not in info:
            continue
        x = info[lang]
        tg = info.get("cta_url")
        tg_btn = (f'<a class="btn btn--tg" href="{e(tg)}" target="_blank" rel="noopener">{e(T[lang]["order_tg"])}</a>'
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


def submit_promo(lang: str) -> str:
    d = T[lang]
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


def eco_link(name: str, url: str, lang: str) -> str:
    if url.startswith("/tools/"):
        return f'<a href="{page_path(url.strip("/").split("/")[1], lang)}">{e(name)}</a>'
    return f'<a href="{e(url)}" target="_blank" rel="noopener">{e(name)}</a>'


def ecosystem_html(lang: str) -> str:
    links = " · ".join(eco_link(n, u, lang) for n, u in ECOSYSTEM)
    return f'<p class="footer__eco"><span>{e(T[lang]["eco"])}</span> {links}</p>'


def badge_snippet(tool: dict, site: str) -> str:
    return (f'<a href="{site}{page_path(tool["id"], "en")}" target="_blank" rel="noopener">'
            f'<img src="{site}/assets/badge-featured.svg" alt="Featured on CreatorDirectory" width="220" height="54" /></a>')


def page_shell(*, lang: str, site: str, css_v: str, title: str, desc: str, path_for, jsonld: str, body: str,
               main_class: str = "tool-page") -> str:
    """Common <head>, header and footer for every generated page."""
    d = T[lang]
    url_self = site + path_for(lang)
    home = HOME[lang]
    alternates = "\n".join(
        f'  <link rel="alternate" hreflang="{l}" href="{site}{path_for(l)}" />' for l in LANGS
    ) + f'\n  <link rel="alternate" hreflang="x-default" href="{site}{path_for("en")}" />'
    og_alt = "\n".join(f'  <meta property="og:locale:alternate" content="{OG_LOCALE[l]}" />' for l in LANGS if l != lang)
    current = ' aria-current="page"'
    lang_switch = "".join(
        f'<a class="lang__btn" href="{path_for(l)}" hreflang="{l}" lang="{l}"'
        f'{current if l == lang else ""}>{"UA" if l == "uk" else l.upper()}</a>'
        for l in LANGS
    )
    best = "/best/" + ("" if lang == "en" else lang + "/")
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{e(title)}</title>
  <meta name="description" content="{e(desc)}" />
  <meta name="robots" content="index, follow, max-image-preview:large" />
  <meta name="theme-color" content="#0b0d12" />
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
  <link rel="stylesheet" href="/assets/styles.css?v={css_v}" />
  <script type="application/ld+json">{jsonld}</script>
  <script>try{{localStorage.setItem("cd_lang","{lang}")}}catch(e){{}}</script>
<!-- Yandex.Metrika counter -->
<script type="text/javascript">
   (function(m,e,t,r,i,k,a){{m[i]=m[i]||function(){{(m[i].a=m[i].a||[]).push(arguments)}};
   m[i].l=1*new Date();k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)}})
   (window, document, "script", "https://mc.yandex.ru/metrika/tag.js", "ym");
   ym(114825386, "init", {{ clickmap:true, trackLinks:true, accurateTrackBounce:true, webvisor:true }});
</script>
<noscript><div><img src="https://mc.yandex.ru/watch/114825386" style="position:absolute; left:-9999px;" alt="" /></div></noscript>
<!-- /Yandex.Metrika counter -->
</head>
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
        <a href="{home}#submit">{e(d["submit"])}</a>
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
      <p class="footer__case"><a href="{YOUTUBE_CASE}" target="_blank" rel="noopener" class="footer__yt"><span class="i i-play" aria-hidden="true"></span> {e(d["case"])}</a></p>
      <p>{e(d["powered"])} <a href="https://koshorts.vercel.app" target="_blank" rel="noopener">KoShorts AI Studio</a></p>
      {ecosystem_html(lang)}
    </div>
  </footer>
</body>
</html>
"""


def asset_version(name: str) -> str:
    return hashlib.sha256((ROOT / "assets" / name).read_bytes()).hexdigest()[:10]


def meta_description(text: str, limit: int = 158) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"


def first_sentence(text: str) -> str:
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return m.group(1) if m else text


def alternatives(tool: dict, tools: list[dict]) -> list[dict]:
    """KoShorts first (unless it is this page), then other pinned tools, then same-category tools (featured first)."""
    flagship = next((t for t in tools if t["id"] == FLAGSHIP_ID), None)
    # Other pinned tools (e.g. NicheRadar AI) are promoted on every page, right after KoShorts
    pinned = [t for t in tools if t.get("pinned") and t["id"] not in (tool["id"], FLAGSHIP_ID)]
    skip = {tool["id"], FLAGSHIP_ID} | {t["id"] for t in pinned}
    mine = set(cats_of(tool))
    same = [t for t in tools if mine & set(cats_of(t)) and t["id"] not in skip]
    same.sort(key=lambda t: (not t.get("featured", False), tools.index(t)))
    result = ([flagship] if flagship and tool["id"] != FLAGSHIP_ID else []) + pinned + same
    return result[:MAX_ALTERNATIVES]


def jsonld(tool: dict, lang: str, site: str) -> str:
    d = T[lang]
    offer = {"@type": "Offer", "priceCurrency": "USD", "description": tool[f"pricing_{lang}"]}
    if tool["pricing_type"] in ("free", "freemium"):
        offer["price"] = "0"
    data = [
        {
            "@context": "https://schema.org",
            "@type": "SoftwareApplication",
            "name": tool["name"],
            "url": tool["url"],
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
                 "item": site + category_link(tool["category"], lang)},
                {"@type": "ListItem", "position": 3, "name": tool["name"], "item": site + page_path(tool["id"], lang)},
            ],
        },
    ]
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def render(tool: dict, tools: list[dict], lang: str, site: str, css_v: str) -> str:
    d = T[lang]
    name, cat = tool["name"], tool["category"]
    rel = rel_for(tool["url"])
    home = HOME[lang]
    cat_url = category_link(cat, lang)
    title = d["title"].format(name=name)
    desc = meta_description(f"{name}: {tool[f'desc_{lang}']}")

    pills = []
    if tool.get("featured"):
        pills.append(f'<span class="pill pill--featured"><span class="i i-star" aria-hidden="true"></span> {e(d["featured"])}</span>')
    if tool.get(f"badge_{lang}"):
        pills.append(f'<span class="pill pill--badge">{e(tool[f"badge_{lang}"])}</span>')
    for c in cats_of(tool):
        pills.append(f'<a class="pill pill--link" href="{category_link(c, lang)}">{e(d["cat"][c])}</a>')
    pills.append(f'<span class="pill pill--{tool["pricing_type"]}">{e(d["price"][tool["pricing_type"]])}</span>')

    actions = []
    if tool.get("tg"):
        actions.append(f'<a class="btn btn--tg" href="{e(tool["tg"])}" target="_blank" rel="noopener">{e(tg_label(tool, lang))}</a>')
    if tool["url"] != tool.get("tg"):
        cls = "btn--gold" if tool.get("featured") else "btn--primary"
        actions.append(f'<a class="btn {cls}" href="{e(tool["url"])}" target="_blank" rel="{rel}">{e(d["visit"])} <span class="i i-arrow" aria-hidden="true"></span></a>')
    case = case_html(tool, lang)

    facts = [
        (d["f_cat"], ", ".join(f'<a href="{category_link(c, lang)}">{e(d["cat"][c])}</a>' for c in cats_of(tool))),
        (d["f_model"], e(d["price"][tool["pricing_type"]])),
        (d["f_price"], e(tool[f"pricing_{lang}"])),
        (d["f_tg"], f'<a href="{e(tool["tg"])}" target="_blank" rel="noopener">{e(tool["tg"].replace("https://", ""))}</a>'
         if tool.get("tg") else e(d["no"])),
        (d["f_added"], e(tool["added_at"])),
    ]
    facts_html = "".join(f"<div><dt>{e(k)}</dt><dd>{v}</dd></div>" for k, v in facts)
    tags_html = "".join(f'<span class="tag">#{e(t)}</span>' for t in tool["tags"])

    featured_pill = '<span class="pill pill--featured"><span class="i i-star" aria-hidden="true"></span> ' + e(d["featured"]) + "</span>"
    alt_cards = []
    for a in alternatives(tool, tools):
        flagship = a["id"] == FLAGSHIP_ID or bool(a.get("pinned"))
        alt_cards.append(
            f'<article class="card{" card--featured" if flagship else ""}">'
            f'<div class="card__top"><div class="card__logo" aria-hidden="true">{e(logo_of(a))}</div>'
            f'<div class="card__head"><h3 class="card__title"><a href="{page_path(a["id"], lang)}">{e(a["name"])}</a></h3>'
            f'<div class="card__meta">{featured_pill if flagship else ""}'
            f'<span class="pill pill--{a["pricing_type"]}">{e(d["price"][a["pricing_type"]])}</span></div></div></div>'
            f'<p class="card__desc">{e(first_sentence(a[f"desc_{lang}"]))}</p>'
            f'<div class="card__actions"><a class="btn {"btn--gold" if flagship else "btn--ghost"}" href="{page_path(a["id"], lang)}">{e(d["details"])}</a></div>'
            f"</article>"
        )
    intro = d["alts_intro"].format(cat=d["cat"][cat])
    if tool["id"] != FLAGSHIP_ID:
        intro += " " + d["alts_pick"]

    start = "cd_" + re.sub(r"[^A-Za-z0-9_-]", "", tool["id"])[:60]
    claim = "" if is_own(tool["url"]) else f"""
    <section class="promo promo--claim" aria-labelledby="claimTitle">
      <div>
        <h2 id="claimTitle">{e(d["claim_title"].format(name=name))}</h2>
        <p>{e(d["claim_text"])}</p>
      </div>
      <div class="promo__actions">
        <a class="btn btn--tg" href="{BOT}?start=claim_{re.sub(r"[^A-Za-z0-9_-]", "", tool["id"])[:57]}" target="_blank" rel="noopener">{e(d["claim_btn"])}</a>
      </div>
      <details class="badge-embed">
        <summary>{e(d["badge_title"])}</summary>
        <p>{e(d["badge_text"].format(name=name))}</p>
        <img src="/assets/badge-featured.svg" alt="Featured on CreatorDirectory" width="220" height="54" loading="lazy" />
        <textarea readonly rows="3" aria-label="{e(d["badge_title"])}" onfocus="this.select()">{e(badge_snippet(tool, site))}</textarea>
      </details>
    </section>"""
    cta = "" if tool["id"] == FLAGSHIP_ID else f"""
    <section class="promo" aria-labelledby="promoTitle">
      <div>
        <h2 id="promoTitle">{e(d["cta_title"])}</h2>
        <p>{e(d["cta_text"])}</p>
      </div>
      <div class="promo__actions">
        <a class="btn btn--gold" href="{BOT}?start={start}" target="_blank" rel="noopener">{e(d["cta_btn"])}</a>
        <a class="case-link" href="{YOUTUBE_CASE}" target="_blank" rel="noopener"><span class="i i-play" aria-hidden="true"></span> {e(d["case"])}</a>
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
{details_html(tool, lang)}

    <section class="facts" aria-labelledby="factsTitle">
      <h2 id="factsTitle" class="tool-h2">{e(d["facts"])}</h2>
      <dl class="facts__list">{facts_html}</dl>
      <h3 class="facts__tags-title">{e(d["tags"])}</h3>
      <div class="tags">{tags_html}</div>
    </section>
{cross_promo(tool, lang)}
{cta}
    <section class="alts" aria-labelledby="altsTitle">
      <h2 id="altsTitle" class="tool-h2">{e(d["alts"].format(name=name))}</h2>
      <p class="alts__intro">{e(intro)}</p>
      <div class="grid">{"".join(alt_cards)}</div>
      <p class="alts__more"><a href="{cat_url}">{e(d["all_tools"].format(cat=d["cat"][cat]))} <span class="i i-arrow" aria-hidden="true"></span></a></p>
    </section>

{claim}
{submit_promo(lang)}"""
    return page_shell(lang=lang, site=site, css_v=css_v, title=title, desc=desc,
                      path_for=lambda l: page_path(tool["id"], l), jsonld=jsonld(tool, lang, site), body=body)


def build(tools: list[dict], site: str) -> list[str]:
    """Regenerate ./tools/. Returns the list of page paths (for the sitemap)."""
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    css_v = asset_version("styles.css")
    paths = []
    for tool in tools:
        for lang in LANGS:
            rel = page_path(tool["id"], lang)
            target = ROOT / rel.strip("/") / "index.html"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(render(tool, tools, lang, site, css_v), encoding="utf-8")
            paths.append(rel)
    return paths
