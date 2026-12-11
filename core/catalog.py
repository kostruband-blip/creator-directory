#!/usr/bin/env python3
"""Config-driven catalog: a new catalog is a folder with three files and no code (step 5).

    <folder>/site.json   - "engine": "core", site_url, fields, collections, theme, monetization
    <folder>/items.json  - {"updated": "YYYY-MM-DD", "items": [...]}
    <folder>/i18n.json   - catalog texts in en / ru / uk (generic UI texts come from core/defaults/i18n.json)

Run:  python3 core/catalog.py <folder>            validate + build
      python3 core/catalog.py <folder> --check    validate only
      python3 core/catalog.py --all               every folder whose site.json has "engine": "core"
      python3 core/catalog.py --new <folder>      start a new catalog from core/example (then edit the 3 files)

It writes the same kind of site as the hand-made catalogs: home page with search and filters, collection
pages, one page per item, all in EN / RU / UK, sitemap.xml, robots.txt, assets/data-<lang>.js, and copies the
shared assets/app.js + assets/styles.css from core/assets/. See docs/catalog-config.md for every setting.

Field kinds (site.json "fields"):
  enum  - one value from "values"            filter: chips | select     card: chip (chips field) / meta line
  tags  - list of values from "values"       filter: select             card: meta line
  flag  - true / false (null = unknown)      filter: toggle (shows items with true)   card: flag badge when true
  text  - short text per language (<id>_en, <id>_ru, <id>_uk), e.g. a price      card: card footer
Labels live in i18n.json "fields": {"<id>": {"label": ..., "all": ..., "values": {...}, "yes": ..., "no": ...}}.
"""
import os
import sys

# Run as a script, Python puts core/ first on sys.path and core/html.py would shadow the stdlib html module.
if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)
import json  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.append(REPO)
from core.html import esc, icon_factory  # noqa: E402
from core.icons import ICONS  # noqa: E402
from core.monetize import MONEY_FIELDS, PAID_PLANS, check_item  # noqa: E402
from core.site import CYRILLIC, LANGS, BaseSite, home_path, prefix  # noqa: E402

CORE = os.path.dirname(os.path.abspath(__file__))
KINDS = {"enum", "tags", "flag", "text"}
FILTERS = {"enum": {"chips", "select"}, "tags": {"select"}, "flag": {"toggle"}, "text": set()}
ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
FIELD_ID = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
RU_ONLY = re.compile("[\u044b\u044d\u044a\u0451\u042b\u042d\u042a\u0401]")
UK_ONLY = re.compile("[\u0456\u0457\u0454\u0491\u0406\u0407\u0404\u0490]")
RESERVED_FIELDS = {"id", "name", "name_ru", "name_uk", "url", "desc_en", "desc_ru", "desc_uk", "featured", "plan",
                   "own", "added_at", "f", "go", "rel", "alt", "desc"}
ITEM_OPTIONAL = {"name_ru", "name_uk", "featured", "plan", "own", "added_at"} | MONEY_FIELDS
RESERVED_PATHS = {"assets", "best", "ru", "uk", "api"}
REQUIRED_TEXTS = ["brand", "title", "metaDesc", "heroTitle", "heroSub", "footer"]
SITE_KEYS = {"engine", "site_url", "vercel_project", "vercel_names", "metrika_id", "contact_email", "github_issues",
             "issue_label", "logo_icon", "items", "fields", "collections", "theme", "monetization", "schema_type", "title",
             "noindex", "factory", "request_url"}
PLAN_RANK = {"top": 0, "fast": 1, "free": 2}
icon = icon_factory(ICONS)


