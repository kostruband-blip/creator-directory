#!/usr/bin/env python3
"""Evidence Store: what a catalog card says and where each statement comes from (stage 2 of docs/human-enrichment).

One JSON file per card: quality/evidence/<catalog>/<item_id>.json (catalogs: creators, tales, classes). The folder is
in the root .vercelignore: it is never published and never starts a deployment. The card files (tools.json,
tales.json, classes.json) are not touched; a record sits next to its card, like tool_details.json next to tools.json.

A record holds
  sources    pages the facts were read from: address, type, when read / re-checked, HTTP status, final address,
             language, primary or not, short extracted snippets (<= 300 characters each) and a checksum of the page
             text - never a copy of the page;
  claims     one statement each (field + value) with a status and the sources / snippets that support it;
  conflicts  sources that disagree on a field: both values are kept, none is picked;
  history    every change: old and new value, reason, model and prompt version when AI was involved.

Statuses are not taken on trust: the validator checks them against the evidence (a "verified" claim must point to a
snippet of an available source; a field with an open conflict cannot be "verified"; "researched" needs the
catalog's required claims verified). The model never sets a status directly - stage 3 code does, by these rules.

    python3 core/quality/evidence.py check [--today YYYY-MM-DD]      # validate the whole store (exit 1 on errors)
    python3 core/quality/evidence.py show <catalog> <item_id>         # print one record's claims
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
from urllib.parse import urlsplit

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STORE = os.path.join("quality", "evidence")
SCHEMA_VERSION = "1.0"
MAX_FILE_BYTES = 128 * 1024
MAX_SNIPPET = 300
MAX_SNIPPETS = 20
STALE_DAYS = 180          # a verified claim whose sources were all checked longer ago -> warning "re-check"
CLOCK_SKEW = datetime.timedelta(days=1)

# catalog -> its card file (published records must point to a card that exists)
CATALOGS = {
    "creators": {"data": "tools.json", "key": "tools"},
    "tales": {"data": os.path.join("kids-directory", "tales.json"), "key": "tales"},
    "classes": {"data": os.path.join("kids-directory", "classes.json"), "key": "classes"},
}
# the statements a card of each catalog may make (spec 4.2 / 4.3 / 5.3); anything else is a typo
FIELDS = {
    "creators": {"name", "url", "purpose", "features", "audience", "platforms", "pricing.type", "pricing.free_plan",
                 "pricing.trial", "pricing.paid_from", "pricing.notes", "limits", "integrations", "signup_required",
                 "api", "telegram_bot", "publisher"},
    "tales": {"name", "url", "type", "ages", "age_rating", "langs", "platforms", "pricing.type", "pricing.free_plan",
              "pricing.trial", "pricing.paid_from", "pricing.free_features", "pricing.paid_features", "ads", "offline",
              "content", "publisher", "author", "license", "songs", "safety", "skills", "requirements"},
    "classes": {"name", "url", "purpose", "subject", "format", "ages", "age_rating", "learning_lang", "group_format",
                "trial_lesson", "price", "equipment", "program", "publisher", "license"},
}
# "researched" = these claims are verified (or partially verified); otherwise the record is research_incomplete
REQUIRED = {
    "creators": ["name", "url", "purpose", "pricing.type"],
    "tales": ["name", "url", "type", "ages", "langs", "pricing.type"],
    "classes": ["name", "url", "subject", "learning_lang"],
}
RECORD_STATUSES = ["new", "researched", "research_incomplete", "research_conflict", "enriched", "enrichment_failed",
                   "enrichment_review"]
PASSED_RESEARCH = {"researched", "enriched", "enrichment_failed", "enrichment_review"}
PUBLICATION = ["published", "quarantine", "draft"]
CLAIM_STATUSES = ["verified", "partially_verified", "unverified", "contradicted", "outdated", "unknown"]
SUPPORTED = {"verified", "partially_verified"}
CONFIDENCE = ["high", "medium", "low"]
SOURCE_TYPES = ["official_website", "official_documentation", "official_pricing", "official_faq",
                "official_app_store", "official_google_play", "official_youtube_channel", "official_publisher",
                "independent_review", "other"]
HISTORY_EVENTS = ["created", "source_added", "source_updated", "claim_added", "claim_changed", "conflict_opened",
                  "conflict_resolved", "status_changed", "enrichment_saved", "fact_check_saved", "seo_review_saved",
                  "quality_decision", "monitoring_check"]
ENRICHMENT_STATUSES = {"enriched", "enrichment_failed", "enrichment_review"}
# stage 5 (fact checker, spec 6.2 / 6.4 / 6.7): reviews.fact_check
CHECK_STATUSES = ["VERIFIED", "PARTIALLY_VERIFIED", "UNVERIFIED", "CONTRADICTED", "OUTDATED", "NOT_APPLICABLE",
                  "NEEDS_HUMAN_REVIEW"]
CHECK_SUPPORTED = {"VERIFIED", "PARTIALLY_VERIFIED"}
FACT_CHECK_RESULTS = ["fact_check_passed", "fact_check_warning", "fact_check_failed", "fact_check_human_review"]
CLAIM_TYPES = ["product_fact", "feature_claim", "pricing_claim", "availability_claim", "audience_claim",
               "platform_claim", "educational_claim", "age_claim", "safety_claim", "editorial_interpretation",
               "comparison_claim", "legal_claim"]
# stage 6 (SEO & editorial reviewer, spec 7.8 / 7.10): reviews.seo
SEO_CRITERIA = ["information_value", "originality", "content_depth", "search_intent_match", "editorial_quality",
                "template_similarity", "factual_support", "technical_seo", "language_quality"]
SEO_RESULTS = ["seo_passed", "seo_warning", "seo_failed", "seo_human_review"]
SEO_SEVERITIES = {"critical", "human", "warning"}
# stage 7 (quality controller, spec 8.5 / 8.8): quality.controller
# stage 9 (quality monitoring, spec 10.6): quality.monitoring - never takes a page down by itself
MONITOR_ACTIONS = ["NO_ACTION", "RECHECK_REQUIRED", "UPDATE_REQUIRED", "HUMAN_REVIEW_REQUIRED", "UNPUBLISH_RECOMMENDED"]
QC_DECISIONS = ["APPROVE", "APPROVE_WITH_WARNINGS", "REVISE", "REJECT", "HUMAN_REVIEW_REQUIRED", "INSUFFICIENT_DATA"]
QC_ROUTES = {"reject": "REJECT", "human": "HUMAN_REVIEW_REQUIRED", "insufficient": "INSUFFICIENT_DATA",
             "revise": "REVISE"}
RECORD_KEYS = {"schema_version", "item_id", "catalog", "status", "publication", "created_at", "checked_at", "sources",
               "claims", "conflicts", "enrichment", "reviews", "quality", "history"}
SOURCE_KEYS = {"id", "url", "title", "type", "retrieved_at", "last_checked_at", "http_status", "final_url",
               "available", "language", "primary", "published_at", "snippets", "content_sha256"}
CLAIM_KEYS = {"claim_id", "field", "value", "status", "source_ids", "evidence", "checked_at", "confidence", "notes"}
CONFLICT_KEYS = {"conflict_id", "field", "values", "detected_at", "resolved_at", "resolution"}
HISTORY_KEYS = {"at", "event", "target", "old", "new", "reason", "model", "prompt_version"}

ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LANG = re.compile(r"^([a-z]{2,3}(-[A-Z]{2})?|multi|unknown)$")
SHA = re.compile(r"^[0-9a-f]{64}$")
BLOCKED_TLDS = (".ru", ".by", ".su", ".xn--p1ai")
HTML_TAG = re.compile(r"<\s*(script|style|html|body|head|iframe)\b", re.I)
# values that must never land in a public repository
SECRETS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{35}"), "Google API key"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"), "GitHub token"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "GitHub token"),
    (re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_\-]{30,}"), "Telegram bot token"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"), "API secret key"),
    (re.compile(r"\by0_[A-Za-z0-9_\-]{30,}"), "Yandex OAuth token"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{20,}"), "bearer token"),
    (re.compile(r"[?&](api_?key|access_token|token|secret|password|sig|signature)=[^&\s]{8,}", re.I),
     "secret in a link"),
]


class EvidenceError(ValueError):
    """A record that does not pass the validator is never written."""


# ---------------------------------------------------------------- small helpers
def now_ts(when=None):
    when = when or datetime.datetime.now(datetime.timezone.utc)
    return when.astimezone(datetime.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s):
    return datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)


def safe_ts(s):
    """parse_ts or None (wrong format, impossible date)."""
    try:
        return parse_ts(s) if isinstance(s, str) and TS.match(s) else None
    except ValueError:
        return None


# The stdlib html module is not imported: scripts run from core/ would get core/html.py instead (see core/review.py).
ENTITIES = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'", "nbsp": " ", "mdash": "—", "ndash": "–",
            "laquo": "«", "raquo": "»", "hellip": "…", "rsquo": "’", "lsquo": "‘", "ldquo": "“", "rdquo": "”",
            "bdquo": "„", "copy": "©", "reg": "®", "trade": "™", "euro": "€", "pound": "£", "times": "×"}


def unescape(s):
    def one(m):
        name = m.group(1)
        try:
            if name[:2].lower() == "#x":
                return chr(int(name[2:], 16))
            if name[:1] == "#":
                return chr(int(name[1:]))
        except (ValueError, OverflowError):
            return m.group(0)
        return ENTITIES.get(name, m.group(0))
    return re.sub(r"&(#[xX][0-9a-fA-F]{1,6}|#\d{1,7}|[A-Za-z]{2,8});", one, s)


def plain_text(raw):
    """HTML or text -> one line of readable text (tags, scripts and styles removed, entities decoded)."""
    s = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1\s*>", " ", str(raw or ""))
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", unescape(s)).strip()


def text_hash(raw):
    """Checksum of the page text (not of the HTML: ads, tokens and timestamps in the markup do not count)."""
    return hashlib.sha256(plain_text(raw).lower().encode("utf-8")).hexdigest()


def norm_quote(s):
    """Lowercase words only: quotes are compared letter by letter, punctuation and spacing aside."""
    return " ".join(re.sub(r"[^\w$€£%]+", " ", str(s).lower()).split())


def quote_in(quote, texts):
    """True when the quote (parts may be joined by '...') is copied word for word from ONE of the texts.
    A checker's own wording is never accepted as evidence (spec 6.3)."""
    parts = [norm_quote(p) for p in re.split(r"\.\.\.|…", str(quote or ""))]
    parts = [p for p in parts if p]
    if not parts or sum(len(p) for p in parts) < 6:
        return False
    for t in texts:
        nt = " %s " % norm_quote(t)
        if all((" %s " % p) in nt for p in parts):
            return True
    return False


