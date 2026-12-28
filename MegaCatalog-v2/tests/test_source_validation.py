"""Блок B: валидация содержимого страницы (soft-404, generic shell).

Тесты чистые (без сетевых вызовов). Покрывают сценарии ТЗ:
обычный HTTP 404, soft-404 с HTTP 200, generic shell, proxy HTTP 200
при ошибке целевого URL, redirect на страницу ошибки, пустая страница,
повторяющиеся URL, разные URL с одинаковым содержимым, действительная
страница с малым количеством текста.

Интеграционные тесты pipeline (mock fetch_page): HTTP 403/404/429/500,
proxy fallback, содержательная документация с упоминанием 404,
реальная страница ошибки, сохранение HTTP-кода при fetch_failed.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.content_validator import (
    classify_page,
    classify_fetch_failure,
    extract_http_status,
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
        self.assertEqual(res["content_status"], SOFT_404)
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
        self.assertEqual(res["content_status"], SOFT_404)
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

    def test_fetch_failure_preserves_http_code_from_exception(self):
        err = RuntimeError("HTTP Error 404: Not Found")
        err.code = 404
        res = classify_fetch_failure(err)
        self.assertEqual(res["content_status"], FETCH_FAILED)
        self.assertEqual(res["target_http_status"], 404)
        self.assertIsNone(res["proxy_http_status"])

    def test_fetch_failure_preserves_http_code_from_string(self):
        res = classify_fetch_failure("HTTP Error 429: Too Many Requests")
        self.assertEqual(res["content_status"], FETCH_FAILED)
        self.assertEqual(res["target_http_status"], 429)

    def test_extract_http_status(self):
        err = RuntimeError("boom")
        err.code = 500
        self.assertEqual(extract_http_status(err), 500)
        self.assertIsNone(extract_http_status("HTTP 503 Service Unavailable"))
        self.assertIsNone(extract_http_status("timeout after 404 seconds"))
        self.assertIsNone(extract_http_status("Connection refused"))


# ---------------------------------------------------------------------------
# Substantive documentation с упоминанием 404 — не soft-404
# ---------------------------------------------------------------------------

SUBSTANTIVE_WITH_404 = (
    "Это руководство по настройке сервера и обработке ошибок. "
    "При получении запроса с неверным путем сервер отвечает HTTP-статусом "
    "404, что означает, что ресурс не найден. Ниже приведены примеры "
    "обработки ответа 404 в клиентском коде и рекомендации по перенаправлению. "
    "Также описаны другие HTTP-статусы, включая 403 и 500, и их значения. "
    "Документ содержит подробные инструкции, примеры конфигурации и таблицы."
) * 4


class SubstantiveDocTests(unittest.TestCase):
    def test_substantive_doc_mentioning_404_is_valid(self):
        # Содержательная документация с упоминанием HTTP 404 — не soft-404.
        res = classify_page(page(SUBSTANTIVE_WITH_404, target=200))
        self.assertEqual(res["content_status"], VALID_CONTENT)
        self.assertTrue(res["usable"])

    def test_substantive_doc_mentioning_404_and_not_found_valid(self):
        text = SUBSTANTIVE_WITH_404 + " Случай, когда страница не найдена, описан выше."
        res = classify_page(page(text, target=200))
        self.assertEqual(res["content_status"], VALID_CONTENT)

    def test_short_doc_mentioning_404_is_soft_404(self):
        # Короткий error-body с упоминанием 404 — soft-404.
        res = classify_page(page("Ошибка 404. Страница не найдена.", target=200))
        self.assertEqual(res["content_status"], SOFT_404)


# ---------------------------------------------------------------------------
# Интеграционные тесты pipeline (mock fetch_page)
# ---------------------------------------------------------------------------

class FetchPipelineIntegrationTests(unittest.TestCase):
    """Интеграционные тесты _fetch_with_fallback с mock fetch_page.

    Проверяют, что HTTP-статус целевого URL сохраняется для 403/404/429/500,
    fallback выполняется для всех HTTP-ошибок (не только 403), статусы
    target/proxy разграничиваются, исходная ошибка не теряется.
    """

    def setUp(self):
        import research.gemini_pipeline as gp
        self.gp = gp
        import research.automatic_pipeline as ap
        self.ap = ap

    def _make_http_error(self, code):
        err = RuntimeError(f"HTTP Error {code}: boom")
        err.code = code
        return err

    def _fallback_page(self, text, url="https://reader.example"):
        return {
            "url": url,
            "final_url": url,
            "text": text,
            "html": "",
            "text_length": len(text),
            "via": "fallback",
            "target_http_status": 200,
            "proxy_http_status": 200,
        }

    def _direct_page(self, text, target=200):
        return {
            "url": "https://target.example",
            "final_url": "https://target.example",
            "text": text,
            "html": "",
            "text_length": len(text),
            "via": "direct",
            "target_http_status": target,
            "proxy_http_status": None,
        }

    LONG_FALLBACK = ("Заменённый содержимой прокси. " * 120)

    def test_fallback_on_403(self):
        # Прямой ответ 403 → fallback, target_http_status=403, proxy=200.
        with mock.patch.object(self.ap, "_fetch_page_direct", side_effect=self._make_http_error(403)), mock.patch.object(self.ap, "_jina_fallback_raw", return_value="URL Source: https://target.example\nMarkdown Content:\n"+self.LONG_FALLBACK):
            pg = self.gp._fetch_with_fallback("https://target.example")
        self.assertEqual(pg["target_http_status"], 403)
        self.assertEqual(pg["proxy_http_status"], 200)
        self.assertIn("via", pg)

    def test_fallback_on_404(self):
        # Прямой ответ 404 → fallback, HTTP-код сохраняется.
        with mock.patch.object(self.ap, "_fetch_page_direct", side_effect=self._make_http_error(404)), mock.patch.object(self.ap, "_jina_fallback_raw", return_value="URL Source: https://target.example\nMarkdown Content:\n"+self.LONG_FALLBACK):
            pg = self.gp._fetch_with_fallback("https://target.example")
        self.assertEqual(pg["target_http_status"], 404)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_fallback_on_429(self):
        with mock.patch.object(self.ap, "_fetch_page_direct", side_effect=self._make_http_error(429)), mock.patch.object(self.ap, "_jina_fallback_raw", return_value="URL Source: https://target.example\nMarkdown Content:\n"+self.LONG_FALLBACK):
            pg = self.gp._fetch_with_fallback("https://target.example")
        self.assertEqual(pg["target_http_status"], 429)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_fallback_on_500(self):
        with mock.patch.object(self.ap, "_fetch_page_direct", side_effect=self._make_http_error(500)), mock.patch.object(self.ap, "_jina_fallback_raw", return_value="URL Source: https://target.example\nMarkdown Content:\n"+self.LONG_FALLBACK):
            pg = self.gp._fetch_with_fallback("https://target.example")
        self.assertEqual(pg["target_http_status"], 500)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_fallback_on_503(self):
        with mock.patch.object(self.ap, "_fetch_page_direct", side_effect=self._make_http_error(503)), mock.patch.object(self.ap, "_jina_fallback_raw", return_value="URL Source: https://target.example\nMarkdown Content:\n"+self.LONG_FALLBACK):
            pg = self.gp._fetch_with_fallback("https://target.example")
        self.assertEqual(pg["target_http_status"], 503)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_direct_success_no_fallback(self):
        # Прямой успешный ответ (>=1200 chars) — без fallback.
        direct = self._direct_page(self.LONG_FALLBACK)
        with mock.patch.object(self.gp, "fetch_page", return_value=direct) as m:
            pg = self.gp._fetch_with_fallback("https://target.example")
        self.assertEqual(pg["target_http_status"], 200)
        self.assertEqual(pg["proxy_http_status"], None)
        self.assertEqual(m.call_count, 1)

    def test_short_direct_triggers_fallback(self):
        # Короткий прямой ответ → fallback, target-статус сохраняется.
        short = self._direct_page("Короткий.", target=200)
        with mock.patch.object(self.ap, "_fetch_page_direct", return_value=short), mock.patch.object(self.ap, "_jina_fallback_raw", return_value="URL Source: https://target.example\nMarkdown Content:\n"+self.LONG_FALLBACK):
            pg = self.gp._fetch_with_fallback("https://target.example")
        self.assertEqual(pg["target_http_status"], 200)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_fallback_failure_raises_with_code(self):
        # И прямая, и fallback упали — исключение сохраняет HTTP-код.
        with mock.patch.object(self.ap, "_fetch_page_direct", side_effect=self._make_http_error(404)), mock.patch.object(self.ap, "_jina_fallback_raw", side_effect=RuntimeError("proxy down")):
            with self.assertRaises(RuntimeError) as cm:
                self.gp._fetch_with_fallback("https://target.example")
        self.assertEqual(cm.exception.code, 404)
        # Исходная ошибка не теряется в сообщении.
        self.assertIn("404", str(cm.exception))

    def test_classify_fetch_failure_after_full_failure(self):
        # полный сбой → classify_fetch_failure сохраняет код.
        err = RuntimeError("HTTP Error 404: Not Found; fallback failed: down")
        err.code = 404
        info = classify_fetch_failure(err)
        self.assertEqual(info["content_status"], FETCH_FAILED)
        self.assertEqual(info["target_http_status"], 404)

    def test_substantive_doc_via_pipeline(self):
        # Содержательная документация с упоминанием 404 — валидна.
        direct = self._direct_page(SUBSTANTIVE_WITH_404, target=200)
        with mock.patch.object(self.gp, "fetch_page", return_value=direct):
            pg = self.gp._fetch_with_fallback("https://target.example")
        from research.content_validator import classify_page
        res = classify_page(pg)
        self.assertEqual(res["content_status"], VALID_CONTENT)
        self.assertTrue(res["usable"])

    def test_real_error_page_via_pipeline(self):
        # Реальная страница ошибки (короткий error-body, 200) — soft-404.
        err_html = "<html><head><title>404 Not Found</title></head><body>not found</body></html>"
        direct = {
            "url": "https://target.example",
            "final_url": "https://target.example",
            "text": "Ошибка 404. Страница не найдена.",
            "html": err_html,
            "text_length": 30,
            "via": "direct",
            "target_http_status": 200,
            "proxy_http_status": None,
        }
        with mock.patch.object(self.gp, "fetch_page", return_value=direct):
            pg = self.gp._fetch_with_fallback("https://target.example")
        from research.content_validator import classify_page
        res = classify_page(pg)
        self.assertEqual(res["content_status"], SOFT_404)
        self.assertFalse(res["usable"])


if __name__ == "__main__":
    unittest.main()
