#!/usr/bin/env python3
"""Catalog factory (step 7): Gemini drafts a whole config-driven catalog, every link is checked, a person reviews.

    python3 core/factory.py new --topic "Free coding courses for kids" [--folder kids-coding] [--force]
    python3 core/factory.py new                       # topic from core/factory/topics.txt, else Gemini suggests one
    options: --items N  --exclude-file F (topics / folders already tried, one per line)  --report F  --today D  --dry-run

Steps:
  1. limits: Vercel Hobby allows 200 projects (core/factory/config.json "max_projects" leaves room for the rest);
  2. topic score 0-5 - one point for each: real search demand in EN/RU/UK; 30+ real entities with official websites;
     evergreen; monetization (affiliate programs or ad-friendly); low risk (not medical / financial / legal advice,
     adult, gambling, personal data). Overlap with an existing catalog = rejected. Below "min_score" (3) the topic is
     rejected unless --force;
  3. Gemini designs site.json fields + collections and writes the texts in EN / RU / UK;
  4. items in batches: name, official link, three descriptions, field values. EVERY link is opened: it must answer,
     be a real HTML page (not parked / for sale) and mention the name; one item per website;
  5. the catalog validator (core/catalog.py) runs; items it rejects and collections with < 3 items are dropped;
     fewer than "items_min" checked items -> nothing is written;
  6. the folder is written and built. The "New catalog" workflow opens a pull request: a person checks it and merges
     (1-2 per week); publish_catalogs.yml then publishes it to Vercel and registers it in Google / Yandex.
site.json gets "factory": {created, topic, score, criteria, ...}; core/review.py uses it on day 60 / 90.
Gemini calls follow core/gemini.py (model list from the API, rings of cells, pauses).
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)  # run as a script: core/html.py must not shadow the stdlib html module
import argparse  # noqa: E402
import concurrent.futures  # noqa: E402
import datetime  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402
from urllib.parse import urlsplit, urlunsplit  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.append(REPO)
from core import catalog  # noqa: E402
from core.icons import ICONS  # noqa: E402
from core.importer import slugify  # noqa: E402
from core.monetize import host_of  # noqa: E402
from core.site import CYRILLIC, LANGS  # noqa: E402

FACTORY = os.path.join(REPO, "core", "factory")
CRITERIA = ["demand", "entities", "evergreen", "monetization", "low_risk"]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
PARKED = ("domain is for sale", "buy this domain", "this domain may be for sale", "domain parking", "parkingcrew",
          "sedoparking", "hugedomains", "dan.com", "is parked", "domain has expired", "account suspended")
STOP = {"the", "and", "for", "app", "com", "org", "net", "online", "www", "official", "free", "club", "school",
        "academy", "studio", "center", "centre", "group", "project", "foundation", "inc", "ltd", "llc"}


class FactoryError(Exception):
    pass


def log(msg):
    print(msg, flush=True)


def load_config():
    return catalog.load_json(os.path.join(FACTORY, "config.json"))


# ---------- what exists already ----------
def existing_catalogs(repo=REPO):
    """[{folder, brand, title, topic, published}] of every top-level folder with site.json (any engine)."""
    out = []
    for d in sorted(os.listdir(repo)):
        path = os.path.join(repo, d, "site.json")
        if d.startswith(".") or not os.path.isfile(path):
            continue
        try:
            cfg = catalog.load_json(path)
        except ValueError:
            continue
        brand = title = ""
        try:
            en = catalog.load_json(os.path.join(repo, d, "i18n.json")).get("en", {})
            brand, title = en.get("brand", ""), en.get("title", "")
        except (OSError, ValueError):
            pass
        out.append({"folder": d, "brand": brand, "title": title or cfg.get("title", ""),
                    "topic": (cfg.get("factory") or {}).get("topic", ""), "published": bool(cfg.get("vercel_project"))})
    return out


def norm_topic(t):
    return " ".join(re.findall(r"[a-zа-яёіїєґ0-9]+", str(t).lower()))


def read_lines(path):
    if not path or not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [x.strip() for x in f.read().splitlines() if x.strip() and not x.strip().startswith("#")]


def queued_topics(exclude, existing):
    """core/factory/topics.txt: "topic" or "folder | topic" per line; the first one not tried yet."""
    done = {norm_topic(x) for x in exclude} | {norm_topic(c["folder"]) for c in existing} | \
        {norm_topic(c["topic"]) for c in existing if c["topic"]}
    out = []
    for line in read_lines(os.path.join(FACTORY, "topics.txt")):
        folder, _, topic = line.partition("|") if "|" in line else ("", "", line)
        folder, topic = folder.strip(), topic.strip()
        if norm_topic(topic) in done or (folder and norm_topic(folder) in done):
            continue
        out.append((topic, folder))
    return out


# ---------- prompts ----------
def existing_text(existing):
    return "\n".join("- %s: %s" % (c["folder"], c["title"] or c["topic"] or c["brand"]) for c in existing) or "- (none)"


def score_prompt(topic, existing):
    return """You evaluate a topic for a new independent web catalog (directory) in English, Russian and Ukrainian.
