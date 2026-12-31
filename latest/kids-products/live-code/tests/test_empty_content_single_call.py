"""Классификация empty_content не меняется; direct_only не вызывает detect_empty_content повторно."""
import unittest
from unittest import mock

from research import automatic_pipeline as ap
from research.content_validator import EMPTY_CONTENT, MIN_USABLE_TEXT, classify_page

BP_PAGE = {
    "text": "BrainPOP JR Loading...",
    "html": '<html><head><title>BrainPOP Jr</title></head><body><div id="root">BrainPOP JR Loading...</div><script src="app.js"></script></body></html>',
    "raw_bytes": b"x" * 86652,
    "target_http_status": 200,
    "proxy_http_status": None,
}


def _direct_result(url, request_id="", **kwargs):
    text = "Substantive educational content. " * 60  # >= 1200 символов, не пусто
    return {
        "url": url, "requested_url": url, "final_url": url,
        "http_status": 200, "target_http_status": 200,
        "content_type": "text/html", "text": text, "html": "<html><body>" + text + "</body></html>",
        "raw_bytes": b"<html>" + text.encode() + b"</html>",
        "response_headers": {"Content-Type": "text/html"},
    }


class EmptyContentSingleCallTests(unittest.TestCase):
    def test_threshold_unchanged(self):
        self.assertEqual(MIN_USABLE_TEXT, 100)

    def test_classification_of_empty_content_unchanged(self):
        res = classify_page(BP_PAGE)
        self.assertFalse(res["usable"])
        self.assertEqual(res["content_status"], EMPTY_CONTENT)
        self.assertTrue(res["empty_content_signals"]["is_empty"])

    def test_classify_page_calls_detect_once(self):
        with mock.patch("research.content_validator.detect_empty_content",
                        wraps=__import__("research.content_validator", fromlist=["x"]).detect_empty_content) as spy:
            classify_page(BP_PAGE)
        self.assertEqual(spy.call_count, 1)

    def test_direct_only_does_not_call_detect_empty_content(self):
        with mock.patch.object(ap, "_fetch_page_direct", side_effect=_direct_result), \
             mock.patch("research.content_validator.detect_empty_content") as spy:
            pg = ap.fetch_page("https://example.com/", direct_only=True, request_id="rid-1")
        spy.assert_not_called()
        self.assertEqual(pg["via"], "direct")
        self.assertEqual(pg["request_id"], "rid-1")

    def test_non_direct_path_still_decides_with_detect(self):
        with mock.patch.object(ap, "_fetch_page_direct", side_effect=_direct_result), \
             mock.patch("research.content_validator.detect_empty_content",
                        wraps=__import__("research.content_validator", fromlist=["x"]).detect_empty_content) as spy:
            pg = ap.fetch_page("https://example.com/", request_id="rid-2")
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(pg["via"], "direct")


if __name__ == "__main__":
    unittest.main()
