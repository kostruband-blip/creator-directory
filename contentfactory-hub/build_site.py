#!/usr/bin/env python3
"""ContentFactory Hub static site generator (stdlib only).

Reads tools.json + stacks.json + collections.json + i18n.json + site.json and writes:
  index.html, ru/index.html, uk/index.html              - home page (prerendered catalog)
  stage/<stage>/index.html   (+ ru/, uk/ prefixes)       - one page per pipeline stage
  stack/<id>/index.html      (+ ru/, uk/ prefixes)       - ready-made tool stacks
  best/<id>/index.html       (+ ru/, uk/ prefixes)       - collections (free, open source, API)
  youtube-monetization-rules/index.html (+ ru/, uk/)     - YPP rules guide for AI/faceless channels
  t/<id>/index.html          (+ ru/, uk/ prefixes)       - one page per tool
  assets/data-<lang>.js                                  - data for the interactive catalog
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
from validate_tools import PRICES, STAGES, matches, validate  # noqa: E402

LANGS = ["en", "ru", "uk"]
OG_LOCALE = {"en": "en_US", "ru": "ru_RU", "uk": "uk_UA"}
GUIDE = "youtube-monetization-rules"
STAGE_ICON = {"ideas": "bulb", "script": "pen", "voice": "mic", "visuals": "image", "editing": "scissors",
              "publish": "send", "money": "coin"}

ICONS = {
    "bulb": '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2V16h5v-.1c0-.8.4-1.5 1-2A6 6 0 0 0 12 3z"/>',
    "pen": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>',
    "image": '<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="2"/><path d="m21 16-5-5-9 9"/>',
    "scissors": '<circle cx="6" cy="7" r="3"/><circle cx="6" cy="17" r="3"/><path d="M8.5 8.5 20 19M8.5 15.5 20 5"/>',
    "send": '<path d="M21 3 3 10.5l7 2.5 2.5 7z"/><path d="m10 13 4.5-4.5"/>',
    "coin": '<circle cx="12" cy="12" r="9"/><path d="M14.8 9.2c-.5-.8-1.5-1.2-2.8-1.2-1.7 0-2.8.8-2.8 2s1.1 1.7 2.8 2 2.8.8 2.8 2-1.1 2-2.8 2c-1.3 0-2.4-.5-2.9-1.3M12 6.5V8M12 16v1.5"/>',
    "spark": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>',
    "rocket": '<path d="M5 15c-1.5 1.5-2 5-2 5s3.5-.5 5-2"/><path d="M9 15l-3-3c1-4 4.5-9 13-9 0 8.5-5 12-9 13z"/><circle cx="14.5" cy="9.5" r="1.5"/>',
    "bolt": '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
    "gear": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    "code": '<path d="m8 8-5 4 5 4M16 8l5 4-5 4M14 4l-4 16"/>',
    "plug": '<path d="M9 2v6M15 2v6M6 8h12v3a6 6 0 0 1-12 0zM12 17v5"/>',
    "shield": '<path d="M12 3 5 6v5c0 4.5 3 8.3 7 10 4-1.7 7-5.5 7-10V6z"/><path d="m9 12 2.2 2.2L15.5 10"/>',
    "factory": '<path d="M3 21V10l5 3V10l5 3V10l5 3V4h3v17z"/><path d="M7 17h2M12 17h2M17 17h2"/>',
    "star": '<path d="m12 3 2.7 5.6 6.1.8-4.5 4.2 1.1 6.1L12 16.8l-5.4 2.9 1.1-6.1-4.5-4.2 6.1-.8z"/>',
    "telegram": '<path d="M21 4 3 11l6 2.5L18 7l-7 7.5V20l3.5-3.5L18 19z"/>',
    "arrow": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "check": '<path d="M5 12.5 10 17 19 7"/>',
    "alert": '<path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17h.01"/>',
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


def stage_path(sid, lang):
    return prefix(lang) + "/stage/" + sid + "/"


def stack_path(sid, lang):
    return prefix(lang) + "/stack/" + sid + "/"


def coll_path(cid, lang):
    return prefix(lang) + "/best/" + cid + "/"


def tool_path(tid, lang):
    return prefix(lang) + "/t/" + tid + "/"


def guide_path(lang):
    return prefix(lang) + "/" + GUIDE + "/"


def price_text(t, lang, T):
    return t.get("price_" + lang) or T["prices"][t["price"]]


def sort_tools(tools):
    """Catalog picks (featured=true) pinned first, then pipeline order, then alphabetical."""
    return sorted(tools, key=lambda t: (not t.get("featured"), STAGES.index(t["stage"]), t["name"].lower()))


def asset_version(path):
    with open(os.path.join(ROOT, path), "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()[:10]


class Site:
    def __init__(self):
        data = load("tools.json")
        self.all = sort_tools(data["tools"])
        self.by_id = {t["id"]: t for t in self.all}
        self.updated = data.get("updated", "")
        self.stacks = load("stacks.json")["stacks"]
        self.colls = load("collections.json")["collections"]
        self.i18n = load("i18n.json")
        self.cfg = load("site.json")
        self.site_url = os.environ.get("SITE_URL", self.cfg["site_url"]).rstrip("/")
        self.files = {}

    def stage_tools(self, sid):
        return [t for t in self.all if t["stage"] == sid]

    def coll_tools(self, c):
        return [t for t in self.all if matches(t, c["rule"])]

    def stacks_with(self, tid):
        return [s for s in self.stacks if any(tid in ids for ids in s["steps"].values())]

    # ---------- shared pieces ----------
    def head(self, lang, title, desc, path, alt_paths, jsonld=None, og_type="website"):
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
            '<meta property="og:type" content="%s"><meta property="og:site_name" content="%s">'
            '<meta property="og:title" content="%s"><meta property="og:description" content="%s">'
            '<meta property="og:url" content="%s"><meta property="og:locale" content="%s">'
            '<meta name="twitter:card" content="summary">\n'
            '<meta name="theme-color" content="#f4f7f6">\n'
            '<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">\n'
            '<link rel="stylesheet" href="/assets/styles.css?v=%s">\n%s%s\n</head>\n'
        ) % (lang, esc(title), esc(desc), canon, alts, og_type, esc(T["brand"]), esc(title), esc(desc), canon, OG_LOCALE[lang],
             asset_version("assets/styles.css"), ld, metrika)

    def header(self, lang, alt_paths):
        T = self.i18n[lang]
        h = home_path(lang)
        langs = "".join('<a class="lang__btn" href="%s" hreflang="%s" lang="%s"%s>%s</a>' % (
            alt_paths[l], l, l, ' aria-current="true"' if l == lang else "", {"en": "EN", "ru": "RU", "uk": "UA"}[l]) for l in LANGS)
        return (
            '<a class="skip-link" href="%s#tools">%s</a>\n'
            '<header class="header"><div class="container header__inner">'
            '<a class="logo" href="%s">%s<span>ContentFactory<b>Hub</b></span></a>'
            '<nav class="nav" aria-label="Main"><a href="%s#stages">%s</a><a href="%s#stacks">%s</a><a href="%s#tools">%s</a>'
            '<a href="%s">%s</a><a class="nav__cta" href="%s#add">%s</a></nav>'
            '<div class="lang" role="group" aria-label="Language">%s</div>'
            '</div></header>\n'
        ) % (h, esc(T["skip"]), h, icon("factory", "logo__mark"), h, esc(T["navStages"]), h, esc(T["navStacks"]),
             h, esc(T["navTools"]), guide_path(lang), esc(T["navGuide"]), h, esc(T["navAdd"]), langs)

    def footer(self, lang):
        T = self.i18n[lang]
        links = " ".join('<a href="%s">%s</a>' % (stage_path(s, lang), esc(T["stages"][s]["name"])) for s in STAGES)
        links2 = " ".join('<a href="%s">%s</a>' % (stack_path(s["id"], lang), esc(s["name_" + lang])) for s in self.stacks)
        links3 = " ".join('<a href="%s">%s</a>' % (coll_path(c["id"], lang), esc(c["name_" + lang])) for c in self.colls)
        links3 += ' <a href="%s">%s</a>' % (guide_path(lang), esc(T["guide"]["h1"]))
        return ('<footer class="footer"><div class="container">'
                '<nav class="footer__colls" aria-label="%s">%s</nav>'
                '<nav class="footer__colls" aria-label="%s">%s</nav>'
                '<nav class="footer__colls" aria-label="%s">%s</nav>'
                '<p>%s</p><p class="footer__disc">%s</p><p class="footer__meta">%s: %s &middot; &copy; 2026 ContentFactory Hub</p>'
                '</div></footer>\n') % (esc(T["navStages"]), links, esc(T["navStacks"]), links2, esc(T["collsTitle"]), links3,
                                        esc(T["footer"]), esc(T["disclosure"]), esc(T["updated"]), esc(self.updated))

    def badges(self, t, T):
        out = ""
        if t.get("featured"):
            out += '<span class="badge badge--top">%s%s</span>' % (icon("star", "ico ico--sm"), esc(T["own"]))
        if t["api"]:
            out += '<span class="flag">%s%s</span>' % (icon("plug", "ico ico--sm"), esc(T["apiBadge"]))
        if t["oss"]:
            out += '<span class="flag flag--oss">%s%s</span>' % (icon("code", "ico ico--sm"), esc(T["ossBadge"]))
        return '<span class="flags">%s</span>' % out if out else ""

    def card(self, t, lang, heading="h3"):
        T = self.i18n[lang]
        rel = "noopener" if t.get("own") else "noopener nofollow"
        return (
            '<article class="card%s" data-stage="%s">'
            '<div class="card__top"><a class="chip" href="%s">%s%s</a>%s</div>'
            '<%s class="card__name"><a href="%s">%s</a></%s>'
            '<p class="card__desc">%s</p>'
            '<div class="card__foot"><span class="price">%s</span></div>'
            '<div class="card__actions"><a class="btn btn--primary" href="%s" target="_blank" rel="%s">%s</a>'
            '<a class="btn btn--ghost" href="%s">%s</a></div>'
            '</article>'
        ) % (" card--top" if t.get("featured") else "", t["stage"], stage_path(t["stage"], lang), icon(STAGE_ICON[t["stage"]], "ico ico--sm"),
             esc(T["stages"][t["stage"]]["name"]), self.badges(t, T),
             heading, tool_path(t["id"], lang), esc(t["name"]), heading,
             esc(t["desc_" + lang]), esc(price_text(t, lang, T)),
             esc(t["url"]), rel, esc(T["visit"]), tool_path(t["id"], lang), esc(T["details"]))

    def cards(self, ts, lang):
        """Cards with a 'Catalog leaders' label above the pinned (featured) group."""
        T = self.i18n[lang]
        out = "".join(self.card(t, lang) for t in ts)
        if ts and ts[0].get("featured"):
            out = '<p class="grid__label">%s%s</p>' % (icon("star", "ico ico--sm"), esc(T["leaders"])) + out
        return out

    def stage_tile(self, sid, lang, num=None, mini=False):
        T = self.i18n[lang]
        S = T["stages"][sid]
        if mini:
            return '<a class="coll coll--mini" href="%s"><span class="coll__ico">%s</span><span class="coll__name">%s</span></a>' % (
                stage_path(sid, lang), icon(STAGE_ICON[sid]), esc(S["name"]))
        return ('<a class="coll stage" href="%s"><span class="stage__num">%d</span><span class="coll__ico">%s</span>'
                '<h3 class="coll__name">%s</h3><p class="coll__text">%s</p><span class="coll__count">%d</span></a>') % (
            stage_path(sid, lang), num, icon(STAGE_ICON[sid]), esc(S["name"]), esc(S["short"]), len(self.stage_tools(sid)))

    def stack_tile(self, s, lang, mini=False):
        T = self.i18n[lang]
        if mini:
            return '<a class="coll coll--mini" href="%s"><span class="coll__ico">%s</span><span class="coll__name">%s</span></a>' % (
                stack_path(s["id"], lang), icon(s["icon"]), esc(s["name_" + lang]))
        n = sum(len(v) for v in s["steps"].values())
        return ('<a class="coll" href="%s"><span class="coll__ico">%s</span><h3 class="coll__name">%s</h3>'
                '<p class="coll__text">%s</p><span class="coll__more">%s %s</span><span class="coll__count">%d</span></a>') % (
            stack_path(s["id"], lang), icon(s["icon"]), esc(s["name_" + lang]), esc(s["intro_" + lang]),
            esc(T["open"]), icon("arrow", "ico ico--sm"), n)

    def coll_tile(self, c, lang):
        return '<a class="coll coll--mini" href="%s"><span class="coll__ico">%s</span><span class="coll__name">%s</span></a>' % (
            coll_path(c["id"], lang), icon(c["icon"]), esc(c["name_" + lang]))

    def guide_tile(self, lang):
        G = self.i18n[lang]["guide"]
        return '<a class="coll coll--mini coll--guide" href="%s"><span class="coll__ico">%s</span><span class="coll__name">%s</span></a>' % (
            guide_path(lang), icon("shield"), esc(G["h1"]))

    def crumbs(self, lang, items):
        T = self.i18n[lang]
        out = '<a href="%s">%s</a>' % (home_path(lang), esc(T["home"]))
        for href, name in items[:-1]:
            out += ' / <a href="%s">%s</a>' % (href, esc(name))
        out += ' / <span>%s</span>' % esc(items[-1][1])
        return '<nav class="crumbs" aria-label="Breadcrumb">%s</nav>' % out

    def breadcrumb_ld(self, lang, items):
        T = self.i18n[lang]
        lst = [(home_path(lang), T["home"])] + items
        return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": n, "item": self.site_url + h} for i, (h, n) in enumerate(lst)]}

    def item_list_ld(self, name, tools, lang):
        return {"@context": "https://schema.org", "@type": "ItemList", "name": name, "numberOfItems": len(tools),
                "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": self.site_url + tool_path(t["id"], lang),
                                     "name": t["name"]} for i, t in enumerate(tools)]}

    def apply_dialog(self, lang):
        T = self.i18n[lang]
        stage_opts = "".join('<option value="%s">%s</option>' % (k, esc(T["stages"][k]["name"])) for k in STAGES)
        plan_opts = "".join('<option value="%s">%s — %s</option>' % (p["id"], esc(p["name"]), esc(p["price"])) for p in T["plans"])

        def fld(fid, label, ph, typ="text"):
            return ('<label class="field"><span class="field__label">%s</span>'
                    '<input id="%s" name="%s" type="%s" placeholder="%s" required></label>') % (esc(label), fid, fid, typ, esc(ph))
        return (
            '<dialog id="applyDlg" class="dlg" aria-labelledby="applyTitle"><form id="applyForm" class="dlg__body" novalidate>'
            '<h2 id="applyTitle" class="dlg__title">%s</h2>'
            '<label class="field"><span class="field__label">%s</span><select id="fPlan" name="fPlan">%s</select></label>'
            '%s'
            '<label class="field"><span class="field__label">%s</span><select id="fStage" name="fStage">%s</select></label>'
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
             esc(T["fStage"]), stage_opts,
             fld("fUrl", T["fUrl"], T["phUrl"], "url"),
             esc(T["fDesc"]), esc(T["phDesc"]),
             fld("fEmail", T["fEmail"], T["phEmail"], "email"),
             esc(T["fCancel"]), esc(T["fCopy"]), esc(T["fSend"]))

    def tip_box(self, lang, sid):
        T = self.i18n[lang]
        return ('<aside class="tipbox">%s<div><h2>%s</h2><p>%s</p><a href="%s">%s %s</a></div></aside>') % (
            icon("alert"), esc(T["tipTitle"]), esc(T["stages"][sid]["tip"]), guide_path(lang), esc(T["guide"]["h1"]),
            icon("arrow", "ico ico--sm"))

    def scripts(self, lang):
        return ('<script src="/assets/data-%s.js?v=%s"></script>\n<script src="/assets/app.js?v=%s"></script>\n') % (
            lang, self.data_versions[lang], asset_version("assets/app.js"))

    def write(self, path, head, body):
        self.files[path.lstrip("/") + "index.html"] = head + body + "</body>\n</html>\n"

    # ---------- pages ----------
    def home(self, lang):
        T = self.i18n[lang]
        alt = {l: home_path(l) for l in LANGS}
        tools = self.all
        n = len(tools)
        stages = "".join(self.stage_tile(s, lang, i + 1) for i, s in enumerate(STAGES))
        stacks = "".join(self.stack_tile(s, lang) for s in self.stacks)
        chips = '<button type="button" class="fchip" data-stage="all" aria-pressed="true">%s <span>%d</span></button>' % (esc(T["allStages"]), n)
        chips += "".join('<button type="button" class="fchip" data-stage="%s" aria-pressed="false">%s <span>%d</span></button>' % (
            k, esc(T["stages"][k]["name"]), len(self.stage_tools(k))) for k in STAGES)
        p_opts = '<option value="all">%s</option>' % esc(T["allPrices"]) + "".join(
            '<option value="%s">%s (%d)</option>' % (k, esc(T["prices"][k]), sum(1 for t in tools if t["price"] == k))
            for k in PRICES if any(t["price"] == k for t in tools))
        cards = self.cards(tools, lang)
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
        G = T["guide"]
        colls = "".join(self.coll_tile(c, lang) for c in self.colls) + self.guide_tile(lang)
        jsonld = [
            {"@context": "https://schema.org", "@type": "WebSite", "name": "ContentFactory Hub", "url": self.site_url + home_path(lang),
             "inLanguage": lang, "description": T["metaDesc"].replace("{n}", str(n))},
            {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in T["faq"]]},
        ]
        body = (
            '<body class="page-home">\n' + self.header(lang, alt) +
            '<main>'
            '<section class="hero"><div class="container">'
            '<h1 class="hero__title">%s</h1><p class="hero__sub">%s</p>'
            '<form class="search" role="search" action="#tools" onsubmit="return false">'
            '<label class="visually-hidden" for="q">%s</label>'
            '<input id="q" class="search__input" type="search" placeholder="%s" autocomplete="off"></form>'
            '</div></section>'
            '<section id="stages" class="section"><div class="container">'
            '<h2 class="section__title">%s</h2><p class="section__sub">%s</p><div class="colls stages">%s</div>'
            '<aside class="guide-cta">%s<div><h3>%s</h3><p>%s</p></div><a class="btn btn--primary" href="%s">%s</a></aside>'
            '</div></section>'
            '<section id="stacks" class="section section--alt"><div class="container">'
            '<h2 class="section__title">%s</h2><p class="section__sub">%s</p><div class="colls">%s</div>'
            '</div></section>'
            '<section id="tools" class="section"><div class="container">'
            '<h2 class="section__title">%s</h2>'
            '<div class="filters"><div class="fchips" role="group" aria-label="%s">%s</div>'
            '<div class="fselects"><label class="fsel"><span>%s</span><select id="fPriceSel">%s</select></label></div>'
            '<div class="ftoggles"><label class="ftog"><input type="checkbox" id="fApi">%s</label>'
            '<label class="ftog"><input type="checkbox" id="fOss">%s</label></div></div>'
            '<p class="found" id="found" aria-live="polite">%s</p>'
            '<div class="grid" id="grid">%s</div>'
            '<div class="empty" id="empty" hidden><p>%s</p><button type="button" class="btn btn--ghost" id="resetBtn">%s</button></div>'
            '<div class="colls colls--mini colls--after">%s</div>'
            '</div></section>'
            '<section id="add" class="section section--alt"><div class="container">'
            '<h2 class="section__title">%s</h2><p class="section__sub">%s</p><div class="tiers%s">%s</div>'
            '<p class="paynote">%s</p></div></section>'
            '<section id="faq" class="section"><div class="container container--narrow">'
            '<h2 class="section__title">%s</h2><div class="faq">%s</div></div></section>'
            '</main>\n'
        ) % (esc(T["heroTitle"]), esc(T["heroSub"].replace("{n}", str(n))),
             esc(T["searchLabel"]), esc(T["searchPh"]),
             esc(T["pipeTitle"]), esc(T["pipeSub"]), stages,
             icon("shield"), esc(G["h1"]), esc(G["metaDesc"]), guide_path(lang), esc(T["open"]),
             esc(T["stacksTitle"]), esc(T["stacksSub"]), stacks,
             esc(T["toolsTitle"]), esc(T["filterStage"]), chips,
             esc(T["filterPrice"]), p_opts, esc(T["apiOnly"]), esc(T["ossOnly"]),
             esc(T["found"].replace("{n}", str(n)).replace("{total}", str(n))), cards,
             esc(T["empty"]), esc(T["reset"]), colls,
             esc(T["addTitle"]), esc(T["addSub"]), " tiers--single" if len(T["plans"]) == 1 else "", plans, esc(T["payNote"]),
             esc(T["faqTitle"]), faq)
        body += self.apply_dialog(lang) + self.footer(lang) + self.scripts(lang)
        self.write(home_path(lang), self.head(lang, T["title"], T["metaDesc"].replace("{n}", str(n)), home_path(lang), alt, jsonld), body)

    def stage(self, sid, lang):
        T = self.i18n[lang]
        S = T["stages"][sid]
        ts = self.stage_tools(sid)
        alt = {l: stage_path(sid, l) for l in LANGS}
        title = T["stageTitle"].replace("{name}", S["name"]).replace("{n}", str(len(ts)))
        desc = T["stageDesc"].replace("{short}", S["short"]).replace("{n}", str(len(ts)))
        i = STAGES.index(sid)
        nav = '<nav class="pipe-nav">%s%s</nav>' % (
            '<a class="btn btn--ghost" href="%s">&larr; %s</a>' % (stage_path(STAGES[i - 1], lang), esc(T["stages"][STAGES[i - 1]]["name"])) if i > 0 else "<span></span>",
            '<a class="btn btn--ghost" href="%s">%s &rarr;</a>' % (stage_path(STAGES[i + 1], lang), esc(T["stages"][STAGES[i + 1]]["name"])) if i + 1 < len(STAGES) else "")
        stacks = [s for s in self.stacks if s["steps"].get(sid)]
        others = "".join(self.stage_tile(o, lang, mini=True) for o in STAGES if o != sid)
        jsonld = [self.breadcrumb_ld(lang, [(stage_path(sid, lang), S["name"])]), self.item_list_ld(S["name"], ts, lang)]
        body = (
            '<body class="page-stage">\n' + self.header(lang, alt) +
            '<main><div class="container">' + self.crumbs(lang, [(home_path(lang) + "#stages", T["navStages"]), (None, S["name"])]) +
            '<header class="coll-hero"><span class="coll-hero__ico">%s</span><p class="coll-hero__step">%d / %d</p><h1>%s</h1><p class="coll-hero__tag">%s</p></header>'
            '%s'
            '<section class="section-in"><h2>%s: %d</h2><div class="grid">%s</div></section>'
            '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>'
            '%s'
            '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s#tools">%s</a></p>'
            '</div></main>\n'
        ) % (icon(STAGE_ICON[sid]), i + 1, len(STAGES), esc(S["name"]), esc(S["intro"]),
             self.tip_box(lang, sid),
             esc(T["toolsIn"]), len(ts), self.cards(ts, lang),
             esc(T["stacksTitle"]), "".join(self.stack_tile(s, lang, mini=True) for s in stacks),
             nav, esc(T["otherStages"]), others, home_path(lang), esc(T["back"]))
        body += self.footer(lang)
        self.write(stage_path(sid, lang), self.head(lang, title, desc, stage_path(sid, lang), alt, jsonld), body)

    def stack(self, s, lang):
        T = self.i18n[lang]
        alt = {l: stack_path(s["id"], l) for l in LANGS}
        name = s["name_" + lang]
        title = T["stackTitle"].replace("{name}", name)
        steps = ""
        ordered = []
        for i, sid in enumerate(STAGES):
            ts = sorted((self.by_id[x] for x in s["steps"][sid]), key=lambda t: not t.get("featured"))
            ordered += ts
            steps += ('<section class="stack-step"><h3><span class="stage__num">%d</span>%s<a href="%s">%s</a></h3>'
                      '<div class="grid">%s</div></section>') % (
                i + 1, icon(STAGE_ICON[sid]), stage_path(sid, lang), esc(T["stages"][sid]["name"]),
                "".join(self.card(t, lang, "h4") for t in ts))
        others = "".join(self.stack_tile(o, lang, mini=True) for o in self.stacks if o["id"] != s["id"])
        jsonld = [self.breadcrumb_ld(lang, [(stack_path(s["id"], lang), name)]), self.item_list_ld(name, ordered, lang)]
        body = (
            '<body class="page-stack">\n' + self.header(lang, alt) +
            '<main><div class="container">' + self.crumbs(lang, [(home_path(lang) + "#stacks", T["navStacks"]), (None, name)]) +
            '<header class="coll-hero"><span class="coll-hero__ico">%s</span><h1>%s</h1><p class="coll-hero__tag">%s</p>'
            '<p class="budget"><b>%s:</b> %s</p></header>'
            '<section class="section-in"><h2>%s</h2>%s</section>'
            '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s#tools">%s</a></p>'
            '</div></main>\n'
        ) % (icon(s["icon"]), esc(name), esc(s["intro_" + lang]), esc(T["stackBudget"]), esc(s["budget_" + lang]),
             esc(T["stackSteps"]), steps, esc(T["otherStacks"]), others, self.guide_tile(lang),
             home_path(lang), esc(T["back"]))
        body += self.footer(lang)
        self.write(stack_path(s["id"], lang), self.head(lang, title, s["intro_" + lang], stack_path(s["id"], lang), alt, jsonld), body)

    def collection(self, c, lang):
        T = self.i18n[lang]
        ts = self.coll_tools(c)
        alt = {l: coll_path(c["id"], l) for l in LANGS}
        name = c["name_" + lang]
        title = "%s (%d)" % (name, len(ts))
        others = "".join(self.coll_tile(o, lang) for o in self.colls if o["id"] != c["id"]) + self.guide_tile(lang)
        jsonld = [self.breadcrumb_ld(lang, [(coll_path(c["id"], lang), name)]), self.item_list_ld(name, ts, lang)]
        body = (
            '<body class="page-coll">\n' + self.header(lang, alt) +
            '<main><div class="container">' + self.crumbs(lang, [(None, name)]) +
            '<header class="coll-hero"><span class="coll-hero__ico">%s</span><h1>%s</h1><p class="coll-hero__tag">%s</p></header>'
            '<section class="section-in"><h2>%s: %d</h2><div class="grid">%s</div></section>'
            '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s#tools">%s</a></p>'
            '</div></main>\n'
        ) % (icon(c["icon"]), esc(name), esc(c["intro_" + lang]), esc(T["toolsIn"]), len(ts),
             self.cards(ts, lang), esc(T["collsTitle"]), others, home_path(lang), esc(T["back"]))
        body += self.footer(lang)
        self.write(coll_path(c["id"], lang), self.head(lang, title, c["intro_" + lang], coll_path(c["id"], lang), alt, jsonld), body)

    def guide(self, lang):
        T = self.i18n[lang]
        G = T["guide"]
        alt = {l: guide_path(l) for l in LANGS}
        secs = "".join('<section><h2>%s</h2><p>%s</p></section>' % (esc(h), esc(p)) for h, p in G["sections"])
        srcs = "".join('<li><a href="%s" target="_blank" rel="noopener">%s</a></li>' % (esc(u), esc(n)) for n, u in G["sources"])
        stages = "".join(self.stage_tile(s, lang, mini=True) for s in STAGES)
        jsonld = [
            {"@context": "https://schema.org", "@type": "Article", "headline": G["h1"], "description": G["metaDesc"],
             "inLanguage": lang, "dateModified": self.updated, "mainEntityOfPage": self.site_url + guide_path(lang),
             "author": {"@type": "Organization", "name": "ContentFactory Hub"}},
            self.breadcrumb_ld(lang, [(guide_path(lang), G["h1"])]),
        ]
        body = (
            '<body class="page-guide">\n' + self.header(lang, alt) +
            '<main><div class="container container--narrow">' + self.crumbs(lang, [(None, T["navGuide"])]) +
            '<header class="coll-hero"><span class="coll-hero__ico">%s</span><h1>%s</h1><p class="coll-hero__tag">%s</p></header>'
            '<article class="prose">%s<section class="sources"><h2>%s</h2><ul>%s</ul><p class="vendor__note">%s</p></section></article>'
            '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s#tools">%s</a></p>'
            '</div></main>\n'
        ) % (icon("shield"), esc(G["h1"]), esc(G["lead"]), secs, esc(G["sourcesTitle"]), srcs, esc(G["checked"]),
             esc(T["pipeTitle"]), stages, home_path(lang), esc(T["back"]))
        body += self.footer(lang)
        self.write(guide_path(lang), self.head(lang, G["title"], G["metaDesc"], guide_path(lang), alt, jsonld, "article"), body)

    def tool(self, t, lang):
        T = self.i18n[lang]
        alt = {l: tool_path(t["id"], l) for l in LANGS}
        S = T["stages"][t["stage"]]
        title = T["tTitle"].replace("{name}", t["name"]).replace("{stage}", S["name"] if lang == "en" else S["name"].lower())
        desc = t["desc_" + lang]
        similar = [o for o in self.stage_tools(t["stage"]) if o["id"] != t["id"]][:6]
        stacks = self.stacks_with(t["id"])
        in_colls = [c for c in self.colls if matches(t, c["rule"])]
        claim = home_path(lang) + "?apply=free&claim=" + t["id"] + "#add"
        rel = "noopener" if t.get("own") else "noopener nofollow"
        tg = ""
        if t.get("tg"):
            tg = ' <a class="btn btn--ghost btn--lg" href="%s" target="_blank" rel="noopener">%s%s</a>' % (
                esc(t["tg"]), icon("telegram", "ico ico--sm"), esc(T["openBot"]))
        app = {"@context": "https://schema.org", "@type": "SoftwareApplication", "name": t["name"], "url": t["url"],
               "description": desc, "applicationCategory": "MultimediaApplication", "operatingSystem": "Web",
               "isAccessibleForFree": t["price"] in ("free", "oss", "freemium", "commission")}
        jsonld = [app, self.breadcrumb_ld(lang, [(stage_path(t["stage"], lang), S["name"]), (tool_path(t["id"], lang), t["name"])])]
        extra = ""
        if stacks:
            extra += '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>' % (
                esc(T["inStacks"]), "".join(self.stack_tile(s, lang, mini=True) for s in stacks))
        if in_colls:
            extra += '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>' % (
                esc(T["alsoIn"]), "".join(self.coll_tile(c, lang) for c in in_colls))
        body = (
            '<body class="page-tool">\n' + self.header(lang, alt) +
            '<main><div class="container">' + self.crumbs(lang, [(stage_path(t["stage"], lang), S["name"]), (None, t["name"])]) +
            '<article class="vendor"><div class="vendor__main">'
            '<div class="card__top"><a class="chip" href="%s">%s%s</a>%s</div><h1 class="vendor__name">%s</h1>'
            '<h2>%s</h2><p class="vendor__desc">%s</p>'
            '<p class="vendor__cta"><a class="btn btn--primary btn--lg" href="%s" target="_blank" rel="%s">%s %s</a>%s</p>'
            '<p class="vendor__note">%s</p></div>'
            '<aside class="vendor__side"><dl class="facts">'
            '<dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd></dl>'
            '%s'
            '<div class="claim"><h2>%s</h2><p>%s</p><a class="btn btn--ghost" href="%s">%s</a></div></aside>'
            '</article>%s'
            '<section class="section-in"><h2>%s</h2><div class="grid">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s#tools">%s</a></p>'
            '</div></main>\n'
        ) % (stage_path(t["stage"], lang), icon(STAGE_ICON[t["stage"]], "ico ico--sm"), esc(S["name"]), self.badges(t, T), esc(t["name"]),
             esc(T["tAbout"]), esc(desc),
             esc(t["url"]), rel, esc(T["visit"]), icon("arrow", "ico ico--sm"), tg, esc(T["tNote"]),
             esc(T["tStage"]), esc(S["name"]), esc(T["tPrice"]), esc(price_text(t, lang, T)),
             esc(T["tApi"]), esc(T["yes"] if t["api"] else T["no"]), esc(T["tOss"]), esc(T["yes"] if t["oss"] else T["no"]),
             self.tip_box(lang, t["stage"]),
             esc(T["tClaim"]), esc(T["tClaimText"]), claim, esc(T["tUpgrade"]),
             extra, esc(T["tSimilar"]), "".join(self.card(o, lang) for o in similar), home_path(lang), esc(T["back"]))
        body += self.footer(lang)
        self.write(tool_path(t["id"], lang), self.head(lang, title, desc, tool_path(t["id"], lang), alt, jsonld), body)

    def data_js(self, lang):
        T = self.i18n[lang]
        data = {
            "lang": lang,
            "t": {k: T[k] for k in ("found", "visit", "details", "own", "leaders", "apiBadge", "ossBadge", "prices", "fHintGh", "fHintMail",
                                    "errRequired", "errUrl", "errEmail", "fCopied", "fCopy", "plans")},
            "stages": {k: T["stages"][k]["name"] for k in STAGES},
            "stageIcon": STAGE_ICON,
            "icons": {k: ICONS[k] for k in sorted(set(STAGE_ICON.values()) | {"star", "plug", "code"})},
            "paths": {"tool": prefix(lang) + "/t/", "stage": prefix(lang) + "/stage/"},
            "config": {"email": self.cfg.get("contact_email", ""), "issues": self.cfg.get("github_issues", "")},
            "tools": [{"id": t["id"], "name": t["name"], "stage": t["stage"], "price": t["price"],
                       "priceText": price_text(t, lang, T), "api": t["api"], "oss": t["oss"], "own": bool(t.get("own")),
                       "top": bool(t.get("featured")),
                       "url": t["url"], "desc": t["desc_" + lang]} for t in self.all],
        }
        js = "/* generated by build_site.py - do not edit */\nwindow.CF=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
        with open(os.path.join(ROOT, "assets/data-%s.js" % lang), "w", encoding="utf-8") as f:
            f.write(js)
        return hashlib.sha1(js.encode("utf-8")).hexdigest()[:10]

    def sitemap(self):
        urls = []
        groups = [{l: home_path(l) for l in LANGS}, {l: guide_path(l) for l in LANGS}]
        groups += [{l: stage_path(s, l) for l in LANGS} for s in STAGES]
        groups += [{l: stack_path(s["id"], l) for l in LANGS} for s in self.stacks]
        groups += [{l: coll_path(c["id"], l) for l in LANGS} for c in self.colls]
        groups += [{l: tool_path(t["id"], l) for l in LANGS} for t in self.all]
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
            self.guide(l)
            for s in STAGES:
                self.stage(s, l)
            for s in self.stacks:
                self.stack(s, l)
            for c in self.colls:
                self.collection(c, l)
            for t in self.all:
                self.tool(t, l)
        self.sitemap()
        for d in ("stage", "stack", "best", "t", GUIDE, "ru", "uk"):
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
    cyr = re.compile("[\u0400-\u04ff]")
    bad = [k for k, v in site.files.items() if not k.startswith(("ru/", "uk/")) and k.endswith(".html") and cyr.search(v)]
    if bad:
        print("Cyrillic found in EN pages:", bad[:5])
        sys.exit(1)
    print("Built %d files for %s (%d tools, %d stacks, %d collections)" % (n, site.site_url, len(site.all), len(site.stacks), len(site.colls)))


if __name__ == "__main__":
    main()
