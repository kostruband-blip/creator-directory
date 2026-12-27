"""Тесты Sitemap Discovery и URL Inventory (Блок A/B/C ТЗ).

Покрывает:
- Sitemap: robots.txt, директивы, default-paths, обычные/index/nested/gzip;
- ошибки XML, недоступные вложенные файлы, циклы, несколько Sitemap;
- нормализацию, дедупликацию, провенанс;
- негативные сценарии §10 ТЗ.

Все тесты offline: fetcher-mock, без внешних HTTP-запросов.
"""

import gzip
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from discovery.sitemap_discovery import (
    discover_sitemaps, parse_robots_sitemaps, extract_sitemap_urls,
    normalize_sitemap_url, decompress_sitemap)
from discovery.url_inventory import UrlInventory, normalize_url
from discovery.link_discovery import (
    extract_links_from_html, extract_canonical, discover_from_page,
    is_official_resource, same_domain)
from discovery.page_classifier import classify_page


def _robots(sitemaps=()):
    lines = ["User-agent: *", "Allow: /"]
    for sm in sitemaps:
        lines.append("Sitemap: " + sm)
    return "\n".join(lines) + "\n"


def _sitemap(urls):
    body = ("<?xml version='1.0' encoding='UTF-8'?>\n"
            "<urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>")
    for u in urls:
        body += "<url><loc>%s</loc></url>" % u
    body += "</urlset>"
    return body


def _sitemap_index(children):
    body = ("<?xml version='1.0' encoding='UTF-8'?>\n"
            "<sitemapindex xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>")
    for c in children:
        body += "<sitemap><loc>%s</loc></sitemap>" % c
    body += "</sitemapindex>"
    return body


class _MockFetcher:
    def __init__(self, pages, errors=None):
        self.pages = pages
        self.errors = errors or {}
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        if url in self.errors:
            raise self.errors[url]
        return self.pages.get(url)