Topic: "%s"

Existing catalogs (a new one must not duplicate any of them):
%s

Answer each criterion strictly true/false:
- demand: people really search for this in English AND in Russian/Ukrainian (lists, "best", "free", comparisons);
- entities: there are at least 30 real, currently working organizations, services, apps or resources on this topic,
  each with its own official website (not articles, not marketplace listings);
- evergreen: still relevant in 2-3 years (not a one-off event or a fad);
- monetization: affiliate programs exist for many entries OR the audience is ad-friendly;
- low_risk: NOT medical/financial/legal advice, NOT adult, gambling, weapons, drugs, NOT about private persons.
Also: "overlap": folder name of an existing catalog with the same audience and purpose, or "".
Return JSON only: {"criteria": {"demand": bool, "entities": bool, "evergreen": bool, "monetization": bool,
"low_risk": bool}, "overlap": "", "reasons": "2-3 short sentences in English"}""" % (topic, existing_text(existing))


def ideas_prompt(existing, exclude, n=8):
    return """Suggest %d topics for new independent web catalogs (directories of real organizations, services, apps or
resources with official websites) for a global audience, in English, Russian and Ukrainian.
Good topics: evergreen, people search for them, 30-150 real entries exist, affiliate programs or ad-friendly
audience. Avoid medical / financial / legal advice, adult, gambling, crypto, news, private persons.
Do not repeat or overlap these existing catalogs:
%s
Do not suggest these (already tried): %s
Return JSON only: [{"topic": "short description in English", "folder": "lowercase-with-dashes, max 30 chars"}]""" % (
        n, existing_text(existing), "; ".join(exclude[-60:]) or "none")


def design_prompt(topic, folder_hint):
    return """Design a web catalog (directory) about: "%s".
It lists real organizations / services / apps / resources, each with an official website. Pages exist in English (en),
Russian (ru) and Ukrainian (uk). Translations must be natural; Ukrainian must be real Ukrainian (not Russian).

Return JSON only with exactly these keys:
{
 "folder": "%s",
 "brand": "2-3 word brand name in Latin letters, same for all languages",
 "logo_icon": one of %s,
 "accent": "#rrggbb dark enough for white text",
 "fields": [
   {"id": "lowercase_id", "kind": "enum", "filter": "chips", "values": ["value-id", ...], "icons": {"value-id": icon},
    "labels": {"en": {"label": "...", "all": "All ...", "values": {"value-id": "Label"}}, "ru": {...}, "uk": {...}}},
   ...
 ],
 "collections": [
   {"id": "lowercase-with-dashes", "icon": icon, "rule": {"field_id": "value-id" or ["value-id", ...] or true},
    "texts": {"en": {"name": "...", "intro": "one sentence"}, "ru": {...}, "uk": {...}}}
 ],
 "texts": {"en": {"title": "max 65 chars, with the main search phrase", "metaDesc": "120-160 chars",
                  "heroTitle": "...", "heroSub": "one sentence", "itemsTitle": "All ...",
                  "faq": [["question", "answer"], ["question", "answer"], ["question", "answer"]]},
           "ru": {...same keys...}, "uk": {...same keys...}}
}
Rules for fields (2 to 4 fields):
- exactly ONE field with "kind": "enum" and "filter": "chips": the main category, 4-8 values, every item has one;
- optional: one "kind": "tags" field ("filter": "select", 4-10 values, an item can have several);
- optional: one more "kind": "enum" with "filter": "select" (e.g. pricing: free / freemium / paid);
- optional: one "kind": "flag" ("filter": "toggle") for a yes/no property that matters to visitors; its labels can
  also have "yes" / "no";
