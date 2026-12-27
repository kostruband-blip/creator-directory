"""Тесты Дефекта 1 для research/gemini_pipeline.py.

Аудит 2026-12-27-kids-6-check-05: fetch-цикл gemini_pipeline должен
- фильтровать статические ассеты ДО загрузки (Mystery Science
  orders_controller-*.js),
- дедупликировать по каноническому final_url + content hash без
  заголовков метаданных прокси (Khan Academy Kids: 21 запись с одним
  final_url → один источник, записываемый в source-materials.json).
"""

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.content_validator import is_static_asset
from research.gemini_pipeline import _gemini_dedup_key


class StaticAssetFilterTests(unittest.TestCase):
    """Дефект 1.2: статические ассеты фильтруются до загрузки."""

    def test_js_controller_is_static_asset(self):
        # Mystery Science: orders_controller-*.js.
        url = "https://mystery-science.example/static/js/orders_controller-abc123.js"
        self.assertTrue(is_static_asset(url))

    def test_common_asset_extensions(self):
        for url in (
            "https://x.example/app.js",
            "https://x.example/style.css",
            "https://x.example/img/photo.png",
            "https://x.example/img/photo.jpg",
            "https://x.example/img/photo.jpeg",
            "https://x.example/img/photo.webp",
            "https://x.example/img/logo.svg",
            "https://x.example/img/anim.gif",
            "https://x.example/fonts/font.woff",
            "https://x.example/fonts/font.woff2",
        ):
            self.assertTrue(is_static_asset(url), url)

    def test_static_asset_paths(self):
        for url in (
            "https://x.example/raw/upload/photo.png",
            "https://x.example/_next/static/chunks/main.js",
        ):
            self.assertTrue(is_static_asset(url), url)

    def test_normal_pages_are_not_static_assets(self):
        for url in (
            "https://x.example/pricing",
            "https://x.example/pricing/",
            "https://x.example/about.html",
            "https://x.example/",
        ):
            self.assertFalse(is_static_asset(url), url)


class GeminiDedupKeyTests(unittest.TestCase):
    """Дефект 1.3: dedup по каноническому final_url + хэш без прокси-заголовков."""

    def _page(self, text, final_url, url="https://req.example/"):
        return {"url": url, "final_url": final_url, "text": text}

    def test_same_final_url_same_content_same_key(self):
        text = "Содержательный текст страницы. " * 40
        pa = self._page(text, "https://kids.example/page")
        pb = self._page(text, "https://kids.example/page")
        self.assertEqual(_gemini_dedup_key(pa, "https://a.example/"),
                         _gemini_dedup_key(pb, "https://b.example/"))

    def test_proxy_headers_do_not_change_hash(self):
        # Khan Academy Kids: один canonical final_url, текст отличается
        # только заголовками метаданных прокси.
        text = "Содержательный текст страницы. " * 40
        pa = self._page(text, "https://www.khanacademy.org/kids")
        pb = self._page(
            "URL Source: https://www.khanacademy.org/kids\n"
            "Markdown Content:\n" + text,
            "https://www.khanacademy.org/kids",
        )
        ka = _gemini_dedup_key(pa, "https://a.example/")
        kb = _gemini_dedup_key(pb, "https://b.example/")
        self.assertEqual(ka[0], kb[0])
        self.assertEqual(ka[1], kb[1])

    def test_different_content_different_hash(self):
        pa = self._page("Текст один. " * 20, "https://x.example/page")
        pb = self._page("Текст два. " * 20, "https://x.example/page")
        ka = _gemini_dedup_key(pa, "https://a.example/")
        kb = _gemini_dedup_key(pb, "https://b.example/")
        self.assertEqual(ka[0], kb[0])
        self.assertNotEqual(ka[1], kb[1])

    def test_different_final_url_different_canon(self):
        text = "Текст. " * 20
        pa = self._page(text, "https://x.example/page")
        pb = self._page(text, "https://x.example/page?utm=1")
        ka = _gemini_dedup_key(pa, "https://a.example/")
        kb = _gemini_dedup_key(pb, "https://b.example/")
        self.assertNotEqual(ka[0], kb[0])


if __name__ == "__main__":
    unittest.main()
