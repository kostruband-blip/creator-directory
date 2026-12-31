"""Тесты разбора ответа редактора (research/editorial_writer.py).

Неразобранный ответ после 2 попыток -> EditorialParseError и код выхода 3.
Сбой транспорта (исключение generate_content) остаётся отдельным (код 1, не 3).
"""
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
        # Поведение, а не текст исходника: main() возвращает код 3, __main__ передаёт его процессу.
        run_id = "20261229-100000-abc"
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "research" / "card-a" / "gemini-runs" / run_id
            run_dir.mkdir(parents=True)
            (run_dir / "evidence-store-bundle.json").write_text(
                '{"schema_version": 1, "claims": [], "sources": [], "evidence": []}', encoding="utf-8")
            (run_dir / "semantic-assessments.json").write_text('{"assessments": {}}', encoding="utf-8")
            env = mock.patch.dict("os.environ", {"MC_DATA": tmp})
            with env, \
                    mock.patch.object(ew, "_item_meta", return_value=("Тест", "2026-12-29")), \
                    mock.patch("research.source_materials.trusted_claim_ids", return_value=(set(), [])), \
                    mock.patch.object(ew, "read_supported_claim_allowlist", return_value=None), \
                    mock.patch.object(ew, "load_optional_use_cases", return_value=None), \
                    mock.patch.object(ew, "write_editorial", side_effect=ew.EditorialParseError("bad")):
                code = ew.main(["card-a", run_id])
            self.assertEqual(code, ew.EDITORIAL_PARSE_FAILED_EXIT)
            self.assertEqual(code, 3)
            self.assertFalse((run_dir / "editorial.json").exists())


if __name__ == "__main__":
    unittest.main()
