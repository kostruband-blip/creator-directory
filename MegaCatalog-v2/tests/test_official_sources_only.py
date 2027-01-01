"""Активный сбор: только официальный домен продукта и его документация.

Новые запуски не классифицируют и не запрашивают community/independent:
внешние хосты (соцсети, сторонние отзывы, независимые сайты) не попадают в
кандидаты, не загружаются и не входят в проходы модели. Архивные артефакты
с такими типами по-прежнему читаются (ALLOWED_SOURCE_TYPES не сужен).
Сеть не используется: fetch подменяется.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import research.gemini_pipeline as gp  # noqa: E402
from research import sitemap_discovery as sd  # noqa: E402
from research.research_engine import ALLOWED_SOURCE_TYPES  # noqa: E402

ITEM_URL = "https://vendor.example/"
PROSE = ("Vendor Example lets families schedule monthly crates for children and review "
         "every delivery in the app. ") * 4
ACTIVE = {"official", "docs", "pricing"}
EXTERNAL_URLS = [
    "https://t.me/vendorchannel",
    "https://www.reddit.com/r/vendor/comments/1/x",
    "https://discord.gg/vendor",
    "https://reviews.other.example/vendor",
]


def _page(url, text=PROSE):
    return {
        "url": url, "final_url": url, "text": text, "text_length": len(text),
        "raw_bytes": text.encode("utf-8"), "via": "direct",
        "content_type": "text/plain; charset=utf-8", "charset": "utf-8",
        "target_http_status": 200, "proxy_http_status": None, "status": "received",
    }


class FetchPolicyTests(unittest.TestCase):
    def _collect(self, urls):
        fetched = []

        def fetch(url):
            fetched.append(url)
            return _page(url, PROSE + " Source: " + url)

        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {"MC_SITEMAP_DISCOVERY": "0"}), \
                mock.patch.object(gp, "_collect_candidate_urls", lambda item, record: list(urls)), \
                mock.patch.object(gp, "_fetch_with_fallback", fetch), \
                mock.patch.object(gp, "_active_profile", lambda: {
                    "profile_id": "test", "url_suffixes": [], "external_sources": [], "passes": []}):
            kept, _m, results, _d = gp._collect_run_pages(
                {"url": ITEM_URL, "candidate_id": "c1"}, {"id": "item"}, Path(td), "run-official-only")
        return kept, results, fetched

    def test_external_urls_are_never_requested(self):
        official = [ITEM_URL, "https://docs.vendor.example/faq"]
        kept, results, fetched = self._collect(official + EXTERNAL_URLS)
        self.assertEqual(sorted(fetched), sorted(official))
        for url in EXTERNAL_URLS:
            self.assertNotIn(url, fetched)
        by_url = {r["url"]: r for r in results}
        for url in EXTERNAL_URLS:
            self.assertEqual(by_url[url]["status"], "non_official_host")
            self.assertEqual(by_url[url]["content_status"], "not_fetched")
        self.assertEqual({p["url"] for p in kept}, set(official))

    def test_kept_pages_are_only_active_source_types(self):
        kept, _results, _fetched = self._collect([ITEM_URL, "https://docs.vendor.example/faq"])
        self.assertTrue(kept)
        for page in kept:
            self.assertIn(gp._classify_source_type(page["url"], ITEM_URL), ACTIVE)


class ClassifierTests(unittest.TestCase):
    def test_external_hosts_are_not_community_or_independent(self):
        for url in EXTERNAL_URLS:
            with self.subTest(url=url):
                kind = gp._classify_source_type(url, ITEM_URL)
                self.assertNotIn(kind, {"community", "independent"})
                self.assertEqual(kind, "external")

    def test_official_host_types(self):
        self.assertEqual(gp._classify_source_type(ITEM_URL, ITEM_URL), "official")
        self.assertEqual(gp._classify_source_type("https://vendor.example/pricing", ITEM_URL), "pricing")
        self.assertEqual(gp._classify_source_type("https://docs.vendor.example/x", ITEM_URL), "docs")
        self.assertEqual(gp._classify_source_type("https://www.vendor.example/docs/a", ITEM_URL), "docs")

    def test_lookalike_domain_is_not_official(self):
        self.assertFalse(gp.is_official_host("evilvendor.example", "vendor.example"))
        self.assertFalse(gp.is_official_host("vendor.example.evil.test", "vendor.example"))
        self.assertTrue(gp.is_official_host("docs.vendor.example", "vendor.example"))
        self.assertFalse(gp.is_official_host("", "vendor.example"))


class CandidateUrlTests(unittest.TestCase):
    def test_candidates_contain_only_official_host(self):
        item = {"url": ITEM_URL, "name": "Vendor"}
        record = {"tg": "https://t.me/vendorchannel",
                  "extra_urls": ["https://docs.vendor.example/faq", "https://reviews.other.example/v"]}
        profile = {"profile_id": "test", "url_suffixes": ["/pricing"],
                   "external_sources": ["https://www.trustpilot.com/review/{domain}"], "passes": []}
        with mock.patch.object(gp, "_active_profile", lambda: profile):
            urls = gp._collect_candidate_urls(item, record)
        self.assertIn(ITEM_URL, urls)
        self.assertIn("https://vendor.example/pricing", urls)
        self.assertIn("https://docs.vendor.example/faq", urls)
        for url in urls:
            self.assertTrue(gp.is_official_host(gp.urlparse(url).hostname, "vendor.example"), url)


class ProfileAndDiscoveryTests(unittest.TestCase):
    def test_profiles_pass_sources_are_official_only(self):
        for path in sorted((ROOT / "profiles").glob("*.json")):
            with self.subTest(profile=path.name):
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                self.assertEqual(data.get("external_sources"), [])
                for row in data["passes"]:
                    self.assertTrue(set(row[1]) <= ACTIVE, (path.name, row[0], row[1]))

    def test_active_set_is_official_docs_pricing(self):
        self.assertEqual(gp.ACTIVE_SOURCE_TYPES, frozenset(ACTIVE))

    def test_discovery_has_no_community_category(self):
        self.assertNotIn("community", sd.TYPE_CATEGORIES)
        self.assertNotIn("community", sd.WORDS)
        kind, _score, _reasons = sd.classify("https://vendor.example/community/forum")
        self.assertNotEqual(kind, "community")

    def test_archived_independent_and_community_types_still_readable(self):
        # Исторические артефакты с этими типами остаются валидными для чтения.
        self.assertIn("independent", ALLOWED_SOURCE_TYPES)
        self.assertIn("community", ALLOWED_SOURCE_TYPES)


if __name__ == "__main__":
    unittest.main()