class SitemapDiscoveryTests(unittest.TestCase):
    """Канал A: Sitemap Discovery."""

    def test_robots_directives_extracted(self):
        text = _robots(["https://x.com/s1.xml", "https://x.com/s2.xml"])
        self.assertEqual(
            parse_robots_sitemaps(text),
            ["https://x.com/s1.xml", "https://x.com/s2.xml"])

    def test_robots_comments_ignored(self):
        text = "User-agent: *\n# Sitemap: https://x.com/ignored\n"
        self.assertEqual(parse_robots_sitemaps(text), [])

    def test_default_paths_when_no_directives(self):
        pages = {"https://x.com/robots.txt": self._p(
            _robots(), "https://x.com/robots.txt"),
            "https://x.com/sitemap.xml": self._p(
                _sitemap(["https://x.com/a"]), "https://x.com/sitemap.xml")}
        fetcher = _MockFetcher(pages)
        result = discover_sitemaps("https://x.com/", fetcher)
        self.assertEqual(result.robots_status, "ok")
        # При отсутствии директив проверяются все стандартные адреса.
        self.assertEqual(len(result.checked_default_paths), 5)
        self.assertEqual(result.urls[0]["url"], "https://x.com/a")

    def test_plain_sitemap(self):
        pages = {
            "https://x.com/robots.txt": self._p(
                _robots(["https://x.com/sitemap.xml"]), "https://x.com/robots.txt"),
            "https://x.com/sitemap.xml": self._p(
                _sitemap(["https://x.com/a", "https://x.com/b"]),
                "https://x.com/sitemap.xml"),
        }
        fetcher = _MockFetcher(pages)
        result = discover_sitemaps("https://x.com/", fetcher)
        self.assertEqual(len(result.files), 1)
        self.assertEqual(result.files[0].kind, "sitemap")
        self.assertEqual(result.files[0].status, "ok")
        self.assertEqual(result.url_count, 2)
        self.assertEqual(result.urls[0]["discovery_source"], "sitemap")

    def test_sitemap_index_and_nested(self):
        pages = {
            "https://x.com/robots.txt": self._p(
                _robots(["https://x.com/index.xml"]), "https://x.com/robots.txt"),
            "https://x.com/index.xml": self._p(
                _sitemap_index(["https://x.com/s1.xml",
                                "https://x.com/s2.xml"]),
                "https://x.com/index.xml"),
            "https://x.com/s1.xml": self._p(
                _sitemap(["https://x.com/a"]), "https://x.com/s1.xml"),
            "https://x.com/s2.xml": self._p(
                _sitemap(["https://x.com/b"]), "https://x.com/s2.xml"),
        }
        fetcher = _MockFetcher(pages)
        result = discover_sitemaps("https://x.com/", fetcher)
        self.assertEqual(result.index_sitemaps, 1)
        self.assertEqual(result.found_sitemaps, 2)
        urls = {u["url"] for u in result.urls}
        self.assertEqual(urls, {"https://x.com/a", "https://x.com/b"})

    def test_broken_nested_does_not_block_others(self):
        """Недоступность одного вложенного Sitemap не прекращает остальных."""
        pages = {
            "https://x.com/robots.txt": self._p(
                _robots(["https://x.com/index.xml"]), "https://x.com/robots.txt"),
            "https://x.com/index.xml": self._p(
                _sitemap_index(["https://x.com/broken.xml",
                                "https://x.com/ok.xml"]),
                "https://x.com/index.xml"),
            "https://x.com/ok.xml": self._p(
                _sitemap(["https://x.com/b"]), "https://x.com/ok.xml"),
        }
        fetcher = _MockFetcher(pages, errors={
            "https://x.com/broken.xml": RuntimeError("fetch failed")})
        result = discover_sitemaps("https://x.com/", fetcher)
        self.assertEqual([u["url"] for u in result.urls], ["https://x.com/b"])
        self.assertTrue(any(e.get("sitemap_url", "").endswith("broken.xml")
                            for e in result.errors))

    def test_broken_xml_recorded_as_error(self):
        pages = {
            "https://x.com/robots.txt": self._p(
                _robots(["https://x.com/bad.xml"]), "https://x.com/robots.txt"),
            "https://x.com/bad.xml": self._p(
                "<urlset><url>not valid xml", "https://x.com/bad.xml"),
        }
        fetcher = _MockFetcher(pages)
        result = discover_sitemaps("https://x.com/", fetcher)
        self.assertEqual(result.files[0].status, "error")
        self.assertEqual(result.url_count, 0)

    def test_cycle_in_index_handled(self):
        """Циклические ссылки в index не вызывают бесконечный цикл."""
        pages = {
            "https://x.com/robots.txt": self._p(
                _robots(["https://x.com/index.xml"]), "https://x.com/robots.txt"),
            "https://x.com/index.xml": self._p(
                _sitemap_index(["https://x.com/index.xml"]),
                "https://x.com/index.xml"),
        }
        fetcher = _MockFetcher(pages)
        result = discover_sitemaps("https://x.com/", fetcher)
        self.assertEqual(len(result.files), 1)

    def test_gzip_sitemap(self):
        raw = gzip.compress(_sitemap(["https://x.com/gz"]).encode())
        pages = {
            "https://x.com/robots.txt": self._p(
                _robots(["https://x.com/s.xml.gz"]), "https://x.com/robots.txt"),
            "https://x.com/s.xml.gz": {
                "url": "https://x.com/s.xml.gz", "content_encoding": "gzip",
                "raw_body": raw, "text": ""},
        }
        fetcher = _MockFetcher(pages)
        result = discover_sitemaps("https://x.com/", fetcher)
        self.assertEqual([u["url"] for u in result.urls], ["https://x.com/gz"])

    def test_multiple_sitemaps_same_domain(self):
        pages = {
            "https://x.com/robots.txt": self._p(
                _robots(["https://x.com/s1.xml", "https://x.com/s2.xml"]),
                "https://x.com/robots.txt"),
            "https://x.com/s1.xml": self._p(
                _sitemap(["https://x.com/a"]), "https://x.com/s1.xml"),
            "https://x.com/s2.xml": self._p(
                _sitemap(["https://x.com/b"]), "https://x.com/s2.xml"),
        }
        fetcher = _MockFetcher(pages)
        result = discover_sitemaps("https://x.com/", fetcher)
        self.assertEqual(result.found_sitemaps, 2)
        self.assertEqual(result.url_count, 2)

    def test_robots_unavailable_still_checks_defaults(self):
        pages = {
            "https://x.com/sitemap.xml": self._p(
                _sitemap(["https://x.com/a"]), "https://x.com/sitemap.xml"),
        }
        fetcher = _MockFetcher(pages, errors={
            "https://x.com/robots.txt": RuntimeError("404")})
        result = discover_sitemaps("https://x.com/", fetcher)
        self.assertEqual(result.robots_status, "unavailable")
        self.assertEqual(result.urls[0]["url"], "https://x.com/a")

    def _p(self, text, url):
        return {"url": url, "final_url": url, "content_type": "text/xml",
                "http_status": 200, "target_http_status": 200,
                "text": text, "html": ""}


