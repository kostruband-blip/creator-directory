#!/usr/bin/env python3
"""TaleNook static site generator (stdlib only).

Reads tales.json + collections.json + i18n.json + site.json and writes:
  index.html, ru/index.html, uk/index.html         - home page (prerendered catalog)
  best/<id>/index.html   (+ ru/, uk/ prefixes)      - collection pages ("Fairy tales in Ukrainian", ...)
  t/<id>/index.html      (+ ru/, uk/ prefixes)      - one page per resource
  assets/data-<lang>.js                             - data for the interactive catalog
  sitemap.xml, robots.txt
Run:  python build_site.py        (SITE_URL env overrides site.json)
"""
import hashlib
import html
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from validate_tales import AGES, matches, validate  # noqa: E402

LANGS = ["en", "ru", "uk"]
OG_LOCALE = {"en": "en_US", "ru": "ru_RU", "uk": "uk_UA"}
PLAN_RANK = {"top": 0, "fast": 1, "free": 2}
TYPE_ORDER = ["app", "audio", "podcast", "website", "youtube", "telegram"]
LANG_ORDER = ["uk", "en", "ru", "multi"]
TYPE_ICON = {"app": "app", "audio": "headphones", "website": "globe", "youtube": "youtube", "telegram": "telegram", "podcast": "mic"}

ICONS = {
    "app": '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
    "headphones": '<path d="M4 15v-3a8 8 0 0 1 16 0v3"/><rect x="3" y="14" width="4.5" height="6.5" rx="1.5"/><rect x="16.5" y="14" width="4.5" height="6.5" rx="1.5"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.8 3 2.8 15 0 18M12 3c-2.8 3-2.8 15 0 18"/>',
    "youtube": '<rect x="2.5" y="5.5" width="19" height="13" rx="4"/><path d="m10 9 5 3-5 3z"/>',
    "telegram": '<path d="M21 4 3 11l6 2.5L18 7l-7 7.5V20l3.5-3.5L18 19z"/>',
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>',
    "heart": '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>',
    "moon": '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
    "star": '<path d="m12 3 2.7 5.6 6.1.8-4.5 4.2 1.1 6.1L12 16.8l-5.4 2.9 1.1-6.1-4.5-4.2 6.1-.8z"/>',
    "shield": '<path d="M12 3 5 6v5c0 4.5 3 8.3 7 10 4-1.7 7-5.5 7-10V6z"/><path d="m9 12 2.2 2.2L15.5 10"/>',
    "download": '<path d="M12 4v11M7 10.5l5 5 5-5M5 20h14"/>',
    "book": '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z"/><path d="M4 20.5A2.5 2.5 0 0 0 6.5 23H20v-5"/>',
    "smile": '<circle cx="12" cy="12" r="9"/><path d="M8.5 14.5a4.5 4.5 0 0 0 7 0M9 9.5h.01M15 9.5h.01"/>',
    "arrow": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "check": '<path d="M5 12.5 10 17 19 7"/>',
}


def icon(name, cls="ico"):
    return ('<svg class="%s" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" '
            'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">%s</svg>') % (cls, ICONS[name])


def esc(s):
    return html.escape(str(s), quote=True)


