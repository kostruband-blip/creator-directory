"""Блок B: тесты fetch_page() из research/automatic_pipeline.py.

Покрывают разграничение target_http_status / proxy_http_status и
корректный переход к fallback при коротком прямом ответе (без исключения)
— сценарий, при котором раньше возможен был UnboundLocalError
(target_status назначался только в except).

Сценарии:
- прямой HTTP 200 с текстом <1200 chars → fallback, target=200, proxy=200;
- полный сбой fallback после короткого прямого ответа → исключение
  (не UnboundLocalError);
- прямой HTTP 404 → fallback, target=404, proxy=200;
- прямой успешный ответ >=1200 chars → без fallback, target=200,
  proxy=None;
- короткий прямой ответ с явным http_status (не 200) → target сохраняется;
- короткий прямой ответ + короткий fallback → корректный dict.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import research.automatic_pipeline as ap


LONG_TEXT = ("Содержательный текст страницы, достаточный для evidence. " * 60)
SHORT_TEXT = "Короткий прямой ответ."


def _direct_page(text, http_status=200, url="https://target.example"):
    return {
        "url": url,
        "final_url": url,
        "content_type": "text/html",
        "http_status": http_status,
        "text": text,
        "text_length": len(text),
        "html": "<html><body>x</body></html>",
    }


def _http_error(code):
    err = RuntimeError(f"HTTP Error {code}: Not Found")
    err.code = code
    return err


class FetchPageTests(unittest.TestCase):
    def setUp(self):
        self.url = "https://target.example"

    def test_short_direct_response_falls_back(self):
        # Прямой HTTP 200 с текстом <1200 chars → fallback, статусы разграничены.
        with mock.patch.object(ap, "_fetch_page_direct",
                               return_value=_direct_page(SHORT_TEXT)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        import re as _re
        self.assertEqual(pg["via"], "fallback")
        self.assertEqual(pg["target_http_status"], 200)
        self.assertEqual(pg["proxy_http_status"], 200)
        self.assertEqual(pg["text"], _re.sub(r"\s+", " ", LONG_TEXT).strip())
        self.assertEqual(pg["url"], self.url)

    def test_short_direct_response_full_fallback_failure(self):
        # Короткий прямой ответ + fallback тоже упал → исключение.
        # До фиксации — UnboundLocalError; после — исключение fallback.
        with mock.patch.object(ap, "_fetch_page_direct",
                               return_value=_direct_page(SHORT_TEXT)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  side_effect=RuntimeError("proxy down")):
            with self.assertRaises(RuntimeError) as cm:
                ap.fetch_page(self.url)
        # Это исключение fallback, не UnboundLocalError.
        self.assertIn("proxy down", str(cm.exception))

    def test_direct_http_error_falls_back(self):
        # Прямой 404 → fallback, target=404, proxy=200.
        with mock.patch.object(ap, "_fetch_page_direct",
                               side_effect=_http_error(404)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["via"], "fallback")
        self.assertEqual(pg["target_http_status"], 404)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_direct_http_403_falls_back(self):
        with mock.patch.object(ap, "_fetch_page_direct",
                               side_effect=_http_error(403)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["target_http_status"], 403)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_direct_http_429_falls_back(self):
        with mock.patch.object(ap, "_fetch_page_direct",
                               side_effect=_http_error(429)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["target_http_status"], 429)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_direct_http_500_falls_back(self):
        with mock.patch.object(ap, "_fetch_page_direct",
                               side_effect=_http_error(500)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["target_http_status"], 500)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_long_direct_response_no_fallback(self):
        # Прямой успешный ответ >=1200 chars → без fallback.
        direct = _direct_page(LONG_TEXT)
        with mock.patch.object(ap, "_fetch_page_direct",
                               return_value=direct) as m, \
                mock.patch.object(ap, "_jina_fallback_raw") as fb:
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["via"], "direct")
        self.assertEqual(pg["target_http_status"], 200)
        self.assertIsNone(pg["proxy_http_status"])
        fb.assert_not_called()
        # Прямой ответ не теряет реальный статус.
        self.assertEqual(pg["http_status"], 200)

    def test_short_direct_with_explicit_non_200_status(self):
        # Короткий прямой ответ с явным http_status (206) → target сохраняется.
        with mock.patch.object(ap, "_fetch_page_direct",
                               return_value=_direct_page(SHORT_TEXT,
                                                         http_status=206)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["via"], "fallback")
        self.assertEqual(pg["target_http_status"], 206)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_short_direct_string_response(self):
        # Строковый прямой ответ (не dict) <1200 → fallback, target=200.
        with mock.patch.object(ap, "_fetch_page_direct",
                               return_value=SHORT_TEXT), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["via"], "fallback")
        self.assertEqual(pg["target_http_status"], 200)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_short_direct_and_short_fallback(self):
        # Короткий прямой + короткий fallback → корректный dict (не падает).
        short_fallback = "Короткий fallback."
        with mock.patch.object(ap, "_fetch_page_direct",
                               return_value=_direct_page(SHORT_TEXT)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=short_fallback):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["via"], "fallback")
        self.assertEqual(pg["target_http_status"], 200)
        self.assertEqual(pg["proxy_http_status"], 200)
        self.assertEqual(pg["text"], short_fallback)

    def test_http_status_extracted_from_error_message(self):
        # HTTP-статус из строки исключения (без .code).
        err = RuntimeError("HTTP Error 503: Service Unavailable")
        with mock.patch.object(ap, "_fetch_page_direct",
                               side_effect=err), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["target_http_status"], 503)
        self.assertEqual(pg["proxy_http_status"], 200)


if __name__ == "__main__":
    unittest.main()
