"""Блок B: альтернатива — только отдельный продукт ( kids-6-check-04 ).

Воспроизводит реальный дефект: Night Zookeeper — alternatives совпадали с
функциями самого продукта. Самостоятельность проверяется по:
1. идентичности названия (не совпадение, не подстрока);
2. идентичности разработчика/источника (неофициальный источник);
3. назначению (цитата в источнике кандидата — проверяется в pipeline).

При неопределённости (нет источника) — insufficient, не автоматическое
принятие. Локально, без network.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.pipeline_guards import (
    is_separate_product,
    is_independent_source,
    normalize_product_name,
    domain_of,
    validate_alternative_identity,
    build_alternative_identity,
)


def _alt(**kw):
    base = {
        "name": "Minecraft",
        "vendor": "",
        "canonical_url": "https://minecraft.example",
        "product_type": "standalone_product",
        "user_task": "",
        "evidence": {"source_url": "https://reviews.example/m", "quote": "Minecraft is a sandbox game"},
        "relationship": "independent",
    }
    base.update(kw)
    return base


def test_standalone_other_vendor_accepted():
    alt = _alt(vendor="Mojang")
    status, reason = validate_alternative_identity(alt, "Roblox", product_url="https://roblox.com/")
    assert status == "accepted", reason


def test_standalone_same_vendor_accepted():
    """Один разработчик ≠ один продукт: самостоятельный продукт
    того же разработчика допустимо при доказательствах."""
    alt = _alt(name="Duolingo ABC", vendor="Duolingo", relationship="same_vendor_independent",
               evidence={"source_url": "https://duolingo.example/abc", "quote": "Duolingo ABC is a separate learning app"})
    status, reason = validate_alternative_identity(alt, "Duolingo", product_vendor="Duolingo",
                                                   product_url="https://duolingo.com/")
    assert status == "accepted", reason


def test_feature_of_product_rejected():
    alt = _alt(name="Roblox Studio", product_type="feature")
    status, _ = validate_alternative_identity(alt, "Roblox", product_url="https://roblox.com/")
    assert status == "rejected"


def test_plan_rejected():
    alt = _alt(name="Roblox Premium", product_type="plan")
    status, _ = validate_alternative_identity(alt, "Roblox", product_url="https://roblox.com/")
    assert status == "rejected"


def test_course_section_rejected():
    alt = _alt(name="Roblox Learn Coding", product_type="course")
    status, _ = validate_alternative_identity(alt, "Roblox", product_url="https://roblox.com/")
    assert status == "rejected"


def test_unknown_type_insufficient():
    alt = _alt(product_type="unknown")
    status, _ = validate_alternative_identity(alt, "Roblox", product_url="https://roblox.com/")
    assert status == "insufficient"


def test_missing_product_type_insufficient():
    alt = _alt(product_type="")
    status, _ = validate_alternative_identity(alt, "Roblox", product_url="https://roblox.com/")
    assert status == "insufficient"


def test_name_without_evidence_insufficient():
    alt = _alt(evidence={"source_url": "", "quote": ""})
    status, _ = validate_alternative_identity(alt, "Roblox", product_url="https://roblox.com/")
    assert status == "insufficient"


def test_short_quote_insufficient():
    alt = _alt(evidence={"source_url": "https://reviews.example/m", "quote": "x"})
    status, _ = validate_alternative_identity(alt, "Roblox", product_url="https://roblox.com/")
    assert status == "insufficient"


def test_name_matching_product_rejected():
    alt = _alt(name="Roblox")
    status, _ = validate_alternative_identity(alt, "Roblox", product_url="https://roblox.com/")
    assert status == "rejected"


def test_official_source_without_relationship_insufficient():
    alt = _alt(evidence={"source_url": "https://roblox.com/x", "quote": "Minecraft is a sandbox game"},
               relationship="")
    status, _ = validate_alternative_identity(alt, "Roblox", product_url="https://roblox.com/")
    assert status == "insufficient"


def test_same_product_not_alternative():
    assert is_separate_product(
        "Roblox", "Roblox", "https://reviews.example/r", "https://roblox.com/"
    ) is False


def test_product_substring_not_alternative():
    """Функция/раздел самого продукта не является альтернативой."""
    assert is_separate_product(
        "Roblox Studio", "Roblox", "https://reviews.example/r", "https://roblox.com/"
    ) is False


def test_actual_alternative_with_independent_source():
    assert is_separate_product(
        "Minecraft", "Roblox", "https://reviews.example/m", "https://roblox.com/"
    ) is True


def test_same_domain_source_not_independent():
    """Кандидат с официального сайта продукта — не отдельный продукт."""
    assert is_separate_product(
        "Roblox Gear", "Roblox", "https://roblox.com/gear", "https://roblox.com/"
    ) is False


def test_missing_source_is_insufficient():
    """Нет источника кандидата — недостаток данных, не автоматическое принятие."""
    assert is_separate_product("Minecraft", "Roblox", "", "https://roblox.com/") is False
    assert is_separate_product("Minecraft", "Roblox", "https://reviews.example/m", "") is False
    assert is_separate_product("Minecraft", "Roblox", "", "") is False


def test_case_and_separator_normalization():
    assert is_separate_product(
        "roblox", "Roblox", "https://reviews.example/r", "https://roblox.com/"
    ) is False


def test_independent_source_helper():
    assert is_independent_source("https://reviews.example/a", "https://roblox.com/") is True
    assert is_independent_source("https://www.roblox.com/a", "https://roblox.com/") is False
    assert is_independent_source("https://roblox.com/x", "https://roblox.com/") is False
    assert is_independent_source("", "https://roblox.com/") is False
    assert is_independent_source("https://reviews.example/a", "") is False


def test_domain_helper():
    assert domain_of("https://www.Roblox.com:443/path") == "roblox.com"
    assert domain_of("not a url") == ""


def test_normalize_helper():
    assert normalize_product_name("Roblox! Studio") == "robloxstudio"
    assert normalize_product_name("CURIOUS World") == "curiousworld"


if __name__ == "__main__":
    for fn in [
        test_same_product_not_alternative,
        test_product_substring_not_alternative,
        test_actual_alternative_with_independent_source,
        test_same_domain_source_not_independent,
        test_missing_source_is_insufficient,
        test_case_and_separator_normalization,
        test_independent_source_helper,
        test_domain_helper,
        test_normalize_helper,
        test_standalone_other_vendor_accepted,
        test_standalone_same_vendor_accepted,
        test_feature_of_product_rejected,
        test_plan_rejected,
        test_course_section_rejected,
        test_unknown_type_insufficient,
        test_missing_product_type_insufficient,
        test_name_without_evidence_insufficient,
        test_short_quote_insufficient,
        test_name_matching_product_rejected,
        test_official_source_without_relationship_insufficient,
    ]:
        fn()
        print("PASS", fn.__name__)
    print("ALL BLOCK B TESTS PASSED")
