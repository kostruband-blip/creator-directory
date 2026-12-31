"""Тесты разбора ответа редактора (research/editorial_writer.py).

Неразобранный ответ после 2 попыток -> EditorialParseError и код выхода 3.
Сбой транспорта (исключение generate_content) остаётся отдельным (код 1, не 3).
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from research import editorial_writer as ew


CLAIMS = [{"category": "pricing", "statement": "Есть бесплатный тариф."}]


class EditorialParseTests(unittest.TestCase):
    def _run(self, responses):
        it = iter(responses)

        def fake(prompt, **kwargs):
            item = next(it)
            if isinstance(item, Exception):
                raise item
            return {"text": item}

        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run-1"
            run_dir.mkdir()
            with mock.patch.object(ew, "generate_content", side_effect=fake):
                return ew.write_editorial(run_dir, CLAIMS, "Item", 1, "2026-12-29")

    def test_exit_code_constant_is_3(self):
        self.assertEqual(ew.EDITORIAL_PARSE_FAILED_EXIT, 3)

    def test_two_unparseable_responses_raise_parse_error(self):
        with self.assertRaises(ew.EditorialParseError) as cm:
            self._run(["не json {{{", "совсем не json"])
        self.assertIn("after 2 attempts", str(cm.exception))

    def test_non_object_json_twice_raises_parse_error(self):
        with self.assertRaises(ew.EditorialParseError):
            self._run(["[1, 2, 3]", "\"строка\""])

    def test_second_attempt_success_is_accepted(self):
        result = self._run(["битый ответ", '{"lead": "Тест", "pros": [], "tradeoffs": [], "verdict": "", "faq": []}'])
        self.assertIsInstance(result, dict)

    def test_transport_error_is_not_parse_error(self):
        with self.assertRaises(RuntimeError) as cm:
            self._run([RuntimeError("network down")])
        self.assertNotIsInstance(cm.exception, ew.EditorialParseError)


class ParseFailureExitCodeTests(unittest.TestCase):
    def test_main_maps_parse_error_to_exit_3(self):
        src = (Path(ew.__file__)).read_text(encoding="utf-8")
        self.assertIn("except EditorialParseError", src)
        self.assertIn("raise SystemExit(EDITORIAL_PARSE_FAILED_EXIT)", src)


if __name__ == "__main__":
    unittest.main()
