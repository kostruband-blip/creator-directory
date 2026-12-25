"""Evidence Recovery Fix #4 (P0): автообнаружение ссылок — HTML + Markdown.

qustodio six-cards-03: главная содержит навигацию (Pricing/Plans/Support),
но фиксированные suffix-URL попадали в SPA-заглушку. Фикс: парсинг
<a href> (HTML) и [text](url) (Markdown), фильтр по ключевым словам,
относительные ссылки, защита от чужих доменов, лимиты, дедупликация.

Защита от ложного PASS: найденная ссылка НЕ считается доказательством
доступности — claim строится только из успешно fetched страницы.

Тесты чистые: `_extract_discoverable_links` — чистая функция; безопасность
URL (`_is_url_safe`) проверяется отдельно в test_url_safety.py с mock DNS.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.gemini_pipeline import (
    MAX_AUTO_DISCOVERED_URLS,
    MAX_TOTAL_FETCH,
    _collect_candidate_urls,
    _extract_discoverable_links,
)

BASE = "https://www.qustodio.com/en/"

HTML_PAGE = f"""
<html><body>
<nav>
  <a href="/en/pricing/">Pricing</a>
  <a href="/en/plans">Plans</a>
  <a href="https://www.qustodio.com/en/support/">Support</a>
  <a href="https://evil.example.com/pricing">Bad domain</a>
  <a href="javascript:void(0)">JS</a>
  <a href="mailto:info@qustodio.com">Mail</a>
  <a href="https://www.qustodio.com/en/pricing/">Duplicate pricing</a>
  <a href="/en/about">About</a>
  <a href="/en/blog">Blog</a>
</nav>
</body></html>
"""

MARKDOWN_PAGE = f"""
[Pricing](/en/pricing/)
[Plans](https://www.qustodio.com/en/plans)
[Bad](https://evil.example.com/pricing)
[About](/en/about)
"""


class ExtractDiscoverableLinksTests(unittest.TestCase):
    def setUp(self) -> None:
        # Безопасность URL проверяется отдельно (mock, чтобы тест был чистым)
        patcher = mock.patch("research.gemini_pipeline._is_url_safe", return_value=True)
        self._mock = patcher.start()
        self.addCleanup(patcher.stop)

    def _urls(self, page: str) -> list[str]:
        return [d["url"] for d in _extract_discoverable_links(page, BASE)]

    def test_html_relative_links_resolved(self) -> None:
        urls = self._urls(HTML_PAGE)
        self.assertIn(urljoin(BASE, "/en/pricing/"), urls)
        self.assertIn("https://www.qustodio.com/en/plans", urls)

    def test_markdown_links_discovered(self) -> None:
        urls = self._urls(MARKDOWN_PAGE)
        self.assertIn(urljoin(BASE, "/en/pricing/"), urls)
        self.assertIn("https://www.qustodio.com/en/plans", urls)

    def test_returns_dicts_with_url_text_reason(self) -> None:
        links = _extract_discoverable_links(HTML_PAGE, BASE)
        for item in links:
            self.assertEqual(set(item.keys()), {"url", "text", "reason"})
            self.assertIsInstance(item["url"], str)
            self.assertIsInstance(item["text"], str)
            self.assertIsInstance(item["reason"], str)

    def test_only_http_https(self) -> None:
        urls = self._urls(HTML_PAGE)
        for link in urls:
            self.assertIn(link.split("//")[0], ("http:", "https:"))
        self.assertNotIn("mailto:info@qustodio.com", urls)

    def test_foreign_domains_excluded(self) -> None:
        urls = self._urls(HTML_PAGE)
        self.assertNotIn("https://evil.example.com/pricing", urls)
        for link in urls:
            self.assertIn("qustodio.com", link)

    def test_keyword_filter(self) -> None:
        urls = self._urls(HTML_PAGE)
        self.assertTrue(any("pricing" in l for l in urls))
        self.assertTrue(any("plans" in l for l in urls))
        self.assertTrue(any("support" in l for l in urls))
        self.assertFalse(any("/about" in l for l in urls))
        self.assertFalse(any("/blog" in l for l in urls))

    def test_deduplication(self) -> None:
        urls = self._urls(HTML_PAGE)
        pricing = [l for l in urls if "/pricing" in l]
        self.assertEqual(len(pricing), 1)

    def test_max_links_cap(self) -> None:
        many = "".join(f'<a href="/en/pricing/{i}">P{i}</a>' for i in range(50))
        urls = self._urls(many)
        self.assertLessEqual(len(urls), MAX_AUTO_DISCOVERED_URLS)

    def test_cap_constant_is_reasonable(self) -> None:
        self.assertLessEqual(MAX_AUTO_DISCOVERED_URLS, 12)
        self.assertLessEqual(MAX_TOTAL_FETCH, 24)

    def test_empty_or_bad_html(self) -> None:
        self.assertEqual(_extract_discoverable_links("", BASE), [])
        self.assertEqual(_extract_discoverable_links("<div>no links</div>", BASE), [])

    def test_url_with_params_and_anchor(self) -> None:
        page = '<a href="/en/pricing?plan=annual#top">Pricing</a>'
        urls = self._urls(page)
        self.assertEqual(len(urls), 1)
        self.assertIn("plan=annual", urls[0])


class CollectCandidateUrlsRegressionTests(unittest.TestCase):
    """Старый контракт `_collect_candidate_urls` не нарушается."""

    def test_profile_suffixes_still_collected(self) -> None:
        item = {"url": "https://example.org/", "name": "Example"}
        record = {"tg": None, "extra_urls": []}
        urls = _collect_candidate_urls(item, record)
        self.assertEqual(urls[0], "https://example.org/")
        self.assertIn("https://example.org/pricing", urls)
        self.assertIn("https://example.org/docs", urls)

    def test_extra_urls_and_tg_still_collected(self) -> None:
        item = {"url": "https://example.org/", "name": "Example"}
        record = {"tg": "https://t.me/example", "extra_urls": ["https://example.org/faq"]}
        urls = _collect_candidate_urls(item, record)
        self.assertIn("https://t.me/example", urls)
        self.assertIn("https://example.org/faq", urls)


if __name__ == "__main__":
    unittest.main()