- optional: one "kind": "text" (no filter, no values) for a short fact such as price or minimum age.
Field ids: lowercase letters and _, not one of: id, name, url, desc, plan, featured, own. Value ids: lowercase-with-dashes.
Icons: only from the list above. Collections: 3 to 6, each rule uses fields above and must match many items.""" % (
        topic, folder_hint or "lowercase-with-dashes, max 30 chars", sorted(ICONS))


def items_prompt(topic, cfg, labels_en, n, exclude_names, exclude_hosts):
    lines = []
    for f in cfg["fields"]:
        if f["kind"] == "text":
            lines.append('"%s_en", "%s_ru", "%s_uk": short text (max 40 chars) - %s' % (
                f["id"], f["id"], f["id"], labels_en[f["id"]]["label"]))
        elif f["kind"] == "flag":
            lines.append('"%s": true / false / null if unknown - %s' % (f["id"], labels_en[f["id"]]["label"]))
        else:
            many = "a list of one or more" if f["kind"] == "tags" else "exactly one"
            lines.append('"%s": %s of %s - %s' % (f["id"], many, f["values"], labels_en[f["id"]]["label"]))
    return """List %d real, currently working entries for a catalog about: "%s".
Each entry must be a real organization / service / app / resource with its OWN official website (home page link,
https). No articles, no marketplace or social media pages, no invented names. Prefer well-known and reputable ones,
then good smaller ones. Different entries must have different websites.
Do NOT include (already in the catalog): %s
Do NOT use these websites: %s

