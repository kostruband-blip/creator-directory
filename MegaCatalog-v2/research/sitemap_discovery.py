"""Bounded official-page discovery. Candidate hints are never claim evidence.

SQLite keeps the full bounded registry off the Python heap; XML is iterparsed,
clearing completed entries. All HTTP is delegated to shared Fetch/raw archive.
"""
import gzip
import functools
import hashlib
import io
import json
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from research.discovery_safety import NetworkPolicy, UnsafeURL, normalize_url

# Код причины, когда robots.txt недоступен из-за таймаута или сетевой ошибки (fail-closed).
BLOCKED_UNKNOWN_ROBOTS = "blocked_by_unknown_robots"
# Имена классов исключений транспорта, которые означают таймаут или сетевую недоступность.
# Классы берутся из существующей записи попытки (outcome == "connection_error", поле error).
# Политика (UnsafeURL), HTTP-ошибки, парсинг и программные исключения сюда не входят.
NETWORK_UNAVAILABLE_ERRORS = frozenset({
    "TimeoutError", "timeout", "URLError", "ConnectionError", "ConnectionRefusedError",
    "ConnectionResetError", "ConnectionAbortedError", "BrokenPipeError", "gaierror",
})


def _unavailable_by_network(info) -> bool:
    """True, если одна из попыток получения robots.txt завершилась таймаутом или сетевой ошибкой."""
    return any(
        isinstance(attempt, dict)
        and attempt.get("outcome") == "connection_error"
        and attempt.get("error") in NETWORK_UNAVAILABLE_ERRORS
        for attempt in (info or {}).get("attempts") or []
    )


def _robots_failure_state(info):
    """(robots_state, state) для robots.txt, который не удалось получить.

    Причина берётся из попыток (attempts), а не из имени исключения: fetch_page в режиме
    direct_only заворачивает исключение транспорта или политики в RuntimeError, поэтому
    info["error"] там всегда RuntimeError и не несёт причину.
    Отказ политики хоста (UnsafeURL, host_not_allowed) и прочие отказы политики остаются
    fail-closed со state, отличным от blocked_by_unknown_robots: это не сетевая неопределённость.
    """
    failed = [a for a in (info or {}).get("attempts") or [] if isinstance(a, dict) and a.get("error")]
    if any(str(a.get("error_detail") or "").startswith("host_not_allowed:") for a in failed):
        return "host_not_allowed", "host_not_allowed"
    if any(a.get("error") == "UnsafeURL" for a in failed):
        return "policy_refused", "policy_refused"
    if _unavailable_by_network(info):
        return "network_error", BLOCKED_UNKNOWN_ROBOTS
    if (info or {}).get("target_http_status") is not None:
        return "http_error", "unknown"  # HTTP 5xx, цикл редиректов и пр.: не сеть, fail-closed
    if (info or {}).get("error") in NETWORK_UNAVAILABLE_ERRORS:
        return "network_error", "unknown"  # сетевое исключение без попыток (прежний путь)
    return "fetch_error", "unknown"  # схема, парсинг, программная ошибка: fail-closed без нового кода


CATEGORIES = ("capability", "pricing", "limit", "audience", "caveat")
# alternatives/comparison классифицируются, но не дают категории: категория alternative
# из активного discovery удалена. Такие URL не попадают в fallback-пути и не получают targets.
TYPE_CATEGORIES = {
    "homepage": ["capability", "audience"], "product_overview": ["capability", "audience"],
    "features": ["capability"], "pricing": ["pricing", "limit"], "plans": ["pricing", "limit"],
    "limits": ["limit", "caveat"], "faq": ["limit", "pricing", "caveat"],
    "documentation": ["capability", "limit"], "help_center": ["limit", "caveat"],
    "integrations": ["capability"], "alternatives": [], "comparison": [],
    "audience": ["audience"], "use_cases": ["audience", "capability"],
    "security": ["caveat"], "terms": ["caveat", "limit"], "privacy": ["caveat"],
    "blog": [], "news": [], "careers": [], "other": [], "unknown": [],
}
WORDS = {
    "blog": r"blog|articles?|journal", "news": r"news|press", "careers": r"careers?|jobs?",
    "pricing": r"pricing|prices?|costs?|billing|тарифы|стоимость|ціни",
    "plans": r"plans?|subscriptions?|membership|subscribe",
    "limits": r"limits?|quotas?|restrictions?|ограничения",
    "faq": r"faq|frequently asked", "documentation": r"docs?|documentation|manual|guides?",
    "help_center": r"help|support|assistance", "features": r"features?|capabilities|функции",
    "product_overview": r"products?|overview|about|platform|solutions?|catalog|releases|audio",
    "integrations": r"integrations?|connectors?", "alternatives": r"alternatives?",
    "comparison": r"comparisons?|compare|versus|vs", "audience": r"families|parents|students|teachers|teams|kids|children",
    "use_cases": r"use.cases?|workflows?|industries", "security": r"security|trust|compliance",
    "terms": r"terms|refund|returns?|delivery|payment", "privacy": r"privacy|gdpr",
}
DEFAULTS = {
    "enabled": False, "max_sitemaps": 32, "max_sitemap_depth": 4,
    "max_file_bytes": 4_000_000, "max_uncompressed_bytes": 16_000_000,
    "max_urls": 100_000, "base_fetch_budget": 16, "additional_fetch_budget": 8,
    "max_link_depth": 2, "max_links_per_page": 200, "external_sitemap_hosts": [],
    "official_hosts": [], "category_priorities": {}, "model_batch_size": 20,
    "max_model_batches": 0, "html_links": True, "max_elapsed_seconds": 180,
    "standard_sitemaps": True, "profile_paths": True, "input_urls": True,
    "homepage_fallback": True,
    "request_timeout_seconds": 20, "max_parallel_requests": 1, "max_robots_origins": 8,
}
CAPS = {"max_sitemaps": 100, "max_sitemap_depth": 8, "max_file_bytes": 8_000_000,
        "max_uncompressed_bytes": 50_000_000, "max_urls": 500_000,
        "base_fetch_budget": 32, "additional_fetch_budget": 32, "max_link_depth": 4,
        "max_links_per_page": 1000, "model_batch_size": 50, "max_model_batches": 5, "max_elapsed_seconds": 600, "request_timeout_seconds": 45, "max_parallel_requests": 1, "max_robots_origins": 32}


def settings(profile):
    raw = profile.get("discovery") or {}
    out = {**DEFAULTS, **{k:v for k,v in raw.items() if k in DEFAULTS}}
    for key, maximum in CAPS.items():
        out[key] = max(0 if key in {"additional_fetch_budget", "max_model_batches"} else 1,
                       min(maximum, int(out[key])))
    out["category_priorities"] = {c: max(0, min(5, float(out["category_priorities"].get(c, 1)))) for c in CATEGORIES}
    return out


