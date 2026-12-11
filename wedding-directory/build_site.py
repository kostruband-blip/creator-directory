#!/usr/bin/env python3
"""WedWonders static site generator (stdlib only).

Reads vendors.json + ideas.json + i18n.json + site.json and writes:
  index.html, ru/index.html, uk/index.html          - home page (prerendered catalog)
  ideas/<cat>/index.html  (+ ru/, uk/ prefixes)      - idea pages with prices, tips and vendors
  v/<id>/index.html       (+ ru/, uk/ prefixes)      - one page per vendor
  assets/data-<lang>.js                              - data for the interactive catalog
  sitemap.xml, robots.txt
Run:  python build_site.py        (SITE_URL env overrides site.json)
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.dirname(ROOT))  # repo root, for core/ (after ROOT: the root has its own validate_tools.py)
from core.html import esc, icon_factory  # noqa: E402
from core.site import LANGS, BaseSite, home_path, prefix  # noqa: E402

PLAN_RANK = {"top": 0, "fast": 1, "free": 2}
SYMBOL = {"USD": "$", "GBP": "\u00a3", "EUR": "\u20ac", "AUD": "A$"}

ICONS = {
    "magnet": '<path d="M6 3v8a6 6 0 0 0 12 0V3h-4v8a2 2 0 0 1-4 0V3z"/><path d="M6 7h4M14 7h4"/>',
    "spark": '<path d="M12 2v5M12 17v5M2 12h5M17 12h5M5 5l3.5 3.5M15.5 15.5 19 19M19 5l-3.5 3.5M8.5 15.5 5 19"/>',
    "phone": '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2"/>',
    "camera": '<path d="M4 8h3l2-3h6l2 3h3a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13.5" r="3.5"/>',
    "brush": '<path d="M14.5 4.5 19.5 9.5 11 18l-5-5z"/><path d="M6 13c-2 0-3 1.5-3 3.5S2 20 2 20s3.5 1 5.5-1S9 16 6 13"/>',
    "flower": '<circle cx="12" cy="9" r="2.5"/><path d="M12 6.5C12 3 15 3 15 5.5S12 9 12 9M12 6.5C12 3 9 3 9 5.5S12 9 12 9M14.5 9c3.5 0 3.5 3 1 3S12 9 12 9M9.5 9C6 9 6 12 8.5 12S12 9 12 9M12 11.5V21M12 17c-2-2-4-2-5-1M12 15c2-2 4-2 5-1"/>',
    "pin": '<path d="M12 21s-6-5.5-6-11a6 6 0 0 1 12 0c0 5.5-6 11-6 11z"/><circle cx="12" cy="10" r="2.2"/>',
    "heart": '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>',
    "arrow": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "check": '<path d="M5 12.5 10 17 19 7"/>',
}


icon = icon_factory(ICONS)


def fmt_num(n, lang):
    if isinstance(n, float) and not n.is_integer():
        s = ("%.2f" % n)
        return s if lang == "en" else s.replace(".", ",")
    s = "{:,}".format(int(n))
    return s if lang == "en" else s.replace(",", "\u00a0")


def fmt_price(p, lang, T):
    if not p:
        return T["onRequest"]
    num = fmt_num(p["amount"], lang)
    cur = p["currency"]
    if cur == "UAH":
        val = ("UAH " + num) if lang == "en" else (num + "\u00a0\u0433\u0440\u043d")
    elif cur in SYMBOL:
        val = SYMBOL[cur] + num
    else:  # AED, PLN, CZK, ...: the ISO code reads clearly in every language
        val = cur + " " + num
    out = T["from"] + " " + val
    if p.get("unit"):
        out += " " + T["unit"][p["unit"]]
    return out


def place(v, lang, T):
    country = T["country"].get(v["country"], v["country"])
    city = city_l(v, T)
    return (city + ", " + country) if city else country


def city_l(v, T):
    return T.get("places", {}).get(v["city"], v["city"])


def idea_path(cat, lang):
    return prefix(lang) + "/ideas/" + cat + "/"


def vendor_path(vid, lang):
    return prefix(lang) + "/v/" + vid + "/"


# RU / UK pages are read mostly in Ukraine and nearby countries: local vendors first, then the ones that work
# online or ship everywhere (INT / EU), then the countries close to the RU / UK audience, then the rest.
# Paid "top" / "fast" and featured cards still come first (that is what the placement plans promise). EN keeps
# the plain order.
LOCAL_FIRST = {"ru", "uk"}
NEAR = {"PL", "MD", "CZ", "SK", "DE", "AT", "LT", "LV", "EE", "GE", "KZ", "AM", "AZ", "IL", "CY", "RO", "BG"}


def local_rank(v):
    c = v["country"]
    return 0 if c == "UA" else 1 if c in ("INT", "EU") else 2 if c in NEAR else 3


def sort_vendors(vendors, cat_order, plan, lang="en"):
    local = lang in LOCAL_FIRST
    return sorted(vendors, key=lambda v: (not v.get("featured"), PLAN_RANK.get(plan(v), 2),
                                          local_rank(v) if local else 0,
                                          cat_order.index(v["cat"]), v["name"].lower()))


class Site(BaseSite):
    THEME_COLOR = "#fbf6f2"
    GENERATED_DIRS = ("ideas", "v", "ru", "uk")
    DATA_VAR = "WD"

    def __init__(self):
        super().__init__(ROOT)
        self.vendors = self.load("vendors.json")["vendors"]
        self.updated = self.load("vendors.json").get("updated", "")
        self.cats = self.load("ideas.json")["categories"]
        self.cat_order = [c["id"] for c in self.cats]
        self.cat_by_id = {c["id"]: c for c in self.cats}
        self.vendors = sort_vendors(self.vendors, self.cat_order, self.money.plan)
        self.by_lang = {l: sort_vendors(self.vendors, self.cat_order, self.money.plan, l) for l in LANGS}

    # ---------- shared pieces ----------
    def cat_name(self, cat, lang):
        return self.cat_by_id[cat]["name_" + lang]

    def header(self, lang, alt_paths):
        T = self.i18n[lang]
        h = home_path(lang)
        langs = self.lang_switch(lang, alt_paths)
        return (
            '<a class="skip-link" href="%s#vendors">%s</a>\n'
            '<header class="header"><div class="container header__inner">'
            '<a class="logo" href="%s">%s<span><b>Wed</b>Wonders</span></a>'
            '<nav class="nav" aria-label="Main"><a href="%s#ideas">%s</a><a href="%s#vendors">%s</a>'
            '<a class="nav__cta" href="%s#add">%s</a></nav>'
            '<div class="lang" role="group" aria-label="Language">%s</div>'
            '</div></header>\n'
        ) % (h, esc(T["skip"]), h, icon("heart", "logo__mark"), h, esc(T["navIdeas"]), h, esc(T["navVendors"]),
             h, esc(T["navAdd"]), langs)

    def footer(self, lang):
        T = self.i18n[lang]
        links = " ".join('<a href="%s">%s</a>' % (idea_path(c["id"], lang), esc(c["name_" + lang])) for c in self.cats)
        return ('<footer class="footer"><div class="container">'
                '<nav class="footer__ideas" aria-label="%s">%s</nav>'
                '<p>%s</p>%s<p class="footer__meta">%s: %s &middot; &copy; 2026 WedWonders</p>'
                '</div></footer>\n') % (esc(T["navIdeas"]), links, esc(T["footer"]), self.affiliate_note(lang, self.vendors),
                                        esc(T["updated"]), esc(self.updated))

    def card(self, v, lang, heading="h3"):
        T = self.i18n[lang]
        cat = self.cat_by_id[v["cat"]]
        cls = "card"
        badge = ""
        plan = self.money.plan(v)
        href, rel = self.money.outbound(v, "noopener nofollow")
        if plan == "top" or v.get("featured"):
            cls += " card--top"
            badge = '<span class="badge badge--top">%s</span>' % esc(T["top"] if plan == "top" else T["featured"])
        elif plan == "fast":
            badge = '<span class="badge badge--ok">%s%s</span>' % (icon("check", "ico ico--sm"), esc(T["verified"]))
        lvl = v["price_level"]
        lvl_html = '<span class="lvl" title="%s">%s</span>' % (esc(T["level"][str(lvl)]), "$" * lvl) if lvl else ""
        return (
            '<article class="%s" data-cat="%s" data-country="%s" data-level="%d">'
            '<div class="card__top"><span class="chip chip--%s">%s%s</span>%s</div>'
            '<%s class="card__name"><a href="%s">%s</a></%s>'
            '<p class="card__place">%s%s</p>'
            '<p class="card__desc">%s</p>'
            '<div class="card__foot"><span class="price">%s</span>%s</div>'
            '<div class="card__actions"><a class="btn btn--primary" href="%s" target="_blank" rel="%s">%s</a>'
            '<a class="btn btn--ghost" href="%s">%s</a></div>'
            '</article>'
        ) % (cls, v["cat"], v["country"], lvl, v["cat"], icon(cat["icon"], "ico ico--sm"), esc(cat["name_" + lang]), badge,
             heading, vendor_path(v["id"], lang), esc(v["name"]), heading,
             icon("pin", "ico ico--sm"), esc(place(v, lang, T)), esc(v["desc_" + lang]),
             esc(fmt_price(v["price"], lang, T)), lvl_html,
             esc(href), rel, esc(self.money.visit_label(v, lang, T["visit"])), vendor_path(v["id"], lang), esc(T["details"]))

    def apply_dialog(self, lang):
        T = self.i18n[lang]
        cat_opts = "".join('<option value="%s">%s</option>' % (c["id"], esc(c["name_" + lang])) for c in self.cats)
        plan_opts = "".join('<option value="%s">%s — %s</option>' % (p["id"], esc(p["name"]), esc(p["price"])) for p in T["plans"])
        def fld(fid, label, ph, typ="text", req=True, extra=""):
            return ('<label class="field"><span class="field__label">%s</span>'
                    '<input id="%s" name="%s" type="%s" placeholder="%s"%s%s></label>') % (
                esc(label), fid, fid, typ, esc(ph), " required" if req else "", extra)
        return (
            '<dialog id="applyDlg" class="dlg" aria-labelledby="applyTitle"><form id="applyForm" class="dlg__body" novalidate>'
            '<h2 id="applyTitle" class="dlg__title">%s</h2>'
            '<label class="field"><span class="field__label">%s</span><select id="fPlan" name="fPlan">%s</select></label>'
            '%s'
            '<label class="field"><span class="field__label">%s</span><select id="fCat" name="fCat">%s</select></label>'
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
             esc(T["fCat"]), cat_opts,
             fld("fCountry", T["fCountry"], T["phCountry"], req=False), fld("fCity", T["fCity"], T["phCity"], req=False),
             fld("fUrl", T["fUrl"], T["phUrl"], "url"),
             esc(T["fDesc"]), esc(T["phDesc"]),
             fld("fEmail", T["fEmail"], T["phEmail"], "email"),
             esc(T["fCancel"]), esc(T["fCopy"]), esc(T["fSend"]))

    # ---------- pages ----------
    def home(self, lang):
        T = self.i18n[lang]
        alt = {l: home_path(l) for l in LANGS}
        countries = sorted({v["country"] for v in self.vendors if v["country"] not in ("INT", "EU")})
        n, c = len(self.vendors), len(countries)
        ideas = "".join(
            '<a class="idea" href="%s"><span class="idea__ico">%s</span><h3 class="idea__name">%s</h3>'
            '<p class="idea__text">%s</p><span class="idea__more">%s %s</span>'
            '<span class="idea__count">%d</span></a>' % (
                idea_path(cat["id"], lang), icon(cat["icon"]), esc(cat["name_" + lang]), esc(cat["tagline_" + lang]),
                esc(T["explore"]), icon("arrow", "ico ico--sm"), sum(1 for v in self.vendors if v["cat"] == cat["id"]))
            for cat in self.cats)
        chips = '<button type="button" class="fchip" data-cat="all" aria-pressed="true">%s <span>%d</span></button>' % (esc(T["allCats"]), n)
        chips += "".join('<button type="button" class="fchip" data-cat="%s" aria-pressed="false">%s <span>%d</span></button>' % (
            cat["id"], esc(cat["name_" + lang]), sum(1 for v in self.vendors if v["cat"] == cat["id"])) for cat in self.cats)
        all_c = sorted({v["country"] for v in self.vendors}, key=lambda k: T["country"].get(k, k))
        c_opts = '<option value="all">%s</option>' % esc(T["allCountries"]) + "".join(
            '<option value="%s">%s (%d)</option>' % (k, esc(T["country"].get(k, k)), sum(1 for v in self.vendors if v["country"] == k)) for k in all_c)
        p_opts = '<option value="all">%s</option>' % esc(T["allPrices"]) + "".join(
            '<option value="%s">%s</option>' % (k, esc(T["level"][k])) for k in ("1", "2", "3", "0"))
        cards = "".join(self.card(v, lang) for v in self.by_lang[lang])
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
            {"@context": "https://schema.org", "@type": "WebSite", "name": "WedWonders", "url": self.site_url + home_path(lang),
             "inLanguage": lang, "description": T["metaDesc"]},
            {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in T["faq"]]},
        ]
        body = (
            '<body class="page-home">\n' + self.header(lang, alt) +
            '<main>'
            '<section class="hero"><div class="container">'
            '<h1 class="hero__title">%s</h1><p class="hero__sub">%s</p>'
            '<form class="search" role="search" action="#vendors" onsubmit="return false">'
            '<label class="visually-hidden" for="q">%s</label>'
            '<input id="q" class="search__input" type="search" placeholder="%s" autocomplete="off"></form>'
            '</div></section>'
            '<section id="ideas" class="section"><div class="container">'
            '<h2 class="section__title">%s</h2><p class="section__sub">%s</p><div class="ideas">%s</div>'
            '</div></section>'
            '<section id="vendors" class="section section--alt"><div class="container">'
            '<h2 class="section__title">%s</h2>'
            '<div class="filters"><div class="fchips" role="group" aria-label="%s">%s</div>'
            '<div class="fselects"><label class="fsel"><span>%s</span><select id="fCountrySel">%s</select></label>'
            '<label class="fsel"><span>%s</span><select id="fPriceSel">%s</select></label></div></div>'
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
        ) % (esc(T["heroTitle"]), esc(T["heroSub"].replace("{n}", str(n)).replace("{c}", str(c))),
             esc(T["searchLabel"]), esc(T["searchPh"]),
             esc(T["ideasTitle"]), esc(T["ideasSub"]), ideas,
             esc(T["vendorsTitle"]), esc(T["filterCat"]), chips,
             esc(T["filterCountry"]), c_opts, esc(T["filterPrice"]), p_opts,
             esc(T["found"].replace("{n}", str(n)).replace("{total}", str(n))), cards,
             esc(T["empty"]), esc(T["reset"]),
             esc(T["addTitle"]), esc(T["addSub"]), " tiers--single" if len(T["plans"]) == 1 else "", plans, esc(T["payNote"]),
             esc(T["faqTitle"]), faq)
        body += self.apply_dialog(lang) + self.footer(lang)
        body += ('<script src="/assets/data-%s.js?v=%s"></script>\n<script src="/assets/app.js?v=%s"></script>\n</body>\n</html>\n') % (
            lang, self.data_versions[lang], self.asset_version("assets/app.js"))
        page = self.head(lang, T["title"], T["metaDesc"], home_path(lang), alt, jsonld) + body
        self.files[home_path(lang).lstrip("/") + "index.html"] = page

    def idea(self, cat, lang):
        T = self.i18n[lang]
        cid = cat["id"]
        vs = [v for v in self.by_lang[lang] if v["cat"] == cid]
        alt = {l: idea_path(cid, l) for l in LANGS}
        name = cat["name_" + lang]
        title = T["iTitle"].replace("{cat}", name).replace("{n}", str(len(vs)))
        desc = cat["tagline_" + lang] + " " + cat["price_" + lang]
        tips = "".join("<li>%s%s</li>" % (icon("check", "ico ico--sm"), esc(t)) for t in cat["tips_" + lang])
        others = "".join('<a class="idea idea--mini" href="%s"><span class="idea__ico">%s</span><span class="idea__name">%s</span></a>' % (
            idea_path(o["id"], lang), icon(o["icon"]), esc(o["name_" + lang])) for o in self.cats if o["id"] != cid)
        jsonld = [
            {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": T["home"], "item": self.site_url + home_path(lang)},
                {"@type": "ListItem", "position": 2, "name": name, "item": self.site_url + idea_path(cid, lang)}]},
            {"@context": "https://schema.org", "@type": "ItemList", "name": name, "numberOfItems": len(vs),
             "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": self.site_url + vendor_path(v["id"], lang), "name": v["name"]}
                                 for i, v in enumerate(vs)]},
        ]
        body = (
            '<body class="page-idea">\n' + self.header(lang, alt) +
            '<main><div class="container">'
            '<nav class="crumbs" aria-label="Breadcrumb"><a href="%s">%s</a> / <span>%s</span></nav>'
            '<header class="idea-hero"><span class="idea-hero__ico">%s</span><h1>%s</h1><p class="idea-hero__tag">%s</p></header>'
            '<div class="idea-body"><section><h2>%s</h2><p>%s</p></section>'
            '<aside class="idea-side"><h2>%s</h2><p>%s</p><h2>%s</h2><ul class="tips">%s</ul></aside></div>'
            '<section class="section-in"><h2>%s</h2><div class="grid">%s</div></section>'
            '<section class="section-in"><h2>%s</h2><div class="ideas ideas--mini">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s#vendors">%s</a></p>'
            '</div></main>\n'
        ) % (home_path(lang), esc(T["home"]), esc(name), icon(cat["icon"]), esc(name), esc(cat["tagline_" + lang]),
             esc(T["iWhat"]), esc(cat["idea_" + lang]), esc(T["iPrice"]), esc(cat["price_" + lang]), esc(T["iTips"]), tips,
             esc(T["iVendors"]), "".join(self.card(v, lang) for v in vs),
             esc(T["iOther"]), others, home_path(lang), esc(T["vBack"]))
        body += self.footer(lang) + "</body>\n</html>\n"
        self.files[idea_path(cid, lang).lstrip("/") + "index.html"] = self.head(lang, title, desc, idea_path(cid, lang), alt, jsonld) + body

    def vendor(self, v, lang):
        T = self.i18n[lang]
        alt = {l: vendor_path(v["id"], l) for l in LANGS}
        cat = self.cat_by_id[v["cat"]]
        cname = cat["name_" + lang]
        where = place(v, lang, T)
        title = T["vTitle"].replace("{name}", v["name"]).replace("{cat}", cname).replace("{place}", where)
        desc = v["desc_" + lang]
        same = [o for o in self.by_lang[lang] if o["cat"] == v["cat"] and o["id"] != v["id"]]
        same.sort(key=lambda o: (o["country"] != v["country"],))
        similar = "".join(self.card(o, lang) for o in same[:6])
        claim = self.claim_link(lang, v["id"])
        href, rel = self.money.outbound(v, "noopener nofollow")
        biz = {"@context": "https://schema.org", "@type": "LocalBusiness", "name": v["name"], "url": v["url"] or self.site_url + vendor_path(v["id"], lang),
               "description": v["desc_en"] if lang == "en" else desc,
               "address": {"@type": "PostalAddress", "addressCountry": v["country"] if len(v["country"]) == 2 and v["country"] != "EU" else None}}
        if v["city"]:
            biz["areaServed"] = v["city"]
        if not biz["address"]["addressCountry"]:
            del biz["address"]
        if v["price"]:
            biz["priceRange"] = "$" * max(1, v["price_level"])
        jsonld = [biz, {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": T["home"], "item": self.site_url + home_path(lang)},
            {"@type": "ListItem", "position": 2, "name": cname, "item": self.site_url + idea_path(v["cat"], lang)},
            {"@type": "ListItem", "position": 3, "name": v["name"], "item": self.site_url + vendor_path(v["id"], lang)}]}]
        body = (
            '<body class="page-vendor">\n' + self.header(lang, alt) +
            '<main><div class="container">'
            '<nav class="crumbs" aria-label="Breadcrumb"><a href="%s">%s</a> / <a href="%s">%s</a> / <span>%s</span></nav>'
            '<article class="vendor"><div class="vendor__main">'
            '<span class="chip chip--%s">%s%s</span><h1 class="vendor__name">%s</h1>'
            '<p class="vendor__place">%s%s</p>'
            '<h2>%s</h2><p class="vendor__desc">%s</p>'
            '<p><a class="btn btn--primary btn--lg" href="%s" target="_blank" rel="%s">%s %s</a></p>'
            '<p class="vendor__note">%s</p></div>'
            '<aside class="vendor__side"><dl class="facts">'
            '<dt>%s</dt><dd><a href="%s">%s</a></dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd></dl>'
            '<div class="claim"><h2>%s</h2><p>%s</p><a class="btn btn--ghost" href="%s">%s</a>%s</div></aside>'
            '</article>'
            '<section class="section-in"><h2>%s</h2><div class="grid">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s">%s</a></p>'
            '</div></main>\n'
        ) % (home_path(lang), esc(T["home"]), idea_path(v["cat"], lang), esc(cname), esc(v["name"]),
             v["cat"], icon(cat["icon"], "ico ico--sm"), esc(cname), esc(v["name"]),
             icon("pin", "ico ico--sm"), esc(where),
             esc(T["vAbout"]), esc(desc),
             esc(href), rel, esc(self.money.visit_label(v, lang, T["visit"])), icon("arrow", "ico ico--sm"), esc(T["vNote"]),
             esc(T["vCat"]), idea_path(v["cat"], lang), esc(cname), esc(T["vLocation"]), esc(where),
             esc(T["vPrice"]), esc(fmt_price(v["price"], lang, T)),
             esc(T["vClaim"]), esc(T["vClaimText"]), claim, esc(T["vUpgrade"]), self.pay_buttons(v, lang),
             esc(T["vSimilar"]), similar, idea_path(v["cat"], lang), esc(T["vBack"]))
        body += self.footer(lang) + "</body>\n</html>\n"
        self.files[vendor_path(v["id"], lang).lstrip("/") + "index.html"] = self.head(lang, title, desc, vendor_path(v["id"], lang), alt, jsonld) + body

    def data_js(self, lang):
        T = self.i18n[lang]
        data = {
            "lang": lang,
            "t": {k: T[k] for k in ("found", "empty", "from", "unit", "onRequest", "visit", "details", "featured", "top", "verified",
                                    "level", "country", "fHintGh", "fHintMail", "errRequired", "errUrl", "errEmail", "fCopied", "fCopy", "plans")},
            "cats": [{"id": c["id"], "name": c["name_" + lang], "icon": c["icon"]} for c in self.cats],
            "icons": {k: ICONS[k] for k in ("magnet", "spark", "phone", "camera", "brush", "flower", "pin", "check")},
            "paths": {"vendor": prefix(lang) + "/v/"},
            "config": {"email": self.cfg.get("contact_email", ""), "issues": self.cfg.get("github_issues", "")},
            "vendors": [{"id": v["id"], "name": v["name"], "cat": v["cat"], "country": v["country"], "city": city_l(v, T), "city0": v["city"],
                         "url": v["url"], "price": v["price"], "level": v["price_level"], "desc": v["desc_" + lang],
                         "featured": bool(v.get("featured")), "plan": self.money.plan(v), **self.money.data_fields(v, lang)}
                        for v in self.by_lang[lang]],
        }
        return self.write_data_js(lang, data)

    def sitemap(self):
        groups = [{l: home_path(l) for l in LANGS}]
        groups += [{l: idea_path(c["id"], l) for l in LANGS} for c in self.cats]
        groups += [{l: vendor_path(v["id"], l) for l in LANGS} for v in self.vendors]
        super().sitemap(groups, self.updated)

    def build(self):
        self.data_versions = {l: self.data_js(l) for l in LANGS}
        for l in LANGS:
            self.home(l)
            for c in self.cats:
                self.idea(c, l)
            for v in self.vendors:
                self.vendor(v, l)
        self.sitemap()
        return self.write_files()


def main():
    sys.path.insert(0, ROOT)
    from validate_vendors import validate
    errors = validate()
    if errors:
        print("vendors.json is invalid:\n  " + "\n  ".join(errors))
        sys.exit(1)
    site = Site()
    n = site.build()
    # EN pages must stay 100% Latin
    bad = site.cyrillic_en_pages()
    if bad:
        print("Cyrillic found in EN pages:", bad[:5])
        sys.exit(1)
    print("Built %d files for %s (%d vendors, %d ideas)" % (n, site.site_url, len(site.vendors), len(site.cats)))


if __name__ == "__main__":
    main()
