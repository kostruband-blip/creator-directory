"""Evidence Recovery — Fix #6: промпт верификатора.

duolingo-abc six-cards-03: 9 weeks / 28% есть в evidence, claim отклонён
только из-за цифр. Промпт должен уточнять правило чисел, но НЕ
превращать совпадение числового значения в автоматическое подтверждение:
верификатор проверяет весь смысл Claim (валюта, период, условия,
ограничения). Жёсткая кодовая проверка чисел (`_assess_one`) сохраняется.

Тест на `build_verify_prompt` — чистая функция, без сетевых вызовов.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.semantic_verifier import build_verify_prompt


ROWS = [
    {
        "id": "c1",
        "cat": "pricing",
        "statement": "Стоимость 13 000 ₽ в месяц.",
        "excerpt": "Cost: 13,000 RUB per month.",
    }
]


class BuildVerifyPromptTests(unittest.TestCase):
    def test_prompt_contains_rows(self) -> None:
        prompt = build_verify_prompt(ROWS)
        self.assertIn("c1", prompt)
        self.assertIn("13 000", prompt)
        self.assertIn("13,000", prompt)

    def test_prompt_states_number_match_is_not_confirmation(self) -> None:
        # Ключевое правило: совпадение числа — не подтверждение
        prompt = build_verify_prompt(ROWS).lower()
        self.assertIn("number", prompt)
        self.assertTrue(
            "matching a number" in prompt or "number match" in prompt or "number alone" in prompt
        )
        self.assertIn("confirmation", prompt)

    def test_prompt_covers_full_meaning(self) -> None:
        # Проверка всего смысла Claim: валюта, период, условия, ограничения
        prompt = build_verify_prompt(ROWS).lower()
        for word in ("currency", "period", "condition", "limit"):
            self.assertIn(word, prompt)

    def test_prompt_keeps_inconclusive_rule(self) -> None:
        # Существующий строгий контракт: отсутствие условия/числа → inconclusive
        prompt = build_verify_prompt(ROWS).lower()
        self.assertIn("inconclusive", prompt)

    def test_prompt_keeps_json_output_contract(self) -> None:
        prompt = build_verify_prompt(ROWS)
        self.assertIn("json", prompt.lower())
        self.assertIn("entailed", prompt)
        self.assertIn("contradicted", prompt)

    def test_prompt_does_not_drop_evidence_check(self) -> None:
        # Доказательная часть — excerpt; контекст не участвует
        prompt = build_verify_prompt(ROWS).lower()
        self.assertIn("excerpt", prompt)


if __name__ == "__main__":
    unittest.main()
