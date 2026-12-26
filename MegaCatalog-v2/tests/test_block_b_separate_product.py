"""Блок B: альтернатива — только отдельный продукт ( kids-6-check-04 ).

Воспроизводит реальный дефект: Night Zookeeper — alternatives совпадали с
функциями самого продукта (например, name «Roblox Studio» для продукта
«Roblox»). Проверка: name должен быть отдельным продуктом.

Тест локальный: без network, без платных API.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.pipeline_guards import is_separate_product, normalize_product_name


def test_same_product_not_alternative():
    assert is_separate_product("Roblox", "Roblox") is False


def test_product_substring_not_alternative():
    """Функция/раздел самого продукта не является альтернативой."""
    assert is_separate_product("Roblox Studio", "Roblox") is False


def test_actual_alternative_accepted():
    assert is_separate_product("Minecraft", "Roblox") is True
    assert is_separate_product("Scratch", "Roblox") is True


def test_case_and_separator_normalization():
    assert is_separate_product("roblox", "Roblox") is False
    assert is_separate_product("Roblox!", "Roblox") is False


def test_empty_name_rejected():
    assert is_separate_product("", "Roblox") is False
    assert is_separate_product("Roblox", "") is False


def test_normalize_helper():
    assert normalize_product_name("Roblox! Studio") == "robloxstudio"
    assert normalize_product_name("CURIOUS World") == "curiousworld"


if __name__ == "__main__":
    for fn in [
        test_same_product_not_alternative,
        test_product_substring_not_alternative,
        test_actual_alternative_accepted,
        test_case_and_separator_normalization,
        test_empty_name_rejected,
        test_normalize_helper,
    ]:
        fn()
        print("PASS", fn.__name__)
    print("ALL BLOCK B TESTS PASSED")
