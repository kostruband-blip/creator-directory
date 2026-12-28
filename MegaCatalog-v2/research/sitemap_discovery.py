"""Bounded official-page discovery. Candidate hints are never claim evidence.

SQLite keeps the full bounded registry off the Python heap; XML is iterparsed,
clearing completed entries. All HTTP is delegated to shared Fetch/raw archive.
"""
import gzip
import functools
import hashlib
import heapq
import io
import json
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from research.discovery_safety import NetworkPolicy, UnsafeURL, normalize_url

CATEGORIES = ("capability", "pricing", "limit", "audience", "alternative", "caveat")
TYPE_CATEGORIES = {
    "homepage": ["capability", "audience"], "product_overview": ["capability", "audience"],
    "features": ["capability"], "pricing": ["pricing", "limit"], "plans": ["pricing", "limit"],
    "limits": ["limit", "caveat"], "faq": ["limit", "pricing", "caveat"],
    "documentation": ["capability", "limit"], "help_center": ["limit", "caveat"],
    "integrations": ["capability"], "alternatives": ["alternative"], "comparison": ["alternative"],
    "audience": ["audience"], "use_cases": ["audience", "capability"],
    "security": ["caveat"], "terms": ["caveat", "limit"], "privacy": ["caveat"],
    "blog": [], "news": [], "careers": [], "community": [], "other": [], "unknown": [],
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
    "community": r"community|forum",
}
DEFAULTS = {
    "enabled": False, "max_sitemaps": 32, "max_sitemap_depth": 4,
    "max_file_bytes": 4_000_000, "max_uncompressed_bytes": 16_000_000,
    "max_urls": 100_000, "base_fetch_budget": 16, "additional_fetch_budget": 8,
    "max_link_depth": 2, "max_links_per_page": 200, "external_sitemap_hosts": [],
    "official_hosts": [], "category_priorities": {}, "model_batch_size": 20,
    "max_model_batches": 0, "html_links": True, "max_elapsed_seconds": 180,
    "standard_sitemaps": True, "profile_paths": True, "input_urls": True,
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
    """RFC-style longest applicable agent/rule matching; Allow wins equal length."""
    def __init__(self, text, agent):
        self.sitemaps, self.sitemap_overflow, groups = [], False, []
        agents, rules, has_rules = [], [], False
        for line in text.lstrip("\ufeff").splitlines():
            line = line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (v.strip() for v in line.split(":", 1))
            key = key.lower()
            if key == "sitemap":
                if len(self.sitemaps) < 1000:
                    self.sitemaps.append(value)
                else:
                    self.sitemap_overflow = True
            elif key == "user-agent":
                if has_rules:
                    groups.append((agents, rules)); agents, rules, has_rules = [], [], False
                agents.append(value.lower())
            elif key in {"allow", "disallow"} and agents:
                has_rules = True
                if value:
                    rules.append((key == "allow", value))
        groups.append((agents, rules))
        specificity = lambda names: max([len(n) for n in names if n != "*" and n in agent.lower()] or ([0] if "*" in names else [-1]))
        best = max([specificity(names) for names, _ in groups] or [-1])
        self.rules = [rule for names, rules in groups if best >= 0 and specificity(names) == best for rule in rules]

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
        self.events = (root / "discovery-events.jsonl").open("x", encoding="utf-8")
        self.seen_files = set()
        self.map_attempts = 0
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

    def metadata(self, url):
        try:
            key = normalize_url(url)
        except UnsafeURL:
            return {}
        row = self.registry.execute("SELECT payload FROM urls WHERE url=?", (key,)).fetchone()
        if not row:
            return {}
        record = json.loads(row[0])
        return {k:record.get(k) for k in ("url_id", "discovery_method", "source_sitemap_url", "source_origin", "depth")}

    def add(self, url, method, source, sitemap=None, lastmod=None, metadata=None, depth=0):
        try:
            key = normalize_url(url)
        except (UnsafeURL, TypeError):
            # Do not persist possibly credential-bearing raw input.
            self.event("unsafe_or_invalid_url", source_method=method)
            return
        uid = hashlib.sha256((self.run_id + ":" + key).encode()).hexdigest()
        origin = {"requested_url":url,"discovery_method":method,"source_origin":source,"source_sitemap_url":sitemap}
        exists = self.registry.execute("SELECT payload FROM urls WHERE id=?", (uid,)).fetchone()
        if exists:
            self.registry.execute("INSERT OR IGNORE INTO origins VALUES(?,?)", (uid,json.dumps(origin)))
            self.event("exact_normalized_duplicate", url_id=uid)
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
                  "source_origin":source,"source_sitemap_url":sitemap,"discovery_method":method,
                  "lastmod":lastmod,"discovery_timestamp":now(),"classification":kind,
                  "classification_stage":"preliminary","expected_categories":TYPE_CATEGORIES[kind],"relevance_score":score,"relevance_reasons":reasons,
                  "fetch_priority":score,"fetch_status":"excluded" if exclusion else "pending",
                  "exclusion_reason":exclusion,"depth":depth,"metadata":metadata or {}}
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
        if code in {404,410}:
            state = "missing_no_rules"  # policy, not a fictitious Allow directive
        elif code in {401,403}:
            state = "denied"
        elif info["status"] == "received_unvalidated":
            try:
                text = data.decode(info.get("charset") or "utf-8-sig", errors="strict").lstrip("\ufeff")
            except (LookupError, UnicodeError):
                text = data.decode("utf-8-sig", errors="replace")
            comments_only = not any(line.split("#",1)[0].strip() for line in text.splitlines())
            if b"\x00" not in data and not re.search(r"<\s*(?:!doctype|html)|captcha|target url returned error|access denied", text, re.I) and (comments_only or re.search(r"(?im)^\s*(?:user-agent|sitemap)\s*:", text)):
                parser, state = Robots(text, USER_AGENT), "parsed"
                if parser.sitemap_overflow:
                    self.event("robots_sitemap_directive_limit")
        info["status"] = "robots_"+state
        self.robots[origin] = (parser, state)
        return parser, state

    def allowed(self, url):
        if time.monotonic() >= self.deadline:
            return False
        p = urlsplit(normalize_url(url))
        origin = p.scheme+"://"+p.netloc
        parser, state = self.load_robots(origin)
        return parser.allowed(url) if parser else state == "missing_no_rules"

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
        self.registry.commit()

    def next_url(self, attempted, expanded=False):
        if time.monotonic() >= self.deadline:
            self.event("discovery_wall_time_budget_exhausted")
            self.stop_reason = "discovery_wall_time_budget_exhausted"
            return None
        missing = {c for c in CATEGORIES if not self.checked[c]}
        def candidates():
            for (payload,) in self.registry.execute("SELECT payload FROM urls"):
                r = json.loads(payload)
                if r["fetch_status"] != "pending" or r["normalized_url"] in attempted:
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
                yield (score, r["normalized_url"])
        best = heapq.nlargest(1, candidates())
        if not best:
            return None
        score, url = best[0]
        self.update(url, selected_score=score, selection_reasons=["deterministic_rank", "coverage_gap:"+",".join(sorted(missing)),
                    "additional_fetch_budget" if expanded else "base_fetch_budget",
                    "opaque_url_exploration_slot" if expanded or len(attempted) % 4 == 3 else "coverage_priority_slot"])
        return url

    def observe(self, url, page):
        if not page.get("usable"):
            self.update(url,fetch_status=page.get("content_status", "fetch_failed"),exclusion_reason=page.get("reason"))
            return
        parser = HTMLMetadata(self.config["max_links_per_page"])
        parser.feed(page.get("html") or "")
        meta = parser.meta
        final = page.get("final_url") or url
        kind, score, reasons = classify(final, meta)
        self.update(url,fetch_status="validated",classification=kind,classification_stage="content_metadata",
                    metadata=meta,final_url=page.get("final_url"),body_sha256=page.get("body_sha256"),relevance_score=score,relevance_reasons=reasons)
        for c in TYPE_CATEGORIES[kind]:
            self.checked[c].append(url)
        row = self.metadata(url)
        depth = row.get("depth",0)
        if self.config["html_links"] and depth < self.config["max_link_depth"]:
            for link in parser.links:
                absolute = urljoin(final,link["href"])
                self.add(absolute,"html_internal_link",final,metadata={"anchor":link["anchor"]},depth=depth+1)
        # Canonical is an observation, NOT permission to merge versions/evidence.
        if meta.get("canonical"):
            try:
                canonical = normalize_url(urljoin(final,meta["canonical"]))
                self.update(url,observed_canonical=canonical)
                if urlsplit(canonical).hostname in self.official:
                    page["discovery_canonical"] = canonical
            except UnsafeURL:
                self.event("invalid_canonical",url_id=row.get("url_id"))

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
        with (self.root/"discovery-urls.jsonl").open("w",encoding="utf-8") as out:
            for uid,payload in self.registry.execute("SELECT id,payload FROM urls ORDER BY url"):
                r = json.loads(payload)
                if r["fetch_status"] == "pending":
                    r["fetch_status"] = "not_selected"
                    r["exclusion_reason"] = reason
                    self.registry.execute("UPDATE urls SET payload=? WHERE id=?",(json.dumps(r),uid))
                r["origins"] = [json.loads(o[0]) for o in self.registry.execute("SELECT origin FROM origins WHERE id=? LIMIT 64",(uid,))]
                r["origins_total"] = self.registry.execute("SELECT COUNT(*) FROM origins WHERE id=?",(uid,)).fetchone()[0]
                r["all_origins_file"] = "discovery-origins.jsonl"
                out.write(json.dumps(r,ensure_ascii=False)+"\n")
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
        (self.root/"discovery-config.json").write_text(json.dumps(self.config,ensure_ascii=False,indent=2)+"\n")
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
