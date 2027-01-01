"""[0.1.20] Приоритет действующих продуктов и исключение снятых линеек.

- снятие только по прямому официальному заявлению (discontinued=true + https-источник
  того же сайта); отсутствие цены или карточки снятием не считается;
- сортировка: сначала кандидаты с https-справкой/техспецификациями;
- claim_next(candidate_id) берёт ровно указанный кандидат реального формата очереди.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from discovery.candidate_queue import CandidateQueue  # noqa: E402
from scripts import discovery_topics as dt  # noqa: E402


class OfficialDiscontinuationTests(unittest.TestCase):
    def test_direct_official_statement_same_site_excludes(self):
        item = {"url": "https://www.example-kids.com/product/old-kit",
                "discontinued": True,
                "discontinuation_source_url": "https://example-kids.com/news/retired-line"}
        self.assertTrue(dt.official_discontinuation(item))

    def test_www_and_source_subdomain_of_candidate_site_are_accepted(self):
        for src in ("https://www.example-kids.com/notice", "https://news.example-kids.com/notice"):
            with self.subTest(src=src):
                item = {"url": "https://example-kids.com/p/old",
                        "discontinued": True,
                        "discontinuation_source_url": src}
                self.assertTrue(dt.official_discontinuation(item))

    def test_candidate_subdomain_with_parent_source_is_not_accepted(self):
        # Докстрин: источник должен быть на сайте кандидата или его поддомене.
        item = {"url": "https://shop.example-kids.com/p/old",
                "discontinued": True,
                "discontinuation_source_url": "https://www.example-kids.com/notice"}
        self.assertFalse(dt.official_discontinuation(item))

    def test_missing_price_or_card_is_not_discontinuation(self):
        for item in (
            {"url": "https://example-kids.com/p/x", "price": None, "discontinued": False},
            {"url": "https://example-kids.com/p/x"},
            {"url": "https://example-kids.com/p/x", "discontinued": None},
            {"url": "https://example-kids.com/p/x", "discontinued": "true",
             "discontinuation_source_url": "https://example-kids.com/n"},
        ):
            with self.subTest(item=item):
                self.assertFalse(dt.official_discontinuation(item))

    def test_flag_without_source_is_not_discontinuation(self):
        self.assertFalse(dt.official_discontinuation(
            {"url": "https://example-kids.com/p/x", "discontinued": True}))

    def test_source_on_foreign_site_or_http_is_rejected(self):
        self.assertFalse(dt.official_discontinuation(
            {"url": "https://example-kids.com/p/x", "discontinued": True,
             "discontinuation_source_url": "https://blog.reviewer.org/gone"}))
        self.assertFalse(dt.official_discontinuation(
            {"url": "https://example-kids.com/p/x", "discontinued": True,
             "discontinuation_source_url": "http://example-kids.com/gone"}))

    def test_non_dict_is_not_discontinuation(self):
        self.assertFalse(dt.official_discontinuation(None))
        self.assertFalse(dt.official_discontinuation("discontinued"))


class PriorityKeyTests(unittest.TestCase):
    def test_help_or_specs_https_sorts_first(self):
        items = [
            {"name": "no-help", "help_or_specs_url": None},
            {"name": "http-help", "help_or_specs_url": "http://x.example/help"},
            {"name": "with-help", "help_or_specs_url": "https://x.example/help"},
            {"name": "junk", "help_or_specs_url": "::not a url::"},
        ]
        ordered = [i["name"] for i in sorted(items, key=dt.priority_key)]
        self.assertEqual(ordered[0], "with-help")
        self.assertEqual(set(ordered[1:]), {"no-help", "http-help", "junk"})

    def test_expansion_prompt_prefers_active_products_and_direct_statements(self):
        prompt = dt.expansion_prompt(set(), 5)
        self.assertIn("действующ", prompt)
        self.assertIn("справк", prompt)
        self.assertIn("прямом официальном заявлении", prompt)
        self.assertIn("отсутствие цены или карточки", prompt)


class ClaimNextByIdTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "queue.json"
        self.queue = CandidateQueue(self.path)
        self.queue.enqueue(url="https://alpha.example.com/", name="Alpha", origin="test")
        self.queue.enqueue(url="https://beta.example.com/", name="Beta", origin="test")

    def tearDown(self):
        self.tmp.cleanup()

    def test_claims_exactly_requested_candidate(self):
        beta = next(i for i in self.queue.list_items() if i["name"] == "Beta")
        item = self.queue.claim_next(candidate_id=beta["candidate_id"])
        self.assertEqual(item["candidate_id"], beta["candidate_id"])
        self.assertEqual(item["status"], "processing")
        self.assertEqual(item["attempts"], 1)
        other = next(i for i in self.queue.list_items() if i["name"] == "Alpha")
        self.assertEqual(other["status"], "queued")

    def test_already_processing_or_missing_id_returns_none(self):
        beta = next(i for i in self.queue.list_items() if i["name"] == "Beta")
        self.queue.claim_next(candidate_id=beta["candidate_id"])
        self.assertIsNone(self.queue.claim_next(candidate_id=beta["candidate_id"]))
        self.assertIsNone(self.queue.claim_next(candidate_id="0" * 20))

    def test_without_id_claims_first_queued(self):
        item = self.queue.claim_next()
        self.assertEqual(item["name"], "Alpha")


if __name__ == "__main__":
    unittest.main()
