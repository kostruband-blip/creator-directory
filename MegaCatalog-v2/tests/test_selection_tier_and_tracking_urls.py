"""Выбор уровня URL по целым сегментам пути и очистка трекинговых query-параметров."""
import unittest

from research.discovery_safety import normalize_url
from research.sitemap_discovery import selection_tier

BASE = "https://example.com"


class SelectionTierSegmentTests(unittest.TestCase):
    def test_exact_segments_get_tier_one(self):
        for path in ["/plans", "/pricing", "/pricing-plans", "/parents/pricing"]:
            with self.subTest(path=path):
                self.assertEqual(selection_tier(BASE + path), 1)

    def test_substring_inside_slug_does_not_match(self):
        self.assertEqual(
            selection_tier(BASE + "/book/19373620/freda-plans-a-picnic"), 4)
        self.assertEqual(
            selection_tier(BASE + "/book/41400306/super-simple-butterfly-gardens-a-kids-guide-to-gardening"), 4)
        self.assertEqual(
            selection_tier(BASE + "/homework-help/article/how-to-be-an-expert-fact-checker"), 4)

    def test_percent_encoded_segment_is_normalized(self):
        self.assertEqual(selection_tier(BASE + "/%70lans"), 1)


class TrackingQueryNormalizationTests(unittest.TestCase):
    def test_tracking_only_query_equals_clean_url(self):
        self.assertEqual(
            normalize_url(BASE + "/pricing?utm_source=x&googsrc=ai-uk"),
            normalize_url(BASE + "/pricing"))
        self.assertEqual(normalize_url(BASE + "/pricing?utm_source=x&googsrc=ai-uk"), BASE + "/pricing")

    def test_non_tracking_pairs_keep_order_repeats_and_bare_flags(self):
        self.assertEqual(
            normalize_url(BASE + "/page?flag&tag=a&utm_medium=cpc&tag=b&id=2"),
            BASE + "/page?flag&tag=a&tag=b&id=2")


if __name__ == "__main__":
    unittest.main()