def make_snippet(text, limit=MAX_SNIPPET):
    """A short quote: plain text, at most `limit` characters, cut at a word boundary."""
    s = plain_text(text)
    if len(s) <= limit:
        return s
    cut = s[:limit - 1].rsplit(" ", 1)[0] or s[:limit - 1]
    return cut.rstrip(" ,.;:") + "…"


def url_problem(url):
    """'' for a usable source address, else why not."""
    if not isinstance(url, str) or not url:
        return "empty"
    if len(url) > 2048 or re.search(r"\s", url):
        return "too long or contains spaces"
    try:
        u = urlsplit(url)
    except ValueError:
        return "cannot be parsed"
    if u.scheme not in ("https", "http"):
        return "must start with https:// or http://"
    host = (u.hostname or "").lower()
    if not host or "." not in host:
        return "no host"
    if u.username or u.password:
        return "contains a login or password"
    if host.endswith(BLOCKED_TLDS):
        return ".ru / .by / .su sites are never used"
    return ""


def secret_in(obj):
    """The kind of secret found anywhere in the record, else ''."""
    stack = [obj]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            stack.extend(x.keys())
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
        elif isinstance(x, str):
            for rx, what in SECRETS:
                if rx.search(x):
                    return what
    return ""


def version_problem(v):
    """Same major version and a minor version this code knows -> ''."""
    if not isinstance(v, str) or not re.match(r"^\d+\.\d+$", v):
        return "schema_version must look like 1.0"
    major, minor = (int(x) for x in v.split("."))
    cur_major, cur_minor = (int(x) for x in SCHEMA_VERSION.split("."))
    if major != cur_major:
        return "schema_version %s is not supported (this code reads %s.x)" % (v, cur_major)
    if minor > cur_minor:
        return "schema_version %s is newer than this code (%s): update the code first" % (v, SCHEMA_VERSION)
    return ""


def H(x):
    """A value usable as a set / dict key (lists and objects from a damaged record would raise TypeError)."""
    return x if isinstance(x, (str, int, float, bool, type(None))) else json.dumps(x, sort_keys=True, default=str)