Return JSON only: a list of objects with keys:
"name": official name in Latin letters,
"url": official website, https,
"desc_en": 120-300 characters, factual: what it is, for whom, what is free or paid; no hype, no superlatives,
"desc_ru": the same in natural Russian, "desc_uk": the same in natural Ukrainian (not Russian),
%s""" % (n, topic, "; ".join(exclude_names[-150:]) or "nothing yet", ", ".join(exclude_hosts[-150:]) or "none",
         ",\n".join(lines))


# ---------- design -> site.json + i18n.json ----------
def _hex(s):
    m = re.match(r"^#?([0-9a-fA-F]{6})$", str(s).strip())
    return tuple(int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4)) if m else None


def _css(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(c)))) for c in rgb)


def _mix(rgb, other, t):
    return tuple(a + (b - a) * t for a, b in zip(rgb, other))


def _lum(rgb):
    def ch(c):
        c /= 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def theme(accent):
    """Accent colour -> theme with enough contrast for white button text (4.5:1)."""
    rgb = _hex(accent) or (74, 61, 179)
    while (1.05 / (_lum(rgb) + 0.05)) < 4.5:
        rgb = _mix(rgb, (0, 0, 0), 0.12)
    return {"color": _css(_mix(rgb, (255, 255, 255), 0.95)),
            "vars": {"--accent": _css(rgb), "--accent-hover": _css(_mix(rgb, (0, 0, 0), 0.2)),
                     "--accent-soft": _css(_mix(rgb, (255, 255, 255), 0.88))}}


def clean_folder(s):
    if not re.search(r"[a-zA-Z0-9а-яА-ЯёЁіїєґІЇЄҐ]", str(s or "")):
        return ""
    s = slugify(s)[:30].strip("-")
    return s if catalog.ID.match(s) and s not in catalog.RESERVED_PATHS else ""


def _txt(x, limit=400):
    return re.sub(r"\s+", " ", str(x or "")).strip()[:limit]


def build_config(design, topic, folder, today, score):
    """Gemini design -> (site.json dict, i18n.json dict). Unknown / broken parts are dropped, not trusted."""
    fields, labels = [], {l: {} for l in LANGS}
    kinds_seen = {"chips": 0, "tags": 0, "select": 0, "flag": 0, "text": 0}
    for f in design.get("fields") or []:
        fid = str(f.get("id", "")).strip().lower()
        kind, filt = f.get("kind"), f.get("filter")
        if not catalog.FIELD_ID.match(fid) or fid in catalog.RESERVED_FIELDS or any(x["id"] == fid for x in fields):
            continue
        lab = f.get("labels") or {}
        if not all(isinstance(lab.get(l), dict) and _txt(lab[l].get("label")) for l in LANGS):
            continue
        out = {"id": fid, "kind": kind}
        if kind in ("enum", "tags"):
            vals = []
            for v in f.get("values") or []:
                v = slugify(v)
                if catalog.ID.match(v) and v not in vals:
                    vals.append(v)
            if not 2 <= len(vals) <= 12 or not all(all(_txt((lab[l].get("values") or {}).get(v)) for v in vals) for l in LANGS):
                continue
            out["values"] = vals
            slot = "tags" if kind == "tags" else ("chips" if filt == "chips" and not kinds_seen["chips"] else "select")
            if kinds_seen[slot]:
                continue
            kinds_seen[slot] += 1
            out["filter"] = "select" if slot == "tags" else slot
            if slot == "chips":
                icons = {v: ic for v, ic in (f.get("icons") or {}).items() if v in vals and ic in ICONS}
                if icons:
                    out["icons"] = icons
            else:
                out["card"] = True
            if kind == "tags":
                out["required"] = False
        elif kind == "flag":
            if kinds_seen["flag"]:
                continue
            kinds_seen["flag"] += 1
            out.update({"filter": "toggle", "card": True, "required": False})
        elif kind == "text":
            if kinds_seen["text"]:
                continue
            kinds_seen["text"] += 1
            out.update({"card": True, "required": False})
        else:
            continue
        if kind != "enum" or out.get("filter") != "chips":
            ic = f.get("icon")
            if ic in ICONS:
                out["icon"] = ic
        fields.append(out)
        for l in LANGS:
            t = {"label": _txt(lab[l]["label"], 40)}
            if out.get("filter") in ("chips", "select"):
                t["all"] = _txt(lab[l].get("all"), 40) or t["label"]
            if "values" in out:
                t["values"] = {v: _txt(lab[l]["values"][v], 40) for v in out["values"]}
            for k in ("yes", "no"):
                if kind == "flag" and _txt(lab[l].get(k)):
                    t[k] = _txt(lab[l][k], 30)
            labels[l][fid] = t
        if len(fields) == 4:
            break
    if not kinds_seen["chips"]:
        raise FactoryError("the design has no main category field (enum + chips)")
    by_id = {f["id"]: f for f in fields}

    colls, ctexts = [], {l: {} for l in LANGS}
    for c in design.get("collections") or []:
        cid = slugify(c.get("id", ""))
        rule, ok = {}, True
        for fid, want in (c.get("rule") or {}).items():
            f = by_id.get(fid)
            if not f or f["kind"] == "text":
                ok = False
            elif f["kind"] == "flag":
                ok = ok and isinstance(want, bool)
                rule[fid] = want
            else:
                ws = [slugify(w) for w in (want if isinstance(want, list) else [want])]
                ok = ok and bool(ws) and not set(ws) - set(f["values"])
                rule[fid] = ws if len(ws) > 1 else (ws[0] if ws else None)
        texts = c.get("texts") or {}
        if not ok or not rule or not catalog.ID.match(cid) or cid in [x["id"] for x in colls] or not all(
                isinstance(texts.get(l), dict) and _txt(texts[l].get("name")) and _txt(texts[l].get("intro")) for l in LANGS):
            continue
        colls.append({"id": cid, "icon": c.get("icon") if c.get("icon") in ICONS else "star", "rule": rule})
        for l in LANGS:
            ctexts[l][cid] = {"name": _txt(texts[l]["name"], 80), "intro": _txt(texts[l]["intro"], 300)}
        if len(colls) == 6:
            break

    brand = _txt(design.get("brand"), 40)
    if not brand or CYRILLIC.search(brand):
        brand = " ".join(w.capitalize() for w in folder.split("-")[:3])
    i18n = {}
    footer = {"en": "%s is an independent catalog. We are not affiliated with the services listed.",
              "ru": "%s — независимый каталог. Мы не связаны с перечисленными сервисами.",
              "uk": "%s — незалежний каталог. Ми не пов'язані з переліченими сервісами."}
    for l in LANGS:
        t = (design.get("texts") or {}).get(l) or {}
        out = {"brand": brand}
        for k, n in (("title", 70), ("metaDesc", 170), ("heroTitle", 90), ("heroSub", 220), ("itemsTitle", 50)):
            out[k] = _txt(t.get(k), n)
        out["footer"] = footer[l] % brand
        out["faq"] = [[_txt(q, 200), _txt(a, 600)] for q, a in (x for x in (t.get("faq") or [])
                                                                if isinstance(x, list) and len(x) == 2) if _txt(q) and _txt(a)][:5]
        out["fields"], out["collections"] = labels[l], ctexts[l]
        i18n[l] = out
    cfg = {
        "engine": "core",
        "site_url": "https://%s.vercel.app" % folder,
        "vercel_names": list(dict.fromkeys([slugify(brand)[:40], folder, folder + "-catalog"])),
        "contact_email": "",
        "github_issues": "https://github.com/kostruband-blip/creator-directory/issues/new",
        "issue_label": folder,
        "logo_icon": design.get("logo_icon") if design.get("logo_icon") in ICONS else "star",
        "schema_type": "WebSite",
        "items": {"file": "items.json", "path": "t"},
        "fields": fields,
        "collections": colls,
        "theme": theme(design.get("accent")),
        "factory": dict({"created": today, "topic": topic}, **score),
    }
    return cfg, i18n


# ---------- items ----------
def clean_url(u):
    u = str(u or "").strip()
    if u.startswith("http://"):
        u = "https://" + u[7:]
    p = urlsplit(u)
    if p.scheme != "https" or "." not in p.netloc or " " in u:
        return ""
    query = "&".join(q for q in p.query.split("&") if q and not re.match(r"(utm_|ref=|fbclid|gclid)", q))
    return urlunsplit(("https", p.netloc.lower(), p.path or "/", query, ""))


def name_tokens(name, url):
    words = [w for w in re.findall(r"[a-z0-9\u0430-\u044f\u0451\u0456\u0457\u0454\u0491]+", str(name).lower())
             if len(w) >= 3 and w not in STOP]
    return words or [host_of(url).split(".")[0]]


def check_url(url, name, timeout=20):
    """(ok, final_url, reason): the link answers, is HTML, is not parked and mentions the name."""
    return open_page(url, name, timeout)[:3]


def open_page(url, name, timeout=20):
    """check_url + the page text (lowercase, first 400 kB): (ok, final_url, reason, body)."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*;q=0.8",
                                               "Accept-Language": "en,ru;q=0.8,uk;q=0.7"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            final, ctype = r.geturl(), r.headers.get("Content-Type", "")
            body = r.read(400000).decode("utf-8", "replace").lower()
    except urllib.error.HTTPError as e:
        return False, url, "HTTP %s" % e.code, ""
    except Exception as e:
        return False, url, "no answer (%s)" % type(e).__name__, ""
    if "html" not in ctype.lower():
        return False, final, "not an HTML page", ""
    if any(p in body for p in PARKED):
        return False, final, "parked / for sale", ""
    toks = name_tokens(name, url)
    hosts = (host_of(url) + " " + host_of(final)).replace("-", "")
    if not any(t in body or t in hosts for t in toks):
        return False, final, "page does not mention %s" % name, ""
    return True, clean_url(final) or url, "", body


