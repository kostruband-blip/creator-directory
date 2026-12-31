"""_collect_run_pages(): дедупликация по полному нормализованному тексту внутри группы.

Страницы A и B имеют один предварительный SHA-256 (тексты различаются только URL-токеном,
который предварительный хэш удаляет), но полный нормализованный текст у них разный:
обе сохраняются. C == B и D == A — дубликаты соответствующей страницы группы.
Сетевой доступ отсутствует: fetch и профиль подменены.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import research.gemini_pipeline as gp  # noqa: E402

PROSE = (
    "Bark app subscription costs 14 dollars per month or 99 dollars per year for parents. "
    "Parents can monitor texts, social media and web activity on supported phones and tablets. "
    "The service sends weekly summaries and alerts about risky conversations to the family."
)
URL_A = "https://a.example/one"
URL_B = "https://b.example/two"
URL_C = "https://c.example/three"
URL_D = "https://d.example/four"
TEXT_A = PROSE + " " + URL_A
TEXT_B = PROSE + " " + URL_B
TEXTS = {URL_A: TEXT_A, URL_B: TEXT_B, URL_C: TEXT_B, URL_D: TEXT_A}


def _page(url, text):
    return {
        "url": url, "final_url": url, "text": text, "text_length": len(text),
        "raw_bytes": text.encode("utf-8"), "via": "direct",
        "content_type": "text/plain; charset=utf-8", "charset": "utf-8",
        "target_http_status": 200, "proxy_http_status": None, "status": "received",
    }


class CollectRunPagesDedupeTests(unittest.TestCase):
    def _collect(self, urls):
        def fetch(url):
            return _page(url, TEXTS[url])

        with tempfile.TemporaryDirectory() as td, \
                patch.dict(os.environ, {"MC_SITEMAP_DISCOVERY": "0"}), \
                patch.object(gp, "_collect_candidate_urls", lambda item, record: list(urls)), \
                patch.object(gp, "_fetch_with_fallback", fetch), \
                patch.object(gp, "_active_profile", lambda: {
                    "profile_id": "test", "url_suffixes": [], "external_sources": [], "passes": []}):
            kept, _materials, _results, diagnostics = gp._collect_run_pages(
                {"url": URL_A, "candidate_id": "c1"}, {"id": "item"}, Path(td), "run-dedupe")
            return kept, diagnostics

    def test_sequence_a_b_c_keeps_a_and_b_and_aliases_c_to_b(self):
        kept, diagnostics = self._collect([URL_A, URL_B, URL_C])
        self.assertEqual([p["url"] for p in kept], [URL_A, URL_B])
        rejected = {d["url"]: d for d in diagnostics}
        self.assertEqual(rejected[URL_C]["content_status"], "duplicate_content")
        self.assertEqual(rejected[URL_C]["duplicate_of"], URL_B)
        by_url = {p["url"]: p for p in kept}
        self.assertEqual(by_url[URL_B]["duplicate_aliases"], [URL_C])
        self.assertNotIn("duplicate_aliases", by_url[URL_A])
        self.assertNotIn("duplicate_of", rejected.get(URL_A, {}))

    def test_later_duplicate_of_first_page_still_aliases_first_page(self):
        kept, diagnostics = self._collect([URL_A, URL_B, URL_C, URL_D])
        self.assertEqual([p["url"] for p in kept], [URL_A, URL_B])
        rejected = {d["url"]: d for d in diagnostics}
        self.assertEqual(rejected[URL_D]["duplicate_of"], URL_A)
        by_url = {p["url"]: p for p in kept}
        self.assertEqual(by_url[URL_A]["duplicate_aliases"], [URL_D])
        self.assertEqual(by_url[URL_B]["duplicate_aliases"], [URL_C])


if __name__ == "__main__":
    unittest.main()