def now():
    return datetime.now(timezone.utc).isoformat()


def clean_metadata(metadata):
    keys = ("title", "description", "h1", "anchor", "breadcrumbs", "language", "canonical", "changefreq", "sitemap_priority")
    return {k:str(v)[:2000] for k,v in (metadata or {}).items() if k in keys and v is not None}


def classify(url, metadata=None):
    """Bounded in-process cache, only exact unchanged URL/metadata inputs."""
    return _classify_cached(url, json.dumps(clean_metadata(metadata),sort_keys=True))


@functools.lru_cache(maxsize=4096)
def _classify_cached(url, serialized_metadata):
    """Explainable preclassification; content may revise it after validation."""
    metadata = json.loads(serialized_metadata)
    path = urlsplit(url).path.lower()
    meta = " ".join(str(metadata.get(k) or "")[:2000] for k in ("title", "description", "h1", "anchor", "breadcrumbs" )).lower()
    matches = []
    for kind, pattern in WORDS.items():
        pattern = r"(?<!\w)(?:" + pattern + r")(?!\w)"
        hits = []
        if re.search(pattern, path.replace("-", " ").replace("_", " ")):
            hits.append("path:" + kind)
        if re.search(pattern, meta):
            hits.append("metadata:" + kind)
        if hits:
            matches.append((len(hits) + (2 if kind in {"blog", "news", "careers"} else 0), kind, hits))
    if not matches:
        kind, reasons = ("homepage", ["origin_root"]) if path == "/" else ("unknown", ["no_semantic_metadata_yet"])
    else:
        _, kind, reasons = max(matches, key=lambda x: x[0])
    # Scores are policy weights with explicit reasons, not probabilities.
    score = 10 + (20 if TYPE_CATEGORIES[kind] else 0) + (10 if meta else 0)
    if kind == "homepage":
        score += 20
    if kind in {"blog", "news", "careers"}:
        score -= 15
        reasons += ["low_fact_density_section"]
    return kind, score, tuple(reasons)


