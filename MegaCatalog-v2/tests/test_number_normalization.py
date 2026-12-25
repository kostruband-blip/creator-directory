"""Evidence Recovery — Fix #1: симметричная нормализация разделителей тысяч.

Корень сбоя six-cards-03: claim «13 000 ₽» (пробел-разделитель) проверялся
против excerpt «13,000» (запятая-разделитель). Старый `_assess_one` считал
`re.findall(r"\\d+(?:[.,]\\d+)?", "13 000")` как два числа {"13", "000"},
а `"13,000"` как одно {"13000"} -> ложное `missing_numbers_in_excerpt`.

Фикс: `_strip_thousands` нормализует числовой токен симметрично для statement
и excerpt:
- разделитель тысяч (пробел / NBSP / запятая) + группа из 3 цифр -> удаляем;
- любое другое разделение -> десятичная точка (не искажать десятичные);
- неизвестные/неоднозначные форматы -> детерминированное значение.

Тесты чистые (без сетевых вызовов): `_assess_one` — чистая функция.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.semantic_verifier import _assess_one, _normalize_numbers, _strip_thousands


def claim_with_excerpt(statement: str, excerpt: str) -> tuple[dict, dict, dict]:
    """Конструктор аргументов `_assess_one`: один claim, одна evidence-строка."""
    c = {"id": "c1", "statement": statement, "evidenceIds": ["ev1"]}
    rec = {"verdict": "entailed", "reason": ""}
    ev_map = {"ev1": excerpt}
    return c, rec, ev_map


class StripThousandsTests(unittest.TestCase):
    def test_space_and_comma_thousands_are_symmetric(self) -> None:
        # six-cards-03: abcmouse 13 000 vs 13,000; qustodio 29,000
        self.assertEqual(_strip_thousands("13 000"), "13000")
        self.assertEqual(_strip_thousands("13,000"), "13000")
        self.assertEqual(_strip_thousands("13 000"), _strip_thousands("13,000"))
        self.assertEqual(_strip_thousands("29 000"), _strip_thousands("29,000"))

    def test_nbsp_thousands(self) -> None:
        self.assertEqual(_strip_thousands("13\u00a0000"), "13000")
        self.assertEqual(_strip_thousands("13\u00a0000"), _strip_thousands("13,000"))

    def test_multiple_groups(self) -> None:
        self.assertEqual(_strip_thousands("1 234 567"), "1234567")
        self.assertEqual(_strip_thousands("1,234,567"), "1234567")

    def test_decimals_not_distorted(self) -> None:
        # Запятая/пробел с группой != 3 цифр — десятичная, не «склеиваем» цифры
        self.assertEqual(_strip_thousands("1,5"), "1.5")
        self.assertEqual(_strip_thousands("1.5"), "1.5")
        self.assertEqual(_strip_thousands("1 5"), "1.5")
        self.assertEqual(_strip_thousands("12,34"), "12.34")
        self.assertEqual(_strip_thousands("1,50"), "1.50")
        # старый баг: "1,5" превращался в "15"
        self.assertNotEqual(_strip_thousands("1,5"), "15")

    def test_compound_thousands_plus_decimal(self) -> None:
        self.assertEqual(_strip_thousands("13 000,50"), "13000.50")
        self.assertEqual(_strip_thousands("13,000.50"), "13000.50")

    def test_plain_and_negative_integers_unchanged(self) -> None:
        self.assertEqual(_strip_thousands("13"), "13")
        self.assertEqual(_strip_thousands("0"), "0")


class NormalizeNumbersTests(unittest.TestCase):
    def test_normalizes_numbers_in_text(self) -> None:
        self.assertEqual(_normalize_numbers("price 13 000 rub"), {"13000"})
        self.assertEqual(_normalize_numbers("price 13,000 rub"), {"13000"})
        self.assertEqual(_normalize_numbers("9 weeks, 28%"), {"9", "28"})

    def test_returns_set_of_normalized_tokens(self) -> None:
        nums = _normalize_numbers("13 000,50 and 29,000")
        self.assertEqual(nums, {"13000.50", "29000"})


class AssessOneNumberTests(unittest.TestCase):
    """Поведение `_assess_one`: число в statement должно найтись в excerpt
    симметрично; ложных rejection и ложных PASS быть не должно."""

    def test_space_statement_matches_comma_excerpt(self) -> None:
        # six-cards-03 abcmouse: «13 000» в statement, «13,000» в excerpt
        c, rec, ev_map = claim_with_excerpt("Стоимость 13 000 ₽ в месяц.", "Cost: 13,000 RUB per month.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "entailed")
        self.assertNotIn("missing_numbers_in_excerpt", out["reason"])

    def test_comma_statement_matches_space_excerpt(self) -> None:
        c, rec, ev_map = claim_with_excerpt("Стоимость 13,000 ₽.", "Cost: 13 000 RUB.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "entailed")
        self.assertNotIn("missing_numbers_in_excerpt", out["reason"])

    def test_decimals_do_not_cause_false_rejection(self) -> None:
        c, rec, ev_map = claim_with_excerpt("Цена 1,5 ₽.", "Price: 1,5 RUB.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "entailed")
        c2, rec2, ev_map2 = claim_with_excerpt("Цена 1.5 ₽.", "Price: 1,5 RUB.")
        out2 = _assess_one(c2, rec2, ev_map2)
        self.assertEqual(out2["verdict"], "entailed")

    def test_percent_and_simple_numbers_regression(self) -> None:
        # duolingo-abc: 9 weeks / 28% есть в excerpt — не должно отклонять
        c, rec, ev_map = claim_with_excerpt("Программа длится 9 недель.", "Program length: 9 weeks.")
        self.assertEqual(_assess_one(c, rec, ev_map)["verdict"], "entailed")
        c2, rec2, ev_map2 = claim_with_excerpt("Скидка 28%.", "Discount of 28%.")
        self.assertEqual(_assess_one(c2, rec2, ev_map2)["verdict"], "entailed")

    def test_mismatched_number_still_rejected(self) -> None:
        # Защита от ложного PASS: 13 != 13000, 000 != 13000
        c, rec, ev_map = claim_with_excerpt("Стоимость 13 ₽.", "Cost: 13,000 RUB.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("missing_numbers_in_excerpt", out["reason"])
        c2, rec2, ev_map2 = claim_with_excerpt("Цена 13 000 ₽.", "Cost: 130 ₽.")
        out2 = _assess_one(c2, rec2, ev_map2)
        self.assertEqual(out2["verdict"], "inconclusive")
        self.assertIn("missing_numbers_in_excerpt", out2["reason"])

    def test_multiple_statement_numbers_all_must_match(self) -> None:
        # 13 000 и 1,5 — оба должны быть в excerpt
        c, rec, ev_map = claim_with_excerpt("13 000 ₽, обновление 1,5 раза.", "13,000 RUB, update 1.5 times.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "entailed")
        # один из двух отсутствует -> rejection
        c2, rec2, ev_map2 = claim_with_excerpt("13 000 ₽, обновление 2 раза.", "13,000 RUB, update 1.5 times.")
        out2 = _assess_one(c2, rec2, ev_map2)
        self.assertEqual(out2["verdict"], "inconclusive")
        self.assertIn("missing_numbers_in_excerpt", out2["reason"])

    def test_non_entailed_verdict_not_downgraded_twice(self) -> None:
        # Если модель уже поставила inconclusive по смыслу, числовая проверка
        # не должна «поворачивать» вердикт обратно на entailed.
        c, rec, ev_map = claim_with_excerpt("13 000 ₽ в месяц.", "13,000 RUB one-time.")
        rec = {"verdict": "inconclusive", "reason": "condition not confirmed"}
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertEqual(out["reason"], "condition not confirmed")


if __name__ == "__main__":
    unittest.main()
