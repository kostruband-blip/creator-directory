#!/usr/bin/env python3
"""Replenishment of the live catalogs: +5-10 checked entries per catalog.

Daily (core/daily_update.py, workflow daily_update.yml): talenook / classes take turns with CreatorDirectory and are
published right away when every check passes. By hand (replenish.yml): a pull request, as below.

The same pipeline as the catalog factory (core/factory.py):
  Gemini ring (core/gemini.py) suggests entries -> every link is opened (it answers, is HTML, is not parked,
  mentions the name, is the entry's own site) -> the catalog's own validator runs (rejected entries are dropped)
  -> the site is rebuilt -> .github/workflows/replenish.yml opens a pull request (manual runs) or core/daily_update.py
  runs the publishing checks and the daily workflow commits to main (daily runs).

Every catalog has its own data format, so each one has an adapter below:
  wedwonders  wedding-directory/vendors.json   country targeting (core/replenish.json: countries, always, per_week)
  talenook    kids-directory/tales.json
  classes     kids-directory/classes.json   TaleNook online classes (ex-KiddoLearn): online schools / platforms for kids
The CreatorDirectory root catalog (tools.json) keeps its own script: auto_update_directory.py (daily rotation). ContentFactory
Hub moved into it in December 2026, so its weekly entries come from there too (all twelve categories).

    python3 core/replenish.py wedwonders                      # count from core/replenish.json
    python3 core/replenish.py wedwonders --count 50 --countries all
    python3 core/replenish.py talenook --dry-run              # report only, nothing written
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import argparse  # noqa: E402
import concurrent.futures  # noqa: E402
import datetime  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import unicodedata  # noqa: E402

from core.factory import clean_url, open_page  # noqa: E402
from core.importer import slugify  # noqa: E402
from core.monetize import host_of  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(REPO, "core", "replenish.json")
CYR = re.compile("[\u0400-\u04ff]")
RU_ONLY = re.compile("[\u044b\u044d\u044a\u0451\u042b\u042d\u042a\u0401]")
UK_ONLY = re.compile("[\u0456\u0457\u0454\u0491\u0406\u0407\u0404\u0490]")
WHERE = re.compile(r"#\d+ \(([^)]*)\)")
# not the entry's own website: social networks, link pages, marketplaces, directories
SOCIAL = ("instagram.com", "facebook.com", "fb.com", "tiktok.com", "linktr.ee", "taplink.cc", "x.com", "twitter.com",
          "pinterest.com", "vk.com", "ok.ru")
SHOPS = ("etsy.com", "amazon.", "ebay.", "olx.", "prom.ua", "rozetka.com.ua", "allegro.pl", "aliexpress.",
         "weddingwire.", "theknot.com", "hitched.co.uk", "bodas.net", "zankyou.", "wedding.ua", "google.", "goo.gl",
         "booking.com", "tripadvisor.")
CHANNELS = ("youtube.com", "youtu.be", "t.me", "telegram.me")
# one host, many entries: here the page path tells entries apart
SHARED = CHANNELS + ("apps.apple.com", "play.google.com", "open.spotify.com", "podcasts.apple.com", "github.io")


def ident(url):
    """What makes two links "the same entry": the host, or host + path on shared hosts (YouTube, app stores)."""
    h = host_of(url)
    if host_hits(h, SHARED):
        from urllib.parse import urlsplit
        return h + urlsplit(url).path.rstrip("/").lower()
    return h


# the first big WedWonders run (Dec 9) showed it: Gemini invents many names and sites (75 of 80 rejected links did
# not exist), and a made-up name can land on a real but unrelated site. So, on top of the factory check:
#   * the NAME must be written in the page itself (a match in the domain alone is not enough);
#   * a redirect to another site is accepted only if that site carries the name; error pages are rejected;
#   * WedWonders: the page must mention weddings (in one of the languages of the target countries).
ERROR_PATH = re.compile(r"(error|404|not[-_]?found|suspended|unavailable|parked)", re.I)
WEDDING_WORDS = ("wedding", "bride", "bridal", "hochzeit", "braut", "свадьб", "невест", "весіл", "наречен",
                 "wesel", "ślub", "slub", "svatb", "svateb", "nevěst", "vestuv", "jaunavedž", "pulm", "kāz", "kazas",
                 "nunt", "mireas", "ქორწ", "חתונ", "כלה", "γάμ", "γαμ", "νύφ", "үйлену", "marriage")
WORD = re.compile(r"[a-z0-9\u00df-\u024f\u0430-\u044f\u0451\u0456\u0457\u0454\u0491]+")


def fold(s):
    """lowercase without accents: "Klasą" -> "klasa", "Łódź" -> "lodz" (Gemini often drops them)."""
    s = unicodedata.normalize("NFKD", str(s).lower().replace("ł", "l").replace("ß", "ss"))
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def compact(s):
    return "".join(WORD.findall(fold(s)))


def name_in_text(names, body, flat=None):
    """Is one of the names really written on the page? All its words, or the name glued together ("pinvideo360")."""
    flat = flat if flat is not None else compact(body)
    body = fold(body)
    for n in names:
        if not n:
            continue
        words = [w for w in WORD.findall(fold(n)) if len(w) >= 3]
        c = compact(n)
        if len(c) >= 4 and c in flat:
            return True
        if words and all(w in body for w in words):
            return True
    return False


def same_site(url, final, names):
    """A redirect to another host is fine when that host still carries the name or the old site's name."""
    a, b = host_of(url).lower(), host_of(final).lower()
    if a == b:
        return True
    label = a[4:] if a.startswith("www.") else a
    label = label.split(".")[0]
    if len(label) >= 3 and label in b:
        return True
    return any(len(w) >= 4 and w in b.replace("-", "") for n in names for w in WORD.findall(str(n).lower()))