def check_urls(cands, checker=check_url, workers=8):
    out = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(checker, c["url"], c["name"]): i for i, c in enumerate(cands)}
        for fut in concurrent.futures.as_completed(futs):
            try:
                out[futs[fut]] = fut.result()
            except Exception as e:  # a checker bug must not stop the run
                out[futs[fut]] = (False, cands[futs[fut]]["url"], "check failed: %s" % e)
    return [out[i] for i in range(len(cands))]


def clean_item(raw, cfg):
    """Gemini item -> catalog item (without id) or (None, reason)."""
    if not isinstance(raw, dict):
        return None, "not an object"
    name, url = _txt(raw.get("name"), 80), clean_url(raw.get("url"))
    if not name or not url:
        return None, "no name or https link"
    if CYRILLIC.search(name):
        return None, "name is not in Latin letters"
    it = {"name": name, "url": url}
    for l in LANGS:
        it["desc_" + l] = _txt(raw.get("desc_" + l), 460)
    for f in cfg["fields"]:
        fid, kind = f["id"], f["kind"]
        if kind == "text":
            vals = [_txt(raw.get("%s_%s" % (fid, l)), 80) for l in LANGS]
            if all(vals) and not CYRILLIC.search(vals[0]):
                for l, v in zip(LANGS, vals):
                    it["%s_%s" % (fid, l)] = v
            continue
        v = raw.get(fid)
        if kind == "flag":
            if isinstance(v, bool):
                it[fid] = v
            continue
        vals = [slugify(x) for x in (v if isinstance(v, list) else [v]) if x not in (None, "")]
        vals = [x for x in dict.fromkeys(vals) if x in f["values"]]
        if kind == "enum":
            if not vals:
                return None, "%s %r is not one of %s" % (fid, v, f["values"])
            it[fid] = vals[0]
        elif vals:
            it[fid] = vals
    return it, ""


