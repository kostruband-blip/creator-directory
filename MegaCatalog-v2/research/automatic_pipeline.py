from __future__ import annotations
import re as _re_slug
def _clean_item_slug(slug: str, item_name: str) -> str:
    if _re_slug.fullmatch(r'[0-9a-f]{20}', str(slug or '')):
        s = _re_slug.sub(r'[^a-z0-9]+', '-', str(item_name or '').lower()).strip('-')
        if s:
            return s
    return slug


import argparse
import json
import os
import re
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
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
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
    req = urllib.request.Request(
        ("https://" + "r" + "." + "jina" + "." + "ai" + "/") + target_url,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return raw

def _jina_fallback(target_url: str) -> str:
    return re.sub(r"\s+", " ", _jina_fallback_raw(target_url)).strip()


def fetch_page(url: str, *args, **kwargs):
    """Получение страницы с разграничением целевого и прокси-статуса.

    Блок B: результат фиксирует, через какой путь получена страница
    (direct / fallback), HTTP-статус целевого URL и HTTP-статус прокси.
    Успешный ответ прокси НЕ маскирует ошибку целевого URL — статусы
    записываются независимо.

    target_status инициализируется ДО try: короткий успешный прямой
    ответ (<1200 chars, без исключения) также переходит к fallback, и
    в этом случае target_status берётся из прямого результата
    (http_status / target_http_status). Иначе — UnboundLocalError.
    """
    target_status = None
    try:
        res = _fetch_page_direct(url, *args, **kwargs)
        txt = res.get("text", "") if isinstance(res, dict) else (res if isinstance(res, str) else "")
        if len(txt) >= 1200:
            res.setdefault("via", "direct")
            res.setdefault("target_http_status", 200)
            res.setdefault("proxy_http_status", None)
            return res
        # Короткий успешный прямой ответ — сохраняем реальный HTTP-статус
        # целевого URL перед переходом к fallback.
        if isinstance(res, dict):
            direct_status = res.get("http_status")
            if not isinstance(direct_status, int):
                direct_status = res.get("target_http_status")
            if isinstance(direct_status, int):
                target_status = direct_status
        else:
            # Строковый прямой ответ — HTTP 200.
            target_status = 200
    except Exception as first_err:
        # Запоминаем цель-статус из исключения (HTTPError носит code).
        code = getattr(first_err, "code", None)
        if isinstance(code, int):
            target_status = code
        elif first_err is not None:
            import re as _re
            _m = _re.search(r"\b(4\d{2}|5\d{2})\b", str(first_err))
            if _m:
                target_status = int(_m.group(1))
    raw_text = _jina_fallback_raw(url)
    text = re.sub(r"\s+", " ", raw_text).strip()
    return {
        "url": url,
        "final_url": url,
        # Контракт результата fetch_page (Block B): direct и fallback
        # возвращают одинаковую структуру. http_status — HTTP-статус
        # соединения, через которое получен контент (fallback — 200 от
        # прокси). target_http_status — HTTP-статус исходного сайта,
        # proxy_http_status — HTTP-статус fallback-сервиса. Статусы
        # разграничены: успешный ответ прокси не маскирует ошибку
        # целевого URL.
        "status": 200,
        "http_status": 200,
        "content_type": "text/plain; charset=utf-8",
        "text": text,
        "raw_text": raw_text,
        "text_length": len(text),
        # Блок B: разграничение статусов.
        "via": "fallback",
        "target_http_status": target_status,
        "proxy_http_status": 200,
    }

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


def process_one(enable_discovery=False):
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
        discovery_report = None
        # Discovery (Sitemap + Internal Links + Official Resources) —
        # расширенное обнаружение URL. Открыт по флагу, чтобы не
        # изменить устройство базового цикла; discovery-URL проходят
        # через тот же fetch → classify_page → raw_sources контур,
        # т.е. они становятся Evidence только после проверки
        # содержимого. Наличие URL в Sitemap само по себе не является
        # Evidence.
        if enable_discovery:
            from discovery.discovery_engine import DiscoveryEngine
            base_url = urls[0] if urls and urls[0] else None
            if base_url:
                try:
                    engine = DiscoveryEngine(
                        base_url, fetch_page, max_pages=30,
                    )
                    discover_report = engine.run()
                    discovery_report = {
                        "sitemaps_found": discover_report.sitemaps_found,
                        "sitemaps_processed": discover_report.sitemaps_processed,
                        "urls_from_sitemap": discover_report.urls_from_sitemap,
                        "urls_from_internal_links": discover_report.urls_from_internal_links,
                        "urls_from_official_resources": discover_report.urls_from_official_resources,
                        "unique_urls": discover_report.unique_urls,
                        "duplicates": discover_report.duplicates,
                        "pages_checked": discover_report.pages_checked,
                        "pages_success": discover_report.pages_success,
                        "sources": len(engine.sources),
                        "errors": discover_report.errors,
                    }
                    # discovered URL, не попавшие в базовый цикл
                    seen_urls = set()
                    for u in urls:
                        if u:
                            from discovery.url_inventory import normalize_url
                            seen_urls.add(normalize_url(u)[0])
                    for source in engine.sources:
                        norm = normalize_url(source.url)[0]
                        if norm in seen_urls or not source.usable:
                            continue
                        seen_urls.add(norm)
                        urls.append(source.url)
                except Exception as discovery_exc:
                    # Discovery-ошибка не прерывает базовую цепочку:
                    # диагностика сохраняется, базовые URL обработаны.
                    discovery_report = {
                        "enabled": True,
                        "error": str(discovery_exc),
                    }

        for index, url in enumerate(urls):
            if not url:
                continue
            try:
                page = fetch_page(url)
                # Блок B: валидация содержимого страницы перед формированием
                # источников. soft-404 и generic shell НЕ добавляются в
                # raw_sources и snippets — цитаты из них не могут быть
                # доказательствами. Решение о пригодности принимается по
                # результату classify_page(), а не только по HTTP-статусу:
                # proxy_http_status=200 (fallback) не доказывает, что
                # исходная страница существует и пригодна. Статусы цели и
                # прокси сохраняются раздельно.
                from research.content_validator import classify_page
                validation = classify_page(page)
                if not validation["usable"]:
                    # Непригодная страница отбрасывается ДО формирования
                    # raw_sources и snippets. Диагностика сохраняется,
                    # обработка остальных источников продолжается.
                    fetch_results.append({
                        "requested_url": url,
                        "final_url": page.get("url") or url,
                        "content_status": validation["content_status"],
                        "status": validation["content_status"],
                        "via": page.get("via", "direct"),
                        "http_status": page.get("http_status"),
                        "target_http_status": validation["target_http_status"],
                        "proxy_http_status": validation["proxy_http_status"],
                        "text_length": page.get("text_length", 0),
                        "reason": validation["reason"],
                    })
                    continue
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
                    # Контракт результата fetch_page: единая структура для
                    # direct/fallback. http_status — статус соединения,
                    # через которое получен контент; target/proxy — статусы
                    # исходного сайта и fallback-сервиса (разграничены).
                    "via": page.get("via", "direct"),
                    "http_status": page.get("http_status"),
                    "target_http_status": page.get("target_http_status"),
                    "proxy_http_status": page.get("proxy_http_status"),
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
            "discovery": discovery_report,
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
    process_parser = sub.add_parser("process-one", help="Fetch queued candidate sources and create a pending Stage 4 dossier")
    process_parser.add_argument("--discovery", action="store_true",
                                help="Enable Sitemap/Internal-Link/Official-Resource Discovery")
    sub.add_parser("stats", help="Show local candidate queue statistics")
    args = parser.parse_args()

    if args.command == "discover":
        discover(args.source, args.id)
        return 0
    if args.command == "process-one":
        return process_one(enable_discovery=getattr(args, "discovery", False))
    if args.command == "stats":
        print(json.dumps(CandidateQueue().stats(), ensure_ascii=False, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