def load(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return json.load(f)


def prefix(lang):
    return "" if lang == "en" else "/" + lang


def home_path(lang):
    return prefix(lang) + "/"


def coll_path(cid, lang):
    return prefix(lang) + "/best/" + cid + "/"


def tale_path(tid, lang):
    return prefix(lang) + "/t/" + tid + "/"


def display_name(t, lang):
    return t["name_en"] if lang == "en" else t["name"]


def age_range(t, T):
    """['3-5','5-7'] -> '3-7 years' (suffix taken from the last bucket label so plurals stay correct)."""
    idx = sorted(AGES.index(a) for a in t["ages"])
    first, last = AGES[idx[0]], AGES[idx[-1]]
    suffix = T["ages"][last].split(" ", 1)[1]
    return "%s-%s %s" % (first.split("-")[0], last.split("-")[1], suffix)


def lang_list(t, T):
    return ", ".join(T["langs"][l] for l in sorted(t["langs"], key=LANG_ORDER.index))


def sort_tales(tales, lang):
    return sorted(tales, key=lambda t: (t.get("plan") != "top", not t.get("featured"), lang not in t["langs"], PLAN_RANK.get(t.get("plan", "free"), 2),
                                        TYPE_ORDER.index(t["type"]), t["name_en"].lower()))


def asset_version(path):
    with open(os.path.join(ROOT, path), "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()[:10]


class Site:
    def __init__(self):
        data = load("tales.json")
        self.all = data["tales"]
        self.updated = data.get("updated", "")
        self.colls = load("collections.json")["collections"]
        self.i18n = load("i18n.json")
        self.cfg = load("site.json")
        self.site_url = os.environ.get("SITE_URL", self.cfg["site_url"]).rstrip("/")
        self.sorted = {l: sort_tales(self.all, l) for l in LANGS}
        self.files = {}

    def coll_tales(self, c, lang):
        return [t for t in self.sorted[lang] if matches(t, c["rule"])]

    # ---------- shared pieces ----------
    def head(self, lang, title, desc, path, alt_paths, jsonld=None):
        T = self.i18n[lang]
        canon = self.site_url + path
        alts = "".join('<link rel="alternate" hreflang="%s" href="%s%s">' % (l, self.site_url, alt_paths[l]) for l in LANGS)
        alts += '<link rel="alternate" hreflang="x-default" href="%s%s">' % (self.site_url, alt_paths["en"])
        ld = ""
        if jsonld:
            ld = '<script type="application/ld+json">%s</script>' % json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/")
        metrika = ""
        if self.cfg.get("metrika_id"):
            mid = esc(self.cfg["metrika_id"])
            metrika = ('<script>(function(m,e,t,r,i,k,a){m[i]=m[i]||function(){(m[i].a=m[i].a||[]).push(arguments)};'
                       'm[i].l=1*new Date();for(var j=0;j<document.scripts.length;j++){if(document.scripts[j].src===r){return;}}'
                       'k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)})'
                       '(window,document,"script","https://mc.yandex.ru/metrika/tag.js?id=%s","ym");'
                       'ym(%s,"init",{ssr:true,webvisor:true,clickmap:true,ecommerce:"dataLayer",referrer:document.referrer,'
                       'url:location.href,accurateTrackBounce:true,trackLinks:true});</script>') % (mid, mid)
        return (
            '<!doctype html>\n<html lang="%s">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            '<title>%s</title>\n<meta name="description" content="%s">\n'
            '<link rel="canonical" href="%s">\n%s\n'
            '<meta property="og:type" content="website"><meta property="og:site_name" content="%s">'
            '<meta property="og:title" content="%s"><meta property="og:description" content="%s">'
            '<meta property="og:url" content="%s"><meta property="og:locale" content="%s">'
            '<meta name="twitter:card" content="summary">\n'
            '<meta name="theme-color" content="#f7f6fd">\n'
            '<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">\n'
            '<link rel="stylesheet" href="/assets/styles.css?v=%s">\n%s%s\n</head>\n'
        ) % (lang, esc(title), esc(desc), canon, alts, esc(T["brand"]), esc(title), esc(desc), canon, OG_LOCALE[lang],
             asset_version("assets/styles.css"), ld, metrika)

    def header(self, lang, alt_paths):
        T = self.i18n[lang]
        h = home_path(lang)
        langs = "".join('<a class="lang__btn" href="%s" hreflang="%s" lang="%s"%s>%s</a>' % (
            alt_paths[l], l, l, ' aria-current="true"' if l == lang else "", {"en": "EN", "ru": "RU", "uk": "UA"}[l]) for l in LANGS)
        return (
            '<a class="skip-link" href="%s#tales">%s</a>\n'
            '<header class="header"><div class="container header__inner">'
            '<a class="logo" href="%s">%s<span>Tale<b>Nook</b></span></a>'
            '<nav class="nav" aria-label="Main"><a href="%s#best">%s</a><a href="%s#tales">%s</a>'
            '<a class="nav__cta" href="%s#add">%s</a></nav>'
            '<div class="lang" role="group" aria-label="Language">%s</div>'
            '</div></header>\n'
        ) % (h, esc(T["skip"]), h, icon("moon", "logo__mark"), h, esc(T["navBest"]), h, esc(T["navTales"]),
             h, esc(T["navAdd"]), langs)

    def footer(self, lang):
        T = self.i18n[lang]
        links = " ".join('<a href="%s">%s</a>' % (coll_path(c["id"], lang), esc(c["name_" + lang])) for c in self.colls)
        return ('<footer class="footer"><div class="container">'
                '<nav class="footer__colls" aria-label="%s">%s</nav>'
                '<p>%s</p><p class="footer__meta">%s: %s &middot; &copy; 2026 TaleNook</p>'
                '</div></footer>\n') % (esc(T["navBest"]), links, esc(T["footer"]), esc(T["updated"]), esc(self.updated))

    def flags(self, t, T):
        out = ""
        if t["ads"] is False:
            out += '<span class="flag">%s%s</span>' % (icon("check", "ico ico--sm"), esc(T["adsNo"]))
        elif t["ads"] is True:
            out += '<span class="flag flag--warn">%s</span>' % esc(T["adsYes"])
        if t["offline"]:
            out += '<span class="flag">%s%s</span>' % (icon("download", "ico ico--sm"), esc(T["offline"]))
        return '<span class="flags">%s</span>' % out if out else ""

    def card(self, t, lang, heading="h3"):
        T = self.i18n[lang]
        cls = "card"
        badge = ""
        if t.get("plan") == "top" or t.get("featured"):
            cls += " card--top"
            badge = '<span class="badge badge--top">%s</span>' % esc(T["top"] if t.get("plan") == "top" else T["featured"])
        elif t.get("plan") == "fast":
            badge = '<span class="badge badge--ok">%s%s</span>' % (icon("check", "ico ico--sm"), esc(T["verified"]))
        return (
            '<article class="%s" data-type="%s">'
            '<div class="card__top"><span class="chip">%s%s</span>%s</div>'
            '<%s class="card__name"><a href="%s">%s</a></%s>'
            '<p class="card__meta"><span>%s%s</span><span>%s%s</span></p>'
            '<p class="card__desc">%s</p>'
            '<div class="card__foot"><span class="price">%s</span>%s</div>'
            '<div class="card__actions"><a class="btn btn--primary" href="%s" target="_blank" rel="noopener nofollow">%s</a>'
            '<a class="btn btn--ghost" href="%s">%s</a></div>'
            '</article>'
        ) % (cls, t["type"], icon(TYPE_ICON[t["type"]], "ico ico--sm"), esc(T["types"][t["type"]]), badge,
             heading, tale_path(t["id"], lang), esc(display_name(t, lang)), heading,
             icon("smile", "ico ico--sm"), esc(age_range(t, T)), icon("globe", "ico ico--sm"), esc(lang_list(t, T)),
             esc(t["desc_" + lang]), esc(t["price_" + lang]), self.flags(t, T),
             esc(t["url"]), esc(T["visit"]), tale_path(t["id"], lang), esc(T["details"]))

    def coll_tile(self, c, lang, mini=False):
        T = self.i18n[lang]
        if mini:
            return '<a class="coll coll--mini" href="%s"><span class="coll__ico">%s</span><span class="coll__name">%s</span></a>' % (
                coll_path(c["id"], lang), icon(c["icon"]), esc(c["name_" + lang]))
        return ('<a class="coll" href="%s"><span class="coll__ico">%s</span><h3 class="coll__name">%s</h3>'
                '<p class="coll__text">%s</p><span class="coll__more">%s %s</span><span class="coll__count">%d</span></a>') % (
            coll_path(c["id"], lang), icon(c["icon"]), esc(c["name_" + lang]), esc(c["intro_" + lang]),
            esc(T["explore"]), icon("arrow", "ico ico--sm"), len(self.coll_tales(c, lang)))

    def apply_dialog(self, lang):
        T = self.i18n[lang]
        type_opts = "".join('<option value="%s">%s</option>' % (k, esc(T["types"][k])) for k in TYPE_ORDER)
        plan_opts = "".join('<option value="%s">%s — %s</option>' % (p["id"], esc(p["name"]), esc(p["price"])) for p in T["plans"])

        def fld(fid, label, ph, typ="text", req=True):
            return ('<label class="field"><span class="field__label">%s</span>'
                    '<input id="%s" name="%s" type="%s" placeholder="%s"%s></label>') % (
                esc(label), fid, fid, typ, esc(ph), " required" if req else "")
        return (
            '<dialog id="applyDlg" class="dlg" aria-labelledby="applyTitle"><form id="applyForm" class="dlg__body" novalidate>'
            '<h2 id="applyTitle" class="dlg__title">%s</h2>'
            '<label class="field"><span class="field__label">%s</span><select id="fPlan" name="fPlan">%s</select></label>'
            '%s'
            '<label class="field"><span class="field__label">%s</span><select id="fType" name="fType">%s</select></label>'
            '<div class="field-row">%s%s</div>'
            '%s'
            '<label class="field"><span class="field__label">%s</span><textarea id="fDesc" name="fDesc" rows="3" maxlength="460" placeholder="%s" required></textarea></label>'
            '%s'
            '<input type="hidden" id="fClaim" name="fClaim" value="">'
            '<p class="dlg__hint" id="fHint"></p><p class="dlg__err" id="fErr" role="alert"></p>'
            '<div class="dlg__actions"><button type="button" class="btn btn--ghost" id="fCancel">%s</button>'
            '<button type="button" class="btn btn--ghost" id="fCopy">%s</button>'
            '<button type="submit" class="btn btn--primary" id="fSend">%s</button></div>'
            '</form></dialog>\n'
        ) % (esc(T["formTitle"]), esc(T["fPlan"]), plan_opts,
             fld("fName", T["fName"], T["phName"]),
             esc(T["fType"]), type_opts,
             fld("fLang", T["fLang"], T["phLang"], req=False), fld("fAge", T["fAge"], T["phAge"], req=False),
             fld("fUrl", T["fUrl"], T["phUrl"], "url"),
             esc(T["fDesc"]), esc(T["phDesc"]),
             fld("fEmail", T["fEmail"], T["phEmail"], "email"),
             esc(T["fCancel"]), esc(T["fCopy"]), esc(T["fSend"]))

    # ---------- pages ----------
    def home(self, lang):
        T = self.i18n[lang]
        alt = {l: home_path(l) for l in LANGS}
        tales = self.sorted[lang]
        n = len(tales)
        colls = "".join(self.coll_tile(c, lang) for c in self.colls)
        chips = '<button type="button" class="fchip" data-type="all" aria-pressed="true">%s <span>%d</span></button>' % (esc(T["allTypes"]), n)
        chips += "".join('<button type="button" class="fchip" data-type="%s" aria-pressed="false">%s <span>%d</span></button>' % (
            k, esc(T["types"][k]), sum(1 for t in tales if t["type"] == k)) for k in TYPE_ORDER)
        a_opts = '<option value="all">%s</option>' % esc(T["allAges"]) + "".join(
            '<option value="%s">%s (%d)</option>' % (a, esc(T["ages"][a]), sum(1 for t in tales if a in t["ages"])) for a in AGES)
        l_opts = '<option value="all">%s</option>' % esc(T["allLangs"]) + "".join(
            '<option value="%s">%s (%d)</option>' % (l, esc(T["langs"][l]), sum(1 for t in tales if l in t["langs"])) for l in LANG_ORDER)
        p_opts = '<option value="all">%s</option>' % esc(T["allPrices"]) + "".join(
            '<option value="%s">%s (%d)</option>' % (k, esc(T["pricing"][k]), sum(1 for t in tales if t["pricing"] == k))
            for k in ("free", "freemium", "paid"))
        cards = "".join(self.card(t, lang) for t in tales)
        plans = ""
        for p in T["plans"]:
            pop = p["id"] == "fast"
            plans += ('<div class="tier%s">%s<h3 class="tier__name">%s</h3><p class="tier__price">%s</p><ul class="tier__list">%s</ul>'
                      '<button type="button" class="btn %s tier__cta" data-plan="%s">%s</button></div>') % (
                " tier--pop" if pop else "", '<span class="tier__pop">%s</span>' % esc(T["popular"]) if pop else "",
                esc(p["name"]), esc(p["price"]),
                "".join("<li>%s%s</li>" % (icon("check", "ico ico--sm"), esc(f)) for f in p["features"]),
                "btn--primary" if pop or len(T["plans"]) == 1 else "btn--ghost", p["id"], esc(T["apply"]))
        faq = "".join('<details class="faq__item"><summary>%s</summary><p>%s</p></details>' % (esc(q), esc(a)) for q, a in T["faq"])
        jsonld = [
            {"@context": "https://schema.org", "@type": "WebSite", "name": "TaleNook", "url": self.site_url + home_path(lang),
             "inLanguage": lang, "description": T["metaDesc"]},
            {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in T["faq"]]},
        ]
        body = (
            '<body class="page-home">\n' + self.header(lang, alt) +
            '<main>'
            '<section class="hero"><div class="container">'
            '<h1 class="hero__title">%s</h1><p class="hero__sub">%s</p>'
            '<form class="search" role="search" action="#tales" onsubmit="return false">'
            '<label class="visually-hidden" for="q">%s</label>'
            '<input id="q" class="search__input" type="search" placeholder="%s" autocomplete="off"></form>'
            '</div></section>'
            '<section id="best" class="section"><div class="container">'
            '<h2 class="section__title">%s</h2><p class="section__sub">%s</p><div class="colls">%s</div>'
            '</div></section>'
            '<section id="tales" class="section section--alt"><div class="container">'
            '<h2 class="section__title">%s</h2>'
            '<div class="filters"><div class="fchips" role="group" aria-label="%s">%s</div>'
            '<div class="fselects"><label class="fsel"><span>%s</span><select id="fAgeSel">%s</select></label>'
            '<label class="fsel"><span>%s</span><select id="fLangSel">%s</select></label>'
            '<label class="fsel"><span>%s</span><select id="fPriceSel">%s</select></label></div>'
            '<div class="ftoggles"><label class="ftog"><input type="checkbox" id="fNoAds">%s</label>'
            '<label class="ftog"><input type="checkbox" id="fOffline">%s</label></div></div>'
            '<p class="found" id="found" aria-live="polite">%s</p>'
            '<div class="grid" id="grid">%s</div>'
            '<div class="empty" id="empty" hidden><p>%s</p><button type="button" class="btn btn--ghost" id="resetBtn">%s</button></div>'
            '</div></section>'
            '<section id="add" class="section"><div class="container">'
            '<h2 class="section__title">%s</h2><p class="section__sub">%s</p><div class="tiers%s">%s</div>'
            '<p class="paynote">%s</p></div></section>'
            '<section id="faq" class="section section--alt"><div class="container container--narrow">'
            '<h2 class="section__title">%s</h2><div class="faq">%s</div></div></section>'
            '</main>\n'
        ) % (esc(T["heroTitle"]), esc(T["heroSub"].replace("{n}", str(n))),
             esc(T["searchLabel"]), esc(T["searchPh"]),
             esc(T["bestTitle"]), esc(T["bestSub"]), colls,
             esc(T["talesTitle"]), esc(T["filterType"]), chips,
             esc(T["filterAge"]), a_opts, esc(T["filterLang"]), l_opts, esc(T["filterPrice"]), p_opts,
             esc(T["noAds"]), esc(T["offline"]),
             esc(T["found"].replace("{n}", str(n)).replace("{total}", str(n))), cards,
             esc(T["empty"]), esc(T["reset"]),
             esc(T["addTitle"]), esc(T["addSub"]), " tiers--single" if len(T["plans"]) == 1 else "", plans, esc(T["payNote"]),
             esc(T["faqTitle"]), faq)
        body += self.apply_dialog(lang) + self.footer(lang)
        body += ('<script src="/assets/data-%s.js?v=%s"></script>\n<script src="/assets/app.js?v=%s"></script>\n</body>\n</html>\n') % (
            lang, self.data_versions[lang], asset_version("assets/app.js"))
        self.files[home_path(lang).lstrip("/") + "index.html"] = self.head(lang, T["title"], T["metaDesc"], home_path(lang), alt, jsonld) + body

    def collection(self, c, lang):
        T = self.i18n[lang]
        cid = c["id"]
        ts = self.coll_tales(c, lang)
        alt = {l: coll_path(cid, l) for l in LANGS}
        name = c["name_" + lang]
        title = T["cTitle"].replace("{name}", name).replace("{n}", str(len(ts)))
        others = "".join(self.coll_tile(o, lang, mini=True) for o in self.colls if o["id"] != cid)
        jsonld = [
            {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": T["home"], "item": self.site_url + home_path(lang)},
                {"@type": "ListItem", "position": 2, "name": name, "item": self.site_url + coll_path(cid, lang)}]},
            {"@context": "https://schema.org", "@type": "ItemList", "name": name, "numberOfItems": len(ts),
             "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": self.site_url + tale_path(t["id"], lang),
                                  "name": display_name(t, lang)} for i, t in enumerate(ts)]},
        ]
        body = (
            '<body class="page-coll">\n' + self.header(lang, alt) +
            '<main><div class="container">'
            '<nav class="crumbs" aria-label="Breadcrumb"><a href="%s">%s</a> / <span>%s</span></nav>'
            '<header class="coll-hero"><span class="coll-hero__ico">%s</span><h1>%s</h1><p class="coll-hero__tag">%s</p></header>'
            '<section class="section-in"><h2>%s: %d</h2><div class="grid">%s</div></section>'
            '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s#tales">%s</a></p>'
            '</div></main>\n'
        ) % (home_path(lang), esc(T["home"]), esc(name), icon(c["icon"]), esc(name), esc(c["intro_" + lang]),
             esc(T["cFor"]), len(ts), "".join(self.card(t, lang) for t in ts),
             esc(T["cOther"]), others, home_path(lang), esc(T["tBack"]))
        body += self.footer(lang) + "</body>\n</html>\n"
        self.files[coll_path(cid, lang).lstrip("/") + "index.html"] = self.head(lang, title, c["intro_" + lang], coll_path(cid, lang), alt, jsonld) + body

    def tale(self, t, lang):
        T = self.i18n[lang]
        alt = {l: tale_path(t["id"], l) for l in LANGS}
        name = display_name(t, lang)
        ages = age_range(t, T)
        tname = T["types"][t["type"]]
        title = T["tTitle"].replace("{name}", name).replace("{type}", tname.lower() if lang != "en" and t["type"] not in ("youtube", "telegram") else tname).replace("{ages}", ages)
        desc = t["desc_" + lang]
        langs = set(t["langs"])
        others = [o for o in self.sorted[lang] if o["id"] != t["id"]]
        others.sort(key=lambda o: (-len(langs & set(o["langs"])), o["type"] != t["type"]))
        similar = "".join(self.card(o, lang) for o in others[:6])
        in_colls = [c for c in self.colls if matches(t, c["rule"])]
        claim = home_path(lang) + "?apply=free&claim=" + t["id"] + "#add"
        ads = {True: T["adsYes"], False: T["adsNo"], None: T["adsUnknown"]}[t["ads"]]
        orig = ""
        if lang == "en" and t["name"] != t["name_en"]:
            orig = '<p class="card__orig" lang="%s">%s</p>' % ("uk" if "uk" in t["langs"] else "ru", esc(t["name"]))
        lo, hi = AGES[min(AGES.index(a) for a in t["ages"])], AGES[max(AGES.index(a) for a in t["ages"])]
        work = {"@context": "https://schema.org", "@type": "CreativeWork", "name": name, "url": t["url"],
                "description": desc, "inLanguage": [l for l in sorted(t["langs"], key=LANG_ORDER.index) if l != "multi"],
                "isAccessibleForFree": t["pricing"] != "paid",
                "audience": {"@type": "PeopleAudience", "suggestedMinAge": int(lo.split("-")[0]), "suggestedMaxAge": int(hi.split("-")[1])}}
        jsonld = [work, {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": T["home"], "item": self.site_url + home_path(lang)},
            {"@type": "ListItem", "position": 2, "name": name, "item": self.site_url + tale_path(t["id"], lang)}]}]
        colls_html = ""
        if in_colls:
            colls_html = '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>' % (
                esc(T["navBest"]), "".join(self.coll_tile(c, lang, mini=True) for c in in_colls))
        body = (
            '<body class="page-tale">\n' + self.header(lang, alt) +
            '<main><div class="container">'
            '<nav class="crumbs" aria-label="Breadcrumb"><a href="%s">%s</a> / <a href="%s#tales">%s</a> / <span>%s</span></nav>'
            '<article class="vendor"><div class="vendor__main">'
            '<span class="chip">%s%s</span><h1 class="vendor__name">%s</h1>%s'
            '<p class="vendor__place">%s%s &middot; %s</p>'
            '<h2>%s</h2><p class="vendor__desc">%s</p>'
            '<p><a class="btn btn--primary btn--lg" href="%s" target="_blank" rel="noopener nofollow">%s %s</a></p>'
            '<p class="vendor__note">%s</p></div>'
            '<aside class="vendor__side"><dl class="facts">'
            '<dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd>'
            '<dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd></dl>'
            '<div class="claim"><h2>%s</h2><p>%s</p><a class="btn btn--ghost" href="%s">%s</a></div></aside>'
            '</article>%s'
            '<section class="section-in"><h2>%s</h2><div class="grid">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s#tales">%s</a></p>'
            '</div></main>\n'
        ) % (home_path(lang), esc(T["home"]), home_path(lang), esc(T["navTales"]), esc(name),
             icon(TYPE_ICON[t["type"]], "ico ico--sm"), esc(tname), esc(name), orig,
             icon("smile", "ico ico--sm"), esc(ages), esc(lang_list(t, T)),
             esc(T["tAbout"]), esc(desc),
             esc(t["url"]), esc(T["visit"]), icon("arrow", "ico ico--sm"), esc(T["tNote"]),
             esc(T["tType"]), esc(tname), esc(T["tAge"]), esc(ages), esc(T["tLang"]), esc(lang_list(t, T)),
             esc(T["tPrice"]), esc(t["price_" + lang]), esc(T["tAds"]), esc(ads),
             esc(T["tOffline"]), esc(T["offlineYes"] if t["offline"] else T["offlineNo"]),
             esc(T["tPlatforms"]), esc(", ".join(T["platforms"][p] for p in t["platforms"])),
             esc(T["tClaim"]), esc(T["tClaimText"]), claim, esc(T["tUpgrade"]),
             colls_html, esc(T["tSimilar"]), similar, home_path(lang), esc(T["tBack"]))
        body += self.footer(lang) + "</body>\n</html>\n"
        self.files[tale_path(t["id"], lang).lstrip("/") + "index.html"] = self.head(lang, title, desc, tale_path(t["id"], lang), alt, jsonld) + body

    def data_js(self, lang):
        T = self.i18n[lang]
        data = {
            "lang": lang,
            "t": {k: T[k] for k in ("found", "visit", "details", "featured", "top", "verified", "types", "ages", "langs", "pricing",
                                    "adsNo", "adsYes", "offline", "fHintGh", "fHintMail", "errRequired", "errUrl", "errEmail",
                                    "fCopied", "fCopy", "plans")},
            "typeIcon": TYPE_ICON,
            "langOrder": LANG_ORDER,
            "ageOrder": AGES,
            "icons": {k: ICONS[k] for k in set(TYPE_ICON.values()) | {"smile", "globe", "check", "download"}},
            "paths": {"tale": prefix(lang) + "/t/"},
            "config": {"email": self.cfg.get("contact_email", ""), "issues": self.cfg.get("github_issues", "")},
            "tales": [{"id": t["id"], "name": display_name(t, lang), "alt": t["name"] if lang == "en" else t["name_en"],
                       "type": t["type"], "ages": t["ages"], "agesText": age_range(t, T), "langs": t["langs"],
                       "pricing": t["pricing"], "price": t["price_" + lang], "ads": t["ads"], "offline": t["offline"],
                       "url": t["url"], "desc": t["desc_" + lang], "featured": bool(t.get("featured")), "plan": t.get("plan", "free")}
                      for t in self.sorted[lang]],
        }
        data["icons"] = dict(sorted(data["icons"].items()))
        js = "/* generated by build_site.py - do not edit */\nwindow.TN=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
        with open(os.path.join(ROOT, "assets/data-%s.js" % lang), "w", encoding="utf-8") as f:
            f.write(js)
        return hashlib.sha1(js.encode("utf-8")).hexdigest()[:10]

    def sitemap(self):
        urls = []
        groups = [{l: home_path(l) for l in LANGS}]
        groups += [{l: coll_path(c["id"], l) for l in LANGS} for c in self.colls]
        groups += [{l: tale_path(t["id"], l) for l in LANGS} for t in self.sorted["en"]]
        for g in groups:
            alts = "".join('<xhtml:link rel="alternate" hreflang="%s" href="%s%s"/>' % (l, self.site_url, g[l]) for l in LANGS)
            for l in LANGS:
                urls.append("<url><loc>%s%s</loc><lastmod>%s</lastmod>%s</url>" % (self.site_url, g[l], self.updated, alts))
        self.files["sitemap.xml"] = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
                                     'xmlns:xhtml="http://www.w3.org/1999/xhtml">\n' + "\n".join(urls) + "\n</urlset>\n")
        self.files["robots.txt"] = "User-agent: *\nAllow: /\n\nSitemap: %s/sitemap.xml\n" % self.site_url

    def build(self):
        self.data_versions = {l: self.data_js(l) for l in LANGS}
        for l in LANGS:
            self.home(l)
            for c in self.colls:
                self.collection(c, l)
            for t in self.all:
                self.tale(t, l)
        self.sitemap()
        for d in ("best", "t", "ru", "uk"):
            shutil.rmtree(os.path.join(ROOT, d), ignore_errors=True)
        if self.cfg.get("metrika_id"):
            pixel = ('<noscript><div><img src="https://mc.yandex.ru/watch/%s" style="position:absolute; left:-9999px;" alt=""></div></noscript>\n'
                     % esc(self.cfg["metrika_id"]))
            for rel in self.files:
                if rel.endswith(".html"):
                    self.files[rel] = re.sub(r"(<body[^>]*>\n)", lambda mm: mm.group(1) + pixel, self.files[rel], count=1)
        for rel, content in self.files.items():
            path = os.path.join(ROOT, rel)
            os.makedirs(os.path.dirname(path) or ROOT, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
        return len(self.files)


def main():
    errors = validate()
    if errors:
        print("data is invalid:\n  " + "\n  ".join(errors))
        sys.exit(1)
    site = Site()
    n = site.build()
    # EN pages must stay Latin, except the original-name line marked with lang="uk|ru"
    cyr = re.compile("[\u0400-\u04ff]")
    orig = re.compile(r'<p class="card__orig" lang="(uk|ru)">[^<]*</p>')
    bad = [k for k, v in site.files.items() if not k.startswith(("ru/", "uk/")) and k.endswith(".html") and cyr.search(orig.sub("", v))]
    if bad:
        print("Cyrillic found in EN pages:", bad[:5])
        sys.exit(1)
    print("Built %d files for %s (%d resources, %d collections)" % (n, site.site_url, len(site.all), len(site.colls)))


if __name__ == "__main__":
    main()