def _ts_problem(value, what, now, errors, where, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or not TS.match(value):
        errors.append("%s: %s must be a UTC time like 2026-12-15T10:00:00Z" % (where, what))
        return None
    try:
        t = parse_ts(value)
    except ValueError:
        errors.append("%s: %s is not a real date" % (where, what))
        return None
    if t > now + CLOCK_SKEW:
        errors.append("%s: %s is in the future" % (where, what))
    return t


# ---------------------------------------------------------------- the validator
def validate_record(rec, today=None, path=None, items=None):
    """-> (errors, warnings). `path` checks the file name and folder; `items` (set of card ids) checks that a
    published record has a card."""
    errors, warnings = [], []
    now = (datetime.datetime.combine(datetime.date.fromisoformat(today), datetime.time(12), datetime.timezone.utc)
           if today else datetime.datetime.now(datetime.timezone.utc))
    if not isinstance(rec, dict):
        return ["the record is not a JSON object"], []
    rid = rec.get("item_id") if isinstance(rec.get("item_id"), str) else "?"
    w = "%s/%s" % (rec.get("catalog", "?"), rid)
    vp = version_problem(rec.get("schema_version"))
    if vp:
        return ["%s: %s" % (w, vp)], []
    extra = set(rec) - RECORD_KEYS
    if extra:
        errors.append("%s: unknown keys %s" % (w, sorted(extra)))
    for k in sorted(RECORD_KEYS - set(rec)):
        errors.append("%s: missing '%s'" % (w, k))
    cat = H(rec.get("catalog"))
    if cat not in CATALOGS:
        errors.append("%s: catalog must be one of %s" % (w, sorted(CATALOGS)))
        cat = None
    if not isinstance(rec.get("item_id"), str) or not ID.match(rec["item_id"]):
        errors.append("%s: item_id must be lowercase-with-dashes" % w)
    if path:
        name = os.path.splitext(os.path.basename(path))[0]
        folder = os.path.basename(os.path.dirname(path))
        if name != rec.get("item_id") or folder != rec.get("catalog"):
            errors.append("%s: must be stored as %s/%s.json, not %s/%s.json" % (w, cat, rid, folder, name))
    if rec.get("status") not in RECORD_STATUSES:
        errors.append("%s: status must be one of %s" % (w, RECORD_STATUSES))
    if rec.get("publication") not in PUBLICATION:
        errors.append("%s: publication must be one of %s" % (w, PUBLICATION))
    created = _ts_problem(rec.get("created_at"), "created_at", now, errors, w)
    checked = _ts_problem(rec.get("checked_at"), "checked_at", now, errors, w)
    if created and checked and checked < created:
        errors.append("%s: checked_at is earlier than created_at" % w)
    for k in ("enrichment", "reviews", "quality"):
        if k in rec and not isinstance(rec[k], dict):
            errors.append("%s: %s must be an object" % (w, k))
    if items is not None and rec.get("publication") == "published" and H(rec.get("item_id")) not in items:
        errors.append("%s: marked published, but the catalog has no card with this id" % w)
    what = secret_in(rec)
    if what:
        errors.append("%s: contains a %s - secrets never go into the repository" % (w, what))
    size = len(json.dumps(rec, ensure_ascii=False).encode("utf-8"))
    if size > MAX_FILE_BYTES:
        errors.append("%s: %d bytes - keep snippets, not pages (limit %d)" % (w, size, MAX_FILE_BYTES))

    # sources
    sources, snippets = {}, {}
    for i, s in enumerate(rec.get("sources") if isinstance(rec.get("sources"), list) else []):
        sw = "%s source #%d" % (w, i + 1)
        if not isinstance(s, dict):
            errors.append("%s: not an object" % sw)
            continue
        sid = s.get("id")
        if not isinstance(sid, str) or not ID.match(sid):
            errors.append("%s: id must be lowercase-with-dashes" % sw)
        elif sid in sources:
            errors.append("%s: duplicate source id %s" % (sw, sid))
        else:
            sources[sid] = s
            sw = "%s source %s" % (w, sid)
        extra = set(s) - SOURCE_KEYS
        if extra:
            errors.append("%s: unknown keys %s" % (sw, sorted(extra)))
        for k in sorted(SOURCE_KEYS - set(s) - {"published_at", "content_sha256", "title"}):
            errors.append("%s: missing '%s'" % (sw, k))
        p = url_problem(s.get("url"))
        if p:
            errors.append("%s: url %s" % (sw, p))
        if s.get("final_url") is not None and url_problem(s.get("final_url")):
            errors.append("%s: final_url %s" % (sw, url_problem(s.get("final_url"))))
        if s.get("type") not in SOURCE_TYPES:
            errors.append("%s: type must be one of %s" % (sw, SOURCE_TYPES))
        got = _ts_problem(s.get("retrieved_at"), "retrieved_at", now, errors, sw)
        last = _ts_problem(s.get("last_checked_at"), "last_checked_at", now, errors, sw)
        if got and last and last < got:
            errors.append("%s: last_checked_at is earlier than retrieved_at" % sw)
        st = s.get("http_status")
        if not isinstance(st, int) or isinstance(st, bool) or not (st == 0 or 100 <= st <= 599):
            errors.append("%s: http_status must be 100-599 (0 = no answer)" % sw)
        if not isinstance(s.get("available"), bool):
            errors.append("%s: available must be true/false" % sw)
        elif s["available"] and isinstance(st, int) and not 200 <= st < 400:
            errors.append("%s: available with HTTP %s" % (sw, st))
        if not isinstance(s.get("language"), str) or not LANG.match(s["language"]):
            errors.append("%s: language must be like en, uk, pt-BR, multi or unknown" % sw)
        if not isinstance(s.get("primary"), bool):
            errors.append("%s: primary must be true/false" % sw)
        elif s["primary"] and s.get("type") == "independent_review":
            errors.append("%s: an independent review is never a primary source" % sw)
        pub = s.get("published_at")
        if pub is not None and not (isinstance(pub, str) and (DAY.match(pub) or TS.match(pub))):
            errors.append("%s: published_at must be YYYY-MM-DD or null" % sw)
        if s.get("content_sha256") is not None and not (isinstance(s["content_sha256"], str) and
                                                         SHA.match(s["content_sha256"])):
            errors.append("%s: content_sha256 must be 64 hex characters or null" % sw)
        if "title" in s and not isinstance(s["title"], str):
            errors.append("%s: title must be text" % sw)
        sn = s.get("snippets")
        if not isinstance(sn, list):
            errors.append("%s: snippets must be a list" % sw)
            sn = []
        if len(sn) > MAX_SNIPPETS:
            errors.append("%s: %d snippets (limit %d)" % (sw, len(sn), MAX_SNIPPETS))
        seen = set()
        for x in sn:
            if not isinstance(x, dict) or not isinstance(x.get("id"), str) or not isinstance(x.get("text"), str):
                errors.append("%s: a snippet must be {\"id\": ..., \"text\": ...}" % sw)
                continue
            if x["id"] in seen:
                errors.append("%s: duplicate snippet id %s" % (sw, x["id"]))
            seen.add(x["id"])
            if not x["text"].strip():
                errors.append("%s: snippet %s is empty" % (sw, x["id"]))
            if len(x["text"]) > MAX_SNIPPET:
                errors.append("%s: snippet %s is %d characters (limit %d)" % (sw, x["id"], len(x["text"]), MAX_SNIPPET))
            if HTML_TAG.search(x["text"]):
                errors.append("%s: snippet %s contains HTML - keep plain text" % (sw, x["id"]))
            if isinstance(sid, str):
                snippets["%s#%s" % (sid, x["id"])] = x
    if not isinstance(rec.get("sources"), list):
        errors.append("%s: sources must be a list" % w)

    # conflicts
    open_fields, conflict_ids = set(), set()
    for i, c in enumerate(rec.get("conflicts") if isinstance(rec.get("conflicts"), list) else []):
        cw = "%s conflict #%d" % (w, i + 1)
        if not isinstance(c, dict):
            errors.append("%s: not an object" % cw)
            continue
        extra = set(c) - CONFLICT_KEYS
        if extra:
            errors.append("%s: unknown keys %s" % (cw, sorted(extra)))
        if not isinstance(c.get("conflict_id"), str) or not ID.match(c["conflict_id"]):
            errors.append("%s: conflict_id must be lowercase-with-dashes" % cw)
        elif c["conflict_id"] in conflict_ids:
            errors.append("%s: duplicate conflict id %s" % (cw, c["conflict_id"]))
        else:
            conflict_ids.add(c["conflict_id"])
        if cat and H(c.get("field")) not in FIELDS[cat]:
            errors.append("%s: unknown field %r for %s" % (cw, c.get("field"), cat))
        vals = c.get("values") if isinstance(c.get("values"), list) else []
        distinct = {json.dumps(v.get("value"), sort_keys=True) for v in vals if isinstance(v, dict)}
        if len(distinct) < 2:
            errors.append("%s: needs at least two different values" % cw)
        for v in vals:
            ids = v.get("source_ids") if isinstance(v, dict) else None
            if not isinstance(ids, list) or not ids:
                errors.append("%s: every value needs its source_ids" % cw)
            else:
                for x in ids:
                    if H(x) not in sources:
                        errors.append("%s: source %s does not exist" % (cw, x))
        _ts_problem(c.get("detected_at"), "detected_at", now, errors, cw)
        resolved = _ts_problem(c.get("resolved_at"), "resolved_at", now, errors, cw, optional=True)
        if resolved and not (isinstance(c.get("resolution"), str) and c["resolution"].strip()):
            errors.append("%s: a resolved conflict needs a resolution (who decided what)" % cw)
        if not resolved:
            open_fields.add(H(c.get("field")))
    if not isinstance(rec.get("conflicts"), list):
        errors.append("%s: conflicts must be a list" % w)

    # claims
    claim_ids, pairs, supported = set(), set(), set()
    for i, c in enumerate(rec.get("claims") if isinstance(rec.get("claims"), list) else []):
        cw = "%s claim #%d" % (w, i + 1)
        if not isinstance(c, dict):
            errors.append("%s: not an object" % cw)
            continue
        cid = c.get("claim_id")
        if not isinstance(cid, str) or not ID.match(cid):
            errors.append("%s: claim_id must be lowercase-with-dashes" % cw)
        elif cid in claim_ids:
            errors.append("%s: duplicate claim id %s" % (cw, cid))
        else:
            claim_ids.add(cid)
            cw = "%s claim %s" % (w, cid)
        extra = set(c) - CLAIM_KEYS
        if extra:
            errors.append("%s: unknown keys %s" % (cw, sorted(extra)))
        for k in sorted({"field", "value", "status", "source_ids", "checked_at", "confidence"} - set(c)):
            errors.append("%s: missing '%s'" % (cw, k))
        field, status = H(c.get("field")), H(c.get("status"))
        if cat and field not in FIELDS[cat]:
            errors.append("%s: unknown field %r for %s" % (cw, field, cat))
        if status not in CLAIM_STATUSES:
            errors.append("%s: status must be one of %s" % (cw, CLAIM_STATUSES))
        if c.get("confidence") not in CONFIDENCE:
            errors.append("%s: confidence must be high / medium / low" % cw)
        if status in SUPPORTED and c.get("value") in (None, "", []):
            errors.append("%s: a %s claim needs a value" % (cw, status))
        key = (field, json.dumps(c.get("value"), sort_keys=True, ensure_ascii=False))
        if key in pairs:
            errors.append("%s: the same statement is recorded twice" % cw)
        pairs.add(key)
        _ts_problem(c.get("checked_at"), "checked_at", now, errors, cw)
        ids = c.get("source_ids")
        if not isinstance(ids, list):
            errors.append("%s: source_ids must be a list" % cw)
            ids = []
        ids = [H(x) for x in ids]
        missing = [x for x in ids if x not in sources]
        for x in missing:
            errors.append("%s: source %s does not exist" % (cw, x))
        ev = c.get("evidence", [])
        if not isinstance(ev, list):
            errors.append("%s: evidence must be a list of source#snippet" % cw)
            ev = []
        ev = [H(r) for r in ev]
        for ref in ev:
            if ref not in snippets:
                errors.append("%s: evidence %s does not exist" % (cw, ref))
            elif ref.split("#")[0] not in ids:
                errors.append("%s: evidence %s is from a source not in source_ids" % (cw, ref))
        if status in SUPPORTED:
            if not ids:
                errors.append("%s: a %s claim needs at least one source" % (cw, status))
            refs = [r for r in ev if r in snippets and str(r).split("#")[0] in sources]
            if not refs:
                errors.append("%s: a %s claim must quote a snippet of its source (evidence)" % (cw, status))
            live = [sources[r.split("#")[0]] for r in refs if sources[r.split("#")[0]].get("available") is True]
            if refs and not live:
                errors.append("%s: every quoted source is unavailable - the claim is outdated, not %s" % (cw, status))
            if status == "verified" and live and not any(s.get("primary") is True for s in live) and \
                    len({id(s) for s in live}) < 2:
                errors.append("%s: verified needs a primary source or two independent ones" % cw)
            if field in open_fields:
                errors.append("%s: the sources disagree on %s (open conflict) - status must be contradicted"
                              % (cw, field))
            if live and not missing:
                checks = [t for t in (safe_ts(s.get("last_checked_at")) for s in live) if t]
                if checks and max(checks) < now - datetime.timedelta(days=STALE_DAYS):
                    warnings.append("%s: its sources were last checked more than %d days ago - re-check (outdated?)"
                                    % (cw, STALE_DAYS))
            supported.add(field)
        if status == "contradicted" and field not in open_fields and len(set(ids)) < 2:
            errors.append("%s: contradicted needs an open conflict on %s or two sources" % (cw, field))
    if not isinstance(rec.get("claims"), list):
        errors.append("%s: claims must be a list" % w)

    # the record status must follow from the claims
    st = H(rec.get("status"))
    if st == "research_conflict" and not open_fields:
        errors.append("%s: research_conflict without an open conflict" % w)
    if st in PASSED_RESEARCH and cat:
        if open_fields:
            errors.append("%s: status %s with an open conflict on %s" % (w, st, ", ".join(sorted(map(str, open_fields)))))
        lack = [f for f in REQUIRED[cat] if f not in supported]
        if lack:
            errors.append("%s: status %s, but these claims are not verified: %s (-> research_incomplete)"
                          % (w, st, ", ".join(lack)))

    # enrichment (stage 4): the text block must belong to the record's status and cite claims that exist
    enr = rec.get("enrichment") if isinstance(rec.get("enrichment"), dict) else {}
    if st in ENRICHMENT_STATUSES:
        if not enr:
            errors.append("%s: status %s without an enrichment block" % (w, st))
        elif enr.get("status") != st:
            errors.append("%s: enrichment.status %r does not match the record status %s" % (w, enr.get("status"), st))
    if enr:
        if not isinstance(enr.get("version"), int) or isinstance(enr.get("version"), bool) or enr["version"] < 1:
            errors.append("%s: enrichment.version must be 1, 2, ..." % w)
        refs = enr.get("source_claims")
        if not isinstance(refs, list):
            errors.append("%s: enrichment.source_claims must be a list" % w)
            refs = []
        by_id = {c.get("claim_id"): c for c in rec.get("claims", []) if isinstance(c, dict)} \
            if isinstance(rec.get("claims"), list) else {}
        for r in refs:
            c = by_id.get(H(r))
            if c is None:
                errors.append("%s: enrichment cites %s, which does not exist" % (w, r))
            elif st == "enriched" and c.get("status") not in SUPPORTED:
                errors.append("%s: enriched text cites %s, which is %s now - re-check, not enriched"
                              % (w, r, c.get("status")))
        if st == "enriched" and not refs:
            errors.append("%s: an enriched text must cite its claims (source_claims)" % w)

    # fact check (stage 5): a verdict about a text that exists, and no "verified" without a copied quote
    fc = (rec.get("reviews") or {}).get("fact_check") if isinstance(rec.get("reviews"), dict) else None
    if fc is not None:
        _fact_check_problems(fc, rec, enr, snippets, w, now, errors, warnings)
    seo = (rec.get("reviews") or {}).get("seo") if isinstance(rec.get("reviews"), dict) else None
    if seo is not None:
        _seo_problems(seo, rec, enr, w, now, errors, warnings)

    qc = (rec.get("quality") or {}).get("controller") if isinstance(rec.get("quality"), dict) else None
    if qc is not None:
        _controller_problems(qc, rec, w, now, errors)
    mon = (rec.get("quality") or {}).get("monitoring") if isinstance(rec.get("quality"), dict) else None
    if mon is not None:
        _monitoring_problems(mon, w, now, errors)

    # history
    for i, h in enumerate(rec.get("history") if isinstance(rec.get("history"), list) else []):
        hw = "%s history #%d" % (w, i + 1)
        if not isinstance(h, dict):
            errors.append("%s: not an object" % hw)
            continue
        extra = set(h) - HISTORY_KEYS
        if extra:
            errors.append("%s: unknown keys %s" % (hw, sorted(extra)))
        if h.get("event") not in HISTORY_EVENTS:
            errors.append("%s: event must be one of %s" % (hw, HISTORY_EVENTS))
        _ts_problem(h.get("at"), "at", now, errors, hw)
    if not isinstance(rec.get("history"), list):
        errors.append("%s: history must be a list" % w)
    elif not rec["history"]:
        errors.append("%s: history is empty (at least the 'created' entry)" % w)
    return errors, warnings


def _fact_check_problems(fc, rec, enr, snippets, w, now, errors, warnings):
    fw = "%s fact_check" % w
    if not isinstance(fc, dict):
        errors.append("%s: must be an object" % fw)
        return
    if fc.get("status") not in FACT_CHECK_RESULTS:
        errors.append("%s: status must be one of %s" % (fw, FACT_CHECK_RESULTS))
    for k in ("version", "enrichment_version"):
        v = fc.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or v < 1:
            errors.append("%s: %s must be 1, 2, ..." % (fw, k))
    _ts_problem(fc.get("checked_at"), "checked_at", now, errors, fw)
    ev = enr.get("version") if enr else None
    if not enr:
        errors.append("%s: a fact check without a text (enrichment)" % fw)
    elif isinstance(fc.get("enrichment_version"), int) and isinstance(ev, int) and fc["enrichment_version"] > ev:
        errors.append("%s: checks text version %s, but the text is only at version %s" % (fw, fc["enrichment_version"], ev))
    elif fc.get("enrichment_version") != ev or fc.get("fact_base_sha256") != fact_hash(rec) or enr.get("stale"):
        warnings.append("%s: made for an older text or older facts - check again" % fw)
    # an outdated check may quote a page that has changed since: it is checked again, the record stays valid
    stale = bool(enr) and (fc.get("enrichment_version") != ev or fc.get("fact_base_sha256") != fact_hash(rec)
                           or bool(enr.get("stale")))
    quote_problems = warnings if stale else errors
    crit = fc.get("critical_errors")
    if not isinstance(crit, list):
        errors.append("%s: critical_errors must be a list" % fw)
        crit = []
    if fc.get("status") == "fact_check_passed" and crit:
        errors.append("%s: passed with critical errors" % fw)
    if fc.get("status") == "fact_check_failed" and not crit:
        errors.append("%s: failed without a critical error named" % fw)
    for group in ("statements", "card_fields", "card_description"):
        lst = fc.get(group, [])
        if not isinstance(lst, list):
            errors.append("%s: %s must be a list" % (fw, group))
            continue
        for st in lst:
            sw = "%s %s %s" % (fw, group, H(st.get("id")) if isinstance(st, dict) else "?")
            if not isinstance(st, dict):
                errors.append("%s: not an object" % sw)
                continue
            if st.get("status") not in CHECK_STATUSES:
                errors.append("%s: status must be one of %s" % (sw, CHECK_STATUSES))
            if group != "card_fields" and st.get("type") not in CLAIM_TYPES:
                errors.append("%s: type must be one of %s" % (sw, CLAIM_TYPES))
            if st.get("status") in CHECK_SUPPORTED and group != "card_fields":
                refs = [H(r) for r in st.get("source_refs") or [] if isinstance(r, str)]
                texts = [str(snippets[r].get("text", "")) for r in refs if r in snippets and isinstance(snippets[r], dict)]
                if not texts:
                    quote_problems.append("%s: %s without an existing source quote" % (sw, st["status"]))
                elif not quote_in(st.get("evidence_quote"), texts):
                    quote_problems.append("%s: %s, but its evidence_quote is not copied from the cited source"
                                          % (sw, st["status"]))


def _seo_problems(seo, rec, enr, w, now, errors, warnings):
    sw = "%s seo" % w
    if not isinstance(seo, dict):
        errors.append("%s: must be an object" % sw)
        return
    if seo.get("status") not in SEO_RESULTS:
        errors.append("%s: status must be one of %s" % (sw, SEO_RESULTS))
    for k in ("version", "enrichment_version"):
        v = seo.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or v < 1:
            errors.append("%s: %s must be 1, 2, ..." % (sw, k))
    _ts_problem(seo.get("reviewed_at"), "reviewed_at", now, errors, sw)
    ev = enr.get("version") if enr else None
    if not enr:
        errors.append("%s: a review without a text (enrichment)" % sw)
    elif isinstance(seo.get("enrichment_version"), int) and isinstance(ev, int) and seo["enrichment_version"] > ev:
        errors.append("%s: reviews text version %s, but the text is only at version %s"
                      % (sw, seo["enrichment_version"], ev))
    elif seo.get("enrichment_version") != ev or seo.get("fact_base_sha256") != fact_hash(rec) or enr.get("stale"):
        warnings.append("%s: made for an older text or older facts - review again" % sw)
    scores = seo.get("scores")
    if not isinstance(scores, dict) or set(scores) != set(SEO_CRITERIA):
        errors.append("%s: scores must have exactly the criteria %s" % (sw, SEO_CRITERIA))
        scores = scores if isinstance(scores, dict) else {}
    for c, v in scores.items():
        if not isinstance(v, dict):
            errors.append("%s %s: not an object" % (sw, H(c)))
            continue
        sc = v.get("score")
        if sc is not None and (not isinstance(sc, (int, float)) or isinstance(sc, bool) or not 0 <= sc <= 10):
            errors.append("%s %s: score must be 0-10 or null (not checked)" % (sw, H(c)))
        if not isinstance(v.get("explanation"), str) or not v["explanation"].strip():
            errors.append("%s %s: a score needs an explanation (spec 7.8)" % (sw, H(c)))
        for i in v.get("issues") if isinstance(v.get("issues"), list) else [None]:
            if not isinstance(i, dict) or i.get("severity") not in SEO_SEVERITIES:
                errors.append("%s %s: issues must be objects with severity %s" % (sw, H(c), sorted(SEO_SEVERITIES)))
                break
    crit = seo.get("critical_errors")
    if not isinstance(crit, list):
        errors.append("%s: critical_errors must be a list" % sw)
        crit = []
    if seo.get("status") in ("seo_passed", "seo_warning", "seo_human_review") and crit:
        errors.append("%s: %s with critical errors (a critical issue fails, whatever the average)"
                      % (sw, seo.get("status")))
    if seo.get("status") == "seo_failed" and not crit:
        errors.append("%s: failed without a critical error named" % sw)


def _monitoring_problems(mon, w, now, errors):
    """The monitoring result: a known action, its changes, never an unpublished page (spec 10.6: report only)."""
    mw = "%s quality.monitoring" % w
    if not isinstance(mon, dict):
        errors.append("%s: must be an object" % mw)
        return
    if mon.get("action") not in MONITOR_ACTIONS:
        errors.append("%s: action must be one of %s" % (mw, MONITOR_ACTIONS))
    _ts_problem(mon.get("checked_at"), "checked_at", now, errors, mw)
    if not isinstance(mon.get("changes"), list) or any(not isinstance(c, dict) or not c.get("kind")
                                                        for c in mon.get("changes") or []):
        errors.append("%s: changes must be a list of {kind, ...}" % mw)
    elif mon.get("action") != "NO_ACTION" and not mon["changes"]:
        errors.append("%s: %s without the change that caused it" % (mw, mon.get("action")))
    if not isinstance(mon.get("failures"), int) or isinstance(mon.get("failures"), bool) or mon["failures"] < 0:
        errors.append("%s: failures must be a whole number >= 0" % mw)
    if mon.get("unpublished"):
        errors.append("%s: monitoring never takes a page down (only recommends it)" % mw)


def _controller_problems(qc, rec, w, now, errors):
    """A decision that follows from its own findings: nothing blocking is approved, nothing approved is blocked."""
    cw = "%s quality.controller" % w
    if not isinstance(qc, dict):
        errors.append("%s: must be an object" % cw)
        return
    d = qc.get("decision")
    if d not in QC_DECISIONS:
        errors.append("%s: decision must be one of %s" % (cw, QC_DECISIONS))
    _ts_problem(qc.get("checked_at"), "checked_at", now, errors, cw)
    if qc.get("item_id") != rec.get("item_id") or qc.get("catalog") != rec.get("catalog"):
        errors.append("%s: item_id / catalog differ from the record" % cw)
    blocking = qc.get("blocking")
    if not isinstance(blocking, list) or any(not isinstance(f, dict) or f.get("route") not in QC_ROUTES
                                             for f in blocking):
        errors.append("%s: blocking must be a list of findings with a route %s" % (cw, sorted(QC_ROUTES)))
        blocking = []
    if qc.get("may_publish") is not (d in ("APPROVE", "APPROVE_WITH_WARNINGS")):
        errors.append("%s: may_publish must be true exactly for APPROVE / APPROVE_WITH_WARNINGS" % cw)
    if d in ("APPROVE", "APPROVE_WITH_WARNINGS") and blocking:
        errors.append("%s: %s with blocking findings (scores never compensate a blocking finding)" % (cw, d))
    if d == "APPROVE" and qc.get("warnings"):
        errors.append("%s: APPROVE with warnings (that is APPROVE_WITH_WARNINGS)" % cw)
    routes = {f.get("route") for f in blocking}
    if d == "REJECT" and "reject" not in routes:
        errors.append("%s: REJECT without a reject finding" % cw)
    if d == "INSUFFICIENT_DATA" and "insufficient" not in routes:
        errors.append("%s: INSUFFICIENT_DATA without an insufficient-data finding" % cw)
    if d == "HUMAN_REVIEW_REQUIRED" and "human" not in routes:
        errors.append("%s: HUMAN_REVIEW_REQUIRED without a question for a person" % cw)
    if "reject" in routes and d != "REJECT":
        errors.append("%s: a reject finding, but the decision is %s" % (cw, d))
    sc = (qc.get("score") or {}).get("total") if isinstance(qc.get("score"), dict) else "?"
    if sc is not None and (not isinstance(sc, (int, float)) or isinstance(sc, bool) or not 0 <= sc <= 100):
        errors.append("%s: score total must be 0-100 or null" % cw)
    if qc.get("enforced") and qc.get("mode") == "observe":
        errors.append("%s: enforced in observe mode" % cw)


def fact_hash(rec):
    """Checksum of the supported claims (id, field, value, status): an enrichment written from other facts is stale."""
    facts = sorted((str(c.get("claim_id")), str(c.get("field")), json.dumps(c.get("value"), sort_keys=True,
                                                                            ensure_ascii=False), str(c.get("status")))
                   for c in rec.get("claims", []) if isinstance(c, dict) and c.get("status") in SUPPORTED)
    return hashlib.sha256(json.dumps(facts, ensure_ascii=False).encode("utf-8")).hexdigest()


def derive_status(rec):
    """The research status the evidence supports: research_conflict / researched / research_incomplete."""
    open_fields = {c.get("field") for c in rec.get("conflicts", []) if not c.get("resolved_at")}
    if open_fields:
        return "research_conflict"
    ok = {c["field"] for c in rec.get("claims", []) if c.get("status") in SUPPORTED}
    return "researched" if all(f in ok for f in REQUIRED[rec["catalog"]]) else "research_incomplete"


# ---------------------------------------------------------------- building records (used by stage 3 code)
def _log(rec, event, target, old=None, new=None, reason="", model="", prompt_version="", at=None):
    entry = {"at": at or now_ts(), "event": event, "target": target}
    if old is not None:
        entry["old"] = old
    if new is not None:
        entry["new"] = new
    for k, v in (("reason", reason), ("model", model), ("prompt_version", prompt_version)):
        if v:
            entry[k] = v
    rec["history"].append(entry)


def new_record(catalog, item_id, publication="draft", at=None):
    if catalog not in CATALOGS:
        raise EvidenceError("unknown catalog %s" % catalog)
    at = at or now_ts()
    rec = {"schema_version": SCHEMA_VERSION, "item_id": item_id, "catalog": catalog, "status": "new",
           "publication": publication, "created_at": at, "checked_at": at, "sources": [], "claims": [],
           "conflicts": [], "enrichment": {}, "reviews": {}, "quality": {}, "history": []}
    _log(rec, "created", item_id, at=at)
    return rec


def _next_id(prefix, existing):
    n = 1
    while "%s-%03d" % (prefix, n) in existing:
        n += 1
    return "%s-%03d" % (prefix, n)


REF_RE = re.compile(r"^(src-\d{3,})#(s\d+)$")


def snippet_refs(rec):
    """Every "src-001#s3" used anywhere in the record outside the sources and the history (claims, reviews ...)."""
    out = set()

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str) and REF_RE.match(x):
            out.add(x)
    walk({k: v for k, v in rec.items() if k not in ("sources", "history")})
    return out


