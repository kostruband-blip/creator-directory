#!/usr/bin/env python3
"""TaleNook static site generator (stdlib only).

Reads tales.json + collections.json + i18n.json + site.json and writes:
  index.html, ru/index.html, uk/index.html         - home page (prerendered catalog)
  best/<id>/index.html   (+ ru/, uk/ prefixes)      - collection pages ("Fairy tales in Ukrainian", ...)
  t/<id>/index.html      (+ ru/, uk/ prefixes)      - one page per resource
  classes/index.html, classes/<id>/index.html (+ ru/, uk/) - online classes (classes.json, ex-KiddoLearn Online);
                                                    their collections live under best/ too
  games/index.html       (+ ru/, uk/)               - learning games (tales.json entries with "section": "games")

Own products ("own": true) never take over a list: at most OWN_TOP of them lead the tales catalog and each
collection, the rest stand in the normal order. Which ones lead: own_rank.json (Metrika visits, written daily by
core/own_apps.py --rank); without visits the owner's order in tales.json (games: the newest first). Learning games (the Skazki factory apps) live in their own section,
not among the fairy tales.
  assets/data-<lang>.js                             - data for the interactive catalog
  sitemap.xml, robots.txt
Run:  python build_site.py        (SITE_URL env overrides site.json)
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.append(os.path.dirname(ROOT))  # repo root, for core/ (after ROOT: the root has its own validate_tools.py)
from core.html import esc, icon_factory  # noqa: E402
from core.site import LANGS, BaseSite, home_path, prefix  # noqa: E402
from validate_tales import AGES, SUBJECTS, class_matches, matches, validate  # noqa: E402

PLAN_RANK = {"top": 0, "fast": 1, "free": 2}
OWN_TOP = 2        # own products on top of the tales catalog and of each collection (the owner's choice, 2026-12-14)
HOME_GAMES = 3     # learning games shown on the home page (one row); all of them on games/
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
    "music": '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
    "code": '<path d="m8 7-5 5 5 5M16 7l5 5-5 5M14 4l-4 16"/>',
    "layers": '<path d="m12 3 9 5-9 5-9-5z"/><path d="m3 13 9 5 9-5"/>',
    "palette": '<path d="M12 3a9 9 0 1 0 0 18c1.1 0 1.6-.8 1.6-1.6 0-.9-.7-1.3-.7-2.2 0-.9.7-1.6 1.6-1.6H17a4 4 0 0 0 4-4c0-4.7-4-8.6-9-8.6z"/><path d="M7.5 11h.01M10 7.5h.01M14.5 7.5h.01"/>',
}
SUBJECT_ICON = {"coding": "code", "math": "layers", "english": "globe", "chess": "shield", "art": "palette"}


icon = icon_factory(ICONS)


def coll_path(cid, lang):
    return prefix(lang) + "/best/" + cid + "/"


def tale_path(tid, lang):
    return prefix(lang) + "/t/" + tid + "/"


def games_path(lang):
    return prefix(lang) + "/games/"


def classes_path(lang):
    return prefix(lang) + "/classes/"


def class_path(cid, lang):
    return prefix(lang) + "/classes/" + cid + "/"


def plural(n, forms, lang):
    """'41 ресурс' / '27 шкіл' / '3 schools': forms = [one, few, many] (ru/uk) or [one, many] (en)."""
    if lang == "en" or len(forms) == 2:
        return "%d %s" % (n, forms[0] if n == 1 else forms[-1])
    if n % 10 == 1 and n % 100 != 11:
        w = forms[0]
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        w = forms[1]
    else:
        w = forms[2]
    return "%d %s" % (n, w)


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


def own_tiebreak(t):
    """Equal visits: the newest learning game first; other own products keep their order in tales.json."""
    return -int(t["added_at"].replace("-", "")) if t.get("section") == "games" else 0


def sort_tales(tales, lang, plan, own_key=None, own_top=OWN_TOP):
    """Paid "top" cards first (their order from tales.json), then at most own_top own products (own_key: Metrika
    visits, then the newest), then everything else: editor's picks, the page language, type, name. The other own
    products stand among the rest as ordinary cards would (they keep their frame, not their place)."""
    order = {t["id"]: i for i, t in enumerate(tales)}
    own = sorted((t for t in tales if t.get("own")), key=own_key or (lambda t: order[t["id"]]))
    lead = own[:own_top]
    lead_ids = {t["id"] for t in lead}

    def key(t):
        p = "free" if t.get("own") else plan(t)
        featured = bool(t.get("featured")) and not t.get("own")
        return (p != "top", not featured, lang not in t["langs"], PLAN_RANK.get(p, 2), order[t["id"]] if p == "top" else 0,
                TYPE_ORDER.index(t["type"]), t["name_en"].lower())
    rest = sorted((t for t in tales if t["id"] not in lead_ids), key=key)
    paid = [t for t in rest if not t.get("own") and plan(t) == "top"]
    return paid + lead + [t for t in rest if t not in paid]


class Site(BaseSite):
    THEME_COLOR = "#f7f6fd"
    GENERATED_DIRS = ("best", "t", "classes", "games", "ru", "uk")
    DATA_VAR = "TN"

    def __init__(self):
        super().__init__(ROOT)
        data = self.load("tales.json")
        self.all = data["tales"]
        self.updated = data.get("updated", "")
        self.colls = self.load("collections.json")["collections"]
        self.rank = self.load_rank()
        index = {t["id"]: i for i, t in enumerate(self.all)}
        # own products: by Metrika visits (own_rank.json); without visits games go newest first, the other own
        # products keep the owner's order from tales.json (Лунные сказки first)
        self.own_key = lambda t: (self.rank.get(t["id"], len(self.rank)), own_tiebreak(t), index[t["id"]])
        self.games = sorted((t for t in self.all if t.get("section") == "games"), key=self.own_key)
        self.tales = [t for t in self.all if t.get("section") != "games"]
        self.more_own = sorted((t for t in self.tales if t.get("own")), key=self.own_key)
        self.sorted = {l: self.arrange(self.tales, l) for l in LANGS}
        cdata = self.load("classes.json")
        self.ccolls = cdata["collections"]
        self.classes = sorted(cdata["classes"], key=lambda x: (
            PLAN_RANK.get(self.money.plan(x), 2), not x.get("featured"), SUBJECTS.index(x["subject"]), x["name"].lower()))
        self.updated = max(self.updated, cdata.get("updated", ""))

    def load_rank(self):
        """{id: place} from own_rank.json ({"order": [ids, most visited first]}); {} when absent or broken."""
        try:
            with open(os.path.join(ROOT, "own_rank.json"), encoding="utf-8") as f:
                order = json.load(f).get("order") or []
        except (OSError, ValueError, AttributeError):
            return {}
        return {tid: i for i, tid in enumerate(x for x in order if isinstance(x, str))}

    def arrange(self, tales, lang):
        return sort_tales(tales, lang, self.money.plan, self.own_key)

    def coll_classes(self, c):
        return [x for x in self.classes if class_matches(x, c["rule"])]

    def coll_tales(self, c, lang):
        return self.arrange([t for t in self.tales if matches(t, c["rule"])], lang)

    # ---------- shared pieces ----------
    def header(self, lang, alt_paths):
        T = self.i18n[lang]
        h = home_path(lang)
        langs = self.lang_switch(lang, alt_paths)
        return (
            '<a class="skip-link" href="%s#sections">%s</a>\n'
            '<header class="header"><div class="container header__inner">'
            '<a class="logo" href="%s">%s<span class="logo__text"><span>Tale<b>Nook</b></span><small class="logo__sub">%s</small></span></a>'
            '<nav class="nav" aria-label="Main"><a href="%s#tales">%s</a><a href="%s">%s</a><a href="%s">%s</a><a href="%s#best">%s</a>'
            '<a class="nav__cta" href="%s#add">%s</a></nav>'
            '<div class="lang" role="group" aria-label="Language">%s</div>'
            '</div></header>\n'
        ) % (h, esc(T["skip"]), h, icon("moon", "logo__mark"), esc(T["classes"]["tagline"]), h, esc(T["navTales"]),
             games_path(lang), esc(T["games"]["nav"]), classes_path(lang), esc(T["classes"]["nav"]), h, esc(T["navBest"]),
             h, esc(T["navAdd"]), langs)

    def footer(self, lang):
        T = self.i18n[lang]
        links = " ".join('<a href="%s">%s</a>' % (coll_path(c["id"], lang), esc(c["name_" + lang])) for c in self.colls + self.ccolls)
        links += ' <a href="%s">%s</a>' % (classes_path(lang), esc(T["classes"]["h1"]))
        if self.games:
            links += ' <a href="%s">%s</a>' % (games_path(lang), esc(T["games"]["h1"]))
        return ('<footer class="footer"><div class="container">'
                '<nav class="footer__colls" aria-label="%s">%s</nav>'
                '<p>%s</p>%s<p class="footer__meta">%s: %s &middot; &copy; 2026 TaleNook</p>'
                '</div></footer>\n') % (esc(T["navBest"]), links, esc(T["footer"]), self.affiliate_note(lang, self.all + self.classes),
                                        esc(T["updated"]), esc(self.updated))

    def flags(self, t, T):
        out = ""
        if t.get("songs"):
            out += '<span class="flag flag--song">%s%s</span>' % (icon("music", "ico ico--sm"), esc(T["songsTag"]))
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
        plan = self.money.plan(t)
        href, rel = self.money.outbound(t, "noopener nofollow")
        if plan == "top" or t.get("featured"):
            cls += " card--top"
            badge = '<span class="badge badge--top">%s</span>' % esc(T["top"] if plan == "top" else T["featured"])
        elif plan == "fast":
            badge = '<span class="badge badge--ok">%s%s</span>' % (icon("check", "ico ico--sm"), esc(T["verified"]))
        return (
            '<article class="%s" data-type="%s">'
            '<div class="card__top"><span class="chip">%s%s</span>%s</div>'
            '<%s class="card__name"><a href="%s">%s</a></%s>'
            '<p class="card__meta"><span>%s%s</span><span>%s%s</span></p>'
            '<p class="card__desc">%s</p>'
            '<div class="card__foot"><span class="price">%s</span>%s</div>'
            '<div class="card__actions"><a class="btn btn--primary" href="%s" target="_blank" rel="%s">%s</a>'
            '<a class="btn btn--ghost" href="%s">%s</a></div>'
            '</article>'
        ) % (cls, t["type"], icon(TYPE_ICON[t["type"]], "ico ico--sm"), esc(T["types"][t["type"]]), badge,
             heading, tale_path(t["id"], lang), esc(display_name(t, lang)), heading,
             icon("smile", "ico ico--sm"), esc(age_range(t, T)), icon("globe", "ico ico--sm"), esc(lang_list(t, T)),
             esc(t["desc_" + lang]), esc(t["price_" + lang]), self.flags(t, T),
             esc(href), rel, esc(self.money.visit_label(t, lang, T["visit"])), tale_path(t["id"], lang), esc(T["details"]))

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
        type_opts += '<option value="classes">%s</option>' % esc(T["hub"]["formClasses"])  # online schools (classes.json)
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
            '<p class="hero__eyebrow">%s</p>'
            '<h1 class="hero__title">%s</h1><p class="hero__sub">%s</p>'
            '%s'
            '</div></section>'
            '<section id="best" class="section"><div class="container">'
            '<h2 class="section__title">%s</h2><p class="section__sub">%s</p><div class="colls">%s</div>'
            '</div></section>'
            '%s'
            '<section id="tales" class="section section--alt"><div class="container">'
            '<h2 class="section__title">%s</h2>'
            '<form class="search search--in" role="search" action="#tales" onsubmit="return false">'
            '<label class="visually-hidden" for="q">%s</label>'
            '<input id="q" class="search__input" type="search" placeholder="%s" autocomplete="off"></form>'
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
            '%s'
            '<section id="add" class="section section--alt"><div class="container">'
            '<h2 class="section__title">%s</h2><p class="section__sub">%s</p><div class="tiers%s">%s</div>'
            '<p class="paynote">%s</p></div></section>'
            '<section id="faq" class="section"><div class="container container--narrow">'
            '<h2 class="section__title">%s</h2><div class="faq">%s</div></div></section>'
            '</main>\n'
        ) % (esc(T["hub"]["eyebrow"]), esc(T["heroTitle"]), esc(T["heroSub"].replace("{n}", str(n))), self.hubs(lang),
             esc(T["bestTitle"]), esc(T["bestSub"]), colls, self.home_games(lang),
             esc(T["talesTitle"]), esc(T["searchLabel"]), esc(T["searchPh"]), esc(T["filterType"]), chips,
             esc(T["filterAge"]), a_opts, esc(T["filterLang"]), l_opts, esc(T["filterPrice"]), p_opts,
             esc(T["noAds"]), esc(T["offline"]),
             esc(T["found"].replace("{n}", str(n)).replace("{total}", str(n))), cards,
             esc(T["empty"]), esc(T["reset"]), self.home_classes(lang),
             esc(T["addTitle"]), esc(T["addSub"]), " tiers--single" if len(T["plans"]) == 1 else "", plans, esc(T["payNote"]),
             esc(T["faqTitle"]), faq)
        body += self.apply_dialog(lang) + self.footer(lang)
        body += ('<script src="/assets/data-%s.js?v=%s"></script>\n<script src="/assets/app.js?v=%s"></script>\n</body>\n</html>\n') % (
            lang, self.data_versions[lang], self.asset_version("assets/app.js"))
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
        game = t.get("section") == "games"
        if game:  # a learning game: the other games (and the interactive tales) are the similar ones
            others = [o for o in self.games + self.more_own if o["id"] != t["id"]]
        else:
            others = [o for o in self.sorted[lang] if o["id"] != t["id"]]
            others.sort(key=lambda o: (-len(langs & set(o["langs"])), o["type"] != t["type"]))
        similar = "".join(self.card(o, lang) for o in others[:6])
        in_colls = [] if game else [c for c in self.colls if matches(t, c["rule"])]
        section_href = games_path(lang) if game else home_path(lang) + "#tales"
        section_name = T["games"]["h1"] if game else T["navTales"]
        claim = self.claim_link(lang, t["id"])
        href, rel = self.money.outbound(t, "noopener nofollow")
        ads = {True: T["adsYes"], False: T["adsNo"], None: T["adsUnknown"]}[t["ads"]]
        orig = ""
        if lang == "en" and t["name"] != t["name_en"]:
            orig = '<p class="card__orig" lang="%s">%s</p>' % ("uk" if "uk" in t["langs"] else "ru", esc(t["name"]))
        lo, hi = AGES[min(AGES.index(a) for a in t["ages"])], AGES[max(AGES.index(a) for a in t["ages"])]
        work = {"@context": "https://schema.org", "@type": "CreativeWork", "name": name, "url": t["url"] or self.site_url + tale_path(t["id"], lang),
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
            '<nav class="crumbs" aria-label="Breadcrumb"><a href="%s">%s</a> / <a href="%s">%s</a> / <span>%s</span></nav>'
            '<article class="vendor"><div class="vendor__main">'
            '<span class="chip">%s%s</span><h1 class="vendor__name">%s</h1>%s'
            '<p class="vendor__place">%s%s &middot; %s</p>'
            '<h2>%s</h2><p class="vendor__desc">%s</p>'
            '<p><a class="btn btn--primary btn--lg" href="%s" target="_blank" rel="%s">%s %s</a></p>'
            '<p class="vendor__note">%s</p></div>'
            '<aside class="vendor__side"><dl class="facts">'
            '<dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd>'
            '<dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd></dl>'
            '<div class="claim"><h2>%s</h2><p>%s</p><a class="btn btn--ghost" href="%s">%s</a>%s</div></aside>'
            '</article>%s'
            '<section class="section-in"><h2>%s</h2><div class="grid">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s">%s</a></p>'
            '</div></main>\n'
        ) % (home_path(lang), esc(T["home"]), section_href, esc(section_name), esc(name),
             icon(TYPE_ICON[t["type"]], "ico ico--sm"), esc(tname), esc(name), orig,
             icon("smile", "ico ico--sm"), esc(ages), esc(lang_list(t, T)),
             esc(T["tAbout"]), esc(desc),
             esc(href), rel, esc(self.money.visit_label(t, lang, T["visit"])), icon("arrow", "ico ico--sm"), esc(T["tNote"]),
             esc(T["tType"]), esc(tname), esc(T["tAge"]), esc(ages), esc(T["tLang"]), esc(lang_list(t, T)),
             esc(T["tPrice"]), esc(t["price_" + lang]), esc(T["tAds"]), esc(ads),
             esc(T["tOffline"]), esc(T["offlineYes"] if t["offline"] else T["offlineNo"]),
             esc(T["tPlatforms"]), esc(", ".join(T["platforms"][p] for p in t["platforms"])),
             esc(T["tClaim"]), esc(T["tClaimText"]), claim, esc(T["tUpgrade"]), self.pay_buttons(t, lang),
             colls_html, esc(T["tSimilar"]), similar, section_href, esc(T["tBack"]))
        body += self.footer(lang) + "</body>\n</html>\n"
        self.files[tale_path(t["id"], lang).lstrip("/") + "index.html"] = self.head(lang, title, desc, tale_path(t["id"], lang), alt, jsonld) + body

    # ---------- online classes (classes.json) ----------
    def class_card(self, x, lang, heading="h3"):
        T, C = self.i18n[lang], self.i18n[lang]["classes"]
        plan = self.money.plan(x)
        href, rel = self.money.outbound(x, "noopener nofollow")
        cls, badge = "card card--class", ""
        if plan == "top":
            cls += " card--top"
            badge = '<span class="badge badge--top">%s</span>' % esc(T["top"])
        elif plan == "fast":
            badge = '<span class="badge badge--ok">%s%s</span>' % (icon("check", "ico ico--sm"), esc(T["verified"]))
        return (
            '<article class="%s">'
            '<div class="card__top"><span class="chip">%s%s</span>%s</div>'
            '<%s class="card__name"><a href="%s">%s</a></%s>'
            '<p class="card__meta"><span>%s%s: %s</span></p>'
            '<p class="card__desc">%s</p>'
            '<div class="card__actions"><a class="btn btn--primary" href="%s" target="_blank" rel="%s">%s</a>'
            '<a class="btn btn--ghost" href="%s">%s</a></div>'
            '</article>'
        ) % (cls, icon(SUBJECT_ICON[x["subject"]], "ico ico--sm"), esc(C["subjects"][x["subject"]]), badge,
             heading, class_path(x["id"], lang), esc(x["name"]), heading,
             icon("globe", "ico ico--sm"), esc(C["learnLabel"]), esc(C["learn"][x["learning_lang"]]),
             esc(x["desc_" + lang]), esc(href), rel, esc(self.money.visit_label(x, lang, T["visit"])),
             class_path(x["id"], lang), esc(T["details"]))

    def class_coll_tile(self, c, lang, mini=False):
        T = self.i18n[lang]
        if mini:
            return '<a class="coll coll--mini" href="%s"><span class="coll__ico">%s</span><span class="coll__name">%s</span></a>' % (
                coll_path(c["id"], lang), icon(c["icon"]), esc(c["name_" + lang]))
        return ('<a class="coll" href="%s"><span class="coll__ico">%s</span><h3 class="coll__name">%s</h3>'
                '<p class="coll__text">%s</p><span class="coll__more">%s %s</span><span class="coll__count">%d</span></a>') % (
            coll_path(c["id"], lang), icon(c["icon"]), esc(c["name_" + lang]), esc(c["intro_" + lang]),
            esc(T["explore"]), icon("arrow", "ico ico--sm"), len(self.coll_classes(c)))

    def classes_mini_tile(self, lang):
        return '<a class="coll coll--mini" href="%s"><span class="coll__ico">%s</span><span class="coll__name">%s</span></a>' % (
            classes_path(lang), icon("book"), esc(self.i18n[lang]["classes"]["h1"]))

    def hubs(self, lang):
        """Hero of the home page: the sections of the family hub, side by side (tales, online classes)."""
        H = self.i18n[lang]["hub"]
        G = self.i18n[lang]["games"]
        tiles = [("tales", home_path(lang) + "#tales", "moon", H["hubTalesTitle"], H["hubTalesText"],
                  plural(len(self.tales), H["talesForms"], lang), H["hubTalesCta"])]
        if self.games:
            tiles.append(("games", games_path(lang), "star", G["hubTitle"], G["hubText"],
                          plural(len(self.games), G["forms"], lang), G["hubCta"]))
        tiles.append(("classes", classes_path(lang), "book", H["hubClassesTitle"], H["hubClassesText"],
                      plural(len(self.classes), H["classesForms"], lang), H["hubClassesCta"]))
        return '<nav id="sections" class="hubs hubs--%d" aria-label="%s">%s</nav>' % (len(tiles), esc(H["hubsLabel"]), "".join(
            '<a class="hub hub--%s" href="%s"><span class="hub__ico">%s</span><span class="hub__title">%s</span>'
            '<span class="hub__text">%s</span><span class="hub__foot"><span class="hub__count">%s</span>'
            '<span class="hub__cta">%s %s</span></span></a>' % (
                key, href, icon(ico), esc(title), esc(text), esc(count), esc(cta), icon("arrow", "ico ico--sm"))
            for key, href, ico, title, text, count, cta in tiles))

    def home_games(self, lang):
        """Home page block: one row of learning games + a link to all of them (games/)."""
        if not self.games:
            return ""
        G = self.i18n[lang]["games"]
        n = len(self.games)
        return ('<section id="games" class="section section--alt"><div class="container">'
                '<h2 class="section__title">%s</h2><p class="section__sub">%s</p>'
                '<div class="grid">%s</div>'
                '<p class="back"><a class="btn btn--primary" href="%s">%s %s</a></p>'
                '</div></section>') % (
            esc(G["homeTitle"]), esc(G["homeSub"]), "".join(self.card(t, lang) for t in self.games[:HOME_GAMES]),
            games_path(lang), esc(G["all"].replace("{n}", str(n))), icon("arrow", "ico ico--sm"))

    def games_page(self, lang):
        T, G = self.i18n[lang], self.i18n[lang]["games"]
        alt = {l: games_path(l) for l in LANGS}
        n = len(self.games)
        more = ""
        if self.more_own:
            more = '<section class="section-in"><h2>%s</h2><p>%s</p><div class="grid">%s</div></section>' % (
                esc(G["moreTitle"]), esc(G["moreText"]), "".join(self.card(t, lang) for t in self.more_own))
        jsonld = [
            {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": T["home"], "item": self.site_url + home_path(lang)},
                {"@type": "ListItem", "position": 2, "name": G["h1"], "item": self.site_url + games_path(lang)}]},
            {"@context": "https://schema.org", "@type": "ItemList", "name": G["h1"], "numberOfItems": n,
             "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": self.site_url + tale_path(t["id"], lang),
                                  "name": display_name(t, lang)} for i, t in enumerate(self.games)]},
        ]
        body = (
            '<body class="page-coll page-games">\n' + self.header(lang, alt) +
            '<main><div class="container">'
            '<nav class="crumbs" aria-label="Breadcrumb"><a href="%s">%s</a> / <span>%s</span></nav>'
            '<header class="coll-hero"><span class="coll-hero__ico">%s</span><h1>%s</h1><p class="coll-hero__tag">%s</p></header>'
            '<section class="section-in"><h2>%s: %d</h2><div class="grid">%s</div></section>'
            '%s'
            '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s#tales">%s</a></p>'
            '</div></main>\n'
        ) % (home_path(lang), esc(T["home"]), esc(G["h1"]), icon("star"), esc(G["h1"]), esc(G["intro"]),
             esc(G["listTitle"]), n, "".join(self.card(t, lang) for t in self.games),
             more,
             esc(T["navBest"]), "".join(self.coll_tile(c, lang, mini=True) for c in self.colls) + self.classes_mini_tile(lang),
             home_path(lang), esc(T["tBack"]))
        body += self.footer(lang) + "</body>\n</html>\n"
        desc = G["metaDesc"].replace("{n}", str(n))
        self.files[games_path(lang).lstrip("/") + "index.html"] = self.head(lang, G["title"], desc, games_path(lang), alt, jsonld) + body

    def home_classes(self, lang):
        """Home page block: a few classes + the class collections + a link to all of them."""
        C = self.i18n[lang]["classes"]
        n = len(self.classes)
        return ('<section id="classes" class="section"><div class="container">'
                '<h2 class="section__title">%s</h2><p class="section__sub">%s</p>'
                '<div class="colls colls--mini">%s</div>'
                '<div class="grid grid--classes">%s</div>'
                '<p class="back"><a class="btn btn--primary" href="%s">%s %s</a></p>'
                '</div></section>') % (
            esc(C["homeTitle"]), esc(C["homeSub"].replace("{n}", str(n))),
            "".join(self.class_coll_tile(c, lang, mini=True) for c in self.ccolls),
            "".join(self.class_card(x, lang) for x in self.classes[:6]),
            classes_path(lang), esc(C["all"].replace("{n}", str(n))), icon("arrow", "ico ico--sm"))

    def classes_page(self, lang):
        T, C = self.i18n[lang], self.i18n[lang]["classes"]
        alt = {l: classes_path(l) for l in LANGS}
        n = len(self.classes)
        groups = ""
        for sub in SUBJECTS:
            xs = [x for x in self.classes if x["subject"] == sub]
            if xs:
                groups += '<section class="section-in" id="%s"><h2>%s%s <span class="count">%d</span></h2><div class="grid">%s</div></section>' % (
                    sub, icon(SUBJECT_ICON[sub], "ico"), esc(C["subjects"][sub]), len(xs), "".join(self.class_card(x, lang) for x in xs))
        jumps = "".join('<a class="coll coll--mini" href="#%s"><span class="coll__ico">%s</span><span class="coll__name">%s</span></a>' % (
            sub, icon(SUBJECT_ICON[sub]), esc(C["subjects"][sub])) for sub in SUBJECTS if any(x["subject"] == sub for x in self.classes))
        jsonld = [
            {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": T["home"], "item": self.site_url + home_path(lang)},
                {"@type": "ListItem", "position": 2, "name": C["h1"], "item": self.site_url + classes_path(lang)}]},
            {"@context": "https://schema.org", "@type": "ItemList", "name": C["h1"], "numberOfItems": n,
             "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": self.site_url + class_path(x["id"], lang),
                                  "name": x["name"]} for i, x in enumerate(self.classes)]},
        ]
        body = (
            '<body class="page-coll page-classes">\n' + self.header(lang, alt) +
            '<main><div class="container">'
            '<nav class="crumbs" aria-label="Breadcrumb"><a href="%s">%s</a> / <span>%s</span></nav>'
            '<header class="coll-hero"><span class="coll-hero__ico">%s</span><h1>%s</h1><p class="coll-hero__tag">%s</p></header>'
            '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>'
            '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>'
            '%s'
            '<p class="back"><a class="btn btn--ghost" href="%s#tales">%s</a></p>'
            '</div></main>\n'
        ) % (home_path(lang), esc(T["home"]), esc(C["h1"]), icon("book"), esc(C["h1"]), esc(C["intro"]),
             esc(C["collsTitle"]), "".join(self.class_coll_tile(c, lang, mini=True) for c in self.ccolls),
             esc(C["bySubject"]), jumps, groups, home_path(lang), esc(T["tBack"]))
        body += self.footer(lang) + "</body>\n</html>\n"
        title = C["title"]
        desc = C["metaDesc"].replace("{n}", str(n))
        self.files[classes_path(lang).lstrip("/") + "index.html"] = self.head(lang, title, desc, classes_path(lang), alt, jsonld) + body

    def class_collection(self, c, lang):
        T, C = self.i18n[lang], self.i18n[lang]["classes"]
        xs = self.coll_classes(c)
        alt = {l: coll_path(c["id"], l) for l in LANGS}
        name = c["name_" + lang]
        title = C["cTitle"].replace("{name}", name).replace("{n}", str(len(xs)))
        others = "".join(self.class_coll_tile(o, lang, mini=True) for o in self.ccolls if o["id"] != c["id"])
        others += self.classes_mini_tile(lang)
        jsonld = [
            {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": T["home"], "item": self.site_url + home_path(lang)},
                {"@type": "ListItem", "position": 2, "name": C["h1"], "item": self.site_url + classes_path(lang)},
                {"@type": "ListItem", "position": 3, "name": name, "item": self.site_url + coll_path(c["id"], lang)}]},
            {"@context": "https://schema.org", "@type": "ItemList", "name": name, "numberOfItems": len(xs),
             "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": self.site_url + class_path(x["id"], lang),
                                  "name": x["name"]} for i, x in enumerate(xs)]},
        ]
        body = (
            '<body class="page-coll">\n' + self.header(lang, alt) +
            '<main><div class="container">'
            '<nav class="crumbs" aria-label="Breadcrumb"><a href="%s">%s</a> / <a href="%s">%s</a> / <span>%s</span></nav>'
            '<header class="coll-hero"><span class="coll-hero__ico">%s</span><h1>%s</h1><p class="coll-hero__tag">%s</p></header>'
            '<section class="section-in"><h2>%s: %d</h2><div class="grid">%s</div></section>'
            '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s">%s</a></p>'
            '</div></main>\n'
        ) % (home_path(lang), esc(T["home"]), classes_path(lang), esc(C["h1"]), esc(name),
             icon(c["icon"]), esc(name), esc(c["intro_" + lang]),
             esc(T["cFor"]), len(xs), "".join(self.class_card(x, lang) for x in xs),
             esc(T["cOther"]), others, classes_path(lang), esc(C["back"]))
        body += self.footer(lang) + "</body>\n</html>\n"
        self.files[coll_path(c["id"], lang).lstrip("/") + "index.html"] = self.head(lang, title, c["intro_" + lang], coll_path(c["id"], lang), alt, jsonld) + body

    def class_page(self, x, lang):
        T, C = self.i18n[lang], self.i18n[lang]["classes"]
        alt = {l: class_path(x["id"], l) for l in LANGS}
        name, desc = x["name"], x["desc_" + lang]
        subject = C["subjects"][x["subject"]]
        title = C["itemTitle"].replace("{name}", name).replace("{subject}", subject if x["subject"] == "english" and lang == "en" else subject.lower())
        href, rel = self.money.outbound(x, "noopener nofollow")
        others = [o for o in self.classes if o["id"] != x["id"]]
        others.sort(key=lambda o: (o["subject"] != x["subject"], o["learning_lang"] != x["learning_lang"]))
        in_colls = [c for c in self.ccolls if class_matches(x, c["rule"])]
        colls_html = '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s%s</div></section>' % (
            esc(C["collsTitle"]), "".join(self.class_coll_tile(c, lang, mini=True) for c in in_colls), self.classes_mini_tile(lang))
        org = {"@context": "https://schema.org", "@type": "EducationalOrganization", "name": name, "description": desc,
               "url": x["url"] or self.site_url + class_path(x["id"], lang)}
        jsonld = [org, {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": T["home"], "item": self.site_url + home_path(lang)},
            {"@type": "ListItem", "position": 2, "name": C["h1"], "item": self.site_url + classes_path(lang)},
            {"@type": "ListItem", "position": 3, "name": name, "item": self.site_url + class_path(x["id"], lang)}]}]
        body = (
            '<body class="page-tale">\n' + self.header(lang, alt) +
            '<main><div class="container">'
            '<nav class="crumbs" aria-label="Breadcrumb"><a href="%s">%s</a> / <a href="%s">%s</a> / <span>%s</span></nav>'
            '<article class="vendor"><div class="vendor__main">'
            '<span class="chip">%s%s</span><h1 class="vendor__name">%s</h1>'
            '<p class="vendor__place">%s%s: %s</p>'
            '<h2>%s</h2><p class="vendor__desc">%s</p>'
            '<p><a class="btn btn--primary btn--lg" href="%s" target="_blank" rel="%s">%s %s</a></p>'
            '<p class="vendor__note">%s</p></div>'
            '<aside class="vendor__side"><dl class="facts">'
            '<dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd></dl>'
            '<div class="claim"><h2>%s</h2><p>%s</p><a class="btn btn--ghost" href="%s">%s</a>%s</div></aside>'
            '</article>%s'
            '<section class="section-in"><h2>%s</h2><div class="grid">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s">%s</a></p>'
            '</div></main>\n'
        ) % (home_path(lang), esc(T["home"]), classes_path(lang), esc(C["h1"]), esc(name),
             icon(SUBJECT_ICON[x["subject"]], "ico ico--sm"), esc(subject), esc(name),
             icon("globe", "ico ico--sm"), esc(C["learnLabel"]), esc(C["learn"][x["learning_lang"]]),
             esc(T["tAbout"]), esc(desc),
             esc(href), rel, esc(self.money.visit_label(x, lang, T["visit"])), icon("arrow", "ico ico--sm"), esc(C["note"]),
             esc(C["subjectLabel"]), esc(subject), esc(C["learnLabel"]), esc(C["learn"][x["learning_lang"]]),
             esc(T["tClaim"]), esc(T["tClaimText"]), self.claim_link(lang, x["id"]), esc(T["tUpgrade"]), self.pay_buttons(x, lang),
             colls_html, esc(C["similar"]), "".join(self.class_card(o, lang) for o in others[:6]), classes_path(lang), esc(C["back"]))
        body += self.footer(lang) + "</body>\n</html>\n"
        self.files[class_path(x["id"], lang).lstrip("/") + "index.html"] = self.head(lang, title, desc, class_path(x["id"], lang), alt, jsonld) + body

    def data_js(self, lang):
        T = self.i18n[lang]
        data = {
            "lang": lang,
            "t": {k: T[k] for k in ("found", "visit", "details", "featured", "top", "verified", "types", "ages", "langs", "pricing",
                                    "adsNo", "adsYes", "offline", "songsTag", "fHintGh", "fHintMail", "errRequired", "errUrl", "errEmail",
                                    "fCopied", "fCopy", "plans")},
            "typeIcon": TYPE_ICON,
            "langOrder": LANG_ORDER,
            "ageOrder": AGES,
            "icons": {k: ICONS[k] for k in set(TYPE_ICON.values()) | {"smile", "globe", "check", "download", "music"}},
            "paths": {"tale": prefix(lang) + "/t/"},
            "config": {"email": self.cfg.get("contact_email", ""), "issues": self.cfg.get("github_issues", "")},
            "tales": [{"id": t["id"], "name": display_name(t, lang), "alt": t["name"] if lang == "en" else t["name_en"],
                       "type": t["type"], "ages": t["ages"], "agesText": age_range(t, T), "langs": t["langs"],
                       "pricing": t["pricing"], "price": t["price_" + lang], "ads": t["ads"], "offline": t["offline"],
                       "songs": bool(t.get("songs")), "url": t["url"], "desc": t["desc_" + lang], "featured": bool(t.get("featured")), "plan": self.money.plan(t),
                       **self.money.data_fields(t, lang)}
                      for t in self.sorted[lang]],
        }
        data["icons"] = dict(sorted(data["icons"].items()))
        return self.write_data_js(lang, data)

    def sitemap(self):
        groups = [{l: home_path(l) for l in LANGS}]
        groups += [{l: coll_path(c["id"], l) for l in LANGS} for c in self.colls]
        if self.games:
            groups += [{l: games_path(l) for l in LANGS}]
        groups += [{l: tale_path(t["id"], l) for l in LANGS} for t in self.sorted["en"] + self.games]
        groups += [{l: classes_path(l) for l in LANGS}]
        groups += [{l: coll_path(c["id"], l) for l in LANGS} for c in self.ccolls]
        groups += [{l: class_path(x["id"], l) for l in LANGS} for x in self.classes]
        super().sitemap(groups, self.updated)

    def build(self):
        self.data_versions = {l: self.data_js(l) for l in LANGS}
        for l in LANGS:
            self.home(l)
            for c in self.colls:
                self.collection(c, l)
            for t in self.all:
                self.tale(t, l)
            if self.games:
                self.games_page(l)
            self.classes_page(l)
            for c in self.ccolls:
                self.class_collection(c, l)
            for x in self.classes:
                self.class_page(x, l)
        self.sitemap()
        return self.write_files()


def main():
    errors = validate()
    if errors:
        print("data is invalid:\n  " + "\n  ".join(errors))
        sys.exit(1)
    site = Site()
    n = site.build()
    # EN pages must stay Latin, except the original-name line marked with lang="uk|ru"
    bad = site.cyrillic_en_pages(re.compile(r'<p class="card__orig" lang="(uk|ru)">[^<]*</p>'))
    if bad:
        print("Cyrillic found in EN pages:", bad[:5])
        sys.exit(1)
    print("Built %d files for %s (%d resources incl. %d learning games, %d collections, %d online classes, %d class collections)" % (
        n, site.site_url, len(site.all), len(site.games), len(site.colls), len(site.classes), len(site.ccolls)))


if __name__ == "__main__":
    main()
