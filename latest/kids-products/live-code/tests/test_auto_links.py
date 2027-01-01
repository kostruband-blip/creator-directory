"""Evidence Recovery — Fix #4: автообнаружение ссылок.

qustodio six-cards-03: главная страница содержит навигацию (Pricing / Plans /
Support), но фиксированные suffix-URL попадали в SPA-заглушку (57.8 КБ),
пока реальные страницы лежали под языковым префиксом. Фикс: парсинг
`<a href>` с главной, фильтр по ключевым словам, только HTTP/HTTPS,
относительные ссылки разрешаются, посторонние домены отбрасываются,
ограничение количества URL/fetch, дедупликация.

Защита от ложного PASS: найденная ссылка НЕ считается доказательством
доступности — claim строится только из успешно fetched и проверенной
подстроки страницы (pages), поэтому страница-заглушка (fetch-failed или
пустой текст) не может подтвердить claim.

Тесты чистые: `_extract_discoverable_links` — чистая функция;
`_collect_candidate_urls` — регрессионная проверка старого контракта.
"""

import sys
import unittest
from pathlib import Path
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


class ExtractDiscoverableLinksTests(unittest.TestCase):
    def test_relative_links_resolved(self) -> None:
        links = _extract_discoverable_links(HTML_PAGE, BASE)
        self.assertIn(urljoin(BASE, "/en/pricing/"), links)
        self.assertIn("https://www.qustodio.com/en/plans", links)

    def test_only_http_https(self) -> None:
        links = _extract_discoverable_links(HTML_PAGE, BASE)
        for link in links:
            self.assertIn(link.split("//")[0], ("http:", "https:"))
        self.assertNotIn("mailto:info@qustodio.com", links)
        self.assertNotIn("javascript:void(0)", links)

    def test_foreign_domains_excluded(self) -> None:
        links = _extract_discoverable_links(HTML_PAGE, BASE)
        self.assertNotIn("https://evil.example.com/pricing", links)
        for link in links:
            self.assertIn("qustodio.com", link)

    def test_keyword_filter(self) -> None:
        links = _extract_discoverable_links(HTML_PAGE, BASE)
        # Ключевые слова: pricing/plans/support — проходят
        self.assertTrue(any("pricing" in l for l in links))
        self.assertTrue(any("plans" in l for l in links))
        self.assertTrue(any("support" in l for l in links))
        # Нерелевантные страницы — нет
        self.assertFalse(any("/about" in l for l in links))
        self.assertFalse(any("/blog" in l for l in links))

    def test_deduplication(self) -> None:
        links = _extract_discoverable_links(HTML_PAGE, BASE)
        # /en/pricing/ и /en/pricing — один URL
        pricing = [l for l in links if "/pricing" in l]
        self.assertEqual(len(pricing), 1)

    def test_max_links_cap(self) -> None:
        many = "".join(f'<a href="/en/pricing/{i}">P{i}</a>' for i in range(50))
        links = _extract_discoverable_links(many, BASE)
        self.assertLessEqual(len(links), MAX_AUTO_DISCOVERED_URLS)

    def test_cap_constant_is_reasonable(self) -> None:
        self.assertLessEqual(MAX_AUTO_DISCOVERED_URLS, 12)
        self.assertLessEqual(MAX_TOTAL_FETCH, 24)

    def test_empty_or_bad_html(self) -> None:
        self.assertEqual(_extract_discoverable_links("", BASE), [])
        self.assertEqual(_extract_discoverable_links("<div>no links</div>", BASE), [])


class CollectCandidateUrlsRegressionTests(unittest.TestCase):
    """Старый контракт `_collect_candidate_urls` не нарушается."""

    def test_profile_suffixes_still_collected(self) -> None:
        item = {"url": "https://example.org/", "name": "Example"}
        record = {"tg": None, "extra_urls": []}
        urls = _collect_candidate_urls(item, record)
        self.assertEqual(urls[0], "https://example.org/")
        # saas-профиль по умолчанию: /pricing и /docs
        self.assertIn("https://example.org/pricing", urls)
        self.assertIn("https://example.org/docs", urls)

    def test_same_domain_extra_urls_collected_and_external_tg_not(self) -> None:
        # Активный сбор: только официальный домен. Telegram-вход не попадает в кандидаты.
        item = {"url": "https://example.org/", "name": "Example"}
        record = {"tg": "https://t.me/example", "extra_urls": ["https://example.org/faq"]}
        urls = _collect_candidate_urls(item, record)
        self.assertNotIn("https://t.me/example", urls)
        self.assertIn("https://example.org/faq", urls)


if __name__ == "__main__":
    unittest.main()