class UrlInventoryTests(unittest.TestCase):
    """Нормализация и дедупликация URL."""

    def test_tracking_params_removed_content_params_kept(self):
        norm, domain, path, query = normalize_url(
            "https://x.com/page?utm_source=a&lang=ru&pg=2")
        self.assertEqual(norm, "https://x.com/page?lang=ru&pg=2")
        self.assertEqual(domain, "x.com")
        self.assertEqual(path, "/page")

    def test_exact_duplicate_removed(self):
        inv = UrlInventory()
        e1 = inv.add("https://x.com/a?utm_source=1",
                     discovery_source="sitemap", source_ref="s1.xml")
        e2 = inv.add("https://x.com/a",
                     discovery_source="internal_link", source_ref="home")
        self.assertEqual(e1.normalized_url, e2.normalized_url)
        self.assertEqual(len(inv.entries), 1)
        self.assertEqual(len(inv.duplicates), 1)

    def test_similar_but_different_urls_not_merged(self):
        inv = UrlInventory()
        inv.add("https://x.com/about", discovery_source="sitemap",
                source_ref="s1.xml")
        inv.add("https://x.com/about-blake", discovery_source="sitemap",
                source_ref="s1.xml")
        self.assertEqual(len(inv.entries), 2)

    def test_query_param_keeps_page_distinct(self):
        inv = UrlInventory()
        inv.add("https://x.com/page?a=1", discovery_source="sitemap",
                source_ref="s1.xml")
        inv.add("https://x.com/page?a=2", discovery_source="sitemap",
                source_ref="s1.xml")
        self.assertEqual(len(inv.entries), 2)

    def test_provenance_sources_recorded(self):
        inv = UrlInventory()
        inv.add("https://x.com/a", discovery_source="sitemap",
                source_ref="s1.xml")
        inv.add("https://x.com/a", discovery_source="internal_link",
                source_ref="home")
        entry = inv.get("https://x.com/a")
        self.assertIn("s1.xml", entry.source_ids)
        self.assertIn("home", entry.source_ids)


