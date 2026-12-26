"""Блок C: обнаружение противоречий между источниками ( kids-6-check-04 ).

Воспроизводит реальные дефекты: Curious World (цена + trial + недоступность
подписки, sourceConflicts пуст) и Night Zookeeper (разные возрастные диапазоны).

Тесты по ТЗ §5.6. Локально, без network.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.research_engine import (
    _detect_claim_conflicts,
    _claim_price_triples,
    _claim_age_ranges,
    _claim_is_availability,
)


def _claim(cid, category, statement, src):
    return {"id": cid, "category": category, "statement": statement, "sourceUrls": [src]}


def _conflict_types(conflicts):
    return [(c["conflict_type"], c["severity"], c["status"]) for c in conflicts]


def test_same_plan_two_prices_detected():
    c1 = _claim("c1", "pricing", "$7.99 per month subscription plan", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month subscription plan", "https://b.example/review")
    conflicts, marked = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "pricing_value_mismatch"
    assert conflicts[0]["severity"] == "high"
    assert conflicts[0]["status"] == "detected"
    assert conflicts[0]["resolution"] == "unresolved"
    assert conflicts[0]["claim_a"] == "c1" and conflicts[0]["claim_b"] == "c2"
    assert marked["c1"] == ["c2"]


def test_monthly_and_yearly_not_conflict():
    c1 = _claim("c1", "pricing", "$7.99 per month subscription plan", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$64.99 per year subscription plan", "https://b.example/pricing")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert conflicts == [], "месячная и годовая цена не должны быть конфликтом"


def test_different_currencies_not_conflict():
    c1 = _claim("c1", "pricing", "$7.99 per month", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "€8.50 per month", "https://b.example/pricing")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert conflicts == [], "разные валюты не должны быть конфликтом"


def test_age_ranges_mismatch_detected():
    c1 = _claim("c1", "audience", "Target audience is ages 5–12+ years", "https://a.example/about")
    c2 = _claim("c2", "audience", "Designed for ages 6–12 years", "https://b.example/review")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Night Zookeeper")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "audience_range_mismatch"


def test_same_age_range_not_conflict():
    c1 = _claim("c1", "audience", "Target audience is ages 6–12 years", "https://a.example/about")
    c2 = _claim("c2", "audience", "Designed for ages 6–12 years", "https://b.example/review")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Night Zookeeper")
    assert conflicts == []


def test_different_products_not_conflict():
    # разные продукты — разные сессии detection, не пересекаются
    c1 = _claim("c1", "audience", "Target audience is ages 5–12+ years", "https://a.example/a")
    c2 = _claim("c2", "audience", "Target audience is ages 3–8 years", "https://b.example/b")
    conflicts_a, _ = _detect_claim_conflicts([c1], "Product A")
    conflicts_b, _ = _detect_claim_conflicts([c2], "Product B")
    assert conflicts_a == [] and conflicts_b == []


def test_availability_vs_pricing_detected():
    c1 = _claim("c1", "pricing", "$7.99 per month subscription plan", "https://a.example/pricing")
    c2 = _claim("c2", "caveat", "Subscription currently unavailable for new sign-ups", "https://b.example/news")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "availability_vs_pricing"
    assert conflicts[0]["severity"] == "high"


def test_conflict_model_fields():
    c1 = _claim("c1", "pricing", "$7.99 per month", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month", "https://b.example/pricing")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    for field in ("conflict_id", "category", "subject", "claim_a", "claim_b",
                  "source_a", "source_b", "conflict_type", "severity",
                  "status", "explanation", "resolution"):
        assert field in conflicts[0], f"missing field: {field}"


def test_helpers():
    assert _claim_price_triples("$7.99 per month plan") == [("$", "per month", "7.99")]
    assert _claim_age_ranges("Ages 5–12+ years old") == [(5, 12)]
    assert _claim_is_availability("Subscription currently unavailable") is True
    assert _claim_is_availability("$7.99 per month plan") is False


if __name__ == "__main__":
    for fn in [
        test_same_plan_two_prices_detected,
        test_monthly_and_yearly_not_conflict,
        test_different_currencies_not_conflict,
        test_age_ranges_mismatch_detected,
        test_same_age_range_not_conflict,
        test_different_products_not_conflict,
        test_availability_vs_pricing_detected,
        test_conflict_model_fields,
        test_helpers,
    ]:
        fn()
        print("PASS", fn.__name__)
    print("ALL BLOCK C TESTS PASSED")