def broken_quotes(rec):
    """Fact-check statements whose quote is no longer in the cited snippet (the page changed since)."""
    snippets = {"%s#%s" % (s.get("id"), x.get("id")): str(x.get("text", "")) for s in rec.get("sources") or []
                if isinstance(s, dict) for x in s.get("snippets") or [] if isinstance(x, dict)}
    fc = ((rec.get("reviews") or {}).get("fact_check")) or {}
    n = 0
    for group in ("statements", "card_description"):
        for st in fc.get(group) or []:
            if isinstance(st, dict) and st.get("status") in CHECK_SUPPORTED:
                texts = [snippets[r] for r in st.get("source_refs") or [] if r in snippets]
                if not texts or not quote_in(st.get("evidence_quote"), texts):
                    n += 1
    return n


def _merge_snippets(rec, s, texts, same_page):
    """New quotes of a page with STABLE ids: a quote keeps its id, a new quote gets a never-used one (so an old
    reference never points at another text). On the same page the quotes the record still refers to are kept."""
    sid = s["id"]
    used = set(snippet_refs(rec))
    known = {x["text"]: x["id"] for x in s["snippets"]}
    nums = [int(x["id"][1:]) for x in s["snippets"] if str(x.get("id", ""))[1:].isdigit()] + \
        [int(REF_RE.match(r).group(2)[1:]) for r in used if REF_RE.match(r).group(1) == sid]
    n = max(nums or [0])
    out = []
    for t in texts:
        if t in known:
            out.append({"id": known[t], "text": t})
        else:
            n += 1
            out.append({"id": "s%d" % n, "text": t})
    if same_page:  # the page did not change: a quote the record still cites is still true
        have = {x["text"] for x in out}
        out += [x for x in s["snippets"] if "%s#%s" % (sid, x["id"]) in used and x["text"] not in have]
    cited = [x for x in out if "%s#%s" % (sid, x["id"]) in used]
    while len(out) > MAX_SNIPPETS and len(out) > len(cited):  # over the limit: drop uncited quotes from the end
        drop = next(x for x in reversed(out) if x not in cited)
        out.remove(drop)
    return out


