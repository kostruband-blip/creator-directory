"""Monetization layer: affiliate links, paid placements, payment links.

Everything here is OFF by default. While the sites run on Vercel Hobby (personal, non-commercial use only)
site.json has no "monetization" block, so:
  * every outbound link is the item's own URL with the catalog's usual rel (byte-identical output);
  * a card shows the plan written in the data file (today that is only the pinned catalog leader).

Turning it on later (Vercel Pro) is configuration, not code:

  site.json
    "monetization": {
      "enabled": true,                       # master switch for this catalog
      "affiliate": {"enabled": true},        # swap item URLs for affiliate URLs from monetization/affiliates.json
      "placements": {"enabled": true,        # paid plans: texts from i18n "paid", plans from monetization/placements.json
                     "plans": {"top": {"pay": "https://secure.wayforpay.com/...?ref={ref}"}}},
      "own_prices": true,                    # own products show prices/links from their "commercial" block
      "adsense": {"enabled": true, "client": "ca-pub-1234567890123456"},  # Auto ads script + ads.txt
      "submissions": false,                  # no "Add listing" / claim / form at all: nobody writes to us
      "auto_links": {"provider": "skimlinks", "id": "123456X1234567"}   # or {"provider": "sovrn", "id": "<32 hex key>"}
    }
  "auto_links" loads the network's script, which turns links to its merchants into affiliate links in the browser
  (Skimlinks / Sovrn Commerce, ex-VigLink). Links from affiliates.json stay as they are; the disclosure line is shown
  on every page because any outbound link may become an affiliate one.

  Profiles (explicit keys above win over the profile):
    "profile": "passive"  -> affiliate + AdSense, no submissions, no paid plans: no contact with people at all
    "profile": "paid"     -> affiliate + paid placements (form, pay buttons, top cards); AdSense only if set

  i18n.json, per language
    "paid": {"plans": [...free, fast, top...], "payNote": "...", ...}   # replaces the same keys while placements are on
    "affiliateNote": "Some links are affiliate links..."               # footer line, shown only if a page set uses one

  item fields (allowed by every validator, see check_item)
    "affiliate_url": "https://..."  "affiliate": false  "commercial": {"price_en": "...", "price_ru": "...", "price_uk": "...", "url": "..."}

Data files (repo root, never published to Vercel; written by bots, reviewed in git):

  monetization/affiliates.json   {"links": [{"domain": "elevenlabs.io", "url": "https://try.elevenlabs.io/abc",
                                              "network": "partnerstack", "checked": "2026-12-09"}]}
      Filled by a sync job from the affiliate networks' APIs (only programs we were APPROVED for) and by hand.
      Matching is by host: "app.elevenlabs.io" matches "elevenlabs.io"; "www." is ignored.
      An item can override: "affiliate_url": "https://..." (manual link) or "affiliate": false (never wrap).
      Own products ("own": true) are never wrapped.

  monetization/placements.json   {"as_of": "2026-12-10", "placements": [{"catalog": "wedding-directory",
                                  "id": "vendor_123", "plan": "top", "until": "2027-01-10", "source": "wayforpay:ORDER"}]}
      Written by the payment sync job (it polls the payment provider's API; no webhook server needed).
      An entry counts while until >= as_of. The build never reads the clock, so the same commit always
      builds the same pages; the sync job moves "as_of" forward and drops expired entries.
"""
import json
import os
import re
from urllib.parse import quote, urlsplit

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(REPO, "monetization")
AFFILIATE_REL = "sponsored nofollow noopener"
PAID_PLANS = ("top", "fast")
MONEY_FIELDS = {"affiliate_url", "affiliate", "commercial"}
COMMERCIAL_KEYS = {"price_en", "price_ru", "price_uk", "url"}
# An entry without a link ("url": "") is offered "on request": its main button opens this Telegram bot instead of a dead
# end. The bot gets /start req-<entry id>, so it can tell which entry the visitor asked about. site.json "request_url"
# overrides the address; a t.me address that already has a query is used as it is.
REQUEST_URL = "https://t.me/remtex_shorts_ai_bot"
REQUEST_REL = "noopener"
REQUEST_LABEL = {"en": "Request on Telegram", "ru": "Запросить в Telegram", "uk": "Запитати в Telegram"}
ADSENSE_CLIENT = re.compile(r"^ca-pub-\d{10,20}$")
AUTO_LINKS = {  # provider -> (id format, <head> snippet)
    "skimlinks": (re.compile(r"^\d{3,10}X\d{3,10}$"),
                  '<script async src="https://s.skimresources.com/js/%s.skimlinks.js"></script>'),
    "sovrn": (re.compile(r"^[0-9a-f]{32}$"),
              '<script>var vglnk={key:"%s"};</script><script async src="https://cdn.viglink.com/api/vglnk.js"></script>'),
}
PROFILES = {
    "passive": {"affiliate": {"enabled": True}, "adsense": {"enabled": True}, "submissions": False},
    "paid": {"affiliate": {"enabled": True}, "placements": {"enabled": True}},
}