def log(msg):
    print(msg, flush=True)


def load_config(path=CONFIG):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    return cfg


def catalog_cfg(name, cfg=None):
    cfg = cfg or load_config()
    if name not in cfg["catalogs"]:
        raise SystemExit("unknown catalog %s (known: %s)" % (name, ", ".join(cfg["catalogs"])))
    return dict(cfg["defaults"], **cfg["catalogs"][name])


def txt(x, limit=460):
    return re.sub(r"\s+", " ", str(x or "")).strip()[:limit]


def host_hits(host, patterns):
    host = host.lower()
    for p in patterns:
        if p.endswith("."):
            if host.startswith(p) or ("." + p) in ("." + host):
                return True
        elif host == p or host.endswith("." + p):
            return True
    return False


def blocked_tld(host, tlds):
    return any(host.lower().endswith(t) for t in tlds)


def load_module(folder, name):
    """wedding-directory/validate_vendors.py etc. (folders with dashes are not packages)."""
    path = os.path.join(folder, name + ".py")
    spec = importlib.util.spec_from_file_location("%s_%s" % (re.sub(r"\W", "_", folder), name), path)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, folder)
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.pop(0)
    return mod


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def as_list(ans):
    if isinstance(ans, dict):
        for v in ans.values():
            if isinstance(v, list):
                return v
        return []
    return ans if isinstance(ans, list) else []


def lang_ok(ru, uk):
    """RU and UK texts are translated and not mixed up."""
    return bool(CYR.search(ru) and CYR.search(uk) and not RU_ONLY.search(uk) and not UK_ONLY.search(ru))


def price_on_page(amount, body):
    """The starting price Gemini quoted is really written on the page (1 200 / 1,200 / 1.200 / 1200)."""
    try:
        n = float(amount)
    except (TypeError, ValueError):
        return False
    if n <= 0:
        return False
    flat = re.sub(r"(?<=\d)[\s,.\u00a0\u202f'](?=\d{3}(?!\d))", "", body)
    nums = ["%d" % n] if n == int(n) else ["%g" % n, "%.2f" % n, ("%.2f" % n).replace(".", ",")]
    return any(re.search(r"(?<![\d.,])%s(?![\d])" % re.escape(x), flat) for x in nums)


def week_countries(c, today, override=""):
    """always + per_week countries of the list, rotated by ISO week; override: "all" or "PL,CZ"."""
    allc = list(c.get("countries", []))
    if override:
        if override.strip().lower() == "all":
            return allc
        pick = [x.strip().upper() for x in override.split(",") if x.strip()]
        return [x for x in pick if x not in c["blocked_countries"]]
    always = [x for x in c.get("always", []) if x in allc]
    rest = [x for x in allc if x not in always]
    if not rest:
        return always
    k = min(int(c.get("per_week", 3)), len(rest))
    week = datetime.date.fromisoformat(today).isocalendar()[1]
    start = (week * k) % len(rest)
    return always + [rest[(start + i) % len(rest)] for i in range(k)]


# ---------------------------------------------------------------- adapters
class Adapter:
    folder = data_file = list_key = validator = ""
    blocked_hosts = SOCIAL + SHOPS + CHANNELS

    def __init__(self, c, today, repo=REPO):
        self.c, self.today, self.repo = c, today, repo
        self.dir = os.path.join(repo, self.folder)
        self.path = os.path.join(self.dir, self.data_file)
        with open(self.path, encoding="utf-8") as f:
            self.data = json.load(f)
        self.items = self.data[self.list_key]
        self.val = load_module(self.dir, self.validator)

    # round contexts: one Gemini question each
    def rounds(self, count):
        return [{} for _ in range(int(self.c["max_rounds"]))]

    def prompt(self, n, names, hosts, ctx):
        raise NotImplementedError

    def clean(self, raw, ctx):
        """Gemini answer -> (item without id, "") or (None, reason)."""
        raise NotImplementedError

    def allowed_host(self, host, item):
        return not host_hits(host, self.blocked_hosts)

    def after_check(self, item, body):
        """The page is open: last checks / fixes. Returns a reason to reject or ""."""
        return ""

    def local_name(self, item):
        return ""

    def validate(self, path):
        return self.val.validate(path)

    def prepare(self, new):
        """Before validation (e.g. city translations). Undone by rollback() when nothing is saved."""

    def rollback(self):
        pass

    def save(self, new):
        self.data[self.list_key] = self.items + new
        if "updated" in self.data:
            self.data["updated"] = self.today
        write_json(self.path, self.data)

    def build(self):
        env = dict(os.environ, PYTHONPATH=REPO)
        r = subprocess.run([sys.executable, "build_site.py"], cwd=self.dir, capture_output=True, text=True, env=env)
        log(r.stdout.strip()[-400:])
        if r.returncode:
            raise RuntimeError("build_site.py failed: %s" % (r.stderr or r.stdout)[-800:])


