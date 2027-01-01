"""PR 7: диагностика сбоев сбора в строках fetch_results.

Каждая строка сбоя получает существующие поля (reason, content_status, target_http_status) и новые
безопасные поля: error_type (тип исходного исключения), error_detail (короткое очищенное сообщение,
только если оно есть), failure_stage (direct / fallback / fetch). Неизвестные исключения остаются
под своим именем и не превращаются в network_error и не дают пустого успешного ответа.

Сеть не используется: подменяются _fetch_page_direct, _jina_fallback_raw, _fetch_with_fallback
и _write_raw_http. Обёртка fetch_page, классификация и строка fetch_results настоящие.
"""
import io
import os
import socket
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from research import automatic_pipeline as ap
from research import gemini_pipeline as gp
from research.discovery_safety import UnsafeURL, safe_error_message
from research.content_validator import VALID_CONTENT

URL = "https://product.example/pricing"
TEXT = "Product pricing details and plans for the service. " * 40


def _fake_page(url=URL):
    return {
        "url": url, "requested_url": url, "final_url": url,
        "http_status": 200, "target_http_status": 200, "proxy_http_status": None,
        "via": "direct", "content_type": "text/html", "charset": "utf-8",
        "raw_bytes": ("<html><body>" + TEXT + "</body></html>").encode(),
        "html": "<html><body>" + TEXT + "</body></html>", "text": TEXT,
        "response_headers": {"Content-Type": "text/html"}, "attempts": [], "elapsed_ms": 1,
        "outcome": "received",
    }


class FetchFailureDiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = mock.patch.dict(os.environ, {"MC_SITEMAP_DISCOVERY": "0",
                                           "MC_DATA": str(Path(self._tmp.name) / "data")})
        env.start()
        self.addCleanup(env.stop)

    def _collect(self, fetch_side_effect=None, direct=None, fallback=None, urls=(URL,)):
        """Запуск _collect_run_pages; строки fetch_results возвращаются как есть."""
        root = Path(tempfile.mkdtemp(dir=self._tmp.name))
        patches = [mock.patch.object(gp, "_collect_candidate_urls", return_value=list(urls))]
        if fetch_side_effect is not None:
            patches.append(mock.patch.object(gp, "_fetch_with_fallback", side_effect=fetch_side_effect))
        if direct is not None:
            patches.append(mock.patch.object(ap, "_fetch_page_direct", side_effect=direct))
        if fallback is not None:
            patches.append(mock.patch.object(ap, "_jina_fallback_raw", side_effect=fallback))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        _, _, results, _ = gp._collect_run_pages({"candidate_id": "c", "url": urls[0]}, {"id": "i"},
                                                 root, root.name)
        return results

    def _row(self, results):
        failed = [r for r in results if r.get("status") == "failed"]
        self.assertEqual(len(failed), 1, results)
        return failed[0]

    # --- RuntimeError ---

    def test_runtime_error_with_message_keeps_message_and_stage(self):
        row = self._row(self._collect(fetch_side_effect=RuntimeError("boom")))
        self.assertEqual(row["reason"], "RuntimeError")  # существующее поле не менялось
        self.assertEqual(row["error_type"], "RuntimeError")
        self.assertEqual(row["error_detail"], "boom")
        self.assertEqual(row["failure_stage"], "fetch")
        self.assertFalse(row["usable"])

    def test_runtime_error_without_message_has_no_invented_detail(self):
        row = self._row(self._collect(fetch_side_effect=RuntimeError()))
        self.assertEqual(row["error_type"], "RuntimeError")
        self.assertNotIn("error_detail", row)

    # --- транспортные ошибки через настоящий fetch_page ---

    def test_timeout_is_reported_with_root_cause_and_fallback_stage(self):
        row = self._row(self._collect(
            direct=socket.timeout("timed out"),
            fallback=TimeoutError("proxy timed out")))
        self.assertEqual(row["reason"], "RuntimeError")  # обёртка fetch_page, как раньше
        self.assertEqual(row["error_type"], "TimeoutError")
        self.assertEqual(row["failure_stage"], "fallback")
        self.assertEqual(row["error_detail"], "proxy timed out")

    def test_http_error_keeps_target_status_and_root_cause(self):
        def http(status):
            return urllib.error.HTTPError(URL, status, "err", {}, io.BytesIO(b"body"))
        row = self._row(self._collect(direct=http(404), fallback=http(503)))
        self.assertEqual(row["target_http_status"], 404)
        self.assertEqual(row["proxy_http_status"], 503)
        self.assertEqual(row["error_type"], "HTTPError")
        self.assertEqual(row["failure_stage"], "fallback")
        self.assertNotIn("body", row.get("error_detail", ""))  # тело ответа не попадает в диагностику

    def test_unsafe_url_refusal_is_reported_sanitized(self):
        refusal = UnsafeURL("host_not_allowed: https://evil.example/info?access_token=SECRET1")
        row = self._row(self._collect(direct=refusal, fallback=UnsafeURL("host_not_allowed: https://evil.example/x")))
        self.assertEqual(row["error_type"], "UnsafeURL")
        self.assertEqual(row["reason"], "host_not_allowed")  # существующая классификация сохранена
        self.assertIn("evil.example", row["error_detail"])
        self.assertNotIn("SECRET1", str(row))

    def test_parse_error_is_reported_as_its_own_type(self):
        row = self._row(self._collect(
            direct=ValueError("parse failed at line 3"),
            fallback=ValueError("parse failed at line 3")))
        self.assertEqual(row["error_type"], "ValueError")
        self.assertEqual(row["error_detail"], "parse failed at line 3")

    def test_unexpected_exception_stays_explicitly_unknown(self):
        row = self._row(self._collect(fetch_side_effect=KeyError("unexpected")))
        self.assertEqual(row["error_type"], "KeyError")
        self.assertEqual(row["reason"], "KeyError")
        self.assertNotEqual(row["reason"], "network_error")
        self.assertNotEqual(row["error_type"], "network_error")
        self.assertEqual(row["failure_stage"], "fetch")
        self.assertFalse(row["usable"])

    def test_unexpected_exception_inside_transport_is_not_masked(self):
        row = self._row(self._collect(direct=KeyError("odd"), fallback=KeyError("odd")))
        self.assertEqual(row["error_type"], "KeyError")
        self.assertEqual(row["failure_stage"], "fallback")

    # --- ошибка записи файла ---

    def test_archive_write_error_is_a_fetch_failure_not_a_usable_page(self):
        with mock.patch.object(ap, "_write_raw_http", side_effect=OSError("disk full")):
            results = self._collect(fetch_side_effect=lambda url: _fake_page(url))
        row = results[0]
        self.assertEqual(row["content_status"], "fetch_failed")
        self.assertEqual(row["reason"], "raw_archive_unavailable")
        self.assertFalse(row["usable"])
        self.assertNotEqual(row.get("content_status"), VALID_CONTENT)

    # --- фильтрация секретов и личных данных ---

    def test_safe_message_strips_tokens_headers_and_personal_data(self):
        msg = safe_error_message(RuntimeError(
            "Authorization: Bearer abc.def.ghi token=SECRET2 password: hunter2 "
            "https://u:pw@product.example/p?api_key=KEY3#frag mail jane.doe@example.com\n"
            "response body: Jane Doe, card 4111"))
        for leaked in ("abc.def.ghi", "SECRET2", "hunter2", "KEY3", "frag", "pw@",
                       "jane.doe@example.com", "response body", "4111"):
            self.assertNotIn(leaked, msg)
        self.assertIn("product.example/p", msg)
        self.assertIn("<redacted>", msg)
        self.assertIn("<email>", msg)

    def test_safe_message_removes_control_characters_and_limits_length(self):
        msg = safe_error_message(RuntimeError("x\x00\x1b[31m" + "y" * 500))
        self.assertNotIn("\x00", msg)
        self.assertNotIn("\x1b", msg)
        self.assertLessEqual(len(msg), 200)
        self.assertTrue(msg.endswith("..."))

    def test_row_never_contains_secrets_from_exception_message(self):
        row = self._row(self._collect(fetch_side_effect=RuntimeError(
            "fetch failed: Cookie: session=S4 and https://product.example/a?token=T5")))
        blob = str(row)
        self.assertNotIn("S4", blob)
        self.assertNotIn("T5", blob)
        self.assertIn("product.example/a", row["error_detail"])


if __name__ == "__main__":
    unittest.main()