def write_folder(dest, cfg, i18n, items, today):
    os.makedirs(dest, exist_ok=True)
    for name, data in (("site.json", cfg), ("i18n.json", i18n), ("items.json", {"updated": today, "items": items})):
        with open(os.path.join(dest, name), "w", encoding="utf-8") as f:
            f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def settle(cfg, i18n, items, today):
    """Run the catalog validator; drop the items and collections it rejects. -> (items, dropped notes, errors left)."""
    notes = []
    tmp = tempfile.mkdtemp()
    try:
        for _ in range(4):
            write_folder(tmp, cfg, i18n, items, today)
            errors = catalog.validate(tmp)
            if not errors:
                return items, notes, []
            bad_items = set()
            for e in errors:
                m = re.match(r"item #\d+ \(([^)]*)\): (.*)", e)
                if m:
                    bad_items.add(m.group(1))
                    notes.append("%s: %s" % (m.group(1), m.group(2)))
            if bad_items:
                items = [x for x in items if x["id"] not in bad_items]
                continue
            bad_colls = {m.group(1) for m in (re.match(r"site\.json collection (\S+): only \d+ matching", e) for e in errors) if m}
            if not bad_colls:
                return items, notes, errors
            cfg["collections"] = [c for c in cfg["collections"] if c["id"] not in bad_colls]
            for l in LANGS:
                for cid in bad_colls:
                    i18n[l]["collections"].pop(cid, None)
            notes += ["collection %s dropped: fewer than 3 items" % c for c in sorted(bad_colls)]
        return items, notes, catalog.validate(tmp)
    finally:
        shutil.rmtree(tmp)


# ---------- the whole run ----------
def score_topic(g, topic, existing):
    ans = g.ask_json(score_prompt(topic, existing))
    crit = {k: (ans.get("criteria") or {}).get(k) is True for k in CRITERIA}
    overlap = str(ans.get("overlap") or "").strip()
    if overlap not in [c["folder"] for c in existing]:
        overlap = ""
    return {"score": sum(crit.values()), "criteria": crit, "overlap": overlap, "reasons": _txt(ans.get("reasons"), 500)}


def pick_topic(g, exclude, existing, report):
    for topic, folder in queued_topics(exclude, existing):
        report["source"] = "core/factory/topics.txt"
        return topic, folder
    ideas = g.ask_json(ideas_prompt(existing, exclude))
    done = {norm_topic(x) for x in exclude} | {norm_topic(c["folder"]) for c in existing}
    for idea in ideas if isinstance(ideas, list) else []:
        topic, folder = _txt((idea or {}).get("topic"), 160), clean_folder((idea or {}).get("folder", ""))
        if topic and norm_topic(topic) not in done and norm_topic(folder) not in done:
            report["source"] = "suggested by Gemini"
            return topic, folder
    raise FactoryError("no new topic: add one to core/factory/topics.txt or run with --topic")