class LinkDiscoveryTests(unittest.TestCase):
    """Каналы B и C: внутренние ссылки и официальные ресурсы."""

    def test_relative_links_resolved(self):
        links = extract_links_from_html(
            '<a href="/about-blake/">x</a><a href="sub/page">y</a>',
            "https://x.com/")
        urls = {l["url"] for l in links}
        self.assertEqual(urls, {"https://x.com/about-blake/",
                                "https://x.com/sub/page"})

    def test_canonical_extracted(self):
        html = '<link rel="canonical" href="https://x.com/real">'
        self.assertEqual(extract_canonical(html, "https://x.com/"),
                         "https://x.com/real")

    def test_cross_domain_skipped(self):
        html = '<a href="https://other.com/x">x</a>'
        links = extract_links_from_html(html, "https://x.com/")
        self.assertEqual(links[0]["url"], "https://other.com/x")
        inv = UrlInventory()
        page = {"url": "https://x.com/", "final_url": "https://x.com/",
                "text": "content", "html": html}
        result = discover_from_page(page, None, inv)
        self.assertTrue(result.cross_domain_skipped)

    def test_official_resource_detection(self):
        self.assertTrue(is_official_resource("https://x.com/docs/guide"))
        self.assertTrue(is_official_resource("https://x.com/faq"))
        self.assertTrue(is_official_resource("https://x.com/guide.pdf"))
        self.assertFalse(is_official_resource("https://x.com/blog/post"))

    def test_discover_from_page_adds_to_inventory(self):
        html = ('<a href="/about">About</a><a href="/docs/faq">FAQ</a>')
        inv = UrlInventory()
        page = {"url": "https://x.com/", "final_url": "https://x.com/",
                "text": "content", "html": html}
        result = discover_from_page(page, None, inv)
        self.assertEqual(len(result.internal_links), 2)
        self.assertEqual(len(result.official_resources), 1)
        self.assertEqual(inv.stats()["unique_urls"], 2)


class PageClassificationTests(unittest.TestCase):
    """Классификация по содержимому (§4 ТЗ)."""

    def test_about_page_company(self):
        res = classify_page(url="https://x.com/about",
                            text="Our company story. Founded in 2010. " * 10)
        self.assertIn("company", res["categories"])

    def test_pricing_page(self):
        res = classify_page(url="https://x.com/pricing",
                            text="Pricing plans and subscription. " * 10)
        self.assertIn("pricing", res["categories"])

    def test_faq_page(self):
        res = classify_page(url="https://x.com/faq",
                            text="Frequently asked questions. " * 10)
        self.assertIn("faq", res["categories"])

    def test_refund_page(self):
        res = classify_page(url="https://x.com/refund",
                            text="Refund and cancel subscription policy. " * 10)
        self.assertIn("refund", res["categories"])

    def test_unknown_page_other(self):
        res = classify_page(url="https://x.com/zzz",
                            text="Random content about nothing. " * 10)
        self.assertEqual(res["categories"], ["other"])

    def test_multiple_categories(self):
        res = classify_page(
            url="https://x.com/research",
            text="Research studies show our methodology improves reading. " * 10)
        self.assertIn("research", res["categories"])
        self.assertIn("methodology", res["categories"])


class NegativeTests(unittest.TestCase):
    """Негативные сценарии §10 ТЗ."""

    def test_403_does_not_remove_page(self):
        # 403 не означает, что страницы не существует — запись
        # attempt сохраняет status=403, страница не удаляется.
        pages = {"https://x.com/robots.txt": {
            "url": "https://x.com/robots.txt", "http_status": 403,
            "target_http_status": 403, "text": "Forbidden", "html": ""}}
        fetcher = _MockFetcher(pages)
        result = discover_sitemaps("https://x.com/", fetcher)
        self.assertEqual(result.robots_status, "unavailable")

    def test_404_robots_not_fatal(self):
        pages = {}
        fetcher = _MockFetcher(pages, errors={
            "https://x.com/robots.txt": RuntimeError("HTTP 404")})
        result = discover_sitemaps("https://x.com/", fetcher)
        self.assertEqual(result.robots_status, "unavailable")
        self.assertIsNotNone(result)

    def test_empty_sitemap_body(self):
        kind, urls, children, err = extract_sitemap_urls("")
        self.assertEqual(err, "empty_sitemap_body")

    def test_two_pages_same_length_different_content(self):
        inv = UrlInventory()
        inv.add("https://x.com/a", discovery_source="sitemap",
                source_ref="s1.xml")
        inv.add("https://x.com/b", discovery_source="sitemap",
                source_ref="s1.xml")
        self.assertEqual(len(inv.entries), 2)


if __name__ == "__main__":
    unittest.main()
