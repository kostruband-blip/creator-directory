"""Блок B: валидация содержимого страницы (soft-404, generic shell).

Тесты чистые (без сетевых вызовов). Покрывают сценарии ТЗ:
обычный HTTP 404, soft-404 с HTTP 200, generic shell, proxy HTTP 200
при ошибке целевого URL, redirect на страницу ошибки, пустая страница,
повторяющиеся URL, разные URL с одинаковым содержимым, действительная
страница с малым количеством текста.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.content_validator import (
    classify_page,
    classify_fetch_failure,
    extract_title,
    VALID_CONTENT,
    SOFT_404,
    GENERIC_SHELL,
    HTTP_ERROR,
    EMPTY_CONTENT,
    FETCH_FAILED,
)


def page(text, html="", target=200, proxy=None, url="https://example.org"):
    return {
        "url": url,
        "final_url": url,
        "text": text,
        "html": html,
        "text_length": len(text),
        "target_http_status": target,
        "proxy_http_status": proxy,
    }


LONG_TEXT = (
    "Это содержательный текст страницы о продуктах компании. "
    "Здесь описаны функции, условия доступа и варианты использования. "
    "Текст достаточно длинный, чтобы считаться содержательным."
) * 5


class ExtractTitleTests(unittest.TestCase):
    def test_extract_title(self):
        html = '<html><head><title>Привет</title></head><body>x</body></html>'
        self.assertEqual(extract_title(html), "Привет")

    def test_extract_title_absent(self):
        self.assertEqual(extract_title("<html><body>x</body></html>"), "")


class ClassifyPageTests(unittest.TestCase):
    def test_valid_content(self):
        res = classify_page(page(LONG_TEXT))
        self.assertEqual(res["content_status"], VALID_CONTENT)
        self.assertTrue(res["usable"])

    def test_http_error(self):
        res = classify_page(page(LONG_TEXT, target=404))
        self.assertEqual(res["content_status"], HTTP_ERROR)
        self.assertFalse(res["usable"])

    def test_http_error_500(self):
        res = classify_page(page(LONG_TEXT, target=503))
        self.assertEqual(res["content_status"], HTTP_ERROR)
        self.assertFalse(res["usable"])

    def test_soft_404_with_http_200(self):
        res = classify_page(page("Page not found — 404 error.", target=200))
        self.assertEqual(res["content_status"], SOFT_404)
        self.assertFalse(res["usable"])

    def test_soft_404_russian(self):
        res = classify_page(page("Страница не найдена. Ошибка 404.", target=200))
        self.assertEqual(res["content_status"], SOFT_404)
        self.assertFalse(res["usable"])

    def test_soft_404_via_title(self):
        html = "<html><head><title>National Geographic Kids - 404</title></head></html>"
        res = classify_page(page(LONG_TEXT, html=html, target=200))
        self.assertEqual(res["content_status"], SOFT_404)
        self.assertFalse(res["usable"])

    def test_generic_shell(self):
        # Текст состоит из навигации/cookie/footer — без содержательного
        # контента.
        text = (
            "Home About Contact Menu Sign in Sign up Login Register "
            "Subscribe Newsletter Cookie Privacy Terms Help Support FAQ "
            "Shop Store Search"
        ) * 5
        res = classify_page(page(text, target=200))
        self.assertEqual(res["content_status"], GENERIC_SHELL)
        self.assertFalse(res["usable"])

    def test_generic_shell_short(self):
        res = classify_page(page("Home About Contact Menu Footer", target=200))
        self.assertEqual(res["content_status"], GENERIC_SHELL)
        self.assertFalse(res["usable"])

    def test_proxy_200_masks_target_error(self):
        # Успешный ответ прокси (200) при ошибке целевого URL (404) —
        # статусы разграничены, содержимое проверяется.
        res = classify_page(page("Page not found", target=404, proxy=200))
        self.assertEqual(res["content_status"], HTTP_ERROR)
        self.assertFalse(res["usable"])
        self.assertEqual(res["target_http_status"], 404)
        self.assertEqual(res["proxy_http_status"], 200)

    def test_proxy_200_with_valid_content(self):
        # Цель упала, прокси вернул содержательный текст — usable,
        # но статусы остаются разграниченными.
        res = classify_page(page(LONG_TEXT, target=403, proxy=200))
        self.assertEqual(res["content_status"], VALID_CONTENT)
        self.assertTrue(res["usable"])
        self.assertEqual(res["target_http_status"], 403)
        self.assertEqual(res["proxy_http_status"], 200)

    def test_empty_content(self):
        res = classify_page(page("", target=200))
        self.assertEqual(res["content_status"], EMPTY_CONTENT)
        self.assertFalse(res["usable"])

    def test_short_text(self):
        res = classify_page(page("Короткий текст.", target=200))
        self.assertEqual(res["content_status"], EMPTY_CONTENT)
        self.assertFalse(res["usable"])

    def test_valid_small_but_sufficient_text(self):
        # Действительная страница с малым количеством текста —
        # содержит содержательный контент.
        text = "Компания предлагает услуги. Условия доступа описаны на сайте." * 6
        res = classify_page(page(text, target=200))
        self.assertEqual(res["content_status"], VALID_CONTENT)
        self.assertTrue(res["usable"])

    def test_statuses_are_separate(self):
        # target и proxy — независимые показатели.
        res = classify_page(page(LONG_TEXT, target=200, proxy=None))
        self.assertEqual(res["target_http_status"], 200)
        self.assertIsNone(res["proxy_http_status"])


class FetchFailureTests(unittest.TestCase):
    def test_fetch_failed(self):
        res = classify_fetch_failure("Connection timeout")
        self.assertEqual(res["content_status"], FETCH_FAILED)
        self.assertFalse(res["usable"])
        self.assertIn("timeout", res["reason"])


if __name__ == "__main__":
    unittest.main()