def create(g, topic="", folder="", items_target=None, force=False, exclude=(), today=None, dry_run=False,
           checker=check_url, repo=REPO, fcfg=None):
    """Returns the report dict; report["folder"] is set when the catalog was written."""
    fcfg = fcfg or load_config()
    today = today or datetime.date.today().isoformat()
    exclude = list(exclude)
    existing = existing_catalogs(repo)
    report = {"topic": topic, "written": False, "rejected_links": [], "dropped": [], "warnings": []}

    projects = sum(1 for c in existing) + 1 + int(fcfg.get("other_vercel_projects", 0))
    if projects >= int(fcfg["max_projects"]):
        raise FactoryError("Vercel project limit: %d of %d used (Hobby allows 200)" % (projects, fcfg["max_projects"]))

    tries = 0
    while True:
        if not topic:
            topic, folder = pick_topic(g, exclude, existing, report)
        report["topic"] = topic
        sc = score_topic(g, topic, existing)
        report.update(sc)
        log("Topic: %s -> score %d/5 %s%s" % (topic, sc["score"], sc["criteria"],
                                             " overlap with " + sc["overlap"] if sc["overlap"] else ""))
        if sc["overlap"] and not force:
            reason = "overlaps the existing catalog %s" % sc["overlap"]
        elif sc["score"] < int(fcfg["min_score"]) and not force:
            reason = "score %d/5 is below %s" % (sc["score"], fcfg["min_score"])
        else:
            break
        tries += 1
        if report.get("source") == "suggested by Gemini" and tries < 3:
            log("  rejected (%s), next idea" % reason)
            exclude.append(topic)
            topic = folder = ""
            continue
        report["reason"] = reason
        return report

    design = g.ask_json(design_prompt(topic, folder))
    folder = clean_folder(folder) or clean_folder(design.get("folder", "")) or clean_folder(topic)
    if folder in [c["folder"] for c in existing] or os.path.exists(os.path.join(repo, folder)):
        folder = clean_folder(folder[:26] + "-" + today[2:4] + today[5:7])
        if os.path.exists(os.path.join(repo, folder)):
            raise FactoryError("folder %s already exists" % folder)
    report["folder_name"] = folder
    cfg, i18n = build_config(design, topic, folder, today, {k: sc[k] for k in ("score", "criteria", "reasons")})
    labels_en = i18n["en"]["fields"]

    target = int(items_target or fcfg["items_target"])
    items, ids, hosts, names = [], set(), set(), []
    for rnd in range(int(fcfg["max_rounds"])):
        if len(items) >= target:
            break
        want = min(int(fcfg["batch"]), target - len(items) + 4)
        try:
            raw = g.ask_json(items_prompt(topic, cfg, labels_en, want, names, sorted(hosts)))
        except Exception as e:
            report["warnings"].append("items round %d failed: %s" % (rnd + 1, e))
            continue
        cands = []
        for r in raw if isinstance(raw, list) else []:
            it, why = clean_item(r, cfg)
            if not it:
                report["dropped"].append("%s: %s" % (_txt((r or {}).get("name") if isinstance(r, dict) else r, 60), why))
                continue
            h = host_of(it["url"])
            if h in hosts or it["name"].lower() in [n.lower() for n in names]:
                continue
            hosts.add(h)
            names.append(it["name"])
            cands.append(it)
        for it, (ok, final, why) in zip(cands, check_urls(cands, checker)):
            if not ok:
                report["rejected_links"].append("%s (%s): %s" % (it["name"], it["url"], why))
                continue
            if host_of(final) != host_of(it["url"]):
                if host_of(final) in hosts:
                    report["rejected_links"].append("%s: redirects to %s, already listed" % (it["name"], host_of(final)))
                    continue
                hosts.add(host_of(final))
                it["url"] = final
            iid = slugify(it["name"])
            base, n = iid, 2
            while iid in ids or iid in catalog.RESERVED_PATHS:
                iid, n = "%s-%d" % (base, n), n + 1
            ids.add(iid)
            items.append(dict({"id": iid}, **it))
        log("  round %d: %d checked items so far" % (rnd + 1, len(items)))

    items = items[:target]
    for x in items[:min(3, len(items))]:
        x["featured"] = True
    items, notes, errors = settle(cfg, i18n, items, today)
    report["dropped"] += notes
    report["items"] = len(items)
    report["collections"] = [c["id"] for c in cfg["collections"]]
    report["models"] = sorted(set(g.used))
    cfg["factory"]["models"] = report["models"]
    if errors:
        report["reason"] = "the catalog does not pass validation: " + "; ".join(errors[:5])
        return report
    if len(items) < int(fcfg["items_min"]):
        report["reason"] = "only %d checked items (need %s)" % (len(items), fcfg["items_min"])
        return report
    if len(cfg["collections"]) < 2:
        report["warnings"].append("only %d collection(s)" % len(cfg["collections"]))
    if dry_run:
        report["reason"] = "dry run: nothing written"
        return report
    dest = os.path.join(repo, folder)
    write_folder(dest, cfg, i18n, items, today)
    if catalog.run(dest) != 0:
        shutil.rmtree(dest)
        raise FactoryError("the catalog was generated but does not build")
    report.update({"written": True, "folder": folder, "brand": i18n["en"]["brand"], "title": i18n["en"]["title"]})
    return report


