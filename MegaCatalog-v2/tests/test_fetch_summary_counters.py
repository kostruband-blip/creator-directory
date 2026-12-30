"""fetch_summary отражает http_error и not_selected вместо нулей (gemini_pipeline)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from research import gemini_pipeline as gp  # noqa: E402


class FetchSummaryCounterTests(unittest.TestCase):
    def test_http_error_is_counted_in_summary(self):
        # Сценарий brilliant/century: все страницы HTTP 200, но http_error.
        results = [
            {"url": "https://brilliant.org/help/", "status": "http_error",
             "content_status": "http_error", "reason": "challenge_or_access_denied"},
            {"url": "https://brilliant.org/faq/", "status": "http_error",
             "content_status": "http_error", "reason": "challenge_or_access_denied"},
        ]
        summary = gp._fetch_summary(results)
        self.assertEqual(summary["http_error"], 2)
        self.assertEqual(summary["total_requests"], 2)
        self.assertEqual(summary["attempted_page_urls"], 2)
        self.assertEqual(summary["fetched"], 0)
        self.assertEqual(summary["failed"], 0)

    def test_empty_content_and_generic_shell_are_counted(self):
        results = [
            {"url": "https://a.test/x", "status": "empty_content", "content_status": "empty_content"},
            {"url": "https://a.test/y", "status": "generic_shell", "content_status": "generic_shell"},
        ]
        summary = gp._fetch_summary(results)
        self.assertEqual(summary["empty_content"], 1)
        self.assertEqual(summary["generic_shell"], 1)

    def test_not_selected_is_reflected_in_not_fetched_candidates(self):
        results = [
            {"url": "https://a.test/", "status": "fetched", "content_status": "valid_content", "usable": True},
            {"url": "https://a.test/r", "status": "robots_blocked_or_unknown",
             "content_status": "not_fetched", "reason": "robots_blocked_or_unknown"},
        ]
        summary = gp._fetch_summary(results, not_selected_count=3)
        self.assertEqual(summary["not_selected_candidates"], 3)
        # 1 not_fetched из fetch_results + 3 not_selected из реестра.
        self.assertEqual(summary["not_fetched_candidates"], 4)
        # attempted не вычитает not_selected, которых нет в fetch_results.
        self.assertEqual(summary["attempted_page_urls"], 1)
        self.assertEqual(summary["fetched"], 1)

    def test_not_selected_count_is_read_from_discovery_registry(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "discovery-urls.jsonl"
            rows = [
                {"normalized_url": "https://a.test/1", "fetch_status": "validated"},
                {"normalized_url": "https://a.test/2", "fetch_status": "not_selected"},
                {"normalized_url": "https://a.test/3", "fetch_status": "not_selected"},
                {"normalized_url": "https://a.test/4", "fetch_status": "robots_blocked_or_unknown"},
            ]
            path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            self.assertEqual(gp._status_count_in_jsonl(path, "not_selected"), 2)
            self.assertEqual(gp._status_count_in_jsonl(path, "validated"), 1)
            self.assertEqual(gp._status_count_in_jsonl(Path(tmp) / "missing.jsonl", "not_selected"), 0)


if __name__ == "__main__":
    unittest.main()
