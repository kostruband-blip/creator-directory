"""Discovery Orchestrator — сквозной прогон Discovery.

Интеграция с production-цепочкой:
Discovery → URL Inventory → Fetch → Content Validation →
Page Classification → Source Registry → Evidence Extraction →
Claim Verification → Quality Gate.

Не создаёт параллельный Discovery: все обнаруженные URL идут через
единый UrlInventory, а Source Registry сохраняет контракт existing
Source (research.research_engine.build_source_record).

Наличие URL в Sitemap само по себе не является Evidence — страница
должна пройти fetch → content validation → classification, и
созданный Source должен иметь проверяемую связь с полученным
содержимым (content_hash / source_version_id).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from discovery.sitemap_discovery import discover_sitemaps
from discovery.link_discovery import discover_from_page, is_official_resource
from discovery.url_inventory import UrlInventory, normalize_url
from discovery.fetch_attempts import AttemptLog, FetchAttempt
from discovery.page_classifier import classify_page, CATEGORIES


@dataclass
class SourceRecord:
    """Source Registry — запись источника с провенансом."""

    source_id: str
    url: str
    final_url: str
    domain: str
    path: str
    discovery_source: str
    discovery_ref: str
    category: str  # page category (company/pricing/...)
    content_hash: str
    source_version_id: str
    text_length: int
    fetch_attempt_id: str
    usable: bool
    content_status: str

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class DiscoveryReport:
    """Отчёт полноты Discovery (§6 ТЗ)."""

    homepage: str
    sitemaps_found: int = 0
    sitemaps_processed: int = 0
    urls_from_sitemap: int = 0
    urls_from_internal_links: int = 0
    urls_from_official_resources: int = 0
    unique_urls: int = 0
    pages_checked: int = 0
    pages_success: int = 0
    status_403: int = 0
    status_404: int = 0
    status_429: int = 0
    status_5xx: int = 0
    fallback_count: int = 0
    irrelevant_results: int = 0
    duplicates: int = 0
    unverified_urls: int = 0
    sources: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    notes: list = field(default_factory=list)


class DiscoveryEngine:
    """Сквозной Discovery для одного домена/продукта."""

    def __init__(self, homepage: str, fetch: callable, *,
                 max_pages: int = 50,
                 follow_internal_links: bool = True,
                 save_dir: str = None):
        self.homepage = homepage
        self.fetch = fetch
        self.max_pages = max_pages
        self.follow_internal_links = follow_internal_links
        self.save_dir = save_dir
        self.inventory = UrlInventory()
        self.attempts = AttemptLog()
        self.sources: list = []
        self.report = DiscoveryReport(homepage=homepage)

    def run(self) -> DiscoveryReport:
        """Сквозной прогон: Sitemap → Inventory → Fetch → Validation →
        Classification → Source Registry."""
        # 1. Канал A: Sitemap Discovery.
        sitemap_result = discover_sitemaps(
            self.homepage, self.fetch, save_dir=self.save_dir,
        )
        self.report.sitemaps_found = len(sitemap_result.files)
        self.report.sitemaps_processed = len(
            [f for f in sitemap_result.files if f.status == "ok"])
        self.report.urls_from_sitemap = len(sitemap_result.urls)

        # 2. Запись URL из Sitemap в инвентарь.
        self.inventory.add_batch(sitemap_result.urls)

        # 3. Канал B/C: внутренние ссылки с главной страницы.
        homepage_fetch = self.fetch(self.homepage)
        homepage_attempt = self.attempts.add_from_page(
            request_id="req-home",
            requested_url=self.homepage,
            page=homepage_fetch,
        )
        homepage_ok = homepage_fetch and (
            homepage_fetch.get("http_status") == 200
            or homepage_fetch.get("target_http_status") == 200)
        if homepage_ok:
            self.report.pages_checked += 1
            self.report.pages_success += 1

        if self.follow_internal_links and homepage_ok:
            link_result = discover_from_page(
                homepage_fetch, self.fetch, self.inventory,
            )
            self.report.urls_from_internal_links = len(
                link_result.internal_links)
            self.report.urls_from_official_resources = len(
                link_result.official_resources)

        # 4. Уникальные URL после нормализации.
        self.report.unique_urls = len(self.inventory.entries)
        self.report.duplicates = len(self.inventory.duplicates)

        # 5. Fetch + validation + classification для каждого URL.
        checked = 0
        for entry in list(self.inventory.entries.values()):
            if checked >= self.max_pages:
                self.report.unverified_urls = len(
                    self.inventory.entries) - checked
                break
            checked += 1
            page = self.fetch(entry.normalized_url)
            attempt = self.attempts.add_from_page(
                request_id="req-%d" % checked,
                requested_url=entry.normalized_url,
                page=page,
            )
            self.report.pages_checked += 1
            status = page.get("http_status") or page.get("target_http_status")
            if isinstance(status, int):
                if status == 403:
                    self.report.status_403 += 1
                elif status == 404:
                    self.report.status_404 += 1
                elif status == 429:
                    self.report.status_429 += 1
                elif status >= 500:
                    self.report.status_5xx += 1
            if attempt.fallback_attempted:
                self.report.fallback_count += 1
            if page and page.get("text") and len(page.get("text", "")) >= 100:
                self.report.pages_success += 1

            # Content validation + classification + source registry.
            if page and page.get("text") and len(page.get("text", "")) >= 100:
                classification = classify_page(
                    url=entry.normalized_url,
                    title=str(page.get("html", ""))[:0],
                    text=page.get("text", ""),
                )
                categories = classification["categories"]
                # source_type: official для страниц домена продукта.
                source_id = "src-%04d" % (len(self.sources) + 1)
                content_hash = attempt.content_hash or "unknown"
                source_version_id = "ver-%s" % (
                    content_hash.split(":")[-1][:12] if content_hash
                    else "unknown")
                self.sources.append(SourceRecord(
                    source_id=source_id,
                    url=entry.normalized_url,
                    final_url=page.get("final_url")
                    or page.get("url") or entry.normalized_url,
                    domain=entry.domain,
                    path=entry.path,
                    discovery_source=entry.discovery_source,
                    discovery_ref=entry.source_ref,
                    category=categories[0] if categories else "other",
                    content_hash=content_hash,
                    source_version_id=source_version_id,
                    text_length=len(page.get("text", "")),
                    fetch_attempt_id=attempt.request_id,
                    usable=True,
                    content_status="valid_content",
                ))
            else:
                self.report.irrelevant_results += 1

        self.report.sources = [s.to_dict() for s in self.sources]
        return self.report

    def to_dict(self) -> dict:
        return {
            "report": dict(self.report.__dict__),
            "inventory_stats": self.inventory.stats(),
            "attempts_stats": self.attempts.stats(),
            "sources": self.report.sources,
        }
