"""Ложный challenge_or_access_denied на содержательных страницах (content_validator.classify_page)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from research.content_validator import classify_page  # noqa: E402

CF_MARKER_SCRIPT = "<script src='/cdn-cgi/challenge-platform/scripts/jsd/main.js'></script>"


def _page(text, html):
    return {
        "url": "https://www.century.tech/revision-hub/example/",
        "requested_url": "https://www.century.tech/revision-hub/example/",
        "final_url": "https://www.century.tech/revision-hub/example/",
        "target_http_status": 200,
        "proxy_http_status": None,
        "via": "direct",
        "text": text,
        "html": html,
        "raw_text": text,
        "content_type": "text/html",
    }


class ChallengeMarkerTests(unittest.TestCase):
    def test_substantive_page_with_cloudflare_marker_is_usable(self):
        # (а) полноценная страница за Cloudflare: маркер есть, текст содержательный.
        body = "Act Five, Scene Four: Much Ado About Nothing. " * 60
        html = f"<html><body><p>{body}</p>{CF_MARKER_SCRIPT}</body></html>"
        result = classify_page(_page(body, html))
        self.assertEqual(result["content_status"], "valid_content")
        self.assertEqual(result["reason"], "ok")
        self.assertTrue(result["usable"])

    def test_thin_stub_with_cloudflare_marker_is_blocked(self):
        # (б) короткая заглушка с тем же маркером: блокируется.
        text = "Checking your browser before accessing example.test."
        html = f"<html><body>{CF_MARKER_SCRIPT}{text}</body></html>"
        result = classify_page(_page(text, html))
        self.assertEqual(result["content_status"], "http_error")
        self.assertEqual(result["reason"], "challenge_or_access_denied")
        self.assertFalse(result["usable"])

    def test_long_page_starting_with_explicit_phrase_is_still_blocked(self):
        # (в) явная фраза в начале текста блокирует даже длинную страницу.
        body = "Just a moment. " + "Real words about the product. " * 60
        result = classify_page(_page(body, f"<html><body>{body}</body></html>"))
        self.assertEqual(result["content_status"], "http_error")
        self.assertEqual(result["reason"], "challenge_or_access_denied")
        self.assertFalse(result["usable"])


if __name__ == "__main__":
    unittest.main()