# ---------- config helpers ----------
def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def merge_texts(defaults, own):
    """Catalog i18n over the generic defaults; "paid" and "fields"/"collections" are merged one level deep."""
    out = dict(defaults)
    for k, v in own.items():
        out[k] = dict(out[k], **v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def items_cfg(cfg):
    it = dict({"file": "items.json", "path": "t"}, **(cfg.get("items") or {}))
    return it


def name_of(item, lang):
    return item["name"] if lang == "en" else item.get("name_" + lang) or item["name"]


def value_text(field, item, lang, T):
    """Human text of one field value, '' when empty."""
    fid, kind = field["id"], field["kind"]
    labels = T["fields"][fid]
    if kind == "text":
        return item.get("%s_%s" % (fid, lang), "")
    v = item.get(fid)
    if kind == "enum":
        return labels["values"][v] if v is not None else ""
    if kind == "tags":
        return ", ".join(labels["values"][x] for x in field["values"] if x in (v or []))
    if v is None:
        return T["unknown"]
    return labels.get("yes", T["yes"]) if v else labels.get("no", T["no"])


def matches(item, rule, fields):
    """Collection rule: {"<field>": value or [values]} - every key must match (enum: one of, tags: any of, flag: equal)."""
    by_id = {f["id"]: f for f in fields}
    for fid, want in rule.items():
        f = by_id[fid]
        v = item.get(fid)
        if f["kind"] == "flag":
            if v is not want:
                return False
            continue
        want = want if isinstance(want, list) else [want]
        if f["kind"] == "enum" and v not in want:
            return False
        if f["kind"] == "tags" and not set(v or []) & set(want):
            return False
    return True


# ---------- validation ----------
def validate(root):
    """All problems of a config-driven catalog folder: site.json, i18n.json, items.json. [] = OK."""
    errors = []
    try:
        cfg = load_json(os.path.join(root, "site.json"))
        own_i18n = load_json(os.path.join(root, "i18n.json"))
        it = items_cfg(cfg)
        data = load_json(os.path.join(root, it["file"]))
    except (OSError, ValueError) as e:
        return ["cannot read the catalog files: %s" % e]
    if cfg.get("engine") != "core":
        return ['site.json: "engine" must be "core"']
    extra = set(cfg) - SITE_KEYS
    if extra:
        errors.append("site.json: unknown keys %s" % sorted(extra))
    if not str(cfg.get("site_url", "")).startswith("https://"):
        errors.append("site.json: site_url must start with https://")
    if not isinstance(cfg.get("noindex", False), bool):
        errors.append("site.json: noindex must be true/false")
    if not isinstance(cfg.get("factory", {}), dict):
        errors.append("site.json: factory must be an object (written by core/factory.py)")
    if cfg.get("logo_icon", "star") not in ICONS:
        errors.append("site.json: logo_icon must be one of %s" % sorted(ICONS))
    if not ID.match(str(it["path"])) or it["path"] in RESERVED_PATHS:
        errors.append("site.json: items.path must be a short slug, not one of %s" % sorted(RESERVED_PATHS))
    if not re.match(r"^[a-z0-9_-]+\.json$", str(it["file"])) or it["file"] in ("site.json", "i18n.json", "vercel.json"):
        errors.append("site.json: items.file must be a .json file name such as items.json")

    # fields
    fields = cfg.get("fields")
    if not isinstance(fields, list):
        return errors + ['site.json: "fields" must be a list (it can be empty)']
    seen = set()
    for f in fields:
        where = "site.json field %s" % f.get("id", "?")
        if not FIELD_ID.match(str(f.get("id", ""))) or f.get("id") in RESERVED_FIELDS:
            errors.append("%s: id must be lowercase letters/digits/_ and not one of %s" % (where, sorted(RESERVED_FIELDS)))
            continue
        if f["id"] in seen:
            errors.append("%s: duplicate field id" % where)
        seen.add(f["id"])
        extra = set(f) - {"id", "kind", "values", "filter", "card", "facts", "icon", "icons", "required"}
        if extra:
            errors.append("%s: unknown keys %s" % (where, sorted(extra)))
        if f.get("kind") not in KINDS:
            errors.append("%s: kind must be one of %s" % (where, sorted(KINDS)))
            continue
        if f["kind"] in ("enum", "tags"):
            vals = f.get("values")
            if not isinstance(vals, list) or not vals or len(set(vals)) != len(vals) or not all(ID.match(str(v)) for v in vals):
                errors.append("%s: values must be a list of unique lowercase-with-dashes ids" % where)
        elif "values" in f:
            errors.append("%s: values only for enum / tags" % where)
        if f.get("filter") and f["filter"] not in FILTERS[f["kind"]]:
            errors.append("%s: filter for %s can be %s" % (where, f["kind"], sorted(FILTERS[f["kind"]]) or "none"))
        for k in ("card", "facts", "required"):
            if k in f and not isinstance(f[k], bool):
                errors.append("%s: %s must be true/false" % (where, k))
        if "icon" in f and f["icon"] not in ICONS:
            errors.append("%s: unknown icon %s" % (where, f["icon"]))
        for v, ic in (f.get("icons") or {}).items():
            if v not in (f.get("values") or []) or ic not in ICONS:
                errors.append("%s: icons must map a value to one of the icon names (%s: %s)" % (where, v, ic))
    if sum(1 for f in fields if f.get("filter") == "chips") > 1:
        errors.append("site.json: only one field can use filter \"chips\"")
    if errors:
        return errors
    by_id = {f["id"]: f for f in fields}

    # texts
    defaults = load_json(os.path.join(CORE, "defaults", "i18n.json"))
    for lang in LANGS:
        T = own_i18n.get(lang)
        if not isinstance(T, dict):
            errors.append("i18n.json: missing language %s" % lang)
            continue
        T = merge_texts(defaults[lang], T)
        for k in REQUIRED_TEXTS:
            if not str(T.get(k, "")).strip():
                errors.append("i18n.json %s: missing text '%s'" % (lang, k))
        for f in fields:
            lab = (T.get("fields") or {}).get(f["id"])
            if not isinstance(lab, dict) or not str(lab.get("label", "")).strip():
                errors.append("i18n.json %s: fields.%s.label is missing" % (lang, f["id"]))
                continue
            if f.get("filter") in ("chips", "select") and not str(lab.get("all", "")).strip():
                errors.append("i18n.json %s: fields.%s.all (\"All ...\" option) is missing" % (lang, f["id"]))
            if f["kind"] in ("enum", "tags"):
                missing = [v for v in f["values"] if not str((lab.get("values") or {}).get(v, "")).strip()]
                if missing:
                    errors.append("i18n.json %s: fields.%s.values missing %s" % (lang, f["id"], missing))
        for c in cfg.get("collections") or []:
            ct = (T.get("collections") or {}).get(c.get("id"), {})
            if not str(ct.get("name", "")).strip() or not str(ct.get("intro", "")).strip():
                errors.append("i18n.json %s: collections.%s needs name and intro" % (lang, c.get("id")))
        faq = T.get("faq", [])
        if not isinstance(faq, list) or not all(isinstance(x, list) and len(x) == 2 for x in faq):
            errors.append("i18n.json %s: faq must be a list of [question, answer]" % lang)
        if lang == "en" and CYRILLIC.search(json.dumps(own_i18n.get("en", {}), ensure_ascii=False)):
            errors.append("i18n.json en: English texts must not contain Cyrillic")

    # items
    if not DATE.match(str(data.get("updated", ""))):
        errors.append("%s: 'updated' must be YYYY-MM-DD" % it["file"])
    items = data.get("items")
    if not isinstance(items, list) or not items:
        return errors + ["%s: 'items' must be a non-empty list" % it["file"]]
    allowed = {"id", "name", "url", "desc_en", "desc_ru", "desc_uk"} | ITEM_OPTIONAL
    for f in fields:
        if f["kind"] == "text":
            allowed |= {"%s_%s" % (f["id"], l) for l in LANGS}
        else:
            allowed.add(f["id"])
    seen_id, seen_url = set(), set()
    before_items = len(errors)
    for i, v in enumerate(items):
        where = "item #%d (%s)" % (i + 1, v.get("id", "?"))
        # "url": "" = no link yet: the card offers "Request on Telegram" (core/monetize.py)
        missing = [k for k in ("id", "name", "desc_en", "desc_ru", "desc_uk") if not str(v.get(k, "")).strip()]
        if not isinstance(v.get("url"), str):
            missing.append("url")
        if missing:
            errors.append("%s: missing %s" % (where, missing))
            continue
        extra = set(v) - allowed
        if extra:
            errors.append("%s: unknown fields %s (declare them in site.json \"fields\")" % (where, sorted(extra)))
        errors += check_item(v, where)
        if not ID.match(v["id"]):
            errors.append("%s: id must be lowercase-with-dashes" % where)
        if v["id"] in seen_id:
            errors.append("%s: duplicate id" % where)
        seen_id.add(v["id"])
        url = str(v["url"]).strip().rstrip("/").lower()
        if url and url in seen_url:
            errors.append("%s: duplicate url" % where)
        seen_url.add(url)
        if url and not str(v["url"]).startswith("https://"):
            errors.append("%s: url must start with https://" % where)
        if CYRILLIC.search(v["name"] + v["desc_en"]):
            errors.append("%s: name and desc_en are shown on English pages and must not contain Cyrillic "
                          "(put the original name into name_ru / name_uk)" % where)
        for l in LANGS:
            if not 20 <= len(v["desc_" + l]) <= 460:
                errors.append("%s: desc_%s must be 20-460 characters" % (where, l))
        if not CYRILLIC.search(v["desc_ru"]) or not CYRILLIC.search(v["desc_uk"]):
            errors.append("%s: desc_ru / desc_uk must be translated" % where)
        if RU_ONLY.search(v["desc_uk"]):
            errors.append("%s: desc_uk contains Russian-only letters" % where)
        if UK_ONLY.search(v["desc_ru"]):
            errors.append("%s: desc_ru contains Ukrainian-only letters" % where)
        for k in ("featured", "own"):
            if k in v and not isinstance(v[k], bool):
                errors.append("%s: %s must be true/false" % (where, k))
        if "plan" in v and v["plan"] not in ("free",) + PAID_PLANS:
            errors.append("%s: plan must be free / fast / top" % where)
        if "added_at" in v and not DATE.match(str(v["added_at"])):
            errors.append("%s: added_at must be YYYY-MM-DD" % where)
        for f in fields:
            fid, kind, req = f["id"], f["kind"], f.get("required", True)
            if kind == "text":
                vals = [v.get("%s_%s" % (fid, l)) for l in LANGS]
                if all(x is None for x in vals) and not req:
                    continue
                if any(not isinstance(x, str) or not 1 <= len(x.strip()) <= 80 for x in vals):
                    errors.append("%s: %s_en / _ru / _uk must be 1-80 characters each" % (where, fid))
                elif CYRILLIC.search(vals[0]):
                    errors.append("%s: %s_en must not contain Cyrillic" % (where, fid))
                continue
            if fid not in v:
                if req:
                    errors.append("%s: missing '%s'" % (where, fid))
                continue
            val = v[fid]
            if kind == "enum" and val not in f["values"]:
                errors.append("%s: %s must be one of %s" % (where, fid, f["values"]))
            elif kind == "tags" and (not isinstance(val, list) or not val or len(set(val)) != len(val)
                                     or set(val) - set(f["values"])):
                errors.append("%s: %s must be a non-empty list of unique values from %s" % (where, fid, f["values"]))
            elif kind == "flag" and val not in (True, False, None):
                errors.append("%s: %s must be true, false or null (unknown)" % (where, fid))
    if len(errors) > before_items:
        return errors  # collection counts are meaningless with broken items

    # collections
    seen_c = set()
    for c in cfg.get("collections") or []:
        where = "site.json collection %s" % c.get("id", "?")
        if not ID.match(str(c.get("id", ""))) or c["id"] in seen_c:
            errors.append("%s: id must be a unique lowercase-with-dashes slug" % where)
            continue
        seen_c.add(c["id"])
        if c.get("icon", "star") not in ICONS:
            errors.append("%s: unknown icon" % where)
        rule = c.get("rule")
        if not isinstance(rule, dict) or not rule or set(rule) - set(by_id):
            errors.append("%s: rule must use field ids from %s" % (where, sorted(by_id)))
            continue
        bad = False
        for fid, want in rule.items():
            f = by_id[fid]
            if f["kind"] == "text":
                bad = True
            elif f["kind"] == "flag":
                bad = bad or not isinstance(want, bool)
            else:
                ws = want if isinstance(want, list) else [want]
                bad = bad or not ws or bool(set(ws) - set(f["values"]))
        if bad:
            errors.append("%s: rule values must be known values (flag: true/false; text fields cannot be used)" % where)
            continue
        n = sum(1 for x in items if matches(x, rule, fields))
        if n < 3:
            errors.append("%s: only %d matching items (need 3+)" % (where, n))
    return errors


# ---------- site ----------
class CatalogSite(BaseSite):
    THEME_COLOR = "#f7f6fd"

    def __init__(self, root):
        super().__init__(root)
        cfg = self.cfg
        self.it = items_cfg(cfg)
        self.GENERATED_DIRS = (self.it["path"], "best", "ru", "uk")
        self.DATA_VAR = "CAT"
        defaults = self.load_core("defaults/i18n.json")
        own = self.load("i18n.json")
        self.i18n = {l: self.money.texts(merge_texts(defaults[l], own[l])) for l in LANGS}
        self.fields = cfg["fields"]
        self.chips = next((f for f in self.fields if f.get("filter") == "chips"), None)
        self.colls = cfg.get("collections") or []
        data = self.load(self.it["file"])
        self.updated = data["updated"]
        self.all = sorted((self.money.commercial(x) for x in data["items"]), key=lambda x: (
            self.money.plan(x) != "top", not x.get("featured"), PLAN_RANK.get(self.money.plan(x), 2), x["name"].lower()))
        self.folder = os.path.basename(os.path.normpath(root))

    def head(self, *args, **kw):
        """site.json "noindex": true (day-60 review, core/review.py) -> every page asks search engines not to index it."""
        kw["noindex"] = kw.get("noindex") or self.cfg.get("noindex") is True
        return super().head(*args, **kw)

    def load_core(self, rel):
        return load_json(os.path.join(CORE, rel))

    # ---------- paths ----------
    def item_path(self, iid, lang):
        return prefix(lang) + "/" + self.it["path"] + "/" + iid + "/"

    def coll_path(self, cid, lang):
        return prefix(lang) + "/best/" + cid + "/"

    def coll_items(self, c):
        return [x for x in self.all if matches(x, c["rule"], self.fields)]

    def ctext(self, c, lang):
        return self.i18n[lang]["collections"][c["id"]]

    # ---------- shared pieces ----------
    def header(self, lang, alt_paths):
        T = self.i18n[lang]
        h = home_path(lang)
        best = '<a href="%s#best">%s</a>' % (h, esc(T["navBest"])) if self.colls else ""
        return (
            '<a class="skip-link" href="%s#items">%s</a>\n'
            '<header class="header"><div class="container header__inner">'
            '<a class="logo" href="%s">%s<span>%s</span></a>'
            '<nav class="nav" aria-label="Main">%s<a href="%s#items">%s</a>'
            '<a class="nav__cta" href="%s#add">%s</a></nav>'
            '<div class="lang" role="group" aria-label="Language">%s</div>'
            '</div></header>\n'
        ) % (h, esc(T["skip"]), h, icon(self.cfg.get("logo_icon", "star"), "logo__mark"), esc(T["brand"]),
             best, h, esc(T["navItems"]), h, esc(T["navAdd"]), self.lang_switch(lang, alt_paths))

    def footer(self, lang):
        T = self.i18n[lang]
        links = " ".join('<a href="%s">%s</a>' % (self.coll_path(c["id"], lang), esc(self.ctext(c, lang)["name"]))
                         for c in self.colls)
        nav = '<nav class="footer__colls" aria-label="%s">%s</nav>' % (esc(T["navBest"]), links) if links else ""
        return ('<footer class="footer"><div class="container">%s<p>%s</p>%s'
                '<p class="footer__meta">%s: %s &middot; &copy; %s %s</p></div></footer>\n') % (
            nav, esc(T["footer"]), self.affiliate_note(lang, self.all), esc(T["updated"]), esc(self.updated),
            self.updated[:4], esc(T["brand"]))

    def chip(self, x, lang):
        if not self.chips or x.get(self.chips["id"]) is None:
            return ""
        f, v = self.chips, x[self.chips["id"]]
        ic = (f.get("icons") or {}).get(v) or f.get("icon")
        return '<span class="chip">%s%s</span>' % (icon(ic, "ico ico--sm") if ic else "", esc(self.i18n[lang]["fields"][f["id"]]["values"][v]))

    def card(self, x, lang, heading="h3"):
        T = self.i18n[lang]
        cls, badge = "card", ""
        plan = self.money.plan(x)
        href, rel = self.money.outbound(x, "noopener nofollow")
        if plan == "top" or x.get("featured"):
            cls += " card--top"
            badge = '<span class="badge badge--top">%s</span>' % esc(T["top"] if plan == "top" else T["featured"])
        elif plan == "fast":
            badge = '<span class="badge badge--ok">%s%s</span>' % (icon("check", "ico ico--sm"), esc(T["verified"]))
        meta, price, flags = "", "", ""
        for f in self.fields:
            if not f.get("card") or f is self.chips:
                continue
            if f["kind"] in ("enum", "tags"):
                txt = value_text(f, x, lang, T)
                if txt:
                    meta += "<span>%s%s</span>" % (icon(f["icon"], "ico ico--sm") if f.get("icon") else "", esc(txt))
            elif f["kind"] == "text":
                txt = value_text(f, x, lang, T)
                if txt:
                    price += '<span class="price">%s</span>' % esc(txt)
            elif x.get(f["id"]) is True:
                flags += '<span class="flag">%s%s</span>' % (icon(f.get("icon", "check"), "ico ico--sm"),
                                                            esc(T["fields"][f["id"]]["label"]))
        top = self.chip(x, lang) + badge
        return (
            '<article class="%s">%s'
            '<%s class="card__name"><a href="%s">%s</a></%s>%s'
            '<p class="card__desc">%s</p>%s'
            '<div class="card__actions"><a class="btn btn--primary" href="%s" target="_blank" rel="%s">%s</a>'
            '<a class="btn btn--ghost" href="%s">%s</a></div></article>'
        ) % (cls, '<div class="card__top">%s</div>' % top if top else "",
             heading, self.item_path(x["id"], lang), esc(name_of(x, lang)), heading,
             '<p class="card__meta">%s</p>' % meta if meta else "",
             esc(x["desc_" + lang]),
             '<div class="card__foot">%s%s</div>' % (price, '<span class="flags">%s</span>' % flags if flags else "") if price or flags else "",
             esc(href), rel, esc(self.money.visit_label(x, lang, T["visit"])), self.item_path(x["id"], lang), esc(T["details"]))

    def coll_tile(self, c, lang, mini=False):
        T = self.i18n[lang]
        ct = self.ctext(c, lang)
        ic = icon(c.get("icon", "star"))
        if mini:
            return '<a class="coll coll--mini" href="%s"><span class="coll__ico">%s</span><span class="coll__name">%s</span></a>' % (
                self.coll_path(c["id"], lang), ic, esc(ct["name"]))
        return ('<a class="coll" href="%s"><span class="coll__ico">%s</span><h3 class="coll__name">%s</h3>'
                '<p class="coll__text">%s</p><span class="coll__more">%s %s</span><span class="coll__count">%d</span></a>') % (
            self.coll_path(c["id"], lang), ic, esc(ct["name"]), esc(ct["intro"]), esc(T["explore"]),
            icon("arrow", "ico ico--sm"), len(self.coll_items(c)))

    def filters(self, lang):
        T = self.i18n[lang]
        n = len(self.all)
        chips, selects, toggles = "", "", ""
        for f in self.fields:
            lab = T["fields"][f["id"]]
            kind = f["kind"]
            count = (lambda v, fid=f["id"]: sum(1 for x in self.all if x.get(fid) == v)) if kind == "enum" else \
                    (lambda v, fid=f["id"]: sum(1 for x in self.all if v in (x.get(fid) or [])))
            if f.get("filter") == "chips":
                chips = '<button type="button" class="fchip" data-f="%s" data-v="all" aria-pressed="true">%s <span>%d</span></button>' % (
                    f["id"], esc(lab["all"]), n)
                chips += "".join('<button type="button" class="fchip" data-f="%s" data-v="%s" aria-pressed="false">%s <span>%d</span></button>' % (
                    f["id"], v, esc(lab["values"][v]), count(v)) for v in f["values"] if count(v))
                chips = '<div class="fchips" role="group" aria-label="%s">%s</div>' % (esc(lab["label"]), chips)
            elif f.get("filter") == "select":
                opts = '<option value="all">%s</option>' % esc(lab["all"]) + "".join(
                    '<option value="%s">%s (%d)</option>' % (v, esc(lab["values"][v]), count(v)) for v in f["values"] if count(v))
                selects += '<label class="fsel"><span>%s</span><select data-f="%s">%s</select></label>' % (esc(lab["label"]), f["id"], opts)
            elif f.get("filter") == "toggle":
                toggles += '<label class="ftog"><input type="checkbox" data-f="%s">%s</label>' % (f["id"], esc(lab["label"]))
        inner = chips + ('<div class="fselects">%s</div>' % selects if selects else "") + \
            ('<div class="ftoggles">%s</div>' % toggles if toggles else "")
        return '<div class="filters">%s</div>' % inner if inner else ""

    def plans_html(self, lang):
        T = self.i18n[lang]
        out = ""
        for p in T["plans"]:
            pop = p["id"] == "fast"
            out += ('<div class="tier%s">%s<h3 class="tier__name">%s</h3><p class="tier__price">%s</p><ul class="tier__list">%s</ul>'
                    '<button type="button" class="btn %s tier__cta" data-plan="%s">%s</button></div>') % (
                " tier--pop" if pop else "", '<span class="tier__pop">%s</span>' % esc(T["popular"]) if pop else "",
                esc(p["name"]), esc(p["price"]), "".join("<li>%s%s</li>" % (icon("check", "ico ico--sm"), esc(x)) for x in p["features"]),
                "btn--primary" if pop or len(T["plans"]) == 1 else "btn--ghost", p["id"], esc(T["apply"]))
        return out

    def apply_dialog(self, lang):
        T = self.i18n[lang]
        plan_opts = "".join('<option value="%s">%s — %s</option>' % (p["id"], esc(p["name"]), esc(p["price"])) for p in T["plans"])

        def fld(fid, label, ph, typ="text", req=True):
            return ('<label class="field"><span class="field__label">%s</span>'
                    '<input id="%s" name="%s" type="%s" placeholder="%s"%s></label>') % (
                esc(label), fid, fid, typ, esc(ph), " required" if req else "")
        cat = ""
        if self.chips:
            lab = T["fields"][self.chips["id"]]
            cat = '<label class="field"><span class="field__label">%s</span><select id="fCat" name="fCat">%s</select></label>' % (
                esc(lab["label"]), "".join('<option value="%s">%s</option>' % (v, esc(lab["values"][v])) for v in self.chips["values"]))
        return (
            '<dialog id="applyDlg" class="dlg" aria-labelledby="applyTitle"><form id="applyForm" class="dlg__body" novalidate>'
            '<h2 id="applyTitle" class="dlg__title">%s</h2>'
            '<label class="field"><span class="field__label">%s</span><select id="fPlan" name="fPlan">%s</select></label>'
            '%s%s%s'
            '<label class="field"><span class="field__label">%s</span><textarea id="fDesc" name="fDesc" rows="3" maxlength="460" placeholder="%s" required></textarea></label>'
            '%s<input type="hidden" id="fClaim" name="fClaim" value="">'
            '<p class="dlg__hint" id="fHint"></p><p class="dlg__err" id="fErr" role="alert"></p>'
            '<div class="dlg__actions"><button type="button" class="btn btn--ghost" id="fCancel">%s</button>'
            '<button type="button" class="btn btn--ghost" id="fCopy">%s</button>'
            '<button type="submit" class="btn btn--primary" id="fSend">%s</button></div>'
            '</form></dialog>\n'
        ) % (esc(T["formTitle"]), esc(T["fPlan"]), plan_opts, fld("fName", T["fName"], T["phName"]), cat,
             fld("fUrl", T["fUrl"], T["phUrl"], "url"), esc(T["fDesc"]), esc(T["phDesc"]),
             fld("fEmail", T["fEmail"], T["phEmail"], "email"), esc(T["fCancel"]), esc(T["fCopy"]), esc(T["fSend"]))

    def scripts(self, lang):
        return '<script src="/assets/data-%s.js?v=%s"></script>\n<script src="/assets/app.js?v=%s"></script>\n' % (
            lang, self.data_versions[lang], self.asset_version("assets/app.js"))

    def crumbs(self, lang, last, middle=None):
        T = self.i18n[lang]
        mid = ' / <a href="%s%s">%s</a>' % (home_path(lang), middle[0], esc(middle[1])) if middle else ""
        return '<nav class="crumbs" aria-label="Breadcrumb"><a href="%s">%s</a>%s / <span>%s</span></nav>' % (
            home_path(lang), esc(T["home"]), mid, esc(last))

    def breadcrumb_ld(self, lang, name, path):
        return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": self.i18n[lang]["home"], "item": self.site_url + home_path(lang)},
            {"@type": "ListItem", "position": 2, "name": name, "item": self.site_url + path}]}

    # ---------- pages ----------
    def home(self, lang):
        T = self.i18n[lang]
        alt = {l: home_path(l) for l in LANGS}
        n = len(self.all)
        faq = T.get("faq") or []
        jsonld = [{"@context": "https://schema.org", "@type": "WebSite", "name": T["brand"], "url": self.site_url + home_path(lang),
                   "inLanguage": lang, "description": T["metaDesc"]}]
        if faq:
            jsonld.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]})
        best = ""
        if self.colls:
            best = ('<section id="best" class="section"><div class="container">'
                    '<h2 class="section__title">%s</h2><p class="section__sub">%s</p><div class="colls">%s</div>'
                    '</div></section>') % (esc(T["bestTitle"]), esc(T["bestSub"]), "".join(self.coll_tile(c, lang) for c in self.colls))
        faq_html = ""
        if faq:
            faq_html = ('<section class="section section--alt"><div class="container container--narrow">'
                        '<h2 class="section__title">%s</h2><div class="faq">%s</div></div></section>') % (
                esc(T["faqTitle"]), "".join('<details class="faq__item"><summary>%s</summary><p>%s</p></details>' % (esc(q), esc(a)) for q, a in faq))
        body = (
            '<body class="page-home">\n' + self.header(lang, alt) +
            '<main>'
            '<section class="hero"><div class="container">'
            '<h1 class="hero__title">%s</h1><p class="hero__sub">%s</p>'
            '<form class="search" role="search" action="#items" onsubmit="return false">'
            '<label class="visually-hidden" for="q">%s</label>'
            '<input id="q" class="search__input" type="search" placeholder="%s" autocomplete="off"></form>'
            '</div></section>%s'
            '<section id="items" class="section section--alt"><div class="container">'
            '<h2 class="section__title">%s</h2>%s'
            '<p class="found" id="found" aria-live="polite">%s</p>'
            '<div class="grid" id="grid">%s</div>'
            '<div class="empty" id="empty" hidden><p>%s</p><button type="button" class="btn btn--ghost" id="resetBtn">%s</button></div>'
            '</div></section>'
            '<section id="add" class="section"><div class="container">'
            '<h2 class="section__title">%s</h2><p class="section__sub">%s</p><div class="tiers%s">%s</div>'
            '<p class="paynote">%s</p></div></section>%s'
            '</main>\n'
        ) % (esc(T["heroTitle"]), esc(T["heroSub"]), esc(T["searchLabel"]), esc(T["searchPh"]), best,
             esc(T["itemsTitle"]), self.filters(lang), esc(T["found"].replace("{n}", str(n)).replace("{total}", str(n))),
             "".join(self.card(x, lang) for x in self.all), esc(T["empty"]), esc(T["reset"]),
             esc(T["addTitle"]), esc(T["addSub"]), " tiers--single" if len(T["plans"]) == 1 else "", self.plans_html(lang),
             esc(T["payNote"]), faq_html)
        body += self.footer(lang) + self.apply_dialog(lang) + self.scripts(lang) + "</body>\n</html>\n"
        self.files[home_path(lang).lstrip("/") + "index.html"] = self.head(lang, T["title"], T["metaDesc"], home_path(lang), alt, jsonld) + body

    def collection(self, c, lang):
        T = self.i18n[lang]
        ct = self.ctext(c, lang)
        xs = self.coll_items(c)
        path = self.coll_path(c["id"], lang)
        alt = {l: self.coll_path(c["id"], l) for l in LANGS}
        title = T["cTitle"].replace("{name}", ct["name"]).replace("{n}", str(len(xs))).replace("{brand}", T["brand"])
        jsonld = [self.breadcrumb_ld(lang, ct["name"], path),
                  {"@context": "https://schema.org", "@type": "ItemList", "name": ct["name"], "numberOfItems": len(xs),
                   "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": self.site_url + self.item_path(x["id"], lang),
                                        "name": name_of(x, lang)} for i, x in enumerate(xs)]}]
        others = "".join(self.coll_tile(o, lang, mini=True) for o in self.colls if o["id"] != c["id"])
        body = (
            '<body class="page-coll">\n' + self.header(lang, alt) +
            '<main><div class="container">%s'
            '<header class="coll-hero"><span class="coll-hero__ico">%s</span><h1>%s</h1><p class="coll-hero__tag">%s</p></header>'
            '<section class="section-in"><h2>%s: %d</h2><div class="grid">%s</div></section>%s'
            '<p class="back"><a class="btn btn--ghost" href="%s#items">%s</a></p>'
            '</div></main>\n'
        ) % (self.crumbs(lang, ct["name"]), icon(c.get("icon", "star")), esc(ct["name"]), esc(ct["intro"]),
             esc(T["cFor"]), len(xs), "".join(self.card(x, lang) for x in xs),
             '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>' % (esc(T["cOther"]), others) if others else "",
             home_path(lang), esc(T["tBack"]))
        body += self.footer(lang) + "</body>\n</html>\n"
        self.files[path.lstrip("/") + "index.html"] = self.head(lang, title, ct["intro"], path, alt, jsonld) + body

    def item(self, x, lang):
        T = self.i18n[lang]
        path = self.item_path(x["id"], lang)
        alt = {l: self.item_path(x["id"], l) for l in LANGS}
        name = name_of(x, lang)
        desc = x["desc_" + lang]
        cat = T["fields"][self.chips["id"]]["values"].get(x.get(self.chips["id"]), T["brand"]) if self.chips else T["brand"]
        title = T["tTitle"].replace("{name}", name).replace("{cat}", cat).replace("{brand}", T["brand"])
        href, rel = self.money.outbound(x, "noopener nofollow")
        facts = "".join("<dt>%s</dt><dd>%s</dd>" % (esc(T["fields"][f["id"]]["label"]), esc(value_text(f, x, lang, T)))
                        for f in self.fields if f.get("facts", True) and value_text(f, x, lang, T))
        key = self.chips["id"] if self.chips else None
        others = [o for o in self.all if o["id"] != x["id"]]
        if key:
            others.sort(key=lambda o: o.get(key) != x.get(key))  # stable: same category first, catalog order inside
        similar = "".join(self.card(o, lang) for o in others[:6])
        in_colls = [c for c in self.colls if matches(x, c["rule"], self.fields)]
        orig = ""
        if lang == "en" and (x.get("name_uk") or x.get("name_ru")):
            ol = "uk" if x.get("name_uk") else "ru"
            orig = '<p class="card__orig" lang="%s">%s</p>' % (ol, esc(x["name_" + ol]))
        work = {"@context": "https://schema.org", "@type": self.cfg.get("schema_type", "CreativeWork"), "name": name,
                "url": x["url"] or self.site_url + path, "description": desc}
        body = (
            '<body class="page-item">\n' + self.header(lang, alt) +
            '<main><div class="container">%s'
            '<article class="vendor"><div class="vendor__main">%s<h1 class="vendor__name">%s</h1>%s'
            '<h2>%s</h2><p class="vendor__desc">%s</p>'
            '<p><a class="btn btn--primary btn--lg" href="%s" target="_blank" rel="%s">%s %s</a></p>'
            '<p class="vendor__note">%s</p></div>'
            '<aside class="vendor__side">%s'
            '<div class="claim"><h2>%s</h2><p>%s</p><a class="btn btn--ghost" href="%s">%s</a>%s</div></aside>'
            '</article>%s'
            '<section class="section-in"><h2>%s</h2><div class="grid">%s</div></section>'
            '<p class="back"><a class="btn btn--ghost" href="%s#items">%s</a></p>'
            '</div></main>\n'
        ) % (self.crumbs(lang, name, ("#items", T["navItems"])), self.chip(x, lang), esc(name), orig,
             esc(T["tAbout"]), esc(desc), esc(href), rel, esc(self.money.visit_label(x, lang, T["visit"])), icon("arrow", "ico ico--sm"), esc(T["tNote"]),
             '<dl class="facts">%s</dl>' % facts if facts else "",
             esc(T["tClaim"]), esc(T["tClaimText"]), self.claim_link(lang, x["id"]), esc(T["tUpgrade"]), self.pay_buttons(x, lang),
             '<section class="section-in"><h2>%s</h2><div class="colls colls--mini">%s</div></section>' % (
                 esc(T["navBest"]), "".join(self.coll_tile(c, lang, mini=True) for c in in_colls)) if in_colls else "",
             esc(T["tSimilar"]), similar, home_path(lang), esc(T["tBack"]))
        body += self.footer(lang) + "</body>\n</html>\n"
        self.files[path.lstrip("/") + "index.html"] = self.head(lang, title, desc, path, alt, [work, self.breadcrumb_ld(lang, name, path)]) + body

    # ---------- data + assets ----------
    def data_js(self, lang):
        T = self.i18n[lang]
        used = {"check", "arrow"} | {f["icon"] for f in self.fields if f.get("icon")}
        for f in self.fields:
            used |= set((f.get("icons") or {}).values())
        fields = []
        for f in self.fields:
            lab = T["fields"][f["id"]]
            spec = {"id": f["id"], "kind": f["kind"], "label": lab["label"]}
            for k in ("filter", "card", "icon", "icons"):
                if f.get(k):
                    spec[k] = f[k]
            if f["kind"] in ("enum", "tags"):
                spec["values"] = [[v, lab["values"][v]] for v in f["values"]]
            if f.get("filter") in ("chips", "select"):
                spec["all"] = lab["all"]
            fields.append(spec)
        items = []
        for x in self.all:
            vals = {}
            for f in self.fields:
                if f["kind"] == "text":
                    vals[f["id"]] = x.get("%s_%s" % (f["id"], lang), "")
                elif x.get(f["id"]) is not None:
                    vals[f["id"]] = x[f["id"]]
            alt = " ".join(sorted({x["name"], x.get("name_ru", ""), x.get("name_uk", "")} - {name_of(x, lang), ""}))
            items.append(dict({"id": x["id"], "name": name_of(x, lang), "alt": alt, "url": x["url"], "desc": x["desc_" + lang],
                               "featured": bool(x.get("featured")), "plan": self.money.plan(x), "f": vals},
                              **self.money.data_fields(x, lang)))
        data = {
            "lang": lang, "brand": T["brand"],
            "t": {k: T[k] for k in ("found", "visit", "details", "featured", "top", "verified", "fHintGh", "fHintMail",
                                    "errRequired", "errUrl", "errEmail", "fCopied", "fCopy", "plans")},
            "fields": fields,
            "icons": {k: ICONS[k] for k in sorted(used)},
            "paths": {"item": prefix(lang) + "/" + self.it["path"] + "/"},
            "config": {"email": self.cfg.get("contact_email", ""), "issues": self.cfg.get("github_issues", ""),
                       "label": self.cfg.get("issue_label", self.folder)},
            "items": items,
        }
        return self.write_data_js(lang, data)

    def copy_assets(self):
        """Shared app.js / styles.css from core/assets, favicon from the theme colour and logo icon."""
        os.makedirs(os.path.join(self.root, "assets"), exist_ok=True)
        for name in ("app.js", "styles.css"):
            shutil.copyfile(os.path.join(CORE, "assets", name), os.path.join(self.root, "assets", name))
        accent = self.theme_vars.get("--accent", "#4a3db3")
        fav = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="16" fill="%s"/>'
               '<g transform="translate(12 12) scale(1.6667)" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" '
               'stroke-linejoin="round">%s</g></svg>\n') % (esc(accent), ICONS[self.cfg.get("logo_icon", "star")])
        self.files["assets/favicon.svg"] = fav
        if not os.path.exists(os.path.join(self.root, "vercel.json")):
            self.files["vercel.json"] = json.dumps(VERCEL_JSON, indent=2) + "\n"
        if not os.path.exists(os.path.join(self.root, ".vercelignore")):
            self.files[".vercelignore"] = "README.md\n__pycache__\n"

    def sitemap(self):
        groups = [{l: home_path(l) for l in LANGS}]
        groups += [{l: self.coll_path(c["id"], l) for l in LANGS} for c in self.colls]
        groups += [{l: self.item_path(x["id"], l) for l in LANGS} for x in self.all]
        super().sitemap(groups, self.updated)

    def build(self):
        self.copy_assets()
        self.data_versions = {l: self.data_js(l) for l in LANGS}
        for l in LANGS:
            self.home(l)
            for c in self.colls:
                self.collection(c, l)
            for x in self.all:
                self.item(x, l)
        self.sitemap()
        return self.write_files()


