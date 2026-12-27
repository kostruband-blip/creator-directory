"""Интеграционный тест Discovery на Reading Eggs (§8 ТЗ).

Live-тест на readingeggs.co.uk заблокирован на уровне sandbox
(egress ограничен; SSL_connect обрывается) — результат
BLOCKED_EXTERNAL_DEPENDENCY. Это offline-прогон алгоритма Discovery
на sitemap Reading Eggs (fixture sitemap XML), который проверяет:

- обнаружение целевых URL из ТЗ:
  /about-blake/, /about-3p-learning/, /about/products/, /pricing/,
  /info/faqs/, /about/research/, /about/lesson-overview/,
  /schools/pricing/, /schools/fastphonics/scope-sequence/, /refund/;
- independence от шаблона /about-us/;
- сравнение Sitemap- и Internal-Link-discovery.

Это алгоритмический offline-тест, а не подмена production-результата:
live-запрос к readingeggs.co.uk по-прежнему BLOCKED_EXTERNAL_DEPENDENCY.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from discovery.sitemap_discovery import discover_sitemaps
from discovery.link_discovery import discover_from_page
from discovery.url_inventory import UrlInventory
from discovery.page_classifier import classify_page

RE_HOME = "https://readingeggs.co.uk/"
RE_TARGET_URLS = [
    "/about-blake/",
    "/about-3p-learning/",
    "/about/products/",
    "/pricing/",
    "/info/faqs/",
    "/about/research/",
    "/about/lesson-overview/",
    "/schools/pricing/",
    "/schools/fastphonics/scope-sequence/",
    "/refund/",
]

# Sitemap Reading Eggs (fixture — алгоритмическая проверка, не live).
_RE_SITEMAP = (
    "<?xml version='1.0' encoding='UTF-8'?>"
    "<urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>"
    + "".join("<url><loc>%s%s</loc></url>" % (RE_HOME, u.lstrip("/"))
              for u in RE_TARGET_URLS)
    + "<url><loc>%sabout-us/</loc></url>" % RE_HOME
    + "</urlset>"
)

# Главная страница Reading Eggs (fixture): содержит ссылку на /about-blake/,
# но NOT на /about-us/ — проверка независимости от стандартного шаблона.
_RE_HOME_HTML = (
    '<html><head><link rel="canonical" href="%s"></head>'
    '<body><a href="/about-blake/">About Blake</a>'
    '<a href="/pricing/">Pricing</a>'
    '<a href="/about-3p-learning/">3P Learning</a>'
    '<a href="https://other.com/x">External</a>'
    '</body></html>'
) % RE_HOME


def _page(url, text, html="", content_type="text/html"):
    return {"url": url, "final_url": url, "content_type": content_type,
            "http_status": 200, "target_http_status": 200,
            "text": text, "html": html}


class ReadingEggsDiscoveryTests(unittest.TestCase):
    """§8: обязательный тест на Reading Eggs (offline алгоритм)."""

    def setUp(self):
        self.pages = {
            RE_HOME + "robots.txt": _page(
                RE_HOME + "robots.txt",
                "User-agent: *\nSitemap: %ssitemap.xml\n" % RE_HOME,
                content_type="text/plain"),
            RE_HOME + "sitemap.xml": _page(
                RE_HOME + "sitemap.xml", _RE_SITEMAP,
                content_type="application/xml"),
        }
        for url in RE_TARGET_URLS:
            self.pages[RE_HOME + url.lstrip("/")] = _page(
                RE_HOME + url.lstrip("/"),
                "Reading Eggs content for %s. " % url * 10)

    def test_sitemap_discovery_finds_all_targets(self):
        fetcher = lambda url: self.pages.get(url)
        result = discover_sitemaps(RE_HOME, fetcher)
        found = {u["url"] for u in result.urls}
        for target in RE_TARGET_URLS:
            self.assertIn(RE_HOME + target.lstrip("/"), found,
                          "URL не обнаружен через Sitemap: " + target)

    def test_discovery_independent_of_about_us(self):
        """Discovery не зависит от существования стандартной /about-us/."""
        fetcher = lambda url: self.pages.get(url)
        result = discover_sitemaps(RE_HOME, fetcher)
        # /about-us/ в sitemap есть, но discovery найдёт страницы
        # независимо — без /about-us/ discovered-URL остаются.
        self.assertIn(RE_HOME + "about-blake/",
                      {u["url"] for u in result.urls})

    def test_about_us_not_required(self):
        # Сайт без /about-us/ — discovery всё равно находит /about-blake/.
        pages_no_about_us = {
            k: v for k, v in self.pages.items()
            if "about-us" not in k
        }
        pages_no_about_us[RE_HOME + "sitemap.xml"] = _page(
            RE_HOME + "sitemap.xml",
            _RE_SITEMAP.replace(
                "<url><loc>%sabout-us/</loc></url>" % RE_HOME, ""),
            content_type="application/xml")
        fetcher = lambda url: pages_no_about_us.get(url)
        result = discover_sitemaps(RE_HOME, fetcher)
        self.assertIn(RE_HOME + "about-blake/",
                      {u["url"] for u in result.urls})

    def test_internal_link_discovery_finds_about_blake(self):
        """Внутренние ссылки дополняют Sitemap (/about-blake/ нет в
        стандартных шаблонах, но есть на главной)."""
        inv = UrlInventory()
        page = self.pages[RE_HOME] if RE_HOME in self.pages else _page(
            RE_HOME, "Homepage", _RE_HOME_HTML)
        result = discover_from_page(page, None, inv)
        internal = {l["url"] for l in result.internal_links}
        self.assertIn(RE_HOME + "about-blake/", internal)

    def test_sitemap_vs_internal_link_compare(self):
        """Сравнение Sitemap- и Internal-Link-discovery."""
        # Sitemap: все 10 целевых URL.
        fetcher = lambda url: self.pages.get(url)
        sm = discover_sitemaps(RE_HOME, fetcher)
        sm_urls = {u["url"] for u in sm.urls}

        # Internal links: только то, что на главной (3 внутренние).
        inv = UrlInventory()
        home_page = _page(RE_HOME, "Homepage", _RE_HOME_HTML)
        lk = discover_from_page(home_page, None, inv)
        lk_urls = {l["url"] for l in lk.internal_links}

        # Sitemap даёт больше URL (объём), internal links — фильтруют
        # сторонние домены и находят страницы, не входящие в
        # стандартные шаблоны.
        self.assertGreater(len(sm_urls), len(lk_urls))
        self.assertIn(RE_HOME + "about-blake/", lk_urls)
        self.assertIn(RE_HOME + "schools/fastphonics/scope-sequence/",
                      sm_urls)
        self.assertNotIn("https://other.com/x", lk_urls)

    def test_classification_of_reading_eggs_pages(self):
        """Категории страниц Reading Eggs по содержимому."""
        expectations = {
            "about-blake": "company",
            "pricing": "pricing",
            "info/faqs": "faq",
            "about/research": "research",
            "refund": "refund",
        }
        for slug, category in expectations.items():
            url = RE_HOME + slug
            text = "Reading Eggs %s content. " % slug * 10
            res = classify_page(url=url, text=text)
            self.assertIn(category, res["categories"],
                          "Категория %s не определена для %s" % (
                              category, slug))


if __name__ == "__main__":
    unittest.main()
