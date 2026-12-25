"""Evidence Recovery Fix #6 (hardening): матрица семантических проверок.

Проверяет:
- `_assess_one` сохраняет исходный ответ модели (`model_verdict`), его
  объяснение (`model_reason`) и evidence ids (`evidence_ids`);
- неоднозначный / невалидный ответ модели NORMALIZE в inconclusive —
  неопределённость модели ≠ supported;
- совпадение числа ≠ подтверждение (жесткая числовая проверка по anchor);
- промпт содержит все измерения матрицы (валюта, период, условия,
  ограничения, аудитория, единицы, время, отрицание, область применимости).
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.semantic_verifier import _assess_one, _normalize_numbers, build_verify_prompt


def _claim(statement: str, evidence_ids: list[str]) -> dict:
    return {"id": "c1", "category": "pricing", "statement": statement, "evidenceIds": evidence_ids}


class AssessmentShapeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ev_map = {
            "e1": "Cost: 13,000 RUB per month.",
            "e2": "The basic plan is free.",
        }

    def test_keeps_model_verdict_and_reason(self) -> None:
        rec = {"verdict": "entailed", "reason": "anchor states the price"}
        out = _assess_one(_claim("Стоимость 13 000 ₽ в месяц.", ["e1"]), rec, self.ev_map)
        self.assertEqual(out["verdict"], "entailed")
        self.assertEqual(out["model_verdict"], "entailed")
        self.assertEqual(out["model_reason"], "anchor states the price")

    def test_keeps_evidence_ids(self) -> None:
        out = _assess_one(
            _claim("Стоимость 13 000 ₽ в месяц.", ["e1", "e2"]),
            {"verdict": "entailed", "reason": "x"},
            self.ev_map,
        )
        self.assertEqual(out["evidence_ids"], ["e1", "e2"])

    def test_unknown_model_verdict_normalizes_to_inconclusive(self) -> None:
        # Невалидный ответ модели → inconclusive, но исходный сохраняется
        rec = {"verdict": "probably", "reason": "uncertain"}
        out = _assess_one(_claim("Стоимость 13 000 ₽ в месяц.", ["e1"]), rec, self.ev_map)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertEqual(out["model_verdict"], "probably")

    def test_missing_model_verdict_normalizes_to_inconclusive(self) -> None:
        rec = {"reason": "no verdict field"}
        out = _assess_one(_claim("Стоимость 13 000 ₽ в месяц.", ["e1"]), rec, self.ev_map)
        self.assertEqual(out["verdict"], "inconclusive")

    def test_ambiguous_model_answer_is_not_supported(self) -> None:
        # Модель вернула что-то вроде «вероятно» — не supported
        rec = {"verdict": "entailed", "reason": "maybe"}
        # Отсутствующее число в anchor → downgrade в inconclusive
        out = _assess_one(
            _claim("Стоимость 99 000 ₽ в месяц.", ["e1"]), rec, self.ev_map
        )
        self.assertNotEqual(out["verdict"], "entailed")
        self.assertEqual(out["verdict"], "inconclusive")


class NumberMatchNotConfirmationTests(unittest.TestCase):
    """Совпадение числа ≠ подтверждение — жесткая проверка по anchor."""

    def test_missing_number_downgrades_entailed(self) -> None:
        ev_map = {"e1": "The app has a free tier."}
        out = _assess_one(
            _claim("Стоимость 99 000 ₽ в месяц.", ["e1"]),
            {"verdict": "entailed", "reason": "has free tier"},
            ev_map,
        )
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("missing_numbers_in_excerpt", out["reason"])

    def test_ambiguous_anchor_number_downgrades_entailed(self) -> None:
        # anchor «13.234» — неоднозначный формат (точка + 3 ненулевые цифры
        # без локали). Statement использует разный разделитель — жесткая
        # числовая проверка по anchor не подтверждает: downgrade в inconclusive.
        ev_map = {"e1": "Price: 13.234 per month."}
        out = _assess_one(
            _claim("Стоимость 13 000 ₽ в месяц.", ["e1"]),
            {"verdict": "entailed", "reason": "13 000 matches"},
            ev_map,
        )
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertTrue(
            "missing_numbers_in_excerpt" in out["reason"]
            or "ambiguous_numbers" in out["reason"]
        )

    def test_anchor_only_number_check(self) -> None:
        # Число в контексте не участвует — только anchor (evidence map).
        ev_map = {"e1": "Cost: 13,000 RUB."}
        out = _assess_one(
            _claim("Стоимость 13 000 ₽.", ["e1"]),
            {"verdict": "entailed", "reason": "ok"},
            ev_map,
        )
        self.assertEqual(out["verdict"], "entailed")


class PromptMatrixTests(unittest.TestCase):
    def test_prompt_covers_all_dimensions(self) -> None:
        prompt = build_verify_prompt([]).lower()
        for word in ("currency", "period", "condition", "limit", "audience",
                     "unit", "timing", "negation", "scope"):
            self.assertIn(word, prompt)

    def test_prompt_states_match_not_confirmation(self) -> None:
        prompt = build_verify_prompt([]).lower()
        self.assertIn("confirmation", prompt)
        self.assertTrue(
            "a matching number alone" in prompt
            or "number alone" in prompt
            or "number match" in prompt
        )

    def test_prompt_states_ambiguous_not_supported(self) -> None:
        prompt = build_verify_prompt([]).lower()
        self.assertIn("ambiguous", prompt)
        self.assertIn("inconclusive", prompt)


if __name__ == "__main__":
    unittest.main()
