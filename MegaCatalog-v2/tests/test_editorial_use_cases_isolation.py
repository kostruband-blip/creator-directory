"""Необязательный use-cases.json: битый файл не останавливает редактора."""
import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from research import editorial_writer as ew

RUN = "20261228-000000-000003"
REPLY = {"lead": "Сервис для семьи.", "pros": ["Удобно"], "tradeoffs": ["Есть лимит"],
         "verdict": "Подойдёт семьям.",
         "faq": [{"q": "Сколько стоит?", "a": "Бесплатно."}, {"q": "С какого возраста?", "a": "С 3 лет."}]}
CLAIMS = [{"category": "capability", "statement": "Функция A"}]


class LoadOptionalUseCasesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self._tmp.name) / "use-cases.json"

    def tearDown(self):
        self._tmp.cleanup()

    def _load(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            payload = ew.load_optional_use_cases(self.path)
        return payload, err.getvalue()

    def test_missing_file_returns_none_silently(self):
        payload, err = self._load()
        self.assertIsNone(payload)
        self.assertEqual(err, "")

    def test_broken_json_warns_and_returns_none(self):
        self.path.write_text('{"run_id": "x", "use_cases": [', encoding="utf-8")
        payload, err = self._load()
        self.assertIsNone(payload)
        self.assertIn("EDITORIAL_WARN", err)
        self.assertIn("JSONDecodeError", err)

    def test_invalid_utf8_warns_and_returns_none(self):
        self.path.write_bytes(b"\xff\xfe\x00broken")
        payload, err = self._load()
        self.assertIsNone(payload)
        self.assertIn("UnicodeDecodeError", err)

    def test_list_top_level_warns_and_returns_none(self):
        self.path.write_text(json.dumps([{"run_id": RUN}]), encoding="utf-8")
        payload, err = self._load()
        self.assertIsNone(payload)
        self.assertIn("expected object", err)

    def test_valid_object_is_returned_unchanged(self):
        data = {"run_id": RUN, "use_cases": []}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        payload, err = self._load()
        self.assertEqual(payload, data)
        self.assertEqual(err, "")


class EditorialContinuesTest(unittest.TestCase):
    """Редактор продолжает работу с пустым списком сценариев при битом use-cases.json."""

    def _write(self, use_cases_bytes):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        run_dir = pathlib.Path(root.name) / RUN
        run_dir.mkdir()
        if use_cases_bytes is not None:
            (run_dir / "use-cases.json").write_bytes(use_cases_bytes)
        return run_dir

    def _run_editor(self, run_dir):
        fake = {"text": json.dumps(REPLY, ensure_ascii=False), "model": "fake"}
        err = io.StringIO()
        with mock.patch.object(ew, "generate_content", return_value=fake) as gen, \
                contextlib.redirect_stderr(err):
            payload = ew.load_optional_use_cases(run_dir / "use-cases.json")
            data = ew.write_editorial(run_dir, CLAIMS, "Item", 2, "2026-12-28", use_cases_payload=payload)
        return data, gen, err.getvalue()

    def _assert_continues_without_scenarios(self, run_dir):
        data, gen, _ = self._run_editor(run_dir)
        self.assertEqual(gen.call_count, 1)
        self.assertEqual(data["verified_workflow_steps"], 0)
        self.assertIn("Подтверждённых шагов сценариев нет", data["disclosure"])
        self.assertTrue((run_dir / "editorial.json").exists())

    def test_broken_json_continues_without_scenarios(self):
        run_dir = self._write(b'{"run_id": ')
        self._assert_continues_without_scenarios(run_dir)
        _, _, err = self._run_editor(run_dir)
        self.assertIn("EDITORIAL_WARN", err)

    def test_wrong_top_level_type_continues_without_scenarios(self):
        run_dir = self._write(b"[1, 2, 3]")
        self._assert_continues_without_scenarios(run_dir)

    def test_missing_file_continues_without_scenarios(self):
        run_dir = self._write(None)
        self._assert_continues_without_scenarios(run_dir)

    def test_valid_file_with_verified_steps_is_used(self):
        payload = {"run_id": RUN, "use_cases": [{"problem": "P", "evidence_status": "supported",
                                                  "missing_evidence": [], "workflow": ["Шаг 1"]}]}
        run_dir = self._write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        data, _, err = self._run_editor(run_dir)
        self.assertEqual(data["verified_workflow_steps"], 1)
        self.assertEqual(err, "")


if __name__ == "__main__":
    unittest.main()