class Robots:
    """RFC-style longest applicable agent/rule matching; Allow wins equal length.

    Implements explicit parse states (case: Panda Tree):
    - parsed: all non-empty/non-comment lines are recognized directives
    - partial: recognized rules (incl. Disallow) applied, warnings recorded
    - unknown_directives: unknown directives ignored (neither Allow nor Disallow),
      recognized Disallow rules preserved
    - malformed: syntactically damaged lines present, not treated as fully parsed,
      recognized Disallow rules preserved
    """
    _KNOWN_DIRECTIVES = {"user-agent", "allow", "disallow", "sitemap", "crawl-delay", "host"}

    def __init__(self, text, agent):
        self.sitemaps, self.sitemap_overflow, groups = [], False, []
        self.warnings, self.unknown_directives, self.malformed_lines = [], [], []
        self.recognized_directive_count = 0
        agents, rules, has_rules = [], [], False
        for lineno, raw_line in enumerate(text.lstrip("\ufeff").splitlines(), 1):
            line = raw_line.split("#", 1)[0].strip()
            if not line:
                continue
            if ":" not in line:
                self.malformed_lines.append({"line": lineno, "reason": "missing_colon"})
                self.warnings.append(f"line {lineno}: missing ':' delimiter")
                continue
            key, value = (v.strip() for v in line.split(":", 1))
            key = key.lower()
            if not key or not re.fullmatch(r"[a-z0-9_-]+", key):
                self.malformed_lines.append({"line": lineno, "reason": "invalid_directive_name"})
                self.warnings.append(f"line {lineno}: invalid directive syntax")
                continue
            if key not in self._KNOWN_DIRECTIVES:
                self.unknown_directives.append({"line": lineno, "directive": key})
                self.warnings.append(f"line {lineno}: unknown directive '{key}' ignored")
                continue
            self.recognized_directive_count += 1
            if key == "sitemap":
                if value and len(self.sitemaps) < 1000:
                    self.sitemaps.append(value)
                elif not value:
                    self.malformed_lines.append({"line": lineno, "reason": "empty_sitemap"})
                    self.warnings.append(f"line {lineno}: empty sitemap directive")
                else:
                    self.sitemap_overflow = True
            elif key == "user-agent":
                if not value:
                    self.malformed_lines.append({"line": lineno, "reason": "empty_user_agent"})
                    self.warnings.append(f"line {lineno}: empty user-agent directive")
                    continue
                if has_rules:
                    groups.append((agents, rules)); agents, rules, has_rules = [], [], False
                agents.append(value.lower())
            elif key in {"allow", "disallow"}:
                if not agents:
                    self.warnings.append(f"line {lineno}: '{key}' before user-agent preserved under wildcard")
                    # Preserve Disallow even in syntactically damaged files.
                    if key == "disallow" and value:
                        rules.append((False, value))
                        agents = ["*"]
                        has_rules = True
                    continue
                has_rules = True
                if value:
                    rules.append((key == "allow", value))
        groups.append((agents, rules))
        specificity = lambda names: max([len(n) for n in names if n != "*" and n in agent.lower()] or ([0] if "*" in names else [-1]))
        best = max([specificity(names) for names, _ in groups] or [-1])
        self.rules = [rule for names, rules in groups if best >= 0 and specificity(names) == best for rule in rules]
        if self.malformed_lines and self.recognized_directive_count == 0:
            self.parse_status = "malformed"
        elif self.malformed_lines:
            self.parse_status = "partial"
        elif self.unknown_directives:
            self.parse_status = "unknown_directives" if self.recognized_directive_count == 0 else "partial"
        else:
            self.parse_status = "parsed"

    def allowed(self, url):
        p = urlsplit(normalize_url(url))
        path = p.path + ("?" + p.query if p.query else "")
        matches = []
        for allow, pattern in self.rules:
            pattern = re.sub(r"%([0-9a-fA-F]{2})", lambda m: chr(int(m[1], 16)) if chr(int(m[1], 16)) in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~" else "%"+m[1].upper(), pattern)
            end = pattern.endswith("$")
            body = pattern[:-1] if end else pattern
            regex = "^" + ".*".join(re.escape(part) for part in body.split("*")) + ("$" if end else "")
            if re.search(regex, path):
                matches.append((len(body.replace("*", "")), allow))
        return max(matches)[1] if matches else True


def sitemap_entries(data, limit):
    """Yield entries from one size-bounded buffer; prohibit DTD/entity expansion."""
    if data.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as zipped:
            data = zipped.read(limit + 1)
    if len(data) > limit:
        raise ValueError("uncompressed_limit")
    # NUL catches UTF-16/32 declarations that could hide ENTITY/DOCTYPE tokens.
    if b"\x00" in data or re.search(br"<!\s*(?:DOCTYPE|ENTITY)", data, re.I):
        raise ValueError("unsafe_xml_declaration_or_encoding")
    root = None
    for event, element in ET.iterparse(io.BytesIO(data), events=("start", "end")):
        tag = element.tag.rsplit("}", 1)[-1]
        if root is None:
            root = element
            if tag not in {"urlset", "sitemapindex"}:
                raise ValueError("not_sitemap_xml")
        if event == "end" and tag in {"url", "sitemap"}:
            fields = {c.tag.rsplit("}", 1)[-1]: (c.text or "").strip()[:4097] for c in element}
            if fields.get("loc"):
                yield {"kind":tag, "loc": fields["loc"], "lastmod": fields.get("lastmod", "")[:80] or None, "title": fields.get("title"), "changefreq":fields.get("changefreq"), "sitemap_priority":fields.get("priority")}
            element.clear()
            root.clear()


# Детерминированный приоритет выбора URL: меньший номер выбирается раньше.
# Совпадение только с целым нормализованным сегментом пути (без разбиения по дефисам).
SELECTION_TIERS = (
    ({"pricing", "plans", "pricing-plans", "super", "subscribe", "membership"}, 1),
    ({"about", "help", "parents", "faq"}, 2),
    ({"courses", "features", "products", "programs", "download"}, 3),
)
ORDINARY_TIER = 4
# Не более стольких страниц из одного родительского префикса (>= 2 сегмента пути).
BRANCH_PREFIX_QUOTA = 3
# Только заглушки с реально загруженным HTML могут дать внутренние ссылки-кандидаты.
# Ошибки HTTP, soft-404 и страницы проверки доступа в этот набор не входят.
SHELL_LINK_SOURCE_STATUSES = {"empty_content", "generic_shell"}
_CHALLENGE_RE = re.compile(
    r"cf-chl-|challenge-platform|just a moment|verify (?:that )?you are (?:a )?human|captcha|access denied",
    re.I,
)


def selection_tier(url):
    segments = {unquote(s).lower() for s in urlsplit(url).path.split("/") if s}
    for words, tier in SELECTION_TIERS:
        if segments & words:
            return tier
    return ORDINARY_TIER


# Базовые ISO-коды языков, которые считаются ведущей локалью пути (/ar/..., /en-us/...).
LOCALE_BASES = (
    "ar", "cs", "da", "de", "el", "en", "es", "fi", "fr", "he", "hi", "hu", "id", "it",
    "ja", "ko", "nb", "nl", "no", "pl", "pt", "ro", "ru", "sv", "th", "tr", "uk", "vi", "zh",
)
# Ведущий сегмент: базовый язык сам по себе или с региональным суффиксом (en-us, pt_br, zh_cn, es-419).
LOCALE_SEGMENT_RE = re.compile(
    r"(?:" + "|".join(LOCALE_BASES) + r")(?:[-_](?:[a-z]{2}|[0-9]{3}))?", re.I)


def strip_locale_segment(segments):
    """Удаляет только первый сегмент пути, если это языковой код; внутренние не трогает."""
    if segments and LOCALE_SEGMENT_RE.fullmatch(segments[0]):
        return segments[1:]
    return segments


def branch_prefix(url):
    """Ключ квоты ветки: родительский префикс без ведущей локали.

    Пустой остаток пути (например, /, /en, /en-us) даёт "/". Для путей короче
    3 сегментов исходного URL квоты нет (None). Квота на ключ "/" не применяется.
    """
    parts = urlsplit(url)
    raw = [s for s in parts.path.split("/") if s]
    normalized = strip_locale_segment(raw)
    if not normalized:
        return "/"
    if len(raw) < 3:
        return None
    return parts.netloc + "/" + "/".join(normalized[:-1])


def is_shell_link_source(page):
    """Загружен ли HTML страницы без пригодного текста (а не ошибка и не заглушка ошибки)."""
    if page.get("content_status") not in SHELL_LINK_SOURCE_STATUSES:
        return False
    if page.get("via") == "fallback":
        return False
    status = page.get("target_http_status")
    if not isinstance(status, int) or not 200 <= status < 300:
        return False
    html = str(page.get("html") or "")
    if "<a" not in html.lower():
        return False
    return not _CHALLENGE_RE.search(html)


class HTMLMetadata(HTMLParser):
    def __init__(self, limit=200):
        super().__init__(convert_charrefs=True)
        self.meta, self.links, self.limit = {}, [], limit
        self.capture = None
        self.anchor = None
        self.breadcrumb_depth = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.breadcrumb_depth and tag not in {"meta", "link", "img", "input", "br", "hr", "source", "wbr", "area", "base", "embed", "param", "track"}:
            self.breadcrumb_depth += 1
        elif "breadcrumb" in (a.get("aria-label", "") + " " + a.get("itemtype", "") + " " + a.get("class", "")).lower():
            self.breadcrumb_depth = 1
        if tag in {"title", "h1"}:
            self.capture = tag
        if tag == "meta":
            if a.get("name", "").lower() == "description":
                self.meta["description"] = a.get("content", "")[:2000]
        if tag == "html":
            self.meta["language"] = a.get("lang")
        if tag == "link" and "canonical" in a.get("rel", "").lower().split():
            self.meta["canonical"] = a.get("href")
        if tag == "a" and a.get("href") and len(self.links) < self.limit:
            self.anchor = {"href":a["href"], "anchor":a.get("title", "")[:1000]}
            self.links.append(self.anchor)

    def handle_data(self, data):
        if self.breadcrumb_depth:
            self.meta["breadcrumbs"] = (self.meta.get("breadcrumbs", "") + " " + data)[:2000]
        if self.capture:
            self.meta[self.capture] = (self.meta.get(self.capture, "") + " " + data)[:2000]
        if self.anchor:
            self.anchor["anchor"] = (self.anchor["anchor"] + " " + data)[:1000]

    def handle_endtag(self, tag):
        if self.breadcrumb_depth and tag not in {"meta", "link", "img", "input", "br", "hr", "source", "wbr", "area", "base", "embed", "param", "track"}:
            self.breadcrumb_depth -= 1
        if tag in {"title", "h1"}:
            self.capture = None
        if tag == "a":
            self.anchor = None


class Discovery:
    def __init__(self, root, run_id, initial_url, profile, fetch=None, resolver=None):
        from research.automatic_pipeline import fetch_page
        self.root, self.run_id = root, run_id
        self.config = settings(profile)
        self.deadline = time.monotonic() + self.config["max_elapsed_seconds"]
        self.initial = normalize_url(initial_url)
        self.host = urlsplit(self.initial).hostname
        self.scope_root = self.host.removeprefix("www.")
        self.official = {self.host, self.scope_root, "www."+self.scope_root, *self.config["official_hosts"]}
        self.page_hosts = set(self.official)
        self.map_hosts = self.official | set(self.config["external_sitemap_hosts"])
        self.fetch = fetch or fetch_page
        self.resolver = resolver
        self.robots = {}
        self.files = []
        self.registry = sqlite3.connect(root / "discovery.sqlite")
        # Never reuse old per-run decisions or overwrite an earlier run registry.
        self.registry.execute("CREATE TABLE urls(id TEXT PRIMARY KEY, url TEXT UNIQUE, payload TEXT)")
        self.registry.execute("CREATE TABLE origins(id TEXT, origin TEXT, UNIQUE(id,origin))")
        self.registry.execute("CREATE TABLE hints(cache_key TEXT PRIMARY KEY, payload TEXT)")
        self.count = 0
        self.origin_seq = 0
        self.profile_fallback_diag = None
        self.events = (root / "discovery-events.jsonl").open("x", encoding="utf-8")
        self.seen_files = set()
        self.map_attempts = 0
        # HTTP-статусы реально выполненных запросов sitemap (None — сетевая ошибка/без ответа).
        self.sitemap_http_codes = []
        self.checked = {c:[] for c in CATEGORIES}
        self.model_batches = 0
        self.stop_reason = None
        self.policy = NetworkPolicy(self.map_hosts, self.allowed, resolver)

    def event(self, reason, **fields):
        self.events.write(json.dumps({"run_id":self.run_id,"reason":reason,**fields}, ensure_ascii=False)+"\n")

    def allow_official_host(self, host):
        if host == self.scope_root or host.endswith("."+self.scope_root):
            self.official.add(host)
            self.page_hosts.add(host)
            self.map_hosts.add(host)
            self.policy.allowed_hosts.add(host)

    def _discovery_sources_for_id(self, uid):
        rows = self.registry.execute("SELECT origin FROM origins WHERE id=?", (uid,)).fetchall()
        sources = []
        for (raw,) in rows:
            o = json.loads(raw)
            sources.append({
                "discovery_method": o.get("discovery_method"),
                "discovery_source_url": o.get("discovery_source_url") or o.get("source_origin"),
                "source_sitemap_url": o.get("source_sitemap_url"),
                "discovered_at": o.get("discovered_at"),
                "discovery_seq": o.get("discovery_seq"),
                "requested_url": o.get("requested_url"),
            })
        return sorted(sources, key=lambda x: (x.get("discovery_seq") if x.get("discovery_seq") is not None else 0, x.get("discovery_method") or ""))

    def metadata(self, url):
        try:
            key = normalize_url(url)
        except UnsafeURL:
            return {}
        row = self.registry.execute("SELECT payload FROM urls WHERE url=?", (key,)).fetchone()
        if not row:
            return {}
        record = json.loads(row[0])
        out = {k:record.get(k) for k in ("url_id", "discovery_method", "source_sitemap_url", "source_origin", "depth")}
        out["discovery_sources"] = self._discovery_sources_for_id(record["url_id"])
        return out

    def add(self, url, method, source, sitemap=None, lastmod=None, metadata=None, depth=0):
        try:
            key = normalize_url(url)
        except (UnsafeURL, TypeError):
            # Do not persist possibly credential-bearing raw input.
            self.event("unsafe_or_invalid_url", source_method=method)
            return
        uid = hashlib.sha256((self.run_id + ":" + key).encode()).hexdigest()
        self.origin_seq += 1
        origin = {
            "requested_url": url,
            "discovery_method": method,
            "discovery_source_url": source,
            "source_origin": source,
            "source_sitemap_url": sitemap if sitemap is not None else None,
            "discovered_at": now(),
            "discovery_seq": self.origin_seq,
        }
        exists = self.registry.execute("SELECT payload FROM urls WHERE id=?", (uid,)).fetchone()
        if exists:
            self.registry.execute("INSERT OR IGNORE INTO origins VALUES(?,?)", (uid,json.dumps(origin)))
            self.event("exact_normalized_duplicate", url_id=uid, discovery_method=method)
            return key
        if self.count >= self.config["max_urls"]:
            self.event("registry_limit_reached")
            return
        self.allow_official_host(urlsplit(key).hostname)
        if method == "input_url":
            self.page_hosts.add(urlsplit(key).hostname)
            self.map_hosts.add(urlsplit(key).hostname)
            self.policy.allowed_hosts.add(urlsplit(key).hostname)
        metadata = clean_metadata(metadata)
        kind, score, reasons = classify(key, metadata)
        score += max([self.config["category_priorities"][c] * 2 for c in TYPE_CATEGORIES[kind]] or [0])
        reasons = [*reasons, "official_origin" if urlsplit(key).hostname in self.official else "external_origin_not_evidence"]
        exclusion = None if urlsplit(key).hostname in self.page_hosts else "non_official_host"
        record = {"url_id":uid,"run_id":self.run_id,"requested_url":url,"normalized_url":key,
                  "source_origin":source,"source_sitemap_url":sitemap if sitemap is not None else None,"discovery_method":method,
                  "lastmod":lastmod,"discovery_timestamp":origin["discovered_at"],"classification":kind,
                  "classification_stage":"preliminary","expected_categories":TYPE_CATEGORIES[kind],"relevance_score":score,"relevance_reasons":reasons,
                  "fetch_priority":score,"fetch_status":"excluded" if exclusion else "pending",
                  "exclusion_reason":exclusion,"depth":depth,"metadata":metadata or {},"redirect_chain":[]}
        self.registry.execute("INSERT INTO urls VALUES(?,?,?)", (uid,key,json.dumps(record)))
        self.registry.execute("INSERT INTO origins VALUES(?,?)", (uid,json.dumps(origin)))
        self.count += 1
        return key

    def update(self, url, **changes):
        key = normalize_url(url)
        row = self.registry.execute("SELECT payload FROM urls WHERE url=?", (key,)).fetchone()
        if row:
            r = {**json.loads(row[0]), **changes}
            self.registry.execute("UPDATE urls SET payload=? WHERE url=?", (json.dumps(r),key))

    def resource(self, url, kind):
        from research.automatic_pipeline import write_raw_http
        if time.monotonic() >= self.deadline:
            status = {"url":url,"resource_kind":kind,"target_http_status":None,"proxy_http_status":None,"status":"time_budget_exhausted"}
            self.files.append(status)
            return b"",status
        rid = hashlib.sha256((self.run_id+":"+kind+":"+url).encode()).hexdigest()
        policy = NetworkPolicy(self.map_hosts, None if kind == "robots" else self.allowed, self.resolver)
        status = {"url":url,"resource_kind":kind,"request_id":rid,"run_id":self.run_id}
        try:
            page = self.fetch(url, request_id=rid, resource_kind=kind,
                              max_bytes=self.config["max_file_bytes"], timeout_seconds=self.config["request_timeout_seconds"], network_policy=policy, direct_only=True)
        except Exception as error:
            page = getattr(error, "page", {})
            status["error"] = type(error).__name__  # never error text/credentials
        page.update(requested_url=url,run_id=self.run_id,request_id=rid,usable=False,content_status="discovery_resource")
        archive = write_raw_http(self.root, rid, page, "discovery_resource", self.run_id)
        status.update({k:page.get(k) for k in ("target_http_status", "proxy_http_status", "final_url", "attempts", "charset")})
        if kind == "sitemap":
            # HTTP-ошибки приходят из fetch_page как исключение с page["target_http_status"];
            # сетевые ошибки без статуса дают None и fallback не запускают.
            self.sitemap_http_codes.append(page.get("target_http_status"))
        status["raw_http"] = {k:archive.get(k) for k in ("sha256", "body_file", "bytes", "save_error")}
        data = page.get("raw_bytes", b"")
        if archive.get("save_error"):
            status["error"] = "raw_archive_unavailable"
        if status.get("error") or page.get("target_http_status") != 200:
            status["status"] = "unavailable"
            data = b""
        elif len(data) > self.config["max_file_bytes"]:
            status["status"] = "body_limit"
            data = b""
        else:
            status["status"] = "received_unvalidated"
        self.files.append(status)
        return data, status

    def load_robots(self, origin):
        from research.automatic_pipeline import USER_AGENT
        if origin in self.robots:
            return self.robots[origin]
        if len(self.robots) >= self.config["max_robots_origins"]:
            self.event("robots_origin_budget_exhausted", origin=origin)
            return None,"unknown"
        # Reserve before request: cycles cannot re-fetch indefinitely.
        self.robots[origin] = (None, "unknown")
        data, info = self.resource(origin + "/robots.txt", "robots")
        code = info["target_http_status"]
        state, parser = "unknown", None
        robots_state = "unknown"
        warnings = []
        if code in {404,410}:
            state = "missing_no_rules"  # policy, not a fictitious Allow directive
            robots_state = "missing_no_rules"
        elif code in {401,403}:
            state = "denied"
            robots_state = "denied"
        elif info.get("error"):
            # Только таймаут/сетевая недоступность получают blocked_by_unknown_robots; отказ
            # политики хоста, HTTP-ошибки и прочие исключения остаются fail-closed со своей меткой.
            robots_state, state = _robots_failure_state(info)
            warnings.append(f"robots fetch error: {info['error']}")
            detail = next((a.get("error_detail") for a in info.get("attempts") or []
                           if isinstance(a, dict) and a.get("error_detail")), None)
            if detail:
                warnings.append(f"robots policy: {detail}")  # уже санитизировано unsafe_error_detail
        elif info["status"] == "received_unvalidated":
            try:
                text = data.decode(info.get("charset") or "utf-8-sig", errors="strict").lstrip("\ufeff")
            except (LookupError, UnicodeError):
                text = data.decode("utf-8-sig", errors="replace")
                warnings.append("robots decode fallback to utf-8 replace")
            looks_html = bool(re.search(r"<\s*(?:!doctype|html)", text, re.I))
            looks_blocked = bool(re.search(r"captcha|target url returned error|access denied", text, re.I))
            comments_only = not any(line.split("#",1)[0].strip() for line in text.splitlines())
            if b"\x00" in data:
                state = "unknown"
                robots_state = "malformed"
                warnings.append("robots response contains NUL bytes")
            elif looks_html or looks_blocked:
                # Never treat an HTML/block page as valid robots, record malformed explicitly.
                state = "unknown"
                robots_state = "malformed"
                warnings.append("robots response looks like HTML or block page")
            else:
                parser = Robots(text, USER_AGENT)
                warnings.extend(parser.warnings)
                if comments_only:
                    state = "parsed"
                    robots_state = "parsed"
                else:
                    state = parser.parse_status
                    robots_state = parser.parse_status
                # Любая повреждённая строка делает файл malformed (fail-closed),
                # даже если часть правил распознана.
                if parser.malformed_lines:
                    state = robots_state = "malformed"
                if parser.sitemap_overflow:
                    self.event("robots_sitemap_directive_limit")
        info["status"] = "robots_"+state
        info["robots_state"] = robots_state
        if warnings:
            info["warnings"] = warnings
        if parser is not None:
            info["unknown_directives"] = parser.unknown_directives
            info["malformed_lines"] = parser.malformed_lines
            info["recognized_rules_count"] = len(parser.rules)
        self.robots[origin] = (parser, state)
        return parser, state

    def robots_block_code(self, url):
        """Код причины для URL, который allowed() отклонил (вызывать после allowed()).

        blocked_by_unknown_robots — только таймаут или сетевая недоступность robots.txt.
        Остальные отказы (бюджет, body_limit, denied, malformed, Disallow) сохраняют
        прежний код robots_blocked_or_unknown. Поведение fail-closed одинаковое.
        """
        p = urlsplit(normalize_url(url))
        origin = p.scheme+"://"+p.netloc
        _, state = self.robots.get(origin, (None, "unknown"))
        return BLOCKED_UNKNOWN_ROBOTS if state == BLOCKED_UNKNOWN_ROBOTS else "robots_blocked_or_unknown"

    def allowed(self, url):
        if time.monotonic() >= self.deadline:
            return False
        p = urlsplit(normalize_url(url))
        origin = p.scheme+"://"+p.netloc
        parser, state = self.load_robots(origin)
        # Fail-closed: повреждённый robots.txt не считается полностью разобранным,
        # даже если часть правил распознана. parser.allowed() не вызывается.
        if state == "malformed":
            return False
        if parser is not None and state in {"parsed", "partial", "unknown_directives"}:
            return parser.allowed(url)
        return state == "missing_no_rules"

    def apply_profile_path_fallback(self, suffixes, base_url=None, *, max_per_category=2):
        """Controlled post-discovery fallback for uncovered categories only.

        Neither a parsed robots.txt nor finding >=1 internal link disables
        profile_paths. Decision is made after URL Registry formation and
        evaluation of required informational category coverage: only suffixes
        targeting uncovered categories are added, skipping already-discovered
        normalized URLs, with explicit diagnostic reasons.
        """
        base = str(base_url or self.initial).rstrip("/")
        covered = set()
        existing_urls = set()
        for (payload,) in self.registry.execute("SELECT payload FROM urls"):
            r = json.loads(payload)
            existing_urls.add(r["normalized_url"])
            if r.get("exclusion_reason") == "non_official_host":
                continue
            for c in TYPE_CATEGORIES.get(r.get("classification"), []):
                covered.add(c)
        uncovered = sorted(set(CATEGORIES) - covered)
        diag = {
            "enabled": bool(self.config.get("profile_paths")),
            "covered_categories_before": sorted(covered),
            "uncovered_categories": uncovered,
            "added_urls": [],
            "skipped_existing_urls": [],
            "skipped_covered_suffixes": [],
            "skipped_unclassified_suffixes": [],
            "reason": "",
        }
        if not self.config.get("profile_paths"):
            diag["reason"] = "profile_paths_disabled_in_config"
            self.profile_fallback_diag = diag
            self.event("profile_paths_fallback", fallback_reason=diag["reason"], **{k: v for k, v in diag.items() if k != "reason"})
            return diag
        if not uncovered:
            diag["reason"] = "all_required_categories_already_covered"
            self.profile_fallback_diag = diag
            self.event("profile_paths_fallback", fallback_reason=diag["reason"], **{k: v for k, v in diag.items() if k != "reason"})
            return diag
        added_per_cat = {c: 0 for c in uncovered}
        for suffix in (suffixes or []):
            s = str(suffix or "").strip()
            if not s:
                continue
            candidate = base + (s if s.startswith("/") else "/" + s)
            try:
                norm = normalize_url(candidate)
            except (UnsafeURL, TypeError):
                continue
            if norm in existing_urls:
                diag["skipped_existing_urls"].append(norm)
                continue
            kind, _score, _reasons = classify(norm)
            targets = [c for c in TYPE_CATEGORIES.get(kind, []) if c in added_per_cat and added_per_cat[c] < max_per_category]
            if not targets:
                if not TYPE_CATEGORIES.get(kind):
                    # Неклассифицированный или неинформационный путь (/collections, /categories,
                    # /alternatives, /comparison, blog, news) не получает категорию. Прежний
                    # generic probe назначал его первой непокрытой категории по алфавиту,
                    # что для alternative давало фиктивные targets.
                    diag["skipped_unclassified_suffixes"].append(s)
                else:
                    diag["skipped_covered_suffixes"].append(s)
                continue
            fallback_kind = "uncovered_category_fallback"
            self.add(candidate, "profile_path", base)
            existing_urls.add(norm)
            diag["added_urls"].append({"url": norm, "targets": targets, "reason": fallback_kind})
            for c in targets:
                added_per_cat[c] += 1
        diag["reason"] = (
            "added_bounded_profile_paths_for_uncovered_categories"
            if diag["added_urls"]
            else "no_eligible_profile_paths_for_uncovered_categories"
        )
        self.profile_fallback_diag = diag
        self.event("profile_paths_fallback", fallback_reason=diag["reason"], **{k: v for k, v in diag.items() if k != "reason"})
        self.registry.commit()
        return diag

    def discover(self):
        p = urlsplit(self.initial)
        origin = p.scheme+"://"+p.netloc
        robots, _ = self.load_robots(origin)
        queue = [(u,0,"robots_sitemap",origin+"/robots.txt") for u in (robots.sitemaps if robots else [])]
        if self.config["standard_sitemaps"]:
            queue += [(origin+path,0,"standard_sitemap",origin) for path in ("/sitemap.xml", "/sitemap_index.xml", "/sitemap-index.xml")]
        index = 0
        while index < len(queue) and self.map_attempts < self.config["max_sitemaps"]:
            if time.monotonic() >= self.deadline:
                self.event("discovery_wall_time_budget_exhausted")
                break
            url, depth, method, source = queue[index]; index += 1
            try:
                url = normalize_url(url)
            except UnsafeURL:
                self.event("invalid_sitemap_reference"); continue
            if url in self.seen_files:
                self.event("sitemap_cycle_or_duplicate", sitemap=url, source_origin=source, discovery_method=method); continue
            if depth > self.config["max_sitemap_depth"]:
                self.event("sitemap_depth_limit", sitemap=url); continue
            self.seen_files.add(url)
            self.allow_official_host(urlsplit(url).hostname)
            if urlsplit(url).hostname not in self.map_hosts:
                self.event("sitemap_host_not_allowlisted", sitemap=url)
                self.files.append({"url":url,"resource_kind":"sitemap","status":"excluded_external_host","source_origin":source})
                continue
            if not self.allowed(url):
                self.event("robots_blocked_or_unknown", sitemap=url)
                self.files.append({"url":url,"resource_kind":"sitemap","status":"robots_blocked_or_unknown","source_origin":source})
                continue
            self.map_attempts += 1
            data, info = self.resource(url, "sitemap")
            info.update(source_origin=source,discovery_method=method,depth=depth,entries=0)
            if not data:
                continue
            try:
                for entry in sitemap_entries(data, self.config["max_uncompressed_bytes"]):
                    info["entries"] += 1
                    if entry["kind"] == "sitemap":
                        if len(queue) < self.config["max_sitemaps"] * 4:
                            queue.append((entry["loc"],depth+1,"sitemap_index",url))
                        else:
                            self.event("sitemap_queue_limit")
                    else:
                        self.add(entry["loc"],method,url,url,entry.get("lastmod"),{k:entry.get(k) for k in ("title", "changefreq", "sitemap_priority")})
                    if self.count >= self.config["max_urls"]:
                        info["status"] = "partial_registry_limit"; break
                else:
                    info["status"] = "parsed"
            except (ValueError, ET.ParseError, OSError, EOFError):
                info["status"] = "invalid_or_unsafe_xml_partial_results_retained"
        if index < len(queue):
            self.event("sitemap_count_budget_exhausted", pending=len(queue)-index)
        self._homepage_fallback(origin)
        self.registry.commit()

    def _homepage_fallback(self, origin):
        """Резервный старт по главной странице и внутренним ссылкам того же хоста.

        Запускается ТОЛЬКО если: включён флаг; robots.txt разрешает стартовый URL;
        была хотя бы одна реальная попытка запроса sitemap; все фактически
        запрошенные sitemap завершились именно HTTP 403 или 404. Пустой список
        sitemap, невозможность получить их URL, 5xx, сетевые ошибки, битый XML и
        запреты robots fallback не запускают. Ссылки проходят общие проверки
        add()/observe()/robots/редиректов/бюджетов; внешние хосты отбрасываются.
        """
        if not self.config["homepage_fallback"]:
            return
        codes = list(self.sitemap_http_codes)
        if not codes or any(c not in (403, 404) for c in codes):
            self.event("homepage_fallback_not_triggered", sitemap_codes=codes)
            return
        start = normalize_url(origin + "/")
        if not self.allowed(start):
            self.event("homepage_fallback_robots_blocked", url=start)
            return
        self.event("homepage_fallback_started", url=start, sitemap_codes=codes)
        data, info = self.resource(start, "homepage_fallback")
        if not data:
            return
        final = info.get("final_url") or start
        if urlsplit(final).hostname not in self.map_hosts:
            self.event("homepage_fallback_redirect_excluded", url=final)
            return
        parser = HTMLMetadata(self.config["max_links_per_page"])
        parser.feed(data.decode("utf-8", errors="replace"))
        for link in parser.links:
            absolute = urljoin(final, link["href"])
            if urlsplit(absolute).hostname != self.host:
                continue
            self.add(absolute, "homepage_fallback", final, metadata={"anchor": link["anchor"]}, depth=1)

    def next_url(self, attempted, expanded=False):
        if time.monotonic() >= self.deadline:
            self.event("discovery_wall_time_budget_exhausted")
            self.stop_reason = "discovery_wall_time_budget_exhausted"
            return None
        missing = {c for c in CATEGORIES if not self.checked[c]}
        prefix_counts = {}
        for done in attempted:
            key = branch_prefix(done)
            if key and key != "/":
                prefix_counts[key] = prefix_counts.get(key, 0) + 1
        def candidates():
            for (payload,) in self.registry.execute("SELECT payload FROM urls"):
                r = json.loads(payload)
                if r["fetch_status"] != "pending" or r["normalized_url"] in attempted:
                    continue
                prefix = branch_prefix(r["normalized_url"])
                if prefix and prefix != "/" and prefix_counts.get(prefix, 0) >= BRANCH_PREFIX_QUOTA:
                    continue
                kind = r.get("model_hint", r["classification"])
                coverage = len(missing.intersection(TYPE_CATEGORIES[kind])) * 25
                score = r["fetch_priority"] + coverage
                # Unknowns get a small exploration opportunity, not a fact label.
                if kind == "unknown" and missing:
                    score += 5
                    # Bounded exploration prevents all slots being consumed by
                    # known sections when opaque paths may fill remaining gaps.
                    if expanded or len(attempted) % 4 == 3:
                        score += 50
                if r["discovery_method"] == "initial_url":
                    score += 1000
                # Ключ полностью детерминирован: стартовый URL, уровень, score, затем URL.
                lead = 0 if r["discovery_method"] == "initial_url" else 1
                yield ((lead, selection_tier(r["normalized_url"]), -score, r["normalized_url"]), score, r["normalized_url"])
        best = min(candidates(), default=None)
        if best is None:
            return None
        _, score, url = best
        self.update(url, selected_score=score, selection_reasons=["deterministic_rank", "coverage_gap:"+",".join(sorted(missing)),
                    "additional_fetch_budget" if expanded else "base_fetch_budget",
                    "opaque_url_exploration_slot" if expanded or len(attempted) % 4 == 3 else "coverage_priority_slot"])
        return url

    def _register_links(self, url, final, links, method):
        """Discovery only: links become pending candidates; nothing here is evidence."""
        row = self.metadata(url)
        depth = row.get("depth", 0)
        if self.config["html_links"] and depth < self.config["max_link_depth"]:
            for link in links:
                absolute = urljoin(final, link["href"])
                self.add(absolute, method, final, metadata={"anchor": link["anchor"]}, depth=depth+1)

    def observe(self, url, page):
        if not page.get("usable"):
            self.update(url,fetch_status=page.get("content_status", "fetch_failed"),exclusion_reason=page.get("reason"))
            # Страница с загруженным HTML без текста (JS-оболочка) может указывать на разделы сайта.
            # Ссылки регистрируются как кандидаты; сама страница не становится источником.
            if is_shell_link_source(page):
                shell = HTMLMetadata(self.config["max_links_per_page"])
                shell.feed(str(page.get("html") or ""))
                self._register_links(url, page.get("final_url") or url, shell.links,
                                     "html_link_from_unusable_page")
            return
        parser = HTMLMetadata(self.config["max_links_per_page"])
        parser.feed(page.get("html") or "")
        meta = parser.meta
        final = page.get("final_url") or url
        kind, score, reasons = classify(final, meta)
        redirect_chain = []
        if final and normalize_url(final) != normalize_url(url):
            redirect_chain.append({"from": url, "to": final})
        self.update(url,fetch_status="validated",classification=kind,classification_stage="content_metadata",
                    metadata=meta,final_url=page.get("final_url"),body_sha256=page.get("body_sha256"),
                    relevance_score=score,relevance_reasons=reasons,redirect_chain=redirect_chain)
        for c in TYPE_CATEGORIES[kind]:
            self.checked[c].append(url)
        self._register_links(url, final, parser.links, "html_internal_link")
        # Canonical is an observation, NOT permission to merge versions/evidence.
        if meta.get("canonical"):
            try:
                canonical = normalize_url(urljoin(final,meta["canonical"]))
                self.update(url,observed_canonical=canonical)
                if urlsplit(canonical).hostname in self.official:
                    page["discovery_canonical"] = canonical
            except UnsafeURL:
                self.event("invalid_canonical",url_id=self.metadata(url).get("url_id"))

    def model_hints(self, callback, classifier_version="local-v1"):
        """Opt-in, caller-supplied free/local classifier. No API/library fallback."""
        batch = []
        def apply(items):
            key = hashlib.sha256(json.dumps(["discovery-v1",classifier_version,items],sort_keys=True).encode()).hexdigest()
            hit = self.registry.execute("SELECT payload FROM hints WHERE cache_key=?",(key,)).fetchone()
            try:
                if hit:
                    hints = json.loads(hit[0])
                else:
                    if self.model_batches >= self.config["max_model_batches"]:
                        return
                    self.model_batches += 1
                    hints = callback(items)
                    if not isinstance(hints,list):
                        raise ValueError("invalid_classifier_shape")
                    hints = [{"url":h.get("url"),"classification":h.get("classification")} for h in hints[:len(items)] if isinstance(h,dict)]
                    if len(json.dumps(hints))>65536:
                        raise ValueError("classifier_output_limit")
                    self.registry.execute("INSERT INTO hints VALUES(?,?)",(key,json.dumps(hints)))
                for r in hints if isinstance(hints,list) else []:
                    if isinstance(r,dict) and r.get("classification") in TYPE_CATEGORIES and r.get("url") in {i["url"] for i in items}:
                        self.update(r["url"],model_hint=r["classification"],model_hint_scope="candidate_only_not_evidence")
            except Exception:
                self.event("optional_classifier_failed")
        for (payload,) in self.registry.execute("SELECT payload FROM urls"):
            r = json.loads(payload)
            if r["classification"] == "unknown" and r["fetch_status"] == "pending":
                batch.append({"url":r["normalized_url"],"metadata":r["metadata"]})
                if len(batch) == self.config["model_batch_size"]:
                    apply(batch); batch=[]
                if self.model_batches >= self.config["max_model_batches"]:
                    break
        if batch:
            apply(batch)

    def finish(self, reason):
        # Possible duplicate groups are diagnostic only, not evidence merges.
        self.registry.execute("CREATE TABLE IF NOT EXISTS duplicate_keys(kind TEXT, value TEXT, id TEXT)")
        for uid, payload in self.registry.execute("SELECT id,payload FROM urls"):
            row = json.loads(payload)
            self.registry.execute("INSERT INTO duplicate_keys VALUES(?,?,?)", ("possible_trailing_slash",row["normalized_url"].rstrip("/"),uid))
            for key in ("observed_canonical","final_url"):
                if row.get(key):
                    self.registry.execute("INSERT INTO duplicate_keys VALUES(?,?,?)",(key,row[key],uid))
        with (self.root/"discovery-duplicate-groups.jsonl").open("w") as out:
            for kind,value,count in self.registry.execute("SELECT kind,value,COUNT(*) FROM duplicate_keys GROUP BY kind,value HAVING COUNT(*)>1"):
                # No large GROUP_CONCAT/list allocation for heavily aliased sites.
                out.write(json.dumps({"kind":kind,"url":value,"count":count,"action":"not_merged"})+"\n")
        self.registry.commit()
        with (self.root/"discovery-origins.jsonl").open("w",encoding="utf-8") as origins:
            for uid, origin in self.registry.execute("SELECT id,origin FROM origins"):
                origins.write(json.dumps({"url_id":uid,**json.loads(origin)},ensure_ascii=False)+"\n")
        registry_entries = []
        with (self.root/"discovery-urls.jsonl").open("w",encoding="utf-8") as out:
            for uid,payload in self.registry.execute("SELECT id,payload FROM urls ORDER BY url"):
                r = json.loads(payload)
                if r["fetch_status"] == "pending":
                    r["fetch_status"] = "not_selected"
                    r["exclusion_reason"] = reason
                    self.registry.execute("UPDATE urls SET payload=? WHERE id=?",(json.dumps(r),uid))
                sources = self._discovery_sources_for_id(uid)
                r["discovery_sources"] = sources
                r["origins"] = [json.loads(o[0]) for o in self.registry.execute("SELECT origin FROM origins WHERE id=? LIMIT 64",(uid,))]
                r["origins_total"] = self.registry.execute("SELECT COUNT(*) FROM origins WHERE id=?",(uid,)).fetchone()[0]
                r["all_origins_file"] = "discovery-origins.jsonl"
                out.write(json.dumps(r,ensure_ascii=False)+"\n")
                registry_entries.append({
                    "url_id": r["url_id"],
                    "normalized_url": r["normalized_url"],
                    "requested_url": r["requested_url"],
                    "final_url": r.get("final_url"),
                    "redirect_chain": r.get("redirect_chain") or [],
                    "classification": r["classification"],
                    "expected_categories": r["expected_categories"],
                    "fetch_status": r["fetch_status"],
                    "exclusion_reason": r.get("exclusion_reason"),
                    "discovery_sources": sources,
                })
        (self.root/"url-registry.json").write_text(json.dumps({
            "schema_version": 1,
            "run_id": self.run_id,
            "url_id_algorithm": "sha256(run_id + ':' + normalized_url)",
            "profile_paths_fallback": self.profile_fallback_diag,
            "entries": registry_entries,
        }, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        coverage = {c:{"candidates":0,"eligible_candidates":0,"candidate_sufficient":False,"checked_pages":[],"claim_support":[],
                       "missing":"no_confirmed_claims_yet","stop_reason":reason} for c in CATEGORIES}
        for (payload,) in self.registry.execute("SELECT payload FROM urls"):
            r = json.loads(payload)
            for c in TYPE_CATEGORIES[r["classification"]]:
                coverage[c]["candidates"] += 1
                if r.get("exclusion_reason") != "non_official_host" and r["fetch_status"] not in {"robots_blocked_or_unknown", "excluded"}:
                    coverage[c]["eligible_candidates"] += 1
                    coverage[c]["candidate_sufficient"] = True
                if r["fetch_status"] == "validated":
                    coverage[c]["checked_pages"].append(r["normalized_url"])
        (self.root/"discovery-coverage.json").write_text(json.dumps(coverage,ensure_ascii=False,indent=2)+"\n")
        (self.root/"discovery-files.json").write_text(json.dumps(self.files,ensure_ascii=False,indent=2)+"\n")
        (self.root/"discovery-config.json").write_text(json.dumps({
            **self.config,
            "profile_paths_fallback": self.profile_fallback_diag,
        },ensure_ascii=False,indent=2)+"\n")
        manifest = {
            "schema_version": 1,
            "run_id": self.run_id,
            "files": [
                "discovery-files.json",
                "url-registry.json",
                "discovery-coverage.json",
                "discovery-config.json",
                "discovery-urls.jsonl",
                "discovery-origins.jsonl",
                "discovery-events.jsonl",
            ],
            "robots": [
                {
                    "url": f.get("url"),
                    "status": f.get("status"),
                    "request_id": f.get("request_id"),
                    "raw_http": f.get("raw_http"),
                }
                for f in self.files if f.get("resource_kind") == "robots"
            ],
            "sitemaps": [
                {
                    "url": f.get("url"),
                    "status": f.get("status"),
                    "discovery_method": f.get("discovery_method"),
                    "entries": f.get("entries", 0),
                    "request_id": f.get("request_id"),
                    "raw_http": f.get("raw_http"),
                }
                for f in self.files if f.get("resource_kind") == "sitemap"
            ],
        }
        (self.root/"discovery-manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
        self.events.close()
        self.registry.commit()
        self.registry.close()


def record_claim_coverage(root, claims, dossier_claims=None):
    """Called only after existing quote validator. Does not confer semantic approval."""
    path = root/"discovery-coverage.json"
    if not path.exists():
        return
    coverage = json.loads(path.read_text())
    claim_ids = {(c.get("category"),c.get("statement")):c.get("id") for c in (dossier_claims or [])}
    for claim in claims:
        category = claim.get("category")
        if category not in coverage:
            continue
        for span in claim.get("evidence_spans") or []:
            if span.get("url_id"):
                coverage[category]["claim_support"].append({"statement":claim.get("statement"),
                    "url_id":span["url_id"],"material_id":span.get("material_id"),"claim_id":claim_ids.get((category,claim.get("statement"))),"status":"quote_matched_not_semantic_approval"})
        if coverage[category]["claim_support"]:
            coverage[category]["missing"] = "semantic_fact_check_still_required"
    path.write_text(json.dumps(coverage,ensure_ascii=False,indent=2)+"\n")
