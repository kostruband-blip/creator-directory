"""Evidence Recovery Fix #1 (hardening): симметричная нормализация чисел.

Корень сбоя six-cards-03: claim «13 000 ₽» (пробел-разделитель) проверялся
против excerpt «13,000» (запятая-разделитель). Старый `_assess_one` считал
«13 000» как два числа {"13", "000"}, а «13,000» как одно {"13000"} -> ложное
missing_numbers_in_excerpt.

Hardening (этап 1):
- разделитель тысяч/пробел + группа «000» — однозначно 13000;
- разделитель + 3 цифры с ненулевыми цифрами — НЕОДНОЗНАЧНО без локали;
- разделитель + !=3 цифр — десятичная точка (1,5 -> 1.5, не 15);
- два самостоятельных числа «, » не склеиваются (9, 28 -> 9 и 28);
- неоднозначное число НЕ становится подтверждённым — state of uncertainty.

Тесты чистые: `_assess_one` — чистая функция.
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
    """Обязательная таблица этапа 1."""

    def test_space_thousands(self) -> None:
        self.assertEqual(_strip_thousands("13 000"), ("13000", False))

    def test_comma_thousands_unambiguous(self) -> None:
        self.assertEqual(_strip_thousands("13,000"), ("13000", False))

    def test_nbsp_thousands(self) -> None:
        self.assertEqual(_strip_thousands("13\u00a0000"), ("13000", False))

    def test_narrow_nbsp_thousands(self) -> None:
        self.assertEqual(_strip_thousands("13\u202f000"), ("13000", False))

    def test_decimal_comma_not_distorted(self) -> None:
        # 1,5 -> 1.5, а не 15
        self.assertEqual(_strip_thousands("1,5"), ("1.5", False))

    def test_dot_decimal(self) -> None:
        self.assertEqual(_strip_thousands("3.5"), ("3.5", False))
        self.assertEqual(_strip_thousands("1.5"), ("1.5", False))

    def test_comma_thousands_large(self) -> None:
        self.assertEqual(_strip_thousands("29 000"), ("29000", False))

    def test_ambiguous_comma_three_digits(self) -> None:
        # 1,234 — неоднозначно без локали (1234 или 1.234)
        norm, amb = _strip_thousands("1,234")
        self.assertTrue(amb)

    def test_ambiguous_dot_three_digits(self) -> None:
        # 1.234 — неоднозначно без локали (EN: тысячи, RU: десятичная)
        norm, amb = _strip_thousands("1.234")
        self.assertTrue(amb)

    def test_space_group_zero_unambiguous(self) -> None:
        self.assertEqual(_strip_thousands("29 000"), ("29000", False))

    def test_multiple_groups_zero(self) -> None:
        self.assertEqual(_strip_thousands("1 234 567"), ("1234567", False))
        self.assertEqual(_strip_thousands("1,234,567"), ("1234567", True))  # 234 не 000

    def test_compound_thousands_plus_decimal(self) -> None:
        self.assertEqual(_strip_thousands("13 000,50"), ("13000.50", False))

    def test_negative_values(self) -> None:
        self.assertEqual(_strip_thousands("-13 000"), ("-13000", False))
        self.assertEqual(_strip_thousands("-1,5"), ("-1.5", False))

    def test_range_hyphen_not_negative(self) -> None:
        # abcmouse six-cards-03: «Ages 2-8» не должен растаскиваться как «-8».
        # Диапазон — два самостоятельных числа 2 и 8, не отрицательное 8.
        st_norm, _ = _normalize_numbers("от 2 до 8 лет")
        ex_norm, _ = _normalize_numbers("Ages 2-8")
        self.assertIn("2", ex_norm)
        self.assertIn("8", ex_norm)
        self.assertNotIn("-8", ex_norm)
        self.assertNotIn("-2", ex_norm)

    def test_range_hyphen_confirms_statement(self) -> None:
        c, rec, ev_map = claim_with_excerpt(
            "Платформа для детей от 2 до 8 лет.",
            "ABCmouse: Online Learning for Ages 2-8",
        )
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "entailed")

    def test_plain_integers(self) -> None:
        self.assertEqual(_strip_thousands("13"), ("13", False))
        self.assertEqual(_strip_thousands("0"), ("0", False))


class NormalizeNumbersTests(unittest.TestCase):
    def test_adjacent_numbers_not_joined(self) -> None:
        # «9, 28» — два самостоятельных числа, не один составной токен
        norm, amb = _normalize_numbers("9, 28")
        self.assertEqual(norm, {"9", "28"})
        self.assertEqual(amb, set())

    def test_comma_no_space_is_decimal(self) -> None:
        # «9,28» без пробела — один токен, десятичный
        norm, amb = _normalize_numbers("9,28")
        self.assertEqual(norm, {"9.28"})

    def test_returns_tuple_set_and_ambiguous(self) -> None:
        norm, amb = _normalize_numbers("13 000,50 and 29,000")
        self.assertEqual(norm, {"13000.50", "29000"})
        self.assertEqual(amb, set())

    def test_ambiguous_tokens_collected(self) -> None:
        norm, amb = _normalize_numbers("1,234 and 3.5")
        self.assertEqual(norm, {"1234", "3.5"})
        self.assertEqual(amb, {"1234"})

    def test_currencies_percents_dates_intervals_units(self) -> None:
        # валюта, проценты, даты, интервалы, числа с единицами — не ломаются
        norm, amb = _normalize_numbers("$14.99, 28%, 2026-12-24, 13 000–29 000, 13 000 активностей")
        self.assertIn("14.99", norm)
        self.assertIn("28", norm)
        self.assertIn("13000", norm)
        self.assertIn("29000", norm)


class AssessOneNumberTests(unittest.TestCase):
    """Поведение `_assess_one`: число в statement должно найтись в excerpt
    симметрично; неоднозначное число не подтверждается; ложных PASS нет."""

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

    def test_decimals_do_not_cause_false_rejection(self) -> None:
        c, rec, ev_map = claim_with_excerpt("Цена 1,5 ₽.", "Price: 1,5 RUB.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "entailed")

    def test_percent_and_simple_numbers_regression(self) -> None:
        # duolingo-abc: 9 weeks / 28% есть в excerpt
        c, rec, ev_map = claim_with_excerpt("Программа длится 9 недель.", "Program length: 9 weeks.")
        self.assertEqual(_assess_one(c, rec, ev_map)["verdict"], "entailed")
        c2, rec2, ev_map2 = claim_with_excerpt("Скидка 28%.", "Discount of 28%.")
        self.assertEqual(_assess_one(c2, rec2, ev_map2)["verdict"], "entailed")

    def test_mismatched_number_still_rejected(self) -> None:
        # Защита от ложного PASS: 13 != 13000
        c, rec, ev_map = claim_with_excerpt("Стоимость 13 ₽.", "Cost: 13,000 RUB.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("missing_numbers_in_excerpt", out["reason"])

    def test_multiple_statement_numbers_all_must_match(self) -> None:
        c, rec, ev_map = claim_with_excerpt("13 000 ₽, обновление 1,5 раза.", "13,000 RUB, update 1.5 times.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "entailed")
        c2, rec2, ev_map2 = claim_with_excerpt("13 000 ₽, обновление 2 раза.", "13,000 RUB, update 1.5 times.")
        out2 = _assess_one(c2, rec2, ev_map2)
        self.assertEqual(out2["verdict"], "inconclusive")
        self.assertIn("missing_numbers_in_excerpt", out2["reason"])

    def test_ambiguous_number_not_auto_confirmed(self) -> None:
        # Защита от ложного PASS: неоднозначное число без локали не подтверждается
        # даже если excerpt содержит «1234» (интерпретация тысяч).
        c, rec, ev_map = claim_with_excerpt("Пользователей 1,234.", "Users: 1234.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("ambiguous_numbers", out["reason"])

    def test_ambiguous_dot_not_auto_confirmed(self) -> None:
        c, rec, ev_map = claim_with_excerpt("Цена 1.234 ₽.", "Price: 1234 RUB.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("ambiguous_numbers", out["reason"])

    def test_ambiguous_evidence_comma_not_auto_confirmed(self) -> None:
        # Anchor "1,234" is locale-ambiguous; it cannot support claim "1234".
        c, rec, ev_map = claim_with_excerpt("Пользователей 1234.", "Users: 1,234.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("ambiguous_numbers_in_evidence", out["reason"])

    def test_ambiguous_evidence_dot_not_auto_confirmed(self) -> None:
        c, rec, ev_map = claim_with_excerpt("Цена 1234.", "Price: 1.234.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("ambiguous_numbers_in_evidence", out["reason"])

    def test_ambiguous_evidence_does_not_block_unrelated_number(self) -> None:
        c, rec, ev_map = claim_with_excerpt("Цена 3.5.", "Price: 3.5; reference 1,234.")
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "entailed")

    def test_non_entailed_verdict_not_upgraded(self) -> None:
        c, rec, ev_map = claim_with_excerpt("13 000 ₽ в месяц.", "13,000 RUB one-time.")
        rec = {"verdict": "inconclusive", "reason": "condition not confirmed"}
        out = _assess_one(c, rec, ev_map)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertEqual(out["reason"], "condition not confirmed")


if __name__ == "__main__":
    unittest.main()
