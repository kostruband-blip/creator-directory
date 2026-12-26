"""Блок B: тесты fetch_page() и process_one() из research/automatic_pipeline.py.

Покрывают разграничение target_http_status / proxy_http_status,
унифицированный контракт результата fetch_page (http_status присутствует
в обоих путях direct/fallback) и использование fallback-результата в
process_one() (без KeyError по полю http_status).

Сценарии:
- прямой HTTP 200 с текстом <1200 chars → fallback, http_status=200,
  target_http_status=200, proxy_http_status=200;
- прямой HTTP 404/403 → fallback, http_status=200, target_http_status=<code>;
- прямой успешный ответ >=1200 chars → без fallback, http_status=200;
- полный сбой fallback после короткого прямого ответа → исключение;
- process_one() после успешного fallback формирует fetch_results без
  KeyError и с разграниченными статусами;
- process_one() при сбое fallback фиксирует error-запись.
"""

import json
import sys
import tempfile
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


def _fallback_page(text, url="https://target.example"):
    # Именно то, что возвращает fetch_page() при fallback: единый контракт
    # с http_status, target_http_status, proxy_http_status.
    return {
        "url": url,
        "final_url": url,
        "status": 200,
        "http_status": 200,
        "content_type": "text/plain; charset=utf-8",
        "text": text,
        "text_length": len(text),
        "via": "fallback",
        "target_http_status": 200,
        "proxy_http_status": 200,
    }


def _http_error(code):
    err = RuntimeError(f"HTTP Error {code}: Not Found")
    err.code = code
    return err


class FetchPageContractTests(unittest.TestCase):
    """fetch_page(): единый контракт результата для direct и fallback."""

    def setUp(self):
        self.url = "https://target.example"

    def test_direct_200_long_text_no_fallback(self):
        # Direct 200 → длинный текст → http_status=200, via=direct.
        with mock.patch.object(ap, "_fetch_page_direct",
                               return_value=_direct_page(LONG_TEXT)) as m, \
                mock.patch.object(ap, "_jina_fallback_raw") as fb:
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["via"], "direct")
        self.assertEqual(pg["http_status"], 200)
        self.assertEqual(pg["target_http_status"], 200)
        self.assertIsNone(pg["proxy_http_status"])
        fb.assert_not_called()

    def test_direct_200_short_text_fallback(self):
        # Direct 200 → короткий текст → fallback 200.
        with mock.patch.object(ap, "_fetch_page_direct",
                               return_value=_direct_page(SHORT_TEXT)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["via"], "fallback")
        self.assertEqual(pg["http_status"], 200)
        self.assertEqual(pg["target_http_status"], 200)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_direct_404_fallback(self):
        # Direct 404 → fallback 200 → http_status=200, target=404.
        with mock.patch.object(ap, "_fetch_page_direct",
                               side_effect=_http_error(404)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["via"], "fallback")
        self.assertEqual(pg["http_status"], 200)
        self.assertEqual(pg["target_http_status"], 404)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_direct_403_fallback(self):
        with mock.patch.object(ap, "_fetch_page_direct",
                               side_effect=_http_error(403)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["http_status"], 200)
        self.assertEqual(pg["target_http_status"], 403)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_direct_429_fallback(self):
        with mock.patch.object(ap, "_fetch_page_direct",
                               side_effect=_http_error(429)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["target_http_status"], 429)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_direct_500_fallback(self):
        with mock.patch.object(ap, "_fetch_page_direct",
                               side_effect=_http_error(500)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["target_http_status"], 500)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_short_direct_full_fallback_failure(self):
        # Короткий прямой ответ + fallback тоже упал → исключение.
        with mock.patch.object(ap, "_fetch_page_direct",
                               return_value=_direct_page(SHORT_TEXT)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  side_effect=RuntimeError("proxy down")):
            with self.assertRaises(RuntimeError) as cm:
                ap.fetch_page(self.url)
        self.assertIn("proxy down", str(cm.exception))

    def test_short_direct_explicit_non_200_status(self):
        # Короткий прямой ответ с явным http_status (206).
        with mock.patch.object(ap, "_fetch_page_direct",
                               return_value=_direct_page(SHORT_TEXT,
                                                         http_status=206)), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["target_http_status"], 206)
        self.assertEqual(pg["proxy_http_status"], 200)

    def test_short_direct_string_response(self):
        # Строковый прямой ответ (не dict) <1200 → fallback.
        with mock.patch.object(ap, "_fetch_page_direct",
                               return_value=SHORT_TEXT), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["via"], "fallback")
        self.assertEqual(pg["http_status"], 200)
        self.assertEqual(pg["target_http_status"], 200)

    def test_http_status_extracted_from_error_message(self):
        err = RuntimeError("HTTP Error 503: Service Unavailable")
        with mock.patch.object(ap, "_fetch_page_direct",
                               side_effect=err), \
                mock.patch.object(ap, "_jina_fallback_raw",
                                  return_value=LONG_TEXT):
            pg = ap.fetch_page(self.url)
        self.assertEqual(pg["target_http_status"], 503)
        self.assertEqual(pg["proxy_http_status"], 200)