VERCEL_JSON = {
    "$schema": "https://openapi.vercel.sh/vercel.json",
    "git": {"deploymentEnabled": False},
    "trailingSlash": True,
    # trailingSlash runs before redirects (/ua -> /ua/), so sources must end with "/" or they never fire.
    "redirects": [{"source": "/ua/", "destination": "/uk/", "permanent": True},
                  {"source": "/ua/:path+/", "destination": "/uk/:path+/", "permanent": True}],
    "headers": [
        {"source": "/assets/(.*)", "headers": [{"key": "Cache-Control", "value": "public, max-age=0, must-revalidate"}]},
        {"source": "/(.*)", "headers": [{"key": "X-Content-Type-Options", "value": "nosniff"},
                                        {"key": "Referrer-Policy", "value": "strict-origin-when-cross-origin"},
                                        {"key": "X-Frame-Options", "value": "SAMEORIGIN"}]}],
}


def is_core_catalog(folder):
    path = os.path.join(folder, "site.json")
    if not os.path.isfile(path):
        return False
    try:
        return load_json(path).get("engine") == "core"
    except ValueError:
        return False


def core_catalogs(repo=REPO):
    return sorted(d for d in os.listdir(repo) if not d.startswith(".") and is_core_catalog(os.path.join(repo, d)))