def add_source(rec, url, type, http_status, final_url=None, title="", language="unknown", primary=False,
               snippets=(), page_text=None, published_at=None, at=None, reason=""):
    """Add a source, or refresh the one with the same address. Returns its id. When the page text changed, the
    old checksum and snippets go to the history; nothing is overwritten without a trace."""
    at = at or now_ts()
    available = 200 <= int(http_status) < 400
    sn = [{"id": "s%d" % (i + 1), "text": make_snippet(t)} for i, t in enumerate(snippets) if plain_text(t)]
    digest = text_hash(page_text) if page_text is not None else None
    for s in rec["sources"]:
        if s["url"] == url or (final_url and s.get("final_url") == final_url):
            old = {"http_status": s["http_status"], "available": s["available"],
                   "content_sha256": s.get("content_sha256"), "snippets": s["snippets"]}
            s.update({"last_checked_at": at, "http_status": int(http_status), "available": available,
                      "final_url": final_url or s.get("final_url")})
            texts = [x["text"] for x in sn]
            if digest and digest != s.get("content_sha256"):
                sn = _merge_snippets(rec, s, texts, same_page=False)
                s["content_sha256"] = digest
                s["snippets"] = sn
                _log(rec, "source_updated", s["id"], old=old, new={"content_sha256": digest, "snippets": sn},
                     reason=reason or "page text changed", at=at)
            elif sn and _merge_snippets(rec, s, texts, same_page=True) != s["snippets"]:
                # same page, quotes extracted again (e.g. a newer research engine)
                sn = _merge_snippets(rec, s, texts, same_page=True)
                s["snippets"] = sn
                _log(rec, "source_updated", s["id"], old={"snippets": old["snippets"]}, new={"snippets": sn},
                     reason=reason or "snippets extracted again", at=at)
            elif old["available"] != available:
                _log(rec, "source_updated", s["id"], old={"available": old["available"]},
                     new={"available": available, "http_status": int(http_status)},
                     reason=reason or "availability changed", at=at)
            rec["checked_at"] = at
            return s["id"]
    sid = _next_id("src", {s["id"] for s in rec["sources"]})
    src = {"id": sid, "url": url, "title": title, "type": type, "retrieved_at": at, "last_checked_at": at,
           "http_status": int(http_status), "final_url": final_url, "available": available, "language": language,
           "primary": bool(primary), "published_at": published_at, "snippets": sn, "content_sha256": digest}
    rec["sources"].append(src)
    rec["checked_at"] = at
    _log(rec, "source_added", sid, new={"url": url, "type": type}, reason=reason, at=at)
    return sid


