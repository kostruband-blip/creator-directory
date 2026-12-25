"""Evidence Recovery — Fix #3: ограниченный словарь синонимов категорий.

minecraft six-cards-03: модель выдавала выдуманные категории
(`subscription`, `category`) — claim отбрасывался как bad_category.
Фикс: узкий словарь допустимых преобразований
(`subscription/plan/plans/cost/fee -> pricing`, `feature/features -> capability`),
логирование исходной и итоговой категории, неизвестные категории отклоняются.

Защита: изменение категории НЕ меняет автоматически статус доказательства
Claim — evidenceClass вычисляется из итоговой категории, а маппинг
subscription->pricing / feature->capability даёт тот же класс (fact),
что и у непреобразованной категории; семантическая проверка claim-а
не ослабляется.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.gemini_pipeline import (
    ALLOWED_CATEGORIES,
    CATEGORY_SYNONYMS,
    _CATEGORY_MAPPINGS,
    _evidence_class_for,
    _normalize_category,
)


class NormalizeCategoryTests(unittest.TestCase):
    def test_allowed_categories_unchanged(self) -> None:
        self.assertEqual(_normalize_category("pricing"), "pricing")
        self.assertEqual(_normalize_category("capability"), "capability")
        self.assertEqual(_normalize_category("limit"), "limit")
        self.assertEqual(_normalize_category("caveat"), "caveat")

    def test_subscription_synonyms_map_to_pricing(self) -> None:
        for syn in ("subscription", "plan", "plans", "cost", "fee"):
            self.assertEqual(_normalize_category(syn), "pricing")
        self.assertEqual(CATEGORY_SYNONYMS["subscription"], "pricing")

    def test_feature_synonyms_map_to_capability(self) -> None:
        self.assertEqual(_normalize_category("feature"), "capability")
        self.assertEqual(_normalize_category("features"), "capability")

    def test_unknown_categories_not_mapped(self) -> None:
        # Неизвестные категории отклоняются (не приписываем им чужую категорию)
        self.assertEqual(_normalize_category("category"), "category")
        self.assertEqual(_normalize_category("subscription_plan_v2"), "subscription_plan_v2")
        self.assertEqual(_normalize_category(""), "")
        self.assertNotIn("category", CATEGORY_SYNONYMS)

    def test_mapping_logged_with_original_and_final(self) -> None:
        _CATEGORY_MAPPINGS.clear()
        _normalize_category("subscription")
        _normalize_category("features")
        self.assertEqual(len(_CATEGORY_MAPPINGS), 2)
        logged = {m["original"]: m["normalized"] for m in _CATEGORY_MAPPINGS}
        self.assertEqual(logged, {"subscription": "pricing", "features": "capability"})

    def test_allowed_category_not_logged(self) -> None:
        _CATEGORY_MAPPINGS.clear()
        _normalize_category("pricing")
        self.assertEqual(_CATEGORY_MAPPINGS, [])

    def test_normalized_categories_are_allowed(self) -> None:
        for syn, target in CATEGORY_SYNONYMS.items():
            self.assertIn(target, ALLOWED_CATEGORIES)


class EvidenceStatusNotChangedTests(unittest.TestCase):
    """Защита от ложного PASS: маппинг категории не меняет статус доказательства."""

    def test_mapping_keeps_evidence_class(self) -> None:
        # subscription и pricing — оба fact; маппинг не «повышает» класс
        self.assertEqual(_evidence_class_for("subscription"), "fact")
        self.assertEqual(_evidence_class_for("pricing"), "fact")
        self.assertEqual(_evidence_class_for("feature"), "fact")
        self.assertEqual(_evidence_class_for("capability"), "fact")
        # caveat остаётся experience (маппинга в caveat нет)
        self.assertEqual(_evidence_class_for("caveat"), "experience")

    def test_normalized_category_still_in_allowed_set(self) -> None:
        for syn in CATEGORY_SYNONYMS:
            self.assertIn(_normalize_category(syn), ALLOWED_CATEGORIES)


if __name__ == "__main__":
    unittest.main()
