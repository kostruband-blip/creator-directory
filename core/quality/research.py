#!/usr/bin/env python3
"""Research Engine (stage 3 of docs/human-enrichment): official pages -> sources and claims in the Evidence Store.

For every new card (or the cards named on the command line):
  1. the card's own address is opened (robots.txt respected, one request at a time per site, a pause between them);
  2. relevant pages of the same site are found by their links: pricing, FAQ / help, documentation, about, and the
     app-store listings the official site itself links to;
  3. facts are read with fixed rules (no model): name, address, purpose (the page's own description), price model,
     free plan, trial, lowest price, stated ages, age rating, interface languages, platforms, ads, offline, subject,
     language of the lessons, publisher, licence;
  4. every fact keeps a short quote (<= 300 characters) of the page it came from - never the page itself;
  5. two sources that disagree -> a conflict with both values; nothing is picked;
  6. the record status follows from the evidence (core/quality/evidence.py derive_status):
     researched / research_incomplete / research_conflict.

Never: logging in, solving or skipping a CAPTCHA, going round a paywall, an access ban (401 / 403 / 451) or a
robots.txt rule; retrying a site that asked to slow down (429); taking an age from the product name; writing a
"safe for children" claim (nothing on a page proves it); treating a link as permission to copy text or images.

The card files are never changed. In observe mode (core/quality.json) the result is reported, it does not decide
publication yet.

    python3 core/quality/research.py run --catalog tales --ids a,b [--today YYYY-MM-DD] [--offline]
    python3 core/quality/research.py run --catalog creators --missing --limit 5     # cards without a record yet
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)
import argparse  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import time  # noqa: E402
import unicodedata  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402
import urllib.robotparser  # noqa: E402
from urllib.parse import urljoin, urlsplit  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.append(REPO)
from core.quality import evidence as E  # noqa: E402

ENGINE = "research-1"          # goes into every record: which rules produced the claims
CONFIG = os.path.join("core", "quality.json")
DEFAULTS = {"max_items_per_run": 10, "max_pages_per_item": 6, "delay_seconds": 2.0, "timeout_seconds": 20,
            "time_budget_seconds": 600, "max_bytes": 400000}
try:  # the catalog factory's browser identity and parked-domain phrases (core/factory.py): one definition
    from core.factory import PARKED, UA  # noqa: E402
except Exception:  # noqa: BLE001 - the factory needs its own packages; research must still work without them
    UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/131.0 Safari/537.36")
    PARKED = ("domain is for sale", "buy this domain", "this domain may be for sale", "domain parking")


def log(msg):
    print(msg, flush=True)


def load_config(root=REPO):
    try:
        with open(os.path.join(root, CONFIG), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    research = dict(DEFAULTS, **(cfg.get("research") or {}))
    return {"enabled": bool(cfg.get("enabled")), "mode": cfg.get("mode", "observe"), "research": research}


# ---------------------------------------------------------------- fetching (polite, never forcing)
CAPTCHA = ("g-recaptcha", "h-captcha", "hcaptcha.com", "cf-challenge", "challenge-platform", "cf-turnstile",
           "verify you are human", "are you a robot", "checking your browser", "just a moment...", "captcha-delivery",
           "px-captcha", "perimeterx")
PAYWALL = ("subscribe to continue reading", "to continue reading, subscribe", "this content is for subscribers",
           "log in to continue", "sign in to continue")
LOGIN_PATH = re.compile(r"/(login|log-in|signin|sign-in|sign_in|auth|sso|account/login|users/sign_in)(/|$|\?)", re.I)


class Page:
    def __init__(self, url, kind, status=0, final_url=None, html="", blocked="", reason=""):
        self.url, self.kind, self.status = url, kind, status
        self.final_url = final_url or url
        self.html = html
        self.blocked = blocked          # why this page was not read ("" = read)
        self.reason = reason            # why it failed when not blocked (network, not HTML, ...)
        self.text = E.plain_text(html) if html else ""

    @property
    def ok(self):
        return not self.blocked and not self.reason and 200 <= self.status < 400 and bool(self.text)


def live_opener(url, timeout=20, max_bytes=400000):
    """-> (http status, final address, content type, body). Network errors raise."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*;q=0.8",
                                               "Accept-Language": "en,uk;q=0.8,ru;q=0.6"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            ctype = r.headers.get("Content-Type", "")
            m = re.search(r"charset=([\w-]+)", ctype)
            raw = r.read(max_bytes)
            try:
                body = raw.decode(m.group(1) if m else "utf-8", "replace")
            except LookupError:
                body = raw.decode("utf-8", "replace")
            return r.status, r.geturl(), ctype, body
    except urllib.error.HTTPError as e:
        return e.code, url, (e.headers.get("Content-Type", "") if e.headers else ""), ""


def offline_opener(url, timeout=20, max_bytes=0):
    raise OSError("offline mode: no network requests")