def set_claim(rec, field, value, status, source_ids=(), evidence=(), confidence="medium", notes="", claim_id=None,
              at=None, reason="", model="", prompt_version=""):
    """Add a claim or change one (by claim_id, else the claim with the same field and value). The previous value and
    status are kept in the history. Returns the claim id."""
    at = at or now_ts()
    body = {"field": field, "value": value, "status": status, "source_ids": list(source_ids),
            "evidence": list(evidence), "checked_at": at, "confidence": confidence, "notes": notes}
    same = json.dumps(value, sort_keys=True, ensure_ascii=False)
    for c in rec["claims"]:
        if c["claim_id"] == claim_id or (claim_id is None and c["field"] == field and
                                         json.dumps(c["value"], sort_keys=True, ensure_ascii=False) == same):
            old = {k: c[k] for k in ("value", "status", "source_ids") if k in c}
            c.update(body)
            new = {k: c[k] for k in ("value", "status", "source_ids")}
            if old != new:
                _log(rec, "claim_changed", c["claim_id"], old=old, new=new, reason=reason, model=model,
                     prompt_version=prompt_version, at=at)
            rec["checked_at"] = at
            return c["claim_id"]
    cid = claim_id or _next_id("claim", {c["claim_id"] for c in rec["claims"]})
    rec["claims"].append(dict({"claim_id": cid}, **body))
    rec["checked_at"] = at
    _log(rec, "claim_added", cid, new={"field": field, "value": value, "status": status}, reason=reason, model=model,
         prompt_version=prompt_version, at=at)
    return cid