def resolve(m):
    """site.json "monetization" with its profile applied; explicit keys win (dicts are merged one level deep)."""
    m = dict(m or {})
    profile = m.get("profile")
    if profile is None:
        return m
    if profile not in PROFILES:
        raise ValueError("site.json monetization.profile must be one of %s" % sorted(PROFILES))
    out = {}
    for k, v in PROFILES[profile].items():
        out[k] = dict(v) if isinstance(v, dict) else v
    for k, v in m.items():
        out[k] = dict(out[k], **v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def check_item(item, where):
    """Errors for the monetization fields of one catalog item (validators call this; the fields are optional)."""
    errors = []
    if "affiliate_url" in item and not str(item["affiliate_url"]).startswith("https://"):
        errors.append("%s: affiliate_url must start with https://" % where)
    if "affiliate" in item and item["affiliate"] is not False:
        errors.append("%s: affiliate can only be false (opt-out); use affiliate_url for a manual link" % where)
    if "commercial" in item:
        c = item["commercial"]
        if not isinstance(c, dict) or not c or set(c) - COMMERCIAL_KEYS:
            errors.append("%s: commercial must be an object with keys from %s" % (where, sorted(COMMERCIAL_KEYS)))
        elif "url" in c and not str(c["url"]).startswith("https://"):
            errors.append("%s: commercial.url must start with https://" % where)
        elif not item.get("own"):
            errors.append("%s: commercial is only for own products (own: true)" % where)
    return errors


def host_of(url):
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def _load(path, default):
    if not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Monetization:
    def __init__(self, cfg, catalog, data_dir=DATA_DIR):
        """cfg: the catalog's site.json; catalog: its folder name, e.g. "wedding-directory"."""
        m = resolve(cfg.get("monetization"))
        self.catalog = catalog
        self.request_url = str(cfg.get("request_url") or REQUEST_URL)
        self.enabled = bool(m.get("enabled"))
        aff = m.get("affiliate") or {}
        pl = m.get("placements") or {}
        self.affiliate_on = self.enabled and bool(aff.get("enabled"))
        self.placements_on = self.enabled and bool(pl.get("enabled"))
        self.plans = pl.get("plans") or {}
        self.own_prices_on = self.enabled and bool(m.get("own_prices"))
        self.submissions = not (self.enabled and m.get("submissions") is False)
        ads = m.get("adsense") or {}
        self.adsense_client = ads.get("client", "") if self.enabled and ads.get("enabled") else ""
        if self.adsense_client and not ADSENSE_CLIENT.match(self.adsense_client):
            raise ValueError("site.json monetization.adsense.client must look like ca-pub-1234567890123456")
        auto = m.get("auto_links") or {}
        self.auto_links = ""
        if self.enabled and auto:
            fmt, snippet = AUTO_LINKS.get(auto.get("provider"), (None, None))
            if not fmt:
                raise ValueError("site.json monetization.auto_links.provider must be one of %s" % sorted(AUTO_LINKS))
            if not fmt.match(str(auto.get("id", ""))):
                raise ValueError("site.json monetization.auto_links.id has the wrong format for %s" % auto["provider"])
            self.auto_links = snippet % auto["id"]
        self.links = {}
        if self.affiliate_on:
            for row in _load(os.path.join(data_dir, "affiliates.json"), {}).get("links", []):
                if row.get("domain") and row.get("url"):
                    self.links[row["domain"].lower().lstrip(".")] = row["url"]
        self.paid = {}
        if self.placements_on:
            data = _load(os.path.join(data_dir, "placements.json"), {})
            as_of = data.get("as_of", "")
            for row in data.get("placements", []):
                if row.get("catalog") == catalog and row.get("plan") in PAID_PLANS and row.get("until", "") >= as_of:
                    self.paid[row["id"]] = row["plan"]

    # ---------- texts and own products ----------
    def texts(self, T):
        """i18n for one language: the "paid" block replaces the same keys while placements are on; never leaks otherwise."""
        T = dict(T)
        paid = T.pop("paid", None) or {}
        if self.placements_on:
            T.update(paid)
        return T

    def commercial(self, item):
        """Own product with its prices/links restored from "commercial" while own_prices is on."""
        if self.own_prices_on and item.get("own") and item.get("commercial"):
            item = dict(item, **item["commercial"])
        return item

    @property
    def claim_plan(self):
        """Plan preselected by the "Is this your listing?" link."""
        return "top" if self.placements_on else "free"

    # ---------- ads ----------
    def adsense_head(self):
        """Everything monetization adds to <head>: AdSense Auto ads and the auto-affiliate script."""
        if not self.adsense_client:
            return self.auto_links
        return self.auto_links + ('<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=%s" '
                'crossorigin="anonymous"></script>' % self.adsense_client)

    def ads_txt(self):
        if not self.adsense_client:
            return None
        return "google.com, %s, DIRECT, f08c47fec0942fa0\n" % self.adsense_client.replace("ca-pub-", "pub-")

    # ---------- outbound links ----------
    def affiliate_url(self, item):
        if not self.affiliate_on or item.get("affiliate") is False or item.get("own"):
            return None
        if item.get("affiliate_url"):
            return item["affiliate_url"]
        host = host_of(item.get("url", ""))
        labels = host.split(".")
        for i in range(len(labels) - 1):  # app.x.com -> x.com, never the bare TLD
            hit = self.links.get(".".join(labels[i:]))
            if hit:
                return hit
        return None

    # ---------- entries without a link: "request on Telegram" ----------
    @staticmethod
    def is_request(item):
        """True for an entry without a link: it is offered on request."""
        return not str(item.get("url") or "").strip()

    def request_link(self, item):
        base = self.request_url
        if urlsplit(base).hostname in ("t.me", "telegram.me") and not urlsplit(base).query:
            start = re.sub(r"[^A-Za-z0-9_-]", "", "req-" + str(item.get("id", "")))[:64]
            return base.rstrip("/") + "?start=" + start
        return base

    def visit_label(self, item, lang, visit):
        """Text of the main button: the catalog's "Visit" text, or "Request on Telegram" for an entry without a link."""
        return REQUEST_LABEL.get(lang, REQUEST_LABEL["en"]) if self.is_request(item) else visit

    def outbound(self, item, rel):
        """(href, rel) for the item's main "Visit" link. rel is the catalog's plain rel, used when no affiliate link applies.
        An entry without a link gets the Telegram request link."""
        if self.is_request(item):
            return self.request_link(item), REQUEST_REL
        aff = self.affiliate_url(item)
        if aff:
            return aff, AFFILIATE_REL
        return item["url"], rel

    def data_fields(self, item, lang="en"):
        """Extra keys for assets/data-<lang>.js so app.js can render the same link. Empty while nothing applies,
        which keeps the data files unchanged; app.js must use `t.go || t.url` and `t.rel || <default>`."""
        if self.is_request(item):  # "req" = the button text; app.js shows it instead of "Visit"
            return {"go": self.request_link(item), "rel": REQUEST_REL, "req": self.visit_label(item, lang, "")}
        aff = self.affiliate_url(item)
        return {"go": aff, "rel": AFFILIATE_REL} if aff else {}

    def uses_affiliates(self, items):
        """True if any of these items links through an affiliate URL: show the disclosure line."""
        return bool(self.auto_links) or any(self.affiliate_url(i) for i in items)

    # ---------- paid placement ----------
    def plan(self, item):
        """Plan shown on the card. Paid plans come only from placements.json while placements are on;
        while they are off the data file decides (the pinned leader keeps its "top")."""
        if self.placements_on:
            return self.paid.get(item["id"], "top" if item.get("featured") and item.get("plan") == "top" else "free")
        return item.get("plan", "free")

    def pay_link(self, plan, item_id):
        """Payment link for a plan with {ref} = "<catalog>:<item id>", so the sync job knows what was paid for."""
        tpl = (self.plans.get(plan) or {}).get("pay")
        if not (self.placements_on and tpl):
            return None
        return tpl.replace("{ref}", quote("%s:%s" % (self.catalog, item_id), safe=""))