class Fetcher:
    """One request at a time per site, a pause between them, robots.txt first, a request budget and a deadline."""

    def __init__(self, opener=live_opener, delay=2.0, timeout=20, max_bytes=400000, deadline=None,
                 sleep=time.sleep, clock=time.monotonic):
        self.opener, self.delay, self.timeout, self.max_bytes = opener, float(delay), timeout, max_bytes
        self.deadline, self.sleep, self.clock = deadline, sleep, clock
        self.robots, self.last, self.stopped = {}, {}, {}
        self.requests = 0

    def out_of_time(self):
        return self.deadline is not None and self.clock() > self.deadline

    def _raw(self, url):
        host = (urlsplit(url).hostname or "").lower()
        wait = self.last.get(host, -1e9) + self.delay - self.clock()
        if wait > 0:
            self.sleep(wait)
        self.last[host] = self.clock()
        self.requests += 1
        try:
            status, final, ctype, body = self.opener(url, self.timeout, self.max_bytes)
            return int(status), final or url, ctype or "", body or "", ""
        except Exception as e:  # noqa: BLE001 - a dead site is a fact, not a crash
            return 0, url, "", "", "no answer (%s)" % (str(e)[:80] or type(e).__name__)

    def allowed(self, url):
        """(True, '') or (False, why) by the site's robots.txt (RFC 9309: 4xx = no rules, 5xx / no answer = stop)."""
        u = urlsplit(url)
        key = "%s://%s" % (u.scheme, u.netloc.lower())
        if key not in self.robots:
            status, _, _, body, _ = self._raw(key + "/robots.txt")
            if status in (401, 403):
                self.robots[key] = "deny"
            elif status == 0 or status >= 500:
                self.robots[key] = "unreachable"
            elif 200 <= status < 300 and body:
                rp = urllib.robotparser.RobotFileParser()
                rp.parse(body.splitlines())
                self.robots[key] = rp
            else:
                self.robots[key] = None
        rp = self.robots[key]
        if rp == "deny":
            return False, "robots.txt is closed to visitors (HTTP 401/403)"
        if rp == "unreachable":
            return False, "robots.txt did not answer: the site is not read (RFC 9309)"
        if rp is not None and not rp.can_fetch("*", url):
            return False, "robots.txt disallows this page"
        return True, ""

    def get(self, url, kind):
        p = E.url_problem(url)
        if p:
            return Page(url, kind, blocked="address not used: %s" % p)
        host = (urlsplit(url).hostname or "").lower()
        if host in self.stopped:
            return Page(url, kind, blocked=self.stopped[host])
        if self.out_of_time():
            return Page(url, kind, blocked="time budget of this run is used up")
        ok, why = self.allowed(url)
        if not ok:
            return Page(url, kind, blocked=why)
        status, final, ctype, body, err = self._raw(url)
        page = Page(url, kind, status, final)
        if err:
            page.reason = err
            return page
        low = body.lower()
        if status in (401, 403, 407):
            page.blocked = "access denied (HTTP %d): not bypassed" % status
        elif status == 451:
            page.blocked = "unavailable for legal reasons (HTTP 451)"
        elif status == 429:
            page.blocked = self.stopped[host] = "the site asked to slow down (HTTP 429): no more requests to it"
        elif not 200 <= status < 400:
            page.reason = "HTTP %d" % status
        elif E.url_problem(final):
            page.blocked = "redirects to an address that is never used (%s)" % E.url_problem(final)
        elif LOGIN_PATH.search(urlsplit(final).path + ("?" + urlsplit(final).query if urlsplit(final).query else "")):
            page.blocked = "redirects to a login page: not bypassed"
        elif any(m in low for m in CAPTCHA):
            page.blocked = self.stopped[host] = "CAPTCHA / bot check: not bypassed, no more requests to this site"
        elif any(m in low for m in PAYWALL):
            page.blocked = "behind a paywall / login: not bypassed"
        elif "html" not in ctype.lower():
            page.reason = "not an HTML page (%s)" % (ctype.split(";")[0] or "unknown type")
        elif any(m in low for m in PARKED):
            page.reason = "parked domain / for sale"
        else:
            page.html = body
            page.text = E.plain_text(body)
        return page


# ---------------------------------------------------------------- reading the markup
def attr(tag, name):
    m = re.search(r"""\b%s\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""" % name, tag, re.I)
    return E.unescape((m.group(1) or m.group(2) or m.group(3) or "").strip()) if m else ""


def meta(html, *names):
    for tag in re.findall(r"<meta\b[^>]*>", html, re.I):
        key = (attr(tag, "name") or attr(tag, "property") or attr(tag, "itemprop")).lower()
        if key in names:
            v = re.sub(r"\s+", " ", attr(tag, "content")).strip()
            if v:
                return v
    return ""


def title_of(html):
    m = re.search(r"(?is)<title\b[^>]*>(.*?)</title>", html)
    return re.sub(r"\s+", " ", E.unescape(m.group(1))).strip()[:200] if m else ""


def norm_lang(code):
    m = re.match(r"^([A-Za-z]{2,3})(?:[-_]([A-Za-z]{2}))?\b", (code or "").strip())
    if not m:
        return ""
    return m.group(1).lower() + ("-" + m.group(2).upper() if m.group(2) else "")


def text_lang(text):
    """Script-based guess for Cyrillic texts only: uk / ru / '' (Latin texts are not guessed)."""
    t = text.lower()
    uk, ru = len(re.findall(r"[іїєґ]", t)), len(re.findall(r"[ыэёъ]", t))
    cyr = len(re.findall(r"[а-я]", t))
    if cyr < 200:
        return ""
    if uk > 3 * ru and uk >= 5:
        return "uk"
    if ru > 3 * uk and ru >= 5:
        return "ru"
    return ""


def page_lang(page):
    m = re.search(r"<html\b[^>]*>", page.html, re.I)
    return norm_lang(attr(m.group(0), "lang") if m else "") or text_lang(page.text) or "unknown"


def site_langs(page):
    """Interface languages a page declares: <html lang> + its hreflang alternates (primary codes)."""
    out = set()
    m = re.search(r"<html\b[^>]*>", page.html, re.I)
    if m and norm_lang(attr(m.group(0), "lang")):
        out.add(norm_lang(attr(m.group(0), "lang")).split("-")[0])
    for tag in re.findall(r"<link\b[^>]*>", page.html, re.I):
        h = attr(tag, "hreflang")
        if h and h.lower() != "x-default" and norm_lang(h):
            out.add(norm_lang(h).split("-")[0])
    if not out and text_lang(page.text):
        out.add(text_lang(page.text))
    return out


def links(page):
    """[(absolute url, link text)] of the page (fragments dropped)."""
    out, seen = [], set()
    for tag, inner in re.findall(r"(?is)(<a\b[^>]*>)(.*?)</a>", page.html):
        href = attr(tag, "href")
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        u = urljoin(page.final_url, href).split("#")[0]
        if u.startswith(("http://", "https://")) and u not in seen:
            seen.add(u)
            out.append((u, E.plain_text(inner)[:80]))
    return out


