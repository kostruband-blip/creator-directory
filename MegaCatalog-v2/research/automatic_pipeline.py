from __future__ import annotations
import re as _re_slug
def _clean_item_slug(slug: str, item_name: str) -> str:
    if _re_slug.fullmatch(r'[0-9a-f]{20}', str(slug or '')):
        s = _re_slug.sub(r'[^a-z0-9]+', '-', str(item_name or '').lower()).strip('-')
        if s:
            return s
    return slug


import argparse
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

from discovery.candidate_queue import CandidateQueue
from research.research_engine import build_dossier, export_store_bundle, write_dossier

MAX_BYTES = 1_500_000
TIMEOUT = 20
USER_AGENT = "MegaCatalog-v2-ResearchCollector/1.0"

# --- Evidence Recovery Fix #4 (P0): защита загрузчика от SSRF / redirect ---
# Запрет на обращение к localhost, private/link-local/multicast/reserved IP
# и переход на чужой домен. Проверка домена после каждого redirect.
MAX_REDIRECTS = 5


def _is_forbidden_ip(ip_str: str) -> bool:
    """IP считать запрещённым, если не глобально бродируемый
    (localhost, private, link-local, multicast, reserved, unspecified)
    или не распарсился. Мультикаст запрещён явно (is_global для мультикста
    может быть True, но он не допустим для загрузчика)."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (not ip.is_global) or ip.is_multicast


def _resolve_public_ip(hostname: str, port: int) -> str:
    """Resolve once, reject any non-public answer, and return the exact IP to pin."""
    if not hostname:
        raise ValueError("Missing hostname")
    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, OSError) as exc:
        raise ValueError("DNS resolution failed: " + hostname) from exc
    addresses = sorted({info[4][0] for info in infos})
    if not addresses:
        raise ValueError("DNS returned no addresses: " + hostname)
    if any(_is_forbidden_ip(address) for address in addresses):
        raise ValueError("DNS resolved to a non-public IP: " + hostname)
    return addresses[0]


def _check_hostname_ips(hostname: str) -> bool:
    """Compatibility predicate. Actual requests use _resolve_public_ip at connect time."""
    try:
        _resolve_public_ip(hostname, 443)
        return True
    except ValueError:
        return False


def _pinned_connection_class(ip_address: str, use_tls: bool):
    base = http.client.HTTPSConnection if use_tls else http.client.HTTPConnection

    class _PinnedConnection(base):
        def connect(self):
            if self._tunnel_host:
                raise OSError("Proxy tunnels are disabled for pinned fetches")
            sock = socket.create_connection(
                (ip_address, self.port), self.timeout, self.source_address
            )
            if use_tls:
                context = self._context or ssl.create_default_context()
                self.sock = context.wrap_socket(sock, server_hostname=self.host)
            else:
                self.sock = sock

    return _PinnedConnection


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        parsed = urlparse(req.full_url)
        ip_address = _resolve_public_ip(parsed.hostname, parsed.port or 80)
        return self.do_open(_pinned_connection_class(ip_address, False), req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self):
        super().__init__(context=ssl.create_default_context(), check_hostname=True)

    def https_open(self, req):
        parsed = urlparse(req.full_url)
        ip_address = _resolve_public_ip(parsed.hostname, parsed.port or 443)
        return self.do_open(
            _pinned_connection_class(ip_address, True),
            req,
            context=self._context,
            check_hostname=self._check_hostname,
        )


def _is_url_safe(url: str, allowed_host: str | None = None) -> bool:
    """Проверка безопасности URL: HTTP/HTTPS, наличие host, доменная граница
    (не подстрока), запрет localhost, проверка IP (SSRF), IPv4/IPv6."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    host_no_www = host.removeprefix("www.")
    if (host_no_www == "localhost"
            or host_no_www.endswith(".localhost")
            or host_no_www.endswith(".localdomain")
            or host_no_www.endswith(".local")):
        return False
    if allowed_host:
        ah = allowed_host.lower().removeprefix("www.")
        if host_no_www != ah and not host_no_www.endswith("." + ah):
            return False
    return _check_hostname_ips(host)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Проверяет каждую перенаправленную строку: домен не должен выходить за
    границу allowed_host, IP должен быть допустим, лимит количества redirect."""

    def __init__(self, allowed_host: str, max_redirects: int = MAX_REDIRECTS):
        super().__init__()
        self._allowed_host = allowed_host
        self._max = max_redirects
        self._count = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self._count += 1
        if self._count > self._max:
            raise urllib.error.HTTPError(newurl, code, "too many redirects", headers, fp)
        if not _is_url_safe(newurl, self._allowed_host):
            raise urllib.error.HTTPError(newurl, code, "redirect to forbidden URL", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "svg"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            value = re.sub(r"\s+", " ", data).strip()
            if value:
                self.parts.append(value)


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def safe_filename(value):
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-.")[:80] or "candidate"


def _fetch_page_direct(url):
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Only absolute HTTP(S) URLs are allowed: " + url)
    # Fix #4 (P0): проверка безопасности исходного URL (SSRF, домен, IP).
    allowed_host = parsed.hostname
    if not _is_url_safe(url, allowed_host):
        raise ValueError("URL rejected by safety check: " + url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})
    # Disable environment proxies: the pinned connection must reach the validated IP.
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _PinnedHTTPHandler(),
        _PinnedHTTPSHandler(),
        _SafeRedirectHandler(allowed_host),
    )
    with opener.open(request, timeout=TIMEOUT) as response:
        final_url = response.geturl()
        content_type = response.headers.get_content_type()
        if content_type not in {"text/html", "application/xhtml+xml", "text/plain"}:
            raise ValueError("Unsupported content type for " + url + ": " + content_type)
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Page exceeds collection limit: " + url)
        charset = response.headers.get_content_charset() or "utf-8"
        body = data.decode(charset, errors="replace")
    if content_type == "text/plain":
        text = re.sub(r"\s+", " ", body).strip()
    else:
        parser = TextExtractor()
        parser.feed(body)
        text = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    return {
        "url": final_url,
        "content_type": content_type,
        "http_status": 200,
        "text": text[:12000],
        "text_length": len(text),
        "html": body if content_type != "text/plain" else "",
    }



def _jina_fallback_raw(target_url: str) -> str:
    # A remote fetch proxy resolves target_url outside this process. We cannot
    # pin or verify the actual destination IP, so fail closed.
    raise RuntimeError("Remote Jina fallback disabled: destination IP cannot be pinned")



def _jina_fallback(target_url: str) -> str:
    return re.sub(r"\s+", " ", _jina_fallback_raw(target_url)).strip()


def fetch_page(url: str, *args, **kwargs):
    # No remote proxy fallback: all network fetches use the pinned transport.
    # Short pages remain valid fetch results; they are not silently re-fetched elsewhere.
    return _fetch_page_direct(url, *args, **kwargs)


def app_data_root():
    if os.environ.get("MC_DATA"):
        return Path(os.environ["MC_DATA"]) / "research"
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        raise RuntimeError("LOCALAPPDATA is not set; refusing to write into the repository")
    return Path(base) / "MegaCatalog-v2" / "research"


def discover(source_path, candidate_id):
    from discovery.discovery_collector import collect_one
    result = collect_one(source_path, candidate_id)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


def process_one():
    queue = CandidateQueue()
    item = queue.claim_next()
    if item is None:
        print("QUEUE_EMPTY")
        return 0
    cid = item["candidate_id"]
    try:
        record = item.get("discovered_data", {}).get("source_record", {})
        item_id = record.get("id") or safe_filename(cid)
        item_name = item.get("name") or record.get("name") or item_id
        urls = [item.get("url")]
        tg = record.get("tg")
        if tg and tg not in urls:
            urls.append(tg)

        fetched_at = utc_now()
        raw_sources = []
        fetch_results = []
        for index, url in enumerate(urls):
            if not url:
                continue
            try:
                page = fetch_page(url)
                excerpt = page["text"][:1200].strip()
                snippets = []
                if len(excerpt) >= 10:
                    snippets.append({
                        "excerpt": excerpt,
                        "locator": "HTML text extraction; beginning of visible page text",
                    })
                host = urlparse(page["url"]).netloc.lower()
                raw_sources.append({
                    "url": page["url"],
                    "type": "official",
                    "publisher": host,
                    "publishedAt": None,
                    "context": "Public webpage fetched by the local MegaCatalog discovery runner.",
                    "snippets": snippets,
                })
                fetch_results.append({
                    "requested_url": url,
                    "final_url": page["url"],
                    "http_status": page["http_status"],
                    "content_type": page["content_type"],
                    "text_length": page["text_length"],
                    "excerpt_captured": bool(snippets),
                })
            except Exception as exc:
                fetch_results.append({"requested_url": url, "error": str(exc)})

        dossier = build_dossier(
            item_id=item_id,
            item_name=item_name,
            item_kind="ai_service",
            raw_sources=raw_sources,
            candidate_claims=[],
            fetched_at=fetched_at,
            review_after=(datetime.now(timezone.utc).date() + timedelta(days=30)).isoformat(),
            ai_quota=0,
            ai_requested=False,
        )
        bundle = export_store_bundle(dossier)
        root = app_data_root() / safe_filename(item_id)
        root.mkdir(parents=True, exist_ok=True)
        dossier_path = root / "stage4-dossier.json"
        bundle_path = root / "evidence-store-bundle.json"
        report_path = root / "collection-report.json"
        if dossier_path.exists() or bundle_path.exists() or report_path.exists():
            raise FileExistsError("Output already exists; refusing to overwrite: " + str(root))
        write_dossier(dossier_path, dossier)
        bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report = {
            "candidate_id": cid,
            "item_id": item_id,
            "fetched_at": fetched_at,
            "fetch_results": fetch_results,
            "dossier_path": str(dossier_path),
            "bundle_path": str(bundle_path),
            "claim_count": len(dossier["candidateClaims"]),
            "evidence_count": len(dossier["evidence"]),
            "missing_sections": dossier["evidenceCoverage"]["missingSections"],
            "publishable": dossier["publishable"],
            "verification": "pending_only",
        }
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        status = "needs_review"
        queue.set_status(cid, status, error=None)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        try:
            queue.set_status(cid, "failed", error=str(exc))
        except Exception:
            pass
        print("PROCESSING_FAILED: " + repr(exc), file=sys.stderr)
        return 1


def main():
    parser = argparse.ArgumentParser(description="MegaCatalog local discovery and Stage 4 runner")
    sub = parser.add_subparsers(dest="command", required=True)
    discover_parser = sub.add_parser("discover", help="Read one record from the legacy source and enqueue it")
    discover_parser.add_argument("--source", required=True)
    discover_parser.add_argument("--id", required=True)
    sub.add_parser("process-one", help="Fetch queued candidate sources and create a pending Stage 4 dossier")
    sub.add_parser("stats", help="Show local candidate queue statistics")
    args = parser.parse_args()

    if args.command == "discover":
        discover(args.source, args.id)
        return 0
    if args.command == "process-one":
        return process_one()
    if args.command == "stats":
        print(json.dumps(CandidateQueue().stats(), ensure_ascii=False, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