def report_md(rep, published_week=None):
    out = []
    if rep.get("written"):
        out.append("## New catalog: %s (`%s/`)" % (rep["brand"], rep["folder"]))
    else:
        out.append("## No catalog created")
        out.append("**Reason:** %s" % rep.get("reason", "?"))
    out.append("- Topic: %s%s" % (rep.get("topic", ""), " (%s)" % rep["source"] if rep.get("source") else ""))
    if "score" in rep:
        crit = rep.get("criteria", {})
        out.append("- Topic score: **%d/5** (%s)" % (rep["score"], ", ".join(
            "%s %s" % ("✅" if crit.get(k) else "❌", k) for k in CRITERIA)))
        if rep.get("reasons"):
            out.append("- Why: %s" % rep["reasons"])
    if "items" in rep:
        out.append("- Checked items: **%d**; collections: %s" % (rep["items"], ", ".join(rep.get("collections", [])) or "none"))
    if rep.get("models"):
        out.append("- Gemini models: %s" % ", ".join(rep["models"]))
    if published_week is not None:
        out.append("- Catalogs published in the last 7 days: **%d** (plan: 1-2 per week)" % published_week)
    for title, key in (("Links rejected by the check", "rejected_links"), ("Dropped", "dropped"), ("Warnings", "warnings")):
        if rep.get(key):
            out.append("\n<details><summary>%s: %d</summary>\n\n%s\n</details>" % (
                title, len(rep[key]), "\n".join("- " + x for x in rep[key][:80])))
    return "\n".join(out) + "\n"


def write_outputs(rep, md):
    gout, summ = os.environ.get("GITHUB_OUTPUT"), os.environ.get("GITHUB_STEP_SUMMARY")
    if gout:
        with open(gout, "a", encoding="utf-8") as f:
            f.write("created=%s\nfolder=%s\nbrand=%s\nscore=%s\nitems=%s\n" % (
                "true" if rep.get("written") else "false", rep.get("folder", ""),
                str(rep.get("brand", "")).replace("\n", " "), rep.get("score", ""), rep.get("items", "")))
    if summ:
        with open(summ, "a", encoding="utf-8") as f:
            f.write(md)


def main(argv):
    ap = argparse.ArgumentParser(description="Gemini drafts a new config-driven catalog (step 7)")
    ap.add_argument("cmd", choices=["new"])
    ap.add_argument("--topic", default="")
    ap.add_argument("--folder", default="")
    ap.add_argument("--items", type=int, default=0)
    ap.add_argument("--force", action="store_true", help="ignore a low topic score / overlap")
    ap.add_argument("--exclude-file", default="")
    ap.add_argument("--report", default="")
    ap.add_argument("--today", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    from core.gemini import Gemini
    from core.review import published_in_last
    folder = clean_folder(a.folder) if a.folder else ""
    if a.folder and not folder:
        raise SystemExit("--folder must be lowercase-with-dashes")
    try:
        rep = create(Gemini(), a.topic.strip(), folder, a.items or None, a.force, read_lines(a.exclude_file),
                     a.today or None, a.dry_run)
    except Exception as e:  # FactoryError, GeminiError: a clear report (the traceback goes to the log)
        if not isinstance(e, FactoryError) and type(e).__name__ != "GeminiError":
            import traceback
            traceback.print_exc()
        rep = {"written": False, "reason": "%s" % e, "topic": a.topic}
    md = report_md(rep, published_in_last(7))
    print(md)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(md)
    write_outputs(rep, md)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