class Wedding(Adapter):
    folder, data_file, list_key, validator = "wedding-directory", "vendors.json", "vendors", "validate_vendors"
    UNITS = ("", "hour", "day", "item")

    def __init__(self, c, today, countries="", repo=REPO):
        super().__init__(c, today, repo)
        self.i18n_path = os.path.join(self.dir, "i18n.json")
        with open(self.i18n_path, encoding="utf-8") as f:
            self.i18n_text = f.read()
        self.i18n = json.loads(self.i18n_text)
        with open(os.path.join(self.dir, "ideas.json"), encoding="utf-8") as f:
            self.cats = json.load(f)["categories"]
        self.countries = [x for x in week_countries(c, today, countries)
                          if x in self.i18n["en"]["country"] and x not in c["blocked_countries"]]
        if not self.countries:
            raise SystemExit("no target countries (check core/replenish.json and i18n.json country names)")
        self.new_places = {}

    def rounds(self, count):
        # one country per round; the "always" countries (Ukraine) get every other round when the list is long,
        # so the RU / UK pages fill with local vendors first. Enough rounds for big first runs (--count 50).
        always = [x for x in self.c.get("always", []) if x in self.countries]
        others = [x for x in self.countries if x not in always]
        if always and len(others) > 3:
            cycle = [x for o in others for x in always + [o]]
        else:
            cycle = always + others
        n = min(max(int(self.c["max_rounds"]), len(cycle) * (2 if count > 20 else 1), -(-count // 4) + 2), 40)
        return [{"country": cycle[i % len(cycle)]} for i in range(n)]

    def weak_cats(self, country):
        have = {c["id"]: 0 for c in self.cats}
        for v in self.items:
            if v["country"] == country:
                have[v["cat"]] = have.get(v["cat"], 0) + 1
        return sorted(have, key=lambda k: (have[k], k))

    def prompt(self, n, names, hosts, ctx):
        code = ctx["country"]
        cname = self.i18n["en"]["country"][code]
        cats = "\n".join('- %s: %s - %s' % (c["id"], c["name_en"], c.get("tagline_en", "")) for c in self.cats)
        return """List %d real wedding vendors based in %s (country code %s) for WedWonders, a catalog of wedding
entertainment and decor ideas. Couples from Ukraine and nearby countries read it in Russian and Ukrainian.
Categories (use the id):
%s
Most needed categories for %s, in this order: %s.

Rules: each vendor is a real business that offers this for weddings, with its OWN working website (https home page
or service page). Not Instagram / Facebook / Telegram / TikTok pages, not marketplaces (Etsy, OLX, Prom, Allegro),
not wedding directories. Never invent names, sites or prices. No vendors from Russia or Belarus, no .ru / .by sites.
Only vendors whose exact website you really know: a shorter list is better than a guessed domain. Every site is opened
and checked: it must exist, show the vendor's name and mention weddings.
Different vendors must have different websites.
Do NOT include (already listed): %s
Do NOT use these websites: %s

Return JSON only: a list of objects with keys:
"name": the brand in Latin letters (transliterate it if the site writes it in Cyrillic),
"name_local": the brand exactly as written on the website (may be Cyrillic), or "",
"cat": one category id,
"country": "%s",
"city": main city or region in English, e.g. "Kyiv" or "Warsaw / Krakow"; "" if they work online / ship everywhere,
"city_ru": the same city in Russian, "city_uk": the same city in Ukrainian,
"url": official website, https,
"price": {"amount": number, "currency": "UAH|PLN|EUR|CZK|MDL|KZT|GEL|ILS|USD|GBP", "unit": "" or "hour" or "day" or "item"}
  ONLY if a starting price is written on the website, otherwise null,
"price_level": 1 budget, 2 mid-range, 3 premium (0 when price is null),
"desc_en": 80-300 characters, factual: what they offer for weddings, package or what is included; no hype,
"desc_ru": the same in natural Russian, "desc_uk": the same in natural Ukrainian (not Russian)""" % (
            n, cname, code, cats, cname, ", ".join(self.weak_cats(code)),
            "; ".join(names[-200:]) or "nothing yet", ", ".join(hosts[-250:]) or "none", code)

    def clean(self, raw, ctx):
        if not isinstance(raw, dict):
            return None, "not an object"
        name, url = txt(raw.get("name"), 80), clean_url(raw.get("url"))
        if not name or not url:
            return None, "no name or https link"
        if CYR.search(name):
            return None, "name is not in Latin letters"
        cat = txt(raw.get("cat"), 30)
        if cat not in [c["id"] for c in self.cats]:
            return None, "unknown category %r" % cat
        country = txt(raw.get("country"), 4).upper()
        if country in self.c["blocked_countries"]:
            return None, "country %s is excluded" % country
        if country not in (ctx["country"], "INT", "EU"):
            country = ctx["country"]
        d = {l: txt(raw.get("desc_" + l), 460) for l in ("en", "ru", "uk")}
        if CYR.search(d["en"]) or not all(20 <= len(x) for x in d.values()) or not lang_ok(d["ru"], d["uk"]):
            return None, "descriptions missing, too short or not translated"
        city = txt(raw.get("city"), 60)
        cru, cuk = txt(raw.get("city_ru"), 60), txt(raw.get("city_uk"), 60)
        if city and CYR.search(city):
            city = ""
        if city:
            have = all(city in self.i18n[l].get("places", {}) for l in ("ru", "uk"))
            if not have and not (cru and cuk and lang_ok(cru, cuk)):
                city = ""
        price, level = raw.get("price"), raw.get("price_level")
        if isinstance(price, dict):
            cur = txt(price.get("currency"), 4).upper()
            unit = txt(price.get("unit"), 8).lower()
            amount = price.get("amount")
            if cur in self.val.CURRENCIES and isinstance(amount, (int, float)) and amount > 0:
                price = {"amount": amount, "currency": cur, "unit": unit if unit in self.UNITS else ""}
            else:
                price = None
        else:
            price = None
        level = level if isinstance(level, int) and 1 <= level <= 3 else 2
        it = {"name": name, "cat": cat, "country": country, "city": city, "url": url,
              "price": price, "price_level": level if price else 0,
              "desc_en": d["en"], "desc_ru": d["ru"], "desc_uk": d["uk"],
              "featured": False, "plan": "free", "added_at": self.today}
        if city:
            it["_places"] = (cru, cuk)
        local = txt(raw.get("name_local"), 80)
        if local and local.lower() != name.lower():
            it["_local"] = local
        return it, ""

    def local_name(self, item):
        return item.get("_local", "")

    def after_check(self, item, body):
        if not any(w in body for w in WEDDING_WORDS) and not any(w in fold(body) for w in WEDDING_WORDS):
            return "the page does not mention weddings"
        p = item["price"]
        if p and not price_on_page(p["amount"], body):
            # the price is not on the opened page: show "on request" instead of a guess
            item["price"], item["price_level"] = None, 0
            item["_note"] = "price %s %s not found on the page -> on request" % (p["amount"], p["currency"])
        return ""

    def finish(self, it, iid):
        """Final key order = the order of vendors.json."""
        out = {"id": iid}
        for k in self.val.REQUIRED[1:]:
            out[k] = it[k]
        return out

    def prepare(self, new):
        self.new_places = {}
        for v in new:
            pl = v.get("_places")
            if v["city"] and pl:
                for l, val in zip(("ru", "uk"), pl):
                    if v["city"] not in self.i18n[l].setdefault("places", {}):
                        self.new_places.setdefault(l, {})[v["city"]] = val
        if self.new_places:
            with open(self.i18n_path, "w", encoding="utf-8") as f:
                f.write(add_places(self.i18n_text, self.new_places))

    def rollback(self):
        with open(self.i18n_path, "w", encoding="utf-8") as f:
            f.write(self.i18n_text)


def add_places(text, new):
    """Insert city translations into the "places" blocks of i18n.json, keeping the file's formatting."""
    lines = text.split("\n")
    for lang, entries in new.items():
        start = next(i for i, l in enumerate(lines) if l == '  "%s": {' % lang)
        p = next(i for i in range(start, len(lines)) if lines[i].startswith('    "places": {'))
        if lines[p].rstrip().endswith("}") or lines[p].rstrip().endswith("},"):  # one-line block
            raise ValueError("places block of %s is on one line" % lang)
        end = next(i for i in range(p + 1, len(lines)) if lines[i].startswith("    }"))
        cur = json.loads("{" + "\n".join(lines[p + 1:end]) + "}")
        cur.update(entries)
        body = ["      %s: %s," % (json.dumps(k, ensure_ascii=False), json.dumps(v, ensure_ascii=False))
                for k, v in sorted(cur.items(), key=lambda kv: kv[0].lower())]
        body[-1] = body[-1][:-1]
        lines[p + 1:end] = body
    return "\n".join(lines)


# a song resource must say so on its own page
SONG_WORDS = ("song", "lullab", "nursery rhyme", "sing-along", "sing along", "music", "пісн", "колиск", "колисан", "песн", "песен", "колыбел",
              "музик", "музык")


class Tales(Adapter):
    folder, data_file, list_key, validator = "kids-directory", "tales.json", "tales", "validate_tales"
    blocked_hosts = SOCIAL + SHOPS
    CHANNEL_TYPES = {"youtube": ("youtube.com",), "telegram": ("t.me", "telegram.me")}

    def rounds(self, count):
        """With 'songs_focus' in the config, rounds alternate between fairy tales and kids' songs / lullabies; the
        day decides which comes first, so song days and tale days take turns (TaleNook song collections, 14.12.2026)."""
        n = int(self.c["max_rounds"])
        if not self.c.get("songs_focus"):
            return [{} for _ in range(n)]
        first = datetime.date.fromisoformat(self.today).toordinal() % 2
        return [{"songs": True} if (first + i) % 2 == 0 else {} for i in range(n)]

    def prompt(self, n, names, hosts, ctx):
        v = self.val
        if ctx.get("songs"):
            what = """List %d real, currently working resources with children's songs, nursery rhymes or lullabies for
children aged 0-10, for TaleNook, a catalog for parents who read English, Russian and Ukrainian.
Types: app, audio (audio service), website, youtube (a channel), telegram (a channel), podcast.
Only the official channel / app / site of the songs' own authors, studio or licensed publisher: no re-uploads, no
channels that collect other people's songs, no lyrics or download sites, no mass-produced AI song channels.
Nothing performed or produced by people or companies from Russia or Belarus.""" % n
            extra = """,
"songs": a list from %s: "lullabies" if it has lullabies / sleep songs, "kids" if it has other children's songs""" % (
                v.SONG_KINDS,)
            focus = self.c.get("songs_focus", "")
        else:
            what = """List %d real, currently working resources with fairy tales, bedtime stories or audio stories for
children aged 0-10, for TaleNook, a catalog for parents who read English, Russian and Ukrainian.
Types: app, audio (audio stories service), website, youtube (a channel), telegram (a channel), podcast.""" % n
            extra, focus = "", self.c.get("focus", "")
        return what + """
%s
Rules: real resources only, each with its own official page: website, app store page, the YouTube channel page
(https://www.youtube.com/@...) for type youtube, the https://t.me/... page for type telegram, the podcast's page.
No marketplaces, no single videos or posts, never invented names. Nothing from Russia or Belarus, no .ru / .by sites.
Do NOT include (already listed): %s
Do NOT use these websites: %s

Return JSON only: a list of objects with keys:
"name": the name as written by the resource (may be Cyrillic), "name_en": the name in Latin letters,
"type": one of %s, "ages": a list from %s, "langs": a list from %s ("multi" = 3+ languages),
"platforms": a list from %s, "pricing": "free" / "freemium" / "paid",
"price_en": 2-60 characters, e.g. "Free" or "Free trial, then subscription", "price_ru", "price_uk": the same,
"ads": true / false / null if unknown, "offline": true if stories can be saved for offline listening,
"url": https,
"desc_en": 80-300 characters, factual: what the stories are, for which ages, what is free; no hype,
"desc_ru": the same in natural Russian, "desc_uk": the same in natural Ukrainian (not Russian)%s""" % (
            focus, "; ".join(names[-200:]) or "nothing yet", ", ".join(hosts[-250:]) or "none",
            sorted(v.TYPES), v.AGES, sorted(v.LANGS), sorted(v.PLATFORMS), extra)

    def clean(self, raw, ctx):
        v = self.val
        if not isinstance(raw, dict):
            return None, "not an object"
        name, name_en, url = txt(raw.get("name"), 80), txt(raw.get("name_en"), 80), clean_url(raw.get("url"))
        if not url or not name_en or CYR.search(name_en):
            return None, "no https link or Latin name"
        if v.excluded(name, name_en, url):
            return None, "excluded by the owner (past ties to Russia)"
        typ = txt(raw.get("type"), 20)
        if typ not in v.TYPES:
            return None, "unknown type %r" % typ

        def lst(key, allowed):
            x = raw.get(key)
            return [y for y in dict.fromkeys(x if isinstance(x, list) else [x]) if y in allowed]
        ages = [a for a in v.AGES if a in lst("ages", v.AGES)]
        langs, plats = lst("langs", v.LANGS), lst("platforms", v.PLATFORMS)
        pricing = txt(raw.get("pricing"), 10)
        if not ages or not langs or not plats or pricing not in v.PRICING:
            return None, "ages / langs / platforms / pricing missing"
        d = {l: txt(raw.get("desc_" + l), 460) for l in ("en", "ru", "uk")}
        pr = {l: txt(raw.get("price_" + l), 60) for l in ("en", "ru", "uk")}
        if CYR.search(d["en"] + pr["en"]) or not all(len(x) >= 20 for x in d.values()) or \
                not all(len(x) >= 2 for x in pr.values()) or not lang_ok(d["ru"], d["uk"]) or \
                RU_ONLY.search(pr["uk"]) or UK_ONLY.search(pr["ru"]):
            return None, "descriptions / prices missing or not translated"
        ads = raw.get("ads") if raw.get("ads") in (True, False) else None
        songs = [k for k in v.SONG_KINDS if k in lst("songs", v.SONG_KINDS)] if ctx.get("songs") else []
        if ctx.get("songs") and not songs:
            return None, "no song kind (lullabies / kids)"
        item = {"name": name or name_en, "name_en": name_en, "type": typ, "ages": ages, "langs": langs,
                "platforms": plats, "pricing": pricing, "price_en": pr["en"], "price_ru": pr["ru"], "price_uk": pr["uk"],
                "ads": ads, "offline": raw.get("offline") is True, "url": url,
                "desc_en": d["en"], "desc_ru": d["ru"], "desc_uk": d["uk"],
                "featured": False, "plan": "free", "added_at": self.today}
        if songs:
            item["songs"] = songs
        return item, ""

    def after_check(self, item, body):
        if item.get("songs") and not any(w in (body or "").lower() for w in SONG_WORDS):
            return "the page does not mention songs or lullabies"
        return ""

    def allowed_host(self, host, item):
        if host_hits(host, CHANNELS):
            return host_hits(host, self.CHANNEL_TYPES.get(item["type"], ()))
        return super().allowed_host(host, item)

    def local_name(self, item):
        return item["name"] if item["name"] != item["name_en"] else ""

    def check_name(self, item):
        return item["name_en"]

    def finish(self, it, iid):
        out = dict({"id": iid}, **{k: it[k] for k in self.val.REQUIRED[1:]})
        if it.get("songs"):
            out["songs"] = it["songs"]
        return out


# online schools founded in Russia / Belarus (or their rebrands): never listed, whatever Gemini says
RU_SCHOOLS = ("logika", "algorithmics", "алгоритмика", "skyeng", "skysmart", "uchi.ru", "uchiru", "foxford", "фоксфорд",
              "kodland", "яндекс", "yandex", "сириус", "sirius", "maximum education", "умскул", "umschool")
KID_WORDS = ("kid", "child", "teen", "student", "pupil", "school", "дет", "ребен", "ребён", "школ", "діт", "дитин",
             "учн", "учен", "kinder", "dzieci", "niños", "crianç")


class Classes(Adapter):
    """TaleNook online classes: kids-directory/classes.json (validated by validate_tales.validate_classes)."""
    folder, data_file, list_key, validator = "kids-directory", "classes.json", "classes", "validate_tales"
    blocked_hosts = SOCIAL + SHOPS + CHANNELS

    def weak_subjects(self):
        have = {s: 0 for s in self.val.SUBJECTS}
        for x in self.items:
            have[x["subject"]] = have.get(x["subject"], 0) + 1
        return sorted(have, key=lambda k: (have[k], self.val.SUBJECTS.index(k)))

    def prompt(self, n, names, hosts, ctx):
        v = self.val
        return """List %d real, currently working online schools, online classes or learning platforms for children and
teenagers, for the "Online classes" section of TaleNook, a catalog for parents who read English, Russian and Ukrainian.
Subjects (use the id): %s. Most needed subjects now, in this order: %s.
%s
Rules: real schools / platforms only, each with its own official website (https). Not marketplaces of single tutors
pages, not social network pages, not YouTube channels, never invented names or sites. Nothing founded in Russia or
Belarus and no rebrands of such companies (for example Algorithmics / Logika, Skyeng, Skysmart, Uchi.ru, Foxford,
Kodland), no .ru / .by sites. Also never AllRight or Englishdom (excluded). Every site is opened and checked: it must exist and show the school's name.
Do NOT include (already listed): %s
Do NOT use these websites: %s

Return JSON only: a list of objects with keys:
"name": the brand in Latin letters (transliterate it if the site writes it in Cyrillic),
"name_local": the brand exactly as written on the website (may be Cyrillic), or "",
"subject": one id from %s,
"learning_lang": "ukrainian" (lessons in Ukrainian), "english-lang" (lessons in English) or "bilingual",
"url": official website, https,
"desc_en": 80-300 characters, factual: what children learn, for which ages, format (live lessons, self-paced, app), what is
free or paid; no hype,
"desc_ru": the same in natural Russian, "desc_uk": the same in natural Ukrainian (not Russian)""" % (
            n, ", ".join(v.SUBJECTS), ", ".join(self.weak_subjects()), self.c.get("focus", ""),
            "; ".join(names[-200:]) or "nothing yet", ", ".join(hosts[-250:]) or "none", v.SUBJECTS)

    def clean(self, raw, ctx):
        v = self.val
        if not isinstance(raw, dict):
            return None, "not an object"
        name, url = txt(raw.get("name"), 80), clean_url(raw.get("url"))
        if not name or not url or CYR.search(name):
            return None, "no https link or Latin name"
        local = txt(raw.get("name_local"), 80)
        if any(w in fold(name + " " + local + " " + url) for w in RU_SCHOOLS):
            return None, "founded in Russia / Belarus (never listed)"
        if v.excluded(name, local, url):
            return None, "excluded by the owner (past ties to Russia)"
        subject, ll = txt(raw.get("subject"), 20), txt(raw.get("learning_lang"), 20)
        if subject not in v.SUBJECTS or ll not in v.LEARN_LANGS:
            return None, "unknown subject / learning_lang"
        d = {l: txt(raw.get("desc_" + l), 460) for l in ("en", "ru", "uk")}
        if CYR.search(d["en"]) or not all(len(x) >= 40 for x in d.values()) or not lang_ok(d["ru"], d["uk"]):
            return None, "descriptions missing, too short or not translated"
        return {"name": name, "_local": local if local != name else "", "url": url, "subject": subject,
                "learning_lang": ll, "desc_en": d["en"], "desc_ru": d["ru"], "desc_uk": d["uk"], "added_at": self.today}, ""

    def local_name(self, item):
        return item.get("_local", "")

    def after_check(self, item, body):
        low = fold(body[:400000])
        if not any(w in low for w in KID_WORDS):
            return "the page does not mention children, students or school"
        return ""

    def validate(self, path):
        return self.val.validate_classes(path)

    def finish(self, it, iid):
        return dict({"id": iid}, **{k: it[k] for k in self.val.CLASS_REQUIRED[1:]})


ADAPTERS = {"wedwonders": Wedding, "talenook": Tales, "classes": Classes}


def make(name, today, countries="", cfg=None, repo=REPO):
    c = catalog_cfg(name, cfg)
    cls = ADAPTERS[name]
    return cls(c, today, countries, repo) if cls is Wedding else cls(c, today, repo)


# ---------------------------------------------------------------- the run
def check_one(ad, it, opener):
    name = ad.check_name(it) if hasattr(ad, "check_name") else it["name"]
    r = opener(it["url"], name)
    local = ad.local_name(it)
    if not r[0] and local and r[2].startswith("page does not mention"):
        r = opener(it["url"], local)
    return r


def run(ad, g, count, opener=open_page, dry_run=False):
    """-> report dict. Writes the data file and rebuilds the site unless dry_run or nothing passed."""
    rep = {"added": [], "rejected": [], "dropped": [], "warnings": [], "notes": []}
    items = ad.items
    hosts = {ident(x["url"]) for x in items}
    names = [x.get("name_en") or x["name"] for x in items]
    lower = {n.lower() for n in names} | {x["name"].lower() for x in items}
    ids = {x["id"] for x in items}
    tlds, new = ad.c["blocked_tlds"], []
    for rnd, ctx in enumerate(ad.rounds(count)):
        if len(new) >= count:
            break
        want = min(int(ad.c["batch"]), (count - len(new)) * 2 + 2)
        try:
            raw = as_list(g.ask_json(ad.prompt(want, names, sorted(hosts), ctx)))
        except Exception as e:  # GeminiError: report it, try the next round
            rep["warnings"].append("round %d%s: %s" % (rnd + 1, " (%s)" % ctx["country"] if ctx.get("country") else "", e))
            if "paused" in str(e):
                break
            continue
        cands = []
        for r in raw:
            it, why = ad.clean(r, ctx)
            label = txt(r.get("name") if isinstance(r, dict) else r, 60)
            if not it:
                rep["dropped"].append("%s: %s" % (label, why))
                continue
            h, key = host_of(it["url"]), ident(it["url"])
            nm = (it.get("name_en") or it["name"]).lower()
            if key in hosts or nm in lower:
                continue
            if blocked_tld(h, tlds) or not ad.allowed_host(h, it):
                rep["rejected"].append("%s (%s): not allowed for this catalog" % (it["name"], h))
                continue
            hosts.add(key)
            lower.add(nm)
            names.append(it.get("name_en") or it["name"])
            cands.append(it)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            checks = list(ex.map(lambda it: check_one(ad, it, opener), cands))
        for it, (ok, final, why, body) in zip(cands, checks):
            if not ok:
                rep["rejected"].append("%s (%s): %s" % (it["name"], it["url"], why))
                continue
            names = [ad.check_name(it) if hasattr(ad, "check_name") else it["name"], ad.local_name(it)]
            if ERROR_PATH.search(final.split("?")[0].split("/", 3)[-1] if final.count("/") >= 3 else ""):
                rep["rejected"].append("%s: ends on an error page (%s)" % (it["name"], final))
                continue
            if not same_site(it["url"], final, names):
                rep["rejected"].append("%s: redirects to another site (%s)" % (it["name"], host_of(final)))
                continue
            if not name_in_text(names, body):
                rep["rejected"].append("%s (%s): the name is not written on the page" % (it["name"], final))
                continue
            fh, fkey = host_of(final), ident(final)
            if fkey != ident(it["url"]):
                if fkey in hosts or blocked_tld(fh, tlds) or not ad.allowed_host(fh, it):
                    rep["rejected"].append("%s: redirects to %s" % (it["name"], fh))
                    continue
                hosts.add(fkey)
                it["url"] = final
            why = ad.after_check(it, body)
            if why:
                rep["rejected"].append("%s: %s" % (it["name"], why))
                continue
            if len(new) < count:
                new.append(it)
        log("round %d%s: %d new entries so far" % (rnd + 1, " (%s)" % ctx["country"] if ctx.get("country") else "",
                                                  len(new)))
    # ids, then the catalog's own validator on a draft file; drop what it rejects
    final = []
    for it in new:
        base = slugify(it.get("name_en") or it["name"]) or "item"
        if base in ids and it.get("city"):  # e.g. remember-kyiv
            base = "%s-%s" % (base, slugify(it["city"].split("/")[0]))
        iid, n = base, 2
        while iid in ids:
            iid, n = "%s-%d" % (base, n), n + 1
        ids.add(iid)
        if it.get("_note"):
            rep["notes"].append("%s: %s" % (it["name"], it["_note"]))
        final.append((ad.finish(it, iid), it))
    ad.prepare([it for _, it in final])
    try:
        out = [x for x, _ in final]
        new_ids = {x["id"] for x in out}
        for _ in range(5):
            if not out:
                break
            fd, tmp = tempfile.mkstemp(suffix=".json")
            os.close(fd)
            try:
                write_json(tmp, dict(ad.data, **{ad.list_key: items + out}))
                errors = ad.validate(tmp)
            finally:
                os.unlink(tmp)
            if not errors:
                break
            bad = {m.group(1) for m in (WHERE.search(e) for e in errors) if m}
            if not bad & new_ids or bad - new_ids:
                raise RuntimeError("the catalog does not validate (not because of the new entries): " +
                                   "; ".join(errors[:5]))
            rep["dropped"] += [e for e in errors if WHERE.search(e) and WHERE.search(e).group(1) in bad]
            out = [x for x in out if x["id"] not in bad]
        else:
            raise RuntimeError("the catalog still does not validate")
        rep["added"] = out
        if dry_run or not out:
            ad.rollback()
            return rep
        if isinstance(ad, Wedding):  # translations only for the vendors that stay
            ad.rollback()
            keep = {x["id"] for x in out}
            ad.prepare([it for x, it in final if x["id"] in keep])
        ad.save(out)
        ad.build()
        return rep
    except Exception:
        ad.rollback()
        raise


def report_md(name, ad, rep, count, dry_run=False):
    c = ad.c
    out = ["## Catalog update: %s +%d" % (c["brand"], len(rep["added"]))]
    out.append("- Folder: `%s/`; asked for %d new entries%s" % (ad.folder, count, " (dry run: nothing written)" if dry_run else ""))
    if isinstance(ad, Wedding):
        out.append("- Countries this time: %s (RU / BY are never added)" % ", ".join(ad.countries))
    if rep["added"]:
        out.append("\n| # | Name | Link | %s |\n|---|---|---|---|" % ("Country / category" if isinstance(ad, Wedding) else "Type"))
        for i, x in enumerate(rep["added"], 1):
            kind = "%s / %s" % (x["country"], x["cat"]) if isinstance(ad, Wedding) else x.get("type") or x.get("stage", "")
            out.append("| %d | %s | %s | %s |" % (i, x.get("name_en") or x["name"], x["url"], kind))
        out.append("\nRU description of the first one: _%s_" % rep["added"][0]["desc_ru"])
    for title, key in (("Notes", "notes"), ("Links rejected by the check", "rejected"),
                       ("Dropped (answer or validator)", "dropped"), ("Warnings", "warnings")):
        if rep[key]:
            out.append("\n<details><summary>%s: %d</summary>\n\n%s\n</details>" % (
                title, len(rep[key]), "\n".join("- " + str(x) for x in rep[key][:80])))
    return "\n".join(out) + "\n"


def main(argv):
    ap = argparse.ArgumentParser(description="Weekly replenishment of a live catalog")
    ap.add_argument("catalog", choices=sorted(ADAPTERS))
    ap.add_argument("--count", type=int, default=0, help="new entries (default: core/replenish.json)")
    ap.add_argument("--countries", default="", help='WedWonders: "all" or "PL,CZ" (default: weekly rotation)')
    ap.add_argument("--today", default="")
    ap.add_argument("--report", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    today = a.today or datetime.date.today().isoformat()
    ad = make(a.catalog, today, a.countries)
    count = max(1, min(a.count or int(ad.c["count"]), 80))
    from core.gemini import Gemini
    rep = {"added": [], "rejected": [], "dropped": [], "warnings": [], "notes": []}
    try:
        rep = run(ad, Gemini(), count, dry_run=a.dry_run)
    except Exception as e:  # a clear report instead of a traceback only
        import traceback
        traceback.print_exc()
        rep["warnings"].append("stopped: %s" % e)
    md = report_md(a.catalog, ad, rep, count, a.dry_run)
    print(md)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(md)
    gout, summ = os.environ.get("GITHUB_OUTPUT"), os.environ.get("GITHUB_STEP_SUMMARY")
    if gout:
        with open(gout, "a", encoding="utf-8") as f:
            f.write("added=%d\nfolder=%s\nbrand=%s\n" % (0 if a.dry_run else len(rep["added"]), ad.folder, ad.c["brand"]))
    if summ:
        with open(summ, "a", encoding="utf-8") as f:
            f.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