def open_conflict(rec, field, values, at=None, reason=""):
    """values: [(value, [source ids]), ...] - all kept, none picked. Claims on the field become 'contradicted'."""
    at = at or now_ts()
    cid = _next_id("conflict", {c["conflict_id"] for c in rec["conflicts"]})
    rec["conflicts"].append({"conflict_id": cid, "field": field,
                             "values": [{"value": v, "source_ids": list(ids)} for v, ids in values],
                             "detected_at": at, "resolved_at": None, "resolution": ""})
    _log(rec, "conflict_opened", cid, new={"field": field, "values": [v for v, _ in values]}, reason=reason, at=at)
    for c in rec["claims"]:
        if c["field"] == field and c["status"] in SUPPORTED:
            set_claim(rec, field, c["value"], "contradicted", c["source_ids"], c.get("evidence", []), c["confidence"],
                      c.get("notes", ""), claim_id=c["claim_id"], at=at, reason="sources disagree (%s)" % cid)
    return cid


def resolve_conflict(rec, conflict_id, resolution, at=None):
    at = at or now_ts()
    for c in rec["conflicts"]:
        if c["conflict_id"] == conflict_id:
            c["resolved_at"], c["resolution"] = at, resolution
            _log(rec, "conflict_resolved", conflict_id, new={"resolution": resolution}, at=at)
            return
    raise EvidenceError("no conflict %s" % conflict_id)