def host(url):
    h = (urlsplit(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def same_site(url, base):
    h, b = host(url), host(base)
    return bool(h) and (h == b or h.endswith("." + b) or b.endswith("." + h))


# ---------------------------------------------------------------- which pages to read
PAGE_KINDS = [  # (kind, source type, path pattern) - in this order of importance
    ("pricing", "official_pricing", re.compile(r"/(pricing|plans?|prices?|tarif\w*|subscriptions?|premium|upgrade|"
                                               r"ціни|тарифи|вартість|цены|тарифы|стоимость)(/|$|\.|\?)", re.I)),
    ("faq", "official_faq", re.compile(r"/(faq|faqs|help|support|questions|питання|вопросы)(/|$|\.|\?)", re.I)),
    ("docs", "official_documentation", re.compile(r"/(docs?|documentation|developers?|api)(/|$|\.|\?)", re.I)),
    ("about", "official_website", re.compile(r"/(about|about-us|company|pro-nas|o-nas|про-нас|о-нас)(/|$|\.|\?)",
                                             re.I)),
]
APPLE = re.compile(r"^https://apps\.apple\.com/[^?#]*/app/[^?#]*id\d+", re.I)
GPLAY = re.compile(r"^https://play\.google\.com/store/apps/details\?id=[\w.]+", re.I)
YOUTUBE = re.compile(r"^https://(www\.|m\.)?youtube\.com/", re.I)


def home_type(url):
    if APPLE.match(url):
        return "official_app_store"
    if GPLAY.match(url):
        return "official_google_play"
    if YOUTUBE.match(url):
        return "official_youtube_channel"
    return "official_website"


def pick_pages(home, limit):
    """[(url, kind, source type)] of relevant pages linked from the home page: one per kind."""
    found = {}
    for u, label in links(home):
        if APPLE.match(u) and "apple" not in found:
            found["apple"] = (APPLE.match(u).group(0), "apple", "official_app_store")
        elif GPLAY.match(u) and "google" not in found:
            found["google"] = (GPLAY.match(u).group(0), "google", "official_google_play")
        elif same_site(u, home.final_url) and u.rstrip("/") != home.final_url.rstrip("/"):
            path = urlsplit(u).path + ("?" + urlsplit(u).query if urlsplit(u).query else "")
            for kind, stype, rx in PAGE_KINDS:
                if kind not in found and (rx.search(path) or (kind == "docs" and host(u).startswith(("docs.",
                                                                                                    "developers.")))):
                    found[kind] = (u, kind, stype)
                    break
    order = ["pricing", "apple", "google", "faq", "docs", "about"]
    return [found[k] for k in order if k in found][:max(0, limit)]


# ---------------------------------------------------------------- facts from text (fixed rules)
class Finding:
    def __init__(self, field, value, quote, status="verified", confidence="high", notes=""):
        self.field, self.value, self.quote = field, value, quote
        self.status, self.confidence, self.notes = status, confidence, notes


def around(text, start, end, width=260):
    """A quote of at most ~width characters containing text[start:end], cut at word boundaries."""
    pad = max(0, (width - (end - start)) // 2)
    a, b = max(0, start - pad), min(len(text), end + pad)
    if a > 0:
        sp = text.find(" ", a)
        a = sp + 1 if 0 <= sp < start else a
    if b < len(text):
        sp = text.rfind(" ", end, b)
        b = sp if sp > end else b
    return E.make_snippet(("… " if a > 0 else "") + text[a:b].strip() + (" …" if b < len(text) else ""))


def fold(s):
    s = unicodedata.normalize("NFKD", str(s or "")).lower()
    return re.sub(r"[^\w]+", " ", "".join(ch for ch in s if not unicodedata.combining(ch))).strip()


def strip_names(text, names):
    """The text with the product names blanked: an age is never read from a name ("Baby Shark 3+", "Kids 5")."""
    for n in sorted({n for n in names if n and len(n) >= 2}, key=len, reverse=True):
        text = re.sub(re.escape(n), lambda m: " " * len(m.group(0)), text, flags=re.I)
    return text


FREE_PLAN = re.compile(r"\b(free (plan|tier|forever|version|account|package)|forever free|free starter|"
                       r"basic plan is free|starter plan is free)\b|(?<![\d.,])[$€£]\s?0(?![\d.,])\s?(usd|eur|gbp)?\s?"
                       r"(/|per\b|forever\b|a month\b)|"
                       r"безкоштовн\w*\s+(тариф|план|версі\w*|пакет)|бесплатн\w*\s+(тариф|план|верси\w*|пакет)", re.I)
ZERO = re.compile(r"(?<![\d.,])[$€£]\s?0(?![\d.,])(\s?(usd|eur|gbp)\b)?")    # "$0" - read on a pricing page only
TRIAL = re.compile(r"\b(\d{1,3})[- ]day(s)? (free )?trial\b|\bfree trial\b|\btry (it )?free for (\d{1,3}) days\b|"
                   r"(безкоштовн\w*|бесплатн\w*)\s+пробн\w*|пробн\w*\s+(період|период)", re.I)
FULLY_FREE = re.compile(r"\b(completely free|100% free|totally free|entirely free|free of charge|always free|"
                        r"free for everyone|no subscription needed|free and ad[- ]free)\b|"
                        r"(абсолютно|повністю|цілком) безкоштовн\w*|(абсолютно|полностью|совершенно) бесплатн\w*", re.I)
PERIOD = (r"(mo|month|monthly|year|yr|annually|user|seat|lesson|class|session|місяць|міс|рік|урок|заняття|"
          r"месяц|мес|год|занятие)")
PRICE = re.compile(r"(?:(?<![\w$€£])([$€£₴])\s?(\d{1,4}(?:[.,]\d{1,2})?)(?:\s?(?:usd|eur|gbp))?|(\d{1,5}(?:[.,]\d{1,2})?)\s?(usd|eur|грн|uah|₴|€|\$))"
                   r"\s*(?:/|per|a|в|на|за)\s*" + PERIOD + r"\b", re.I)
TRIAL_LESSON = re.compile(r"\b(free trial (lesson|class)|trial (lesson|class) (is )?free|free (first|intro) "
                          r"(lesson|class))\b|(безкоштовн\w*|бесплатн\w*)\s+(пробн\w*\s+)?(урок|заняття|занятие)|"
                          r"пробн\w*\s+(урок|заняття|занятие)", re.I)
NO_ADS = re.compile(r"\b(no ads|ad[- ]free|without ads|no advertising|zero ads|without advertising)\b|"
                    r"без\s+реклам\w*", re.I)
HAS_ADS = re.compile(r"\bcontains ads\b", re.I)
IAP = re.compile(r"\b(in-app purchases|offers in-app purchases|in-app purchase)\b", re.I)
OFFLINE = re.compile(r"\b(works offline|offline mode|play offline|listen offline|without (an )?internet( connection)?|"
                     r"no internet (connection )?(needed|required)|available offline|download (stories |episodes )?"
                     r"for offline)\b|без\s+інтернету|без\s+интернета|офлайн[- ]режим|працює\s+офлайн|работает\s+офлайн",
                     re.I)
API = re.compile(r"\b(api (access|documentation|docs|reference|key)|developer api|rest api|public api|open api)\b",
                 re.I)
AGE_RANGE = [
    re.compile(r"\b(?:ages?|aged|for (?:kids|children|toddlers|preschoolers)(?: aged)?)\s*(\d{1,2})\s*(?:-|–|—|to)\s*"
               r"(\d{1,2})\b", re.I),
    re.compile(r"\b(\d{1,2})\s*(?:-|–|—|to)\s*(\d{1,2})\s*(?:years?|yrs?|y\.o\.)(?:[- ]olds?)?\b", re.I),
    re.compile(r"\b(?:від|вiд)\s*(\d{1,2})\s*до\s*(\d{1,2})\s*(?:років|рок)", re.I),
    re.compile(r"\b(\d{1,2})\s*[-–—]\s*(\d{1,2})\s*(?:років|рок)", re.I),
    re.compile(r"\bот\s*(\d{1,2})\s*до\s*(\d{1,2})\s*(?:лет|года)", re.I),
    re.compile(r"\b(\d{1,2})\s*[-–—]\s*(\d{1,2})\s*(?:лет|года)", re.I),
]
AGE_FROM = [
    re.compile(r"\bages?\s*(\d{1,2})\s*\+", re.I),
    re.compile(r"\b(\d{1,2})\s*\+\s*(?:years?|yrs?)\b", re.I),
    re.compile(r"\b(?:від|вiд)\s*(\d{1,2})\s*(?:років|року|рік)\b", re.I),
    re.compile(r"\bот\s*(\d{1,2})\s*(?:лет|года)\b", re.I),
]
AGE_UNDER = re.compile(r"\bages?\s*(\d{1,2})\s*(?:&|and)\s*under\b", re.I)       # App Store Kids category
AGE_RATING = [re.compile(r"\brated (?:for )?(\d{1,2})\+", re.I), re.compile(r"\bpegi\s*(\d{1,2})\b", re.I),
              re.compile(r"\bage rating\s*:?\s*(\d{1,2})\+", re.I)]
SUBJECTS = {  # classes.json subjects -> words that name them on a school's site
    "coding": r"\b(coding|programming|scratch|python|roblox|minecraft education|програмуванн\w*|программировани\w*)\b",
    "math": r"\b(math|maths|mathematics|arithmetic|математик\w*|ментальн\w* арифметик\w*)\b",
    "english": r"\b(english (lessons|classes|courses|for kids)|learn english|англійськ\w*|английск\w*)\b",
    "chess": r"\b(chess|шах\w*)\b",
    "art": r"\b(drawing|painting|art classes|art lessons|малюванн\w*|рисовани\w*|живопис\w*)\b",
}
LESSON_LANG = [
    ("ukrainian", re.compile(r"(уроки|заняття|навчання|викладання)\s+(\w+\s+){0,2}(українською|українській мові)",
                             re.I)),
    ("ukrainian", re.compile(r"(lessons|classes|taught)\s+(are\s+)?in\s+ukrainian", re.I)),
    ("english-lang", re.compile(r"(lessons|classes|taught)\s+(are\s+)?(only\s+)?in\s+english|english[- ]speaking "
                                r"teachers|native[- ]speaker teachers", re.I)),
    ("bilingual", re.compile(r"\b(bilingual|двомовн\w*|двуязычн\w*)\b", re.I)),
]
COPYRIGHT = re.compile(r"(?:©|\(c\)|copyright\s*©?\s*(?=\d{4}))\s*(?:\d{4}\s*(?:[-–]\s*\d{4})?\s*,?\s*)?([A-ZА-ЯІЇЄҐ][\w&.'’ -]{1,60}?)"
                       r"(?=\s*(?:\.|,|\||·|all rights|усі права|все права|$|\d))", re.I)
CC = re.compile(r"creativecommons\.org/(licenses|publicdomain)/([a-z-]+)/(\d\.\d)?", re.I)


def first(rx, text):
    return rx.search(text)


# a comma ends the negation too: "Do I need a credit card? No, the Free plan includes everything" (pilot, stage 13)
NEGATION = re.compile(r"(\bno|\bnot|\bwithout|n't|\bnone|\bнет|\bнемає|\bбез|\bне)[^\w.,!?;:|·]+(\w+[^\w.,!?;:|·]+){0,3}$",
                      re.I)
NEGATED_AFTER = re.compile(r"^\W*(is|are)?\s*(not|no longer)\s+(available|offered|included)|^\W*(was )?discontinued|"
                           r"^\W*(не|немає)\b", re.I)


def free_plan_match(text):
    """(first free-plan mention that is not negated, first negated one): "No free plan" is not a free plan."""
    yes = no = None
    for m in FREE_PLAN.finditer(text):
        if NEGATION.search(text[max(0, m.start() - 30):m.start()]) or NEGATED_AFTER.search(text[m.end():m.end() + 30]):
            no = no or m
        elif yes is None:
            yes = m
    return yes, no


def pricing_findings(page, catalog):
    """Price model from one page (pricing page, home page or store listing)."""
    t = page.text
    out = []
    store = page.kind in ("apple", "google") or home_type(page.final_url) in ("official_app_store",
                                                                              "official_google_play")
    prices = list(PRICE.finditer(t))
    (free_plan, no_free), trial, fully = free_plan_match(t), first(TRIAL, t), first(FULLY_FREE, t)
    if not free_plan and not no_free and page.kind == "pricing":
        free_plan = first(ZERO, t)  # a plan priced $0 next to paid plans
    if store:
        iap = first(IAP, t)
        if iap:
            out.append(Finding("pricing.type", "freemium", around(t, iap.start(), iap.end()),
                               notes="store listing: free download with in-app purchases"))
        return out
    pt_field = "pricing.type" if catalog != "classes" else None
    if prices and free_plan:
        m = free_plan
        if pt_field:
            out.append(Finding(pt_field, "freemium", around(t, m.start(), m.end()),
                               notes="a free plan and paid prices on the same page"))
    elif prices and pt_field and not fully:
        m = prices[0]
        out.append(Finding(pt_field, "paid", around(t, m.start(), m.end()),
                           status="partially_verified", confidence="medium",
                           notes="prices on the page, no free plan found (a trial is not a free plan)"))
    elif free_plan and pt_field:
        out.append(Finding(pt_field, "freemium", around(t, free_plan.start(), free_plan.end()),
                           status="partially_verified", confidence="medium",
                           notes="a free plan is named, paid plans were not found on this page"))
    elif fully and not prices and pt_field:
        out.append(Finding(pt_field, "free", around(t, fully.start(), fully.end()),
                           notes="the page says it is free"))
    if free_plan and catalog != "classes":
        out.append(Finding("pricing.free_plan", True, around(t, free_plan.start(), free_plan.end())))
    elif no_free and catalog != "classes":
        out.append(Finding("pricing.free_plan", False, around(t, no_free.start(), no_free.end()),
                           notes="the page says there is no free plan"))
    if trial and catalog != "classes":
        out.append(Finding("pricing.trial", re.sub(r"\s+", " ", trial.group(0)).strip().lower(),
                           around(t, trial.start(), trial.end())))
    if prices and page.kind == "pricing":
        def amount(m):
            try:
                return float((m.group(2) or m.group(3)).replace(",", "."))
            except (TypeError, ValueError):
                return 1e9
        paid = [m for m in prices if amount(m) > 0]
        if paid:
            low = min(paid, key=amount)
            field = "price" if catalog == "classes" else "pricing.paid_from"
            out.append(Finding(field, re.sub(r"\s+", " ", low.group(0)).strip(), around(t, low.start(), low.end()),
                               status="partially_verified", confidence="medium",
                               notes="the lowest amount on the pricing page; currency, period and billing terms as "
                                     "in the quote (annual billing / per user / taxes may apply)"))
    if catalog == "classes":
        tl = first(TRIAL_LESSON, t)
        if tl:
            out.append(Finding("trial_lesson", True, around(t, tl.start(), tl.end())))
    return out


def age_findings(page, names):
    """Stated ages - only from the text of an official page, never from the product name."""
    t = strip_names(page.text, names)
    out, ranges = [], []
    for rx in AGE_RANGE:
        for m in rx.finditer(t):
            a, b = int(m.group(1)), int(m.group(2))
            if 0 <= a < b <= 18:
                ranges.append((a, b, m))
    under = AGE_UNDER.search(t)
    if under and 1 <= int(under.group(1)) <= 18:
        ranges.append((0, int(under.group(1)), under))
    if not ranges:
        for rx in AGE_FROM:
            m = rx.search(t)
            if m and 0 < int(m.group(1)) <= 16:
                out.append(Finding("ages", "%d+" % int(m.group(1)), around(page.text, m.start(), m.end()),
                                   status="partially_verified", confidence="medium",
                                   notes="only the lower age is stated"))
                break
    else:
        distinct = sorted({(a, b) for a, b, _ in ranges})
        lo, hi = min(a for a, _ in distinct), max(b for _, b in distinct)
        m = ranges[0][2]
        if len(distinct) == 1:
            out.append(Finding("ages", "%d-%d" % (lo, hi), around(page.text, m.start(), m.end()),
                               notes="the age stated on the official page"))
        else:
            # the span needs the quotes of its lowest and its highest range (pilot, stage 13: Robocode "6-16" was
            # quoted with the "8 to 16" sentence only, and the Fact Checker rightly called the text contradicted)
            ml = next(m for a, _, m in ranges if a == lo)
            mh = next(m for _, b, m in ranges if b == hi)
            qs = [around(page.text, ml.start(), ml.end())]
            if mh is not ml and around(page.text, mh.start(), mh.end()) not in qs:
                qs.append(around(page.text, mh.start(), mh.end()))
            out.append(Finding("ages", "%d-%d" % (lo, hi), qs if len(qs) > 1 else qs[0],
                               status="partially_verified", confidence="medium",
                               notes="several age ranges on the page (%s): the span is shown" %
                                     ", ".join("%d-%d" % x for x in distinct)))
    for rx in AGE_RATING:
        m = rx.search(t)
        if m:
            out.append(Finding("age_rating", "%d+" % int(m.group(1)), around(page.text, m.start(), m.end()),
                               notes="a content rating, not the age the product is made for"))
            break
    return out


def common_findings(page, card, catalog, home):
    t, out = page.text, []
    names = [card.get("name"), card.get("name_en")]
    title = title_of(page.html)
    site_name = meta(page.html, "og:site_name", "application-name", "og:title")
    if home:
        label = next((x for x in (title, site_name) if x), "")
        hit = next((n for n in names if n and fold(n) and fold(n) in fold(label + " " + site_name)), "")
        if hit:
            out.append(Finding("name", card.get("name"), label if fold(hit) in fold(label) else site_name,
                               notes="the name in the page title / site name"))
        else:
            for n in names:
                m = re.search(re.escape(n), t, re.I) if n else None
                if m:
                    out.append(Finding("name", card.get("name"), around(t, m.start(), m.end()),
                                       status="partially_verified", confidence="medium",
                                       notes="the name is in the text, not in the page title"))
                    break
        if label or t:
            out.append(Finding("url", page.final_url.split("#")[0], E.make_snippet(label or t[:200]),
                               notes="the address opens (HTTP %d)" % page.status))
        desc = meta(page.html, "description", "og:description")
        if desc and len(desc) >= 20 and catalog in ("creators", "classes"):
            out.append(Finding("purpose", E.make_snippet(desc, 200), desc,
                               notes="the site's own description of itself (marketing text, not a review)"))
        author = meta(page.html, "author")
        if author and catalog == "tales" and not re.search(r"https?://|@", author):
            out.append(Finding("author", author[:80], "author: " + author[:120], status="partially_verified",
                               confidence="low", notes="from the page's author tag"))
    m = COPYRIGHT.search(t)
    if m and len(m.group(1).strip()) >= 2 and not re.match(r"^(all|the|this)\b", m.group(1).strip(), re.I):
        out.append(Finding("publisher", m.group(1).strip(" .-"), around(t, m.start(), m.end()),
                           status="partially_verified", confidence="medium", notes="the copyright line of the site"))
    if catalog in ("tales", "classes"):
        cc = CC.search(page.html)
        if cc:
            kind = cc.group(2).upper()
            value = ("CC0" if cc.group(1).lower() == "publicdomain" else "CC " + kind) + \
                    (" " + cc.group(3) if cc.group(3) else "")
            out.append(Finding("license", value, "licence link on the page: " + cc.group(0)[:200],
                               notes="the licence the site itself links to"))
    return out


def tales_findings(page, card, home):
    out, t = [], page.text
    names = [card.get("name"), card.get("name_en")]
    if home:
        ht = home_type(page.final_url)
        kind = {"official_app_store": "app", "official_google_play": "app", "official_youtube_channel": "youtube"}
        if ht in kind:
            out.append(Finding("type", kind[ht], E.make_snippet(title_of(page.html) or t[:200]),
                               notes="the address is a %s page" % ht.replace("official_", "").replace("_", " ")))
        elif host(page.final_url) in ("t.me", "telegram.me"):
            out.append(Finding("type", "telegram", E.make_snippet(title_of(page.html) or t[:200])))
        elif not any(APPLE.match(u) or GPLAY.match(u) for u, _ in links(page)):
            # absence is weak: store links are often added by scripts (pilot, stage 13: Epic has apps)
            out.append(Finding("type", "website", E.make_snippet(title_of(page.html) or t[:200]),
                               status="partially_verified", confidence="medium",
                               notes="the address is a website; no app-store link was seen in its HTML"))
    if page.kind in ("apple", "google") or home_type(page.final_url) in ("official_app_store", "official_google_play"):
        plat = "ios" if (page.kind == "apple" or APPLE.match(page.final_url)) else "android"
        out.append(Finding("platforms", [plat], E.make_snippet(title_of(page.html) or t[:200]),
                           notes="an app-store listing linked from the official site" if not home else
                           "the address is the app-store listing"))
        m = HAS_ADS.search(t)
        if m:
            out.append(Finding("ads", True, around(t, m.start(), m.end()), notes="the store marks it 'Contains ads'"))
    elif home and home_type(page.final_url) == "official_website" and host(page.final_url) not in ("t.me",):
        out.append(Finding("platforms", ["web"], E.make_snippet(title_of(page.html) or t[:200]),
                           notes="opens in the browser"))
    if page.kind not in ("apple", "google") and home_type(page.final_url) == "official_website":
        langs = sorted(site_langs(page))
        if langs:
            out.append(Finding("langs", langs, "page language: %s" % ", ".join(langs), status="partially_verified",
                               confidence="medium",
                               notes="interface languages from the page markup (lang / hreflang); the language of "
                                     "the stories themselves is not checked"))
        m = NO_ADS.search(t)
        if m:
            out.append(Finding("ads", False, around(t, m.start(), m.end()), notes="the developer's own statement"))
    m = OFFLINE.search(t)
    if m:
        out.append(Finding("offline", True, around(t, m.start(), m.end()), notes="the developer's own statement"))
    out += age_findings(page, names)
    return out


def classes_findings(page, card, home):
    out, t = [], page.text
    subj = []
    for s, rx in SUBJECTS.items():
        m = re.search(rx, t, re.I)
        if m:
            subj.append((s, m))
    if subj:
        s, m = subj[0]
        out.append(Finding("subject", sorted(x for x, _ in subj), around(t, m.start(), m.end()),
                           notes="subjects named on the page" + (": " + ", ".join(sorted(x for x, _ in subj))
                                                                if len(subj) > 1 else "")))
        for s, m in subj[1:]:
            out[-1].quote = [out[-1].quote] if isinstance(out[-1].quote, str) else out[-1].quote
            out[-1].quote.append(around(t, m.start(), m.end()))
    said = [(v, m) for v, rx in LESSON_LANG for m in [rx.search(t)] if m]
    if said:
        v, m = said[0]
        out.append(Finding("learning_lang", v, around(t, m.start(), m.end()),
                           notes="the language of the lessons as the school states it"))
    elif home:
        langs = site_langs(page)
        guess = {frozenset({"uk"}): "ukrainian", frozenset({"en"}): "english-lang"}.get(frozenset(langs))
        if guess:
            out.append(Finding("learning_lang", guess, "page language: %s" % ", ".join(sorted(langs)),
                               status="partially_verified", confidence="low",
                               notes="only the site's interface language is known; the language of the lessons "
                                     "is not stated"))
    out += age_findings(page, [card.get("name"), card.get("name_en")])
    return out


def creators_findings(page, card, home):
    out, t = [], page.text
    if page.kind in ("apple", "google"):
        out.append(Finding("platforms", ["ios" if page.kind == "apple" else "android"],
                           E.make_snippet(title_of(page.html) or t[:200]),
                           notes="an app-store listing linked from the official site"))
    m = API.search(t)
    if m:
        out.append(Finding("api", True, around(t, m.start(), m.end()), status="partially_verified",
                           confidence="medium", notes="an API is named on the official site"))
    return out


def findings_for(page, card, catalog, home, has_pricing_page):
    out = common_findings(page, card, catalog, home)
    out += {"creators": creators_findings, "tales": tales_findings, "classes": classes_findings}[catalog](
        page, card, home)
    if page.kind in ("pricing", "apple", "google") or not has_pricing_page or \
            home_type(page.final_url) != "official_website":
        out += pricing_findings(page, catalog)
    elif catalog == "classes":
        out += [f for f in pricing_findings(page, catalog) if f.field == "trial_lesson"]
    return [f for f in out if f.field in E.FIELDS[catalog] and f.field != "safety"]


# ---------------------------------------------------------------- findings -> sources, claims, conflicts
UNION = {"langs", "platforms", "subject"}
STRENGTH = {"verified": 2, "partially_verified": 1}


def quote(q):
    """A stored quote: plain text, short, no markup left over from broken pages."""
    return E.make_snippet(str(q).replace("<", " ").replace(">", " "))


def record_page(rec, page, stype, primary, at, quotes):
    """add_source for one page (snippets = the quotes of its findings) -> (source id, {quote: evidence ref})."""
    uniq = []
    for q in quotes:
        q = quote(q)
        if q and q not in uniq:
            uniq.append(q)
    uniq = uniq[:E.MAX_SNIPPETS]
    final = page.final_url if page.status and not E.url_problem(page.final_url) else None
    sid = E.add_source(rec, page.url, stype, page.status, final_url=final,
                       title=E.make_snippet(title_of(page.html), 120) if page.html else "",
                       language=page_lang(page) if page.html else "unknown", primary=primary,
                       snippets=uniq, page_text=page.html if page.html else None, at=at,
                       reason="research (%s)" % ENGINE)
    src = next(s for s in rec["sources"] if s["id"] == sid)
    refs = {x["text"]: "%s#%s" % (sid, x["id"]) for x in src["snippets"]}
    return sid, refs


def research_card(rec, card, catalog, fetcher, max_pages=6, at=None):
    """Read the official pages of one card into its record. Returns the research summary (also stored in
    rec['quality']['research'])."""
    at = at or E.now_ts()
    url = card.get("url") or ""
    meta_info = {"engine": ENGINE, "at": at, "pages": [], "blocked": [], "mismatches": [], "unconfirmed": [],
                 "claims": list(((rec.get("quality") or {}).get("research") or {}).get("claims", []))}
    home = fetcher.get(url, "home")
    pages = [(home, home_type(home.final_url if home.ok else url), True)]
    if home.ok:
        for u, kind, stype in pick_pages(home, max_pages - 1):
            if fetcher.out_of_time():
                meta_info["blocked"].append({"url": u, "why": "time budget of this run is used up"})
                break
            pages.append((fetcher.get(u, kind), stype, True))
    has_pricing = any(p.kind == "pricing" and p.ok for p, _, _ in pages)
    collected = []   # (finding, page)
    for page, stype, primary in pages:
        meta_info["pages"].append({"url": page.url, "kind": page.kind, "status": page.status,
                                   "read": page.ok, "why": page.blocked or page.reason})
        if page.blocked:
            meta_info["blocked"].append({"url": page.url, "why": page.blocked})
            if page.status == 0 or 200 <= page.status < 400 or E.url_problem(page.url):
                continue  # never asked (robots / budget) or not read (CAPTCHA, login, .ru redirect): not a source
        fs = findings_for(page, card, catalog, page is home, has_pricing) if page.ok else []
        quotes = []
        for f in fs:
            quotes += f.quote if isinstance(f.quote, list) else [f.quote]
        sid, refs = record_page(rec, page, stype, primary, at, quotes)
        for f in fs:
            qs = f.quote if isinstance(f.quote, list) else [f.quote]
            ev = [refs[quote(q)] for q in qs if quote(q) in refs]
            if ev:
                collected.append((f, sid, ev))
    apply_findings(rec, catalog, collected, meta_info, at)
    if rec["status"] in ("new", "researched", "research_incomplete", "research_conflict"):
        E.set_status(rec, E.derive_status(rec), reason="research (%s)" % ENGINE, at=at)
    elif rec["status"] in E.ENRICHMENT_STATUSES:
        # a text written from other facts is not trusted any more: back to the research status, text kept as stale
        enr = rec.get("enrichment") or {}
        derived = E.derive_status(rec)
        if derived != "researched" or enr.get("fact_base_sha256") != E.fact_hash(rec):
            enr["stale"] = True
            E.set_status(rec, derived, at=at, reason="research (%s): the facts changed after the text was written - "
                                                    "the text needs a new version" % ENGINE)
        elif E.broken_quotes(rec):
            # the page changed and the Fact Checker's quotes are gone from it (pilot, stage 13): check again
            enr["stale"] = True
            E.set_status(rec, derived, at=at, reason="research (%s): the quotes of the fact check are no longer on "
                                                    "the page - the text is checked again" % ENGINE)
    meta_info["mismatches"] = mismatches(rec, card, catalog)
    supported = {c["field"] for c in rec["claims"] if c["status"] in E.SUPPORTED}
    meta_info["unconfirmed"] = [f for f in E.REQUIRED[catalog] if f not in supported]
    if catalog in ("tales", "classes"):
        lic = [c for c in rec["claims"] if c["field"] == "license" and c["status"] in E.SUPPORTED]
        meta_info["reuse"] = {
            "texts_images_fragments": "licence: %s - check its terms before reusing anything" % lic[0]["value"]
            if lic else "no licence found on the official pages: descriptions, images and fragments are not copied "
                        "(a link is not permission); the catalog writes its own text",
        }
    rec.setdefault("quality", {})["research"] = meta_info
    return meta_info


def apply_findings(rec, catalog, collected, meta_info, at):
    by_field = {}
    for f, sid, ev in collected:
        by_field.setdefault(f.field, []).append((f, sid, ev))
    mine = set(meta_info["claims"])
    touched = set()
    reason = "research (%s)" % ENGINE
    for field, items in sorted(by_field.items()):
        if field in UNION:
            value = sorted({v for f, _, _ in items for v in f.value})
            status = min((f.status for f, _, _ in items), key=lambda s: STRENGTH.get(s, 0))
            conf = "high" if status == "verified" else "medium"
            notes = "; ".join(sorted({f.notes for f, _, _ in items if f.notes}))[:300]
            cid = E.set_claim(rec, field, value, status, sorted({s for _, s, _ in items}),
                              [r for _, _, ev in items for r in ev], conf, notes, at=at, reason=reason)
            touched.add(cid)
            continue
        values = {}
        for f, sid, ev in items:
            key = json.dumps(f.value, sort_keys=True, ensure_ascii=False)
            values.setdefault(key, []).append((f, sid, ev))
        open_c = [c for c in rec["conflicts"] if c["field"] == field and not c.get("resolved_at")]
        if len(values) == 1:
            group = next(iter(values.values()))
            best = max(group, key=lambda x: STRENGTH.get(x[0].status, 0))[0]
            status = best.status
            if status == "verified" and len({s for _, s, _ in group}) >= 2:
                best.confidence = "high"
            for c in open_c:  # the sources agree again: the old disagreement is closed, nothing was picked by hand
                E.resolve_conflict(rec, c["conflict_id"], "research re-run %s: every source now says %s" %
                                   (at[:10], json.dumps(best.value, ensure_ascii=False)), at=at)
            cid = E.set_claim(rec, field, best.value, status, sorted({s for _, s, _ in group}),
                              [r for _, _, ev in group for r in ev], best.confidence, best.notes[:300], at=at,
                              reason=reason)
            touched.add(cid)
            continue
        wanted = sorted(values)
        same = [c for c in open_c if sorted(json.dumps(v["value"], sort_keys=True, ensure_ascii=False)
                                            for v in c["values"]) == wanted]
        for c in open_c:
            if c not in same:
                E.resolve_conflict(rec, c["conflict_id"], "research re-run %s: replaced by a new comparison of the "
                                   "sources" % at[:10], at=at)
        if not same:
            E.open_conflict(rec, field, [(json.loads(k), sorted({s for _, s, _ in g})) for k, g in sorted(values.items())],
                            at=at, reason="%s: sources disagree" % reason)
        for k, g in sorted(values.items()):
            f = g[0][0]
            cid = E.set_claim(rec, field, f.value, "contradicted", sorted({s for _, s, _ in g}),
                              [r for _, _, ev in g for r in ev], "low",
                              ("sources disagree - kept for review, none picked. " + f.notes)[:300], at=at,
                              reason=reason)
            touched.add(cid)
    if catalog in ("tales", "classes") and "license" not in by_field and \
            not any(c["field"] == "license" for c in rec["claims"] if c["claim_id"] not in mine):
        cid = E.set_claim(rec, "license", None, "unknown", [], [], "low",
                          "no licence on the official pages read: texts, images and fragments may not be copied "
                          "(a link is not permission to copy)", at=at, reason=reason)
        touched.add(cid)
    # what this engine said before and did not find again: kept, marked outdated (never deleted)
    open_fields = {c["field"] for c in rec["conflicts"] if not c.get("resolved_at")}
    for c in rec["claims"]:
        stale = c["claim_id"] in mine and c["claim_id"] not in touched and \
            c["status"] in E.SUPPORTED | {"unknown", "contradicted"}
        orphan = c["status"] == "contradicted" and c["field"] not in open_fields and len(set(c["source_ids"])) < 2
        if (stale and not (c["status"] == "contradicted" and c["field"] in open_fields)) or orphan:
            E.set_claim(rec, c["field"], c["value"], "outdated", c["source_ids"], [], "low",
                        "not found again on %s" % at[:10], claim_id=c["claim_id"], at=at, reason=reason)
    meta_info["claims"] = sorted(mine | touched)


# ---------------------------------------------------------------- the card against its evidence (report only)
def _range(v):
    m = re.match(r"^(\d+)(?:-(\d+)|\+)$", str(v))
    return (int(m.group(1)), int(m.group(2)) if m.group(2) else 18) if m else None


WEAK_FIELDS = ("langs", "type")  # read from markup or from what is NOT on a page: a hint, never proof of an error


def mismatches(rec, card, catalog, include_weak=False):
    """[{field, card, evidence}] where the card says something its supported claims do not.

    For langs and type only a verified claim can show the card is wrong: the page markup names one language when a
    switcher offers three, and a store link missing from the HTML does not mean there is no app (pilot, stage 13).
    include_weak=True adds those as {"weak": True} so the Fact Checker can say "not confirmed" instead."""
    sup, verified = {}, set()
    for c in rec["claims"]:
        if c["status"] in E.SUPPORTED:
            sup.setdefault(c["field"], c["value"])
            if c["status"] == "verified" and c["value"] == sup[c["field"]]:
                verified.add(c["field"])
    out = []

    def add(field, cv, ev):
        if field in WEAK_FIELDS and field not in verified:
            if include_weak:
                out.append({"field": field, "card": cv, "evidence": ev, "weak": True})
            return
        out.append({"field": field, "card": cv, "evidence": ev})
    ptype = card.get("pricing_type") if catalog == "creators" else card.get("pricing")
    if "pricing.type" in sup and ptype and ptype != sup["pricing.type"]:
        add("pricing.type", ptype, sup["pricing.type"])
    if catalog == "tales":
        if "ages" in sup and card.get("ages"):
            ev, spans = _range(sup["ages"]), [_range(a) for a in card["ages"]]
            spans = [s for s in spans if s]
            if ev and spans and not any(a < ev[1] and ev[0] < b for a, b in spans):
                add("ages", card["ages"], sup["ages"])
        if "langs" in sup and card.get("langs"):
            missing = [l for l in card["langs"] if l != "multi" and l not in sup["langs"]]
            if missing:
                add("langs", card["langs"], sup["langs"])
        for f in ("ads", "type"):
            if f in sup and f in card and card[f] != sup[f]:
                add(f, card[f], sup[f])
        if sup.get("offline") is True and card.get("offline") is False:
            add("offline", False, True)
        if "platforms" in sup:
            extra = [p for p in sup["platforms"] if p in ("ios", "android") and p not in (card.get("platforms") or [])]
            if extra:
                add("platforms", card.get("platforms"), sup["platforms"])
    if catalog == "classes":
        if "subject" in sup and card.get("subject") and card["subject"] not in sup["subject"]:
            add("subject", card["subject"], sup["subject"])
        if "learning_lang" in sup and card.get("learning_lang") and card["learning_lang"] != sup["learning_lang"]:
            add("learning_lang", card["learning_lang"], sup["learning_lang"])
    return out


# ---------------------------------------------------------------- running over cards
def cards(catalog, root=REPO):
    c = E.CATALOGS[catalog]
    with open(os.path.join(root, c["data"]), encoding="utf-8") as f:
        return json.load(f)[c["key"]]


def run(catalog, ids, root=REPO, fetcher=None, cfg=None, today=None):
    """Research the given card ids of a catalog -> summary dict. Records are written (validated) to the store."""
    cfg = cfg or load_config(root)["research"]
    by_id = {x.get("id"): x for x in cards(catalog, root)}
    fetcher = fetcher or Fetcher(delay=cfg["delay_seconds"], timeout=cfg["timeout_seconds"],
                                 max_bytes=cfg["max_bytes"], deadline=time.monotonic() + cfg["time_budget_seconds"])
    summary = {"catalog": catalog, "engine": ENGINE, "items": [], "skipped": [], "statuses": {}}
    for iid in ids[:int(cfg["max_items_per_run"])]:
        card = by_id.get(iid)
        if not card:
            summary["skipped"].append({"id": iid, "why": "no such card"})
            continue
        if fetcher.out_of_time():
            summary["skipped"].append({"id": iid, "why": "time budget of this run is used up"})
            continue
        try:
            at = E.now_ts()
            if today and today < at[:10]:
                at = today + "T12:00:00Z"
            rec = E.get_record(catalog, iid, root) or E.new_record(catalog, iid, at=at)
            rec["publication"] = "published"  # observe mode: the existing pipeline publishes the card
            info = research_card(rec, card, catalog, fetcher, int(cfg["max_pages_per_item"]), at=at)
            E.save_record(rec, root, today=today)
        except Exception as e:  # noqa: BLE001 - one card must not stop the others (observe mode)
            summary["skipped"].append({"id": iid, "why": "research failed: %s" % str(e)[:200]})
            continue
        summary["statuses"][rec["status"]] = summary["statuses"].get(rec["status"], 0) + 1
        summary["items"].append({"id": iid, "name": card.get("name_en") or card.get("name"), "status": rec["status"],
                                 "mismatches": info["mismatches"], "unconfirmed": info["unconfirmed"],
                                 "blocked": len(info["blocked"]),
                                 "pages": sum(1 for p in info["pages"] if p["read"])})
        log("%s/%s: %s (%d pages read, %d blocked)%s" % (
            catalog, iid, rec["status"], summary["items"][-1]["pages"], len(info["blocked"]),
            "; card differs: " + ", ".join(m["field"] for m in info["mismatches"]) if info["mismatches"] else ""))
    summary["skipped"] += [{"id": i, "why": "over the per-run limit"} for i in ids[int(cfg["max_items_per_run"]):]]
    summary["requests"] = fetcher.requests
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="research cards into the Evidence Store")
    r.add_argument("--catalog", required=True, choices=sorted(E.CATALOGS))
    r.add_argument("--ids", default="", help="comma-separated card ids")
    r.add_argument("--missing", action="store_true", help="cards that have no record yet")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--today", default="")
    r.add_argument("--root", default=REPO)
    r.add_argument("--offline", action="store_true", help="no network (tests): every page counts as unreachable")
    a = ap.parse_args(argv)
    cfg = load_config(a.root)
    if not cfg["enabled"]:
        print("research: switched off in %s (\"enabled\": false)" % CONFIG)
        print("RESEARCH_SUMMARY " + json.dumps({"catalog": a.catalog, "disabled": True}))
        return 0
    ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    if a.missing:
        have = set()
        d = os.path.join(a.root, E.STORE, a.catalog)
        if os.path.isdir(d):
            have = {os.path.splitext(n)[0] for n in os.listdir(d)}
        ids += [x["id"] for x in cards(a.catalog, a.root) if x.get("id") not in have and x.get("id") not in ids]
    if a.limit > 0:
        ids = ids[:a.limit]
    rc = cfg["research"]
    offline = a.offline or os.environ.get("QUALITY_RESEARCH_OFFLINE") == "1"
    fetcher = Fetcher(opener=offline_opener if offline else live_opener, delay=0 if offline else rc["delay_seconds"],
                      timeout=rc["timeout_seconds"], max_bytes=rc["max_bytes"],
                      deadline=time.monotonic() + rc["time_budget_seconds"])
    summary = run(a.catalog, ids, a.root, fetcher, rc, a.today or None)
    print("RESEARCH_SUMMARY " + json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
