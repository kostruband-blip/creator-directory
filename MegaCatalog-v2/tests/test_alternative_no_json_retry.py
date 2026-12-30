"""Повторы JSON/структурных ошибок по секциям Gemini-pipeline.

- alternative (необязательная секция): 0 повторов JSON/структурных ошибок, пропуск секции;
- остальные секции: прежнее число запросов (MAX_JSON_RETRIES + 1);
- повтор после structure_validation_failed получает только ошибки текущего ответа;
- claims_returned — длина распарсенного массива claims до фильтрации.

Сеть не используется: generate_content подменяется.
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import research.gemini_pipeline as gp  # noqa: E402

VALID_CLAIM = {
    "category": "pricing",
    "statement": "Тариф стоит 29 долларов в месяц.",
    "source_url": "https://www.bark.us:443/",
    "quote": "The starter plan costs $29 per month.",
}
MAT = [{"url": "https://www.bark.us:443/", "text": "The starter plan costs $29 per month."}]
PARSE_ERROR = "not valid json {"


def _valid_response():
    return json.dumps({"claims": [VALID_CLAIM]})


def _missing_field_response(missing):
    claim = {k: v for k, v in VALID_CLAIM.items() if k != missing}
    return json.dumps({"claims": [claim]})


def _reply(text):
    return {"text": text, "model": "test-model"}


class _PassTestBase(unittest.TestCase):
    def setUp(self):
        gp._STAGE1_JSON_DIAG.clear()
        gp._STAGE1_SECTION_FAILURES.clear()
        gp._STAGE1_RAW_LOG.clear()

    def _run_pass(self, cat, replies):
        """Вызывает _ask_pass с последовательностью ответов; возвращает (мок, исключение|None)."""
        mock_gen = mock.Mock(side_effect=[_reply(t) for t in replies])
        with mock.patch.object(gp, "generate_content", mock_gen):
            try:
                gp._ask_pass(MAT, cat, "focus", "Bark", item_id="test-item")
                err = None
            except RuntimeError as exc:
                err = exc
        return mock_gen, err


class AlternativeNoJsonRetryTest(_PassTestBase):

    def test_alternative_json_error_is_one_request_and_recorded_skip(self):
        gen, err = self._run_pass("alternative", [PARSE_ERROR] * 5)
        self.assertEqual(gen.call_count, 1)
        self.assertIsNotNone(err)
        self.assertIn("after 0 retries", str(err))
        self.assertIn("alternative", gp._STAGE1_SECTION_FAILURES)
        self.assertTrue(gp._STAGE1_SECTION_FAILURES["alternative"].startswith(
            "json_parse_or_structure_failure"))

    def test_alternative_structure_error_is_one_request(self):
        gen, err = self._run_pass("alternative", [_missing_field_response("quote")] * 5)
        self.assertEqual(gen.call_count, 1)
        self.assertIsNotNone(err)
        self.assertIn("structure_validation_failed", str(err))
        self.assertEqual(gen.call_count, 1)

    def test_alternative_valid_empty_claims_keeps_prior_extra_request(self):
        # (в) валидный JSON с пустым claims — прежняя логика: один дополнительный запрос.
        gen, err = self._run_pass("alternative", [json.dumps({"claims": []}), _valid_response()])
        self.assertIsNone(err)
        self.assertEqual(gen.call_count, 2)


class PricingRetryUnchangedTest(_PassTestBase):

    def test_other_sections_keep_three_requests_on_json_errors(self):
        for cat in ("capability", "pricing", "limit", "audience", "caveat"):
            with self.subTest(section=cat):
                gp._STAGE1_JSON_DIAG.clear()
                gp._STAGE1_SECTION_FAILURES.clear()
                gen, err = self._run_pass(cat, [PARSE_ERROR] * 5)
                self.assertEqual(gen.call_count, gp.MAX_JSON_RETRIES + 1)
                self.assertIn("after 2 retries", str(err))

    def test_transport_error_is_not_retried_inside_section(self):
        # (б) транспортная ошибка уходит наверх без повтора внутри секции.
        gen = mock.Mock(side_effect=RuntimeError("All carousel cells failed"))
        with mock.patch.object(gp, "generate_content", gen):
            with self.assertRaisesRegex(RuntimeError, "All carousel cells failed"):
                gp._ask_pass(MAT, "alternative", "focus", "Bark", item_id="test-item")
        self.assertEqual(gen.call_count, 1)
        self.assertNotIn("alternative", gp._STAGE1_SECTION_FAILURES)


class RetryPromptTest(_PassTestBase):

    def test_retry_prompt_contains_only_current_failed_response_errors(self):
        # Ответ 1: нет quote. Ответ 2: нет source_url. Ответ 3: валидный.
        replies = [
            _missing_field_response("quote"),
            _missing_field_response("source_url"),
            _valid_response(),
        ]
        gen, err = self._run_pass("pricing", replies)
        self.assertIsNone(err)
        self.assertEqual(gen.call_count, 3)
        prompt_after_first = gen.call_args_list[1].args[0]
        prompt_after_second = gen.call_args_list[2].args[0]
        self.assertIn("$.claims[0].quote", prompt_after_first)
        self.assertNotIn("$.claims[0].source_url", prompt_after_first)
        self.assertIn("$.claims[0].source_url", prompt_after_second)
        self.assertNotIn("$.claims[0].quote", prompt_after_second)
        self.assertIn('{"claims": [...]}', prompt_after_second)
        self.assertIn("statement, category, source_url, quote", prompt_after_second)


class ClaimsReturnedTest(_PassTestBase):

    def test_claims_returned_is_raw_array_length_before_filtering(self):
        # Ответ 1: 5 элементов, у трёх нет quote (структурная ошибка) → попытка провалена,
        # но массив распарсен: claims_returned = 5. Ответ 2: 1 валидный элемент.
        five = {"claims": [dict(VALID_CLAIM) for _ in range(2)] +
                [{"category": "pricing", "statement": "x", "source_url": "https://a/"} for _ in range(3)]}
        gen, err = self._run_pass("pricing", [json.dumps(five), _valid_response()])
        self.assertIsNone(err)
        attempts = [d for d in gp._STAGE1_JSON_DIAG if d.get("section") == "pricing"]
        self.assertEqual([d["claims_returned"] for d in attempts], [5, 1])

    def test_section_claims_returned_sums_known_counts_only(self):
        gen, err = self._run_pass("pricing", [PARSE_ERROR, _valid_response()])
        self.assertIsNone(err)
        sections = gp._build_section_diagnostics(
            [("pricing", set(), "")], gp._STAGE1_RAW_LOG, gp._STAGE1_JSON_DIAG,
            {}, [VALID_CLAIM | {"match_type": "exact"}])
        s = sections[0]
        self.assertEqual(s["claims_returned"], 1)
        self.assertEqual(s["claims_returned_unknown_attempts"], 1)

    def test_unparseable_json_gives_no_invented_number(self):
        gen, err = self._run_pass("alternative", [PARSE_ERROR])
        d = [x for x in gp._STAGE1_JSON_DIAG if x.get("section") == "alternative"][0]
        self.assertIsNone(d["claims_returned"])
        self.assertEqual(d["parse_status"], "failed")

    def test_non_array_claims_gives_no_invented_number(self):
        gen, err = self._run_pass("alternative", [json.dumps({"claims": "nope"})])
        d = [x for x in gp._STAGE1_JSON_DIAG if x.get("section") == "alternative"][0]
        self.assertIsNone(d["claims_returned"])


if __name__ == "__main__":
    unittest.main()