class ProcessOnePageUsabilityTests(unittest.TestCase):
    """Блокер №1: отсев soft-404 / generic shell до raw_sources.

    process_one() должен пропускать классify_page() перед добавлением
    страницы в raw_sources/snippets. Непригодные страницы не становятся
    источниками evidence. Решение о пригодности принимается по
    результату classify_page(), а не только по HTTP-статусу прокси.
    """

    def _run_process_one(self, pages_by_url):
        """Запуск process_one с замоканной очередью и fetch_page.

        pages_by_url: {url: page}. Возвращает (report, captured_sources).
        """
        ap._STAGE1_DROPPED.clear() if hasattr(ap, "_STAGE1_DROPPED") else None

        urls = list(pages_by_url.keys())

        class FakeQueue:
            def claim_next(self):
                return {
                    "candidate_id": "cand-ap-us",
                    "name": "Test Product",
                    "url": urls[0],
                    "discovered_data": {"source_record": {
                        "id": "test-product-us",
                        "item_kind": "ai_service",
                        "tg": urls[1] if len(urls) > 1 else None,
                    }},
                }

            def set_status(self, cid, status, error=None):
                self.status = status

        fake_dossier = {
            "candidateClaims": [],
            "evidence": [],
            "evidenceCoverage": {"missingSections": []},
            "publishable": False,
        }
        captured = {}

        def capture_dossier(*a, **k):
            captured["raw_sources"] = k.get("raw_sources", [])
            return fake_dossier

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(ap, "CandidateQueue", lambda: FakeQueue()), \
                    mock.patch.object(ap, "fetch_page",
                                      side_effect=lambda u, *a, **k: pages_by_url[u]), \
                    mock.patch.object(ap, "build_dossier",
                                      side_effect=capture_dossier), \
                    mock.patch.object(ap, "export_store_bundle",
                                      return_value={}), \
                    mock.patch.object(ap, "write_dossier", lambda *a, **k: None), \
                    mock.patch.object(ap, "app_data_root", lambda: Path(td)):
                ap.process_one()
            report = json.loads(
                (Path(td) / "test-product-us" / "collection-report.json")
                .read_text(encoding="utf-8"))
        return report, captured.get("raw_sources", [])

    def _soft_404_page(self, url="https://soft404.example"):
        return {
            "url": url,
            "final_url": url,
            "content_type": "text/html",
            "http_status": 200,
            "text": "Page not found",
            "text_length": 15,
            "html": "<html><head><title>404 Not Found</title></head>"
                    "<body>Page not found</body></html>",
        }

    def _shell_page(self, url="https://shell.example"):
        # Текст состоит из навигационных элементов → generic_shell.
        text = " ".join(
            "home menu footer login register cookie privacy terms".split()
            * 10)
        return {
            "url": url,
            "final_url": url,
            "content_type": "text/html",
            "http_status": 200,
            "text": text,
            "text_length": len(text),
            "html": "<html><body>home menu footer</body></html>",
        }

    def test_a_soft_404_excluded(self):
        # Тест A: soft-404 → страница не попадает в raw_sources/snippets.
        page = self._soft_404_page()
        report, sources = self._run_process_one(
            {"https://soft404.example/": page})
        fr = report["fetch_results"][0]
        self.assertEqual(fr["content_status"], "soft_404")
        self.assertNotIn("excerpt_captured", fr)
        self.assertEqual(sources, [])

    def test_b_generic_shell_excluded(self):
        # Тест B: generic shell → страница не попадает в raw_sources.
        page = self._shell_page()
        report, sources = self._run_process_one(
            {"https://shell.example/": page})
        fr = report["fetch_results"][0]
        self.assertEqual(fr["content_status"], "generic_shell")
        self.assertEqual(sources, [])

    def test_c_usable_page_processed(self):
        # Тест C: usable=True → страница обрабатывается как раньше.
        page = _fallback_page(LONG_TEXT, url="https://ok.example/")
        report, sources = self._run_process_one(
            {"https://ok.example/": page})
        fr = report["fetch_results"][0]
        self.assertEqual(fr["via"], "fallback")
        self.assertTrue(fr["excerpt_captured"])
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["url"], "https://ok.example/")

    def test_d_unusable_and_usable_in_one_run(self):
        # Тест D: непригодная и пригодная страницы в одном запуске —
        # первая исключается, вторая продолжает обрабатываться.
        pages = {
            "https://bad.example/": self._soft_404_page(
                url="https://bad.example/"),
            "https://good.example/": _fallback_page(
                LONG_TEXT, url="https://good.example/"),
        }
        report, sources = self._run_process_one(pages)
        by_url = {fr["requested_url"]: fr for fr in report["fetch_results"]}
        self.assertEqual(by_url["https://bad.example/"]["content_status"],
                         "soft_404")
        self.assertTrue(by_url["https://good.example/"]["excerpt_captured"])
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["url"], "https://good.example/")

    def test_e_fallback_200_with_target_404_status_preserved(self):
        # Тест E: fallback вернул 200, цель — 404. Статусы сохраняются
        # раздельно; решение о пригодности — по classify_page().
        # Блок A: явный target-404 НЕ оправдывает содержательный текст
        # fallback-прокси — страница непригодна (http_error), но статусы
        # целевого URL не заменены на 200 прокси.
        page = _fallback_page(LONG_TEXT, url="https://e.example/")
        page["target_http_status"] = 404
        report, sources = self._run_process_one(
            {"https://e.example/": page})
        fr = report["fetch_results"][0]
        self.assertEqual(fr["http_status"], 200)
        self.assertEqual(fr["target_http_status"], 404)
        self.assertEqual(fr["proxy_http_status"], 200)
        self.assertEqual(fr["content_status"], "http_error")
        self.assertEqual(sources, [])

    def test_f_target_error_without_substantive_text_excluded(self):
        # Тест E (дополнение): цель 404, fallback-текст не содержательный
        # → не пригоден даже при proxy_http_status=200.
        page = _fallback_page(SHORT_TEXT, url="https://e2.example/")
        page["target_http_status"] = 404
        report, sources = self._run_process_one(
            {"https://e2.example/": page})
        fr = report["fetch_results"][0]
        self.assertEqual(fr["target_http_status"], 404)
        self.assertEqual(fr["proxy_http_status"], 200)
        self.assertEqual(fr["content_status"], "http_error")
        self.assertEqual(sources, [])