def set_status(rec, status, reason="", at=None):
    if status != rec["status"]:
        _log(rec, "status_changed", rec["item_id"], old=rec["status"], new=status, reason=reason, at=at)
        rec["status"] = status


# ---------------------------------------------------------------- files
def record_path(catalog, item_id, root=REPO):
    return os.path.join(root, STORE, catalog, item_id + ".json")


def load_record(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def get_record(catalog, item_id, root=REPO):
    p = record_path(catalog, item_id, root)
    return load_record(p) if os.path.exists(p) else None


def save_record(rec, root=REPO, today=None):
    """Validate, then write (standard repository JSON format). An invalid record is never written."""
    path = record_path(rec.get("catalog", "?"), rec.get("item_id", "?"), root)
    errors, _ = validate_record(rec, today=today, path=path)
    if errors:
        raise EvidenceError("; ".join(errors[:8]))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(rec, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, path)
    return path


def catalog_ids(catalog, root=REPO):
    c = CATALOGS[catalog]
    try:
        with open(os.path.join(root, c["data"]), encoding="utf-8") as f:
            return {x.get("id") for x in json.load(f).get(c["key"], []) if isinstance(x, dict)}
    except (OSError, ValueError):
        return None


def validate_store(root=REPO, today=None):
    """Every record of the store -> (errors, warnings, number of records)."""
    errors, warnings, n = [], [], 0
    base = os.path.join(root, STORE)
    if not os.path.isdir(base):
        return errors, warnings, 0
    for cat in sorted(os.listdir(base)):
        d = os.path.join(base, cat)
        if not os.path.isdir(d):
            if not cat.startswith(("README", ".")):
                errors.append("%s/%s: only catalog folders belong here" % (STORE, cat))
            continue
        if cat not in CATALOGS:
            errors.append("%s/%s: unknown catalog (known: %s)" % (STORE, cat, ", ".join(sorted(CATALOGS))))
            continue
        ids = catalog_ids(cat, root)
        seen = {}
        for name in sorted(os.listdir(d)):
            p = os.path.join(d, name)
            if not name.endswith(".json"):
                errors.append("%s/%s/%s: only .json records belong here" % (STORE, cat, name))
                continue
            n += 1
            try:
                rec = load_record(p)
            except (OSError, ValueError) as e:
                errors.append("%s/%s/%s: damaged JSON (%s)" % (STORE, cat, name, e))
                continue
            iid = H(rec.get("item_id")) if isinstance(rec, dict) else None
            if iid in seen:
                errors.append("%s/%s/%s: duplicate item_id %s (also in %s)" % (STORE, cat, name, iid, seen[iid]))
            seen[iid] = name
            e, w = validate_record(rec, today=today, path=p, items=ids)
            errors += e
            warnings += w
    return errors, warnings, n


# ---------------------------------------------------------------- CLI
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="validate every record")
    c.add_argument("--root", default=REPO)
    c.add_argument("--today")
    s = sub.add_parser("show", help="print one record")
    s.add_argument("catalog", choices=sorted(CATALOGS))
    s.add_argument("item_id")
    s.add_argument("--root", default=REPO)
    a = ap.parse_args(argv)
    if a.cmd == "check":
        errors, warnings, n = validate_store(a.root, a.today)
        for x in warnings:
            print("WARNING: " + x)
        for x in errors:
            print("ERROR: " + x)
        print("Evidence Store: %d records, %d errors, %d warnings" % (n, len(errors), len(warnings)))
        return 1 if errors else 0
    rec = get_record(a.catalog, a.item_id, a.root)
    if rec is None:
        print("no record %s/%s" % (a.catalog, a.item_id))
        return 1
    print("%s/%s: %s, %s, checked %s" % (rec["catalog"], rec["item_id"], rec["status"], rec["publication"],
                                         rec["checked_at"]))
    for cl in rec["claims"]:
        print("  [%s] %s = %s  (%s)" % (cl["status"], cl["field"], json.dumps(cl["value"], ensure_ascii=False),
                                        ", ".join(cl.get("evidence") or cl["source_ids"]) or "no source"))
    for cf in rec["conflicts"]:
        if not cf.get("resolved_at"):
            print("  CONFLICT %s: %s" % (cf["field"], "; ".join(json.dumps(v["value"], ensure_ascii=False)
                                                                for v in cf["values"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
