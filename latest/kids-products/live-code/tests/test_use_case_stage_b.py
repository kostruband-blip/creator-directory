"""Вариант B: use-case этап без HTTP, редактор с подтверждёнными шагами.

Все тесты офлайн: сеть и Gemini подменены; при любом обращении к urlopen тест падает.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _no_network(*_a, **_k):
    raise AssertionError("network access attempted")


class SavedRunPagesTests(unittest.TestCase):
    def test_no_http_when_raw_index_missing(self):
        from research import use_case_agent
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "20261228-000000-000001"
            run.mkdir()
            (run / "source-materials.json").write_text(json.dumps([{
                "url": "https://example.test/a", "requested_url": "https://example.test/a",
                "final_url": "https://example.test/a", "text": "x" * 500, "usable": True,
                "request_id": "r1", "run_id": run.name,
                "raw_http": {"request_id": "r1", "sha256": "0" * 64, "body_file": "missing.body"},
            }]), encoding="utf-8")
            with mock.patch("urllib.request.urlopen", side_effect=_no_network), \
                 mock.patch("research.gemini_pipeline._fetch_with_fallback", side_effect=_no_network):
                pages, diag = use_case_agent._pages_from_saved_run(run)
            self.assertEqual(pages, [])
            self.assertEqual(diag["materials_loaded"], 0)
            self.assertTrue(diag["rejected"], "unverifiable material must be rejected with a reason")


class EditorialDisclosureTests(unittest.TestCase):
    def _run(self, use_cases_payload, run_name="20261228-000000-000002"):
        from research import editorial_writer
        claims = [{"category": "capability", "statement": "Функция A"}]
        reply = {"lead": "Сервис для семьи. Подходит детям.", "pros": ["Удобно"], "tradeoffs": ["Есть лимит"],
                 "verdict": "Подойдёт семьям.", "faq": [{"q": "Сколько стоит?", "a": "Бесплатно."},
                                                       {"q": "С какого возраста?", "a": "С 3 лет."}]}
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / run_name
            run.mkdir()
            fake = {"text": json.dumps(reply, ensure_ascii=False), "model": "replay"}
            with mock.patch.object(editorial_writer, "generate_content", return_value=fake) as gen:
                data = editorial_writer.write_editorial(run, claims, "Пример", 4, "2026-12-28",
                                                        use_cases_payload=use_cases_payload)
            return data, gen

    def test_zero_verified_steps_no_confirmed_claim(self):
        data, gen = self._run({"run_id": "20261228-000000-000002", "use_cases": [
            {"problem": "P", "evidence_status": "partial", "workflow": ["Шаг"], "missing_evidence": ["partial_workflow_0_of_1"]}]})
        self.assertNotIn("сверен", data["disclosure"].lower())
        self.assertIn("Подтверждённых шагов сценариев нет", data["disclosure"])
        self.assertEqual(data["verified_workflow_steps"], 0)
        # humanization_status вычисляет только scripts/card-status.mjs (единый владелец)
        self.assertNotIn("humanization_status", data)
        prompt = gen.call_args[0][0]
        self.assertIn("не описывай шаги", prompt)

    def test_other_run_payload_is_ignored(self):
        data, gen = self._run({"run_id": "OTHER-RUN", "use_cases": [
            {"problem": "P", "evidence_status": "supported", "workflow": ["Открыть", "Нажать"], "missing_evidence": []}]})
        self.assertEqual(data["verified_workflow_steps"], 0)
        self.assertNotIn("Открыть", gen.call_args[0][0])

    def test_verified_steps_counted_for_current_run(self):
        data, gen = self._run({"run_id": "20261228-000000-000002", "use_cases": [
            {"problem": "P", "evidence_status": "supported", "workflow": ["Открыть", "Нажать"], "missing_evidence": []}]})
        self.assertEqual(data["verified_workflow_steps"], 2)
        # Фраза о сверке не связывается с числом шагов workflow
        self.assertNotIn("сверен", data["disclosure"].lower())
        self.assertIn("Подтверждено шагов сценариев: 2", data["disclosure"])
        self.assertIn("Открыть", gen.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