class ProcessOneFallbackTests(unittest.TestCase):
    """process_one(): использование fallback-результата без KeyError."""

    def _run_process_one(self, page):
        """Запуск automatic_pipeline.process_one с замоканной очередью.

        Возвращает report (dict) из collection-report.json.
        """
        ap._STAGE1_DROPPED.clear() if hasattr(ap, "_STAGE1_DROPPED") else None

        class FakeQueue:
            def claim_next(self):
                return {
                    "candidate_id": "cand-ap-1",
                    "name": "Test Product",
                    "url": "https://target.example/",
                    "discovered_data": {"source_record": {
                        "id": "test-product", "item_kind": "ai_service"}},
                }

            def set_status(self, cid, status, error=None):
                self.status = status

        fake_dossier = {
            "candidateClaims": [],
            "evidence": [],
            "evidenceCoverage": {"missingSections": []},
            "publishable": False,
        }
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(ap, "CandidateQueue", lambda: FakeQueue()), \
                    mock.patch.object(ap, "fetch_page", return_value=page), \
                    mock.patch.object(ap, "build_dossier",
                                      return_value=fake_dossier), \
                    mock.patch.object(ap, "export_store_bundle",
                                      return_value={}), \
                    mock.patch.object(ap, "write_dossier", lambda *a, **k: None), \
                    mock.patch.object(ap, "app_data_root", lambda: Path(td)):
                ap.process_one()
            report = json.loads(
                (Path(td) / "test-product" / "collection-report.json")
                .read_text(encoding="utf-8"))
        return report

    def test_process_one_fallback_no_keyerror(self):
        # process_one() после успешного fallback — без KeyError, с
        # разграниченными статусами в fetch_results.
        page = _fallback_page(LONG_TEXT)
        report = self._run_process_one(page)
        fr = report["fetch_results"][0]
        self.assertEqual(fr["via"], "fallback")
        self.assertEqual(fr["http_status"], 200)
        self.assertEqual(fr["target_http_status"], 200)
        self.assertEqual(fr["proxy_http_status"], 200)
        self.assertEqual(fr["requested_url"], "https://target.example/")
        self.assertTrue(fr["excerpt_captured"])

    def test_process_one_fallback_with_target_error(self):
        # Fallback-результат с ошибкой целевого сайта (404).
        # Блок A: target-404 фиксируется, статусы разграничены, но
        # страница непригодна — diagnosis без KeyError.
        page = _fallback_page(LONG_TEXT)
        page["target_http_status"] = 404
        report = self._run_process_one(page)
        fr = report["fetch_results"][0]
        self.assertEqual(fr["http_status"], 200)
        self.assertEqual(fr["target_http_status"], 404)
        self.assertEqual(fr["proxy_http_status"], 200)
        self.assertEqual(fr["content_status"], "http_error")

    def test_process_one_direct_no_keyerror(self):
        # Direct-результат тоже проходит process_one без KeyError.
        page = _direct_page(LONG_TEXT)
        report = self._run_process_one(page)
        fr = report["fetch_results"][0]
        self.assertEqual(fr["via"], "direct")
        self.assertEqual(fr["http_status"], 200)
        self.assertIsNone(fr["proxy_http_status"])

    def test_process_one_fetch_failure_recorded(self):
        # Сбой fetch_page → error-запись в fetch_results (не KeyError).
        class FailingQueue:
            def claim_next(self):
                return {
                    "candidate_id": "cand-ap-2",
                    "name": "X",
                    "url": "https://target.example/",
                    "discovered_data": {"source_record": {
                        "id": "x-item", "item_kind": "ai_service"}},
                }

            def set_status(self, cid, status, error=None):
                self.status = status

        fake_dossier = {
            "candidateClaims": [],
            "evidence": [],
            "evidenceCoverage": {"missingSections": []},
            "publishable": False,
        }
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(ap, "CandidateQueue", lambda: FailingQueue()), \
                    mock.patch.object(ap, "fetch_page",
                                      side_effect=RuntimeError("boom")), \
                    mock.patch.object(ap, "build_dossier",
                                      return_value=fake_dossier), \
                    mock.patch.object(ap, "export_store_bundle",
                                      return_value={}), \
                    mock.patch.object(ap, "write_dossier", lambda *a, **k: None), \
                    mock.patch.object(ap, "app_data_root", lambda: Path(td)):
                ap.process_one()
            report = json.loads(
                (Path(td) / "x-item" / "collection-report.json")
                .read_text(encoding="utf-8"))
        fr = report["fetch_results"][0]
        self.assertIn("error", fr)
        self.assertIn("boom", fr["error"])


if __name__ == "__main__":
    unittest.main()