def run(folder, check_only=False):
    root = os.path.abspath(folder)
    errors = validate(root)
    if errors:
        print("%s: %d problem(s):" % (os.path.basename(root), len(errors)))
        for e in errors:
            print("  - " + e)
        return 1
    if check_only:
        print("%s: OK" % os.path.basename(root))
        return 0
    site = CatalogSite(root)
    n = site.build()
    bad = site.cyrillic_en_pages(re.compile(r'<p class="card__orig" lang="(uk|ru)">[^<]*</p>'))
    if bad:
        print("Cyrillic found in EN pages:", bad[:5])
        return 1
    print("Built %d files for %s (%d items, %d collections)" % (n, site.site_url, len(site.all), len(site.colls)))
    return 0


def new_catalog(folder, repo=REPO):
    """Copy core/example (site.json, items.json, i18n.json) into a new top-level folder. Nothing is built or published:
    edit the files, run core/catalog.py <folder>, commit; publish_catalogs.yml publishes it after the merge."""
    name = os.path.basename(os.path.normpath(folder))
    if not ID.match(name):
        raise SystemExit("folder name must be lowercase-with-dashes, e.g. pet-shelters")
    dest = os.path.join(repo, name)
    if os.path.exists(dest):
        raise SystemExit("%s already exists" % name)
    os.makedirs(dest)
    for f in ("items.json", "i18n.json"):
        shutil.copyfile(os.path.join(CORE, "example", f), os.path.join(dest, f))
    cfg = load_json(os.path.join(CORE, "example", "site.json"))
    cfg.update({"site_url": "https://%s.vercel.app" % name, "vercel_names": [name], "issue_label": name})
    with open(os.path.join(dest, "site.json"), "w", encoding="utf-8") as f:
        f.write(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    print("Created %s/ (site.json, items.json, i18n.json) from core/example.\n"
          "Next: edit the three files, run  python3 core/catalog.py %s  and commit the folder." % (name, name))
    return 0


def main(argv):
    if argv[:1] == ["--new"] and len(argv) == 2:
        return new_catalog(argv[1])
    check = "--check" in argv
    args = [a for a in argv if not a.startswith("--")]
    if "--all" in argv:
        args = [os.path.join(REPO, d) for d in core_catalogs()]
        if not args:
            print('No folders with "engine": "core" in site.json.')
            return 0
    if not args:
        print(__doc__)
        return 2
    return max(run(a, check) for a in args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
