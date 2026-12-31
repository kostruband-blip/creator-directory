"""classify_page(): прежние вердикты и reason (фиксированы относительно origin/main).

Проверяет ветки empty_content, soft_404 (title и раздельные text/body_for_check),
generic_shell, короткий текст и пригодную страницу, включая fallback-прокси.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.content_validator import classify_page  # noqa: E402

PROSE = (
    "Bark app subscription costs 14 dollars per month or 99 dollars per year for parents. "
    "Parents can monitor texts, social media and web activity on supported phones and tablets. "
    "The service sends weekly summaries and alerts about risky conversations to the family."
)
NAV = "Home About Contact Menu Login Sign in Subscribe Privacy Terms Help Shop Search Cookie"


class ClassifyPageVerdictTests(unittest.TestCase):
    def _assert_verdict(self, page, status, usable, reason):
        out = classify_page(page)
        self.assertEqual(out["content_status"], status)
        self.assertEqual(out["usable"], usable)
        self.assertEqual(out["reason"], reason)
        return out

    def test_target_404_explicit(self):
        self._assert_verdict({"text": PROSE, "target_http_status": 404, "proxy_http_status": 200},
                             "soft_404", False, "target_http_404_explicit")

    def test_empty_content(self):
        out = self._assert_verdict({"text": "", "target_http_status": 200},
                                   "empty_content", False, "empty_page_text")
        self.assertIn("empty_content_signals", out)
        self._assert_verdict({"text": "   \n  ", "target_http_status": 200},
                             "empty_content", False, "empty_page_text")

    def test_soft_404_by_title(self):
        self._assert_verdict({"text": PROSE, "html": "<html><title>404 Not Found</title></html>",
                              "target_http_status": 200}, "soft_404", False, "soft_404_content")

    def test_soft_404_body_for_check_differs_from_text(self):
        # text длинный и содержательный, а body_for_check (после Markdown Content:) — error-шаблон:
        # soft-404 определяется по body_for_check, а не по text.
        self._assert_verdict({"text": PROSE, "raw_text": "Title: x\nMarkdown Content:\nPage not found. Go home.",
                              "target_http_status": 200}, "soft_404", False, "soft_404_content")

    def test_soft_404_when_text_equals_body(self):
        self._assert_verdict({"text": "Page not found. Go home.", "target_http_status": 200},
                             "soft_404", False, "soft_404_content")

    def test_generic_shell_long_and_short(self):
        self._assert_verdict({"text": NAV + " " + NAV, "target_http_status": 200},
                             "generic_shell", False, "generic_shell_no_substantive_text")
        self._assert_verdict({"text": "Home About Contact Menu", "target_http_status": 200},
                             "generic_shell", False, "generic_shell_no_substantive_text")

    def test_short_text_is_empty_content_with_length_reason(self):
        self._assert_verdict({"text": "Short product note about kids apps.", "target_http_status": 200},
                             "empty_content", False, "text_too_short_35")

    def test_valid_content_direct_and_fallback(self):
        self._assert_verdict({"text": PROSE, "target_http_status": 200}, "valid_content", True, "ok")
        self._assert_verdict({
            "text": PROSE, "via": "fallback", "requested_url": "https://a.example/x",
            "final_url": "https://a.example/x", "target_http_status": 503, "proxy_http_status": 200,
            "raw_text": "Title: T\nURL Source: https://a.example/x\nMarkdown Content:\n" + PROSE,
        }, "valid_content", True, "ok")


if __name__ == "__main__":
    unittest.main()
