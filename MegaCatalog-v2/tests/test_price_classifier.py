"""Блок A: строгая классификация цены (price_classifier).

Тесты чистые (без сетевых вызовов). Покрывают сценарии ТЗ:
подтверждённая бесплатность, платность, freemium, пробный период,
бесплатная отдельная функция при платном продукте, отсутствие
pricing-evidence, неизвестная цена и регрессия code-org.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.price_classifier import classify_price, detect_price, PRICE_CLASSES


def fact(statement, excerpt="", category="pricing", **extra):
    f = {
        "id": "clm-test",
        "category": category,
        "statement": statement,
        "evidenceClass": "fact",
        "excerpt": excerpt,
        "url": "https://example.org",
    }
    f.update(extra)
    return f


class PriceClassifierTests(unittest.TestCase):
    def test_free_confirmed(self):
        self.assertEqual(
            classify_price([fact("Курсы доступны бесплатно.", "Courses are free.")]),
            "free",
        )

    def test_paid_confirmed(self):
        self.assertEqual(
            classify_price([
                fact("Подписка платная, требуется оплата.", "The subscription is paid.")
            ]),
            "paid",
        )

    def test_freemium_combination(self):
        self.assertEqual(
            classify_price([
                fact("Базовый функционал бесплатный.", "The basic plan is free."),
                fact("Расширенный тариф платный.", "The pro plan is paid."),
            ]),
            "freemium",
        )

    def test_free_trial_is_not_free(self):
        # Пробный период — не бесплатный доступ.
        self.assertEqual(
            classify_price([
                fact("Доступ к приложению возможен в пробный период.", "Free trial available.")
            ]),
            "unknown",
        )

    def test_free_feature_in_paid_product_is_freemium(self):
        # Бесплатная отдельная функция при платном продукте — freemium,
        # если платность продукта подтверждена.
        self.assertEqual(
            classify_price([
                fact("Продукт платный.", "The product is paid."),
                fact("Отдельная функция бесплатна.", "One feature is free."),
            ]),
            "freemium",
        )

    def test_no_pricing_evidence_is_unknown(self):
        self.assertEqual(classify_price([]), "unknown")
        self.assertEqual(
            classify_price([fact("Функционал описан.", "Features described.", category="capability")]),
            "unknown",
        )

    def test_unknown_price_not_paid(self):
        # Упоминание тарифа без подтверждения оплаты — не платный.
        self.assertEqual(
            classify_price([fact("Тарифы представлены на сайте.", "Tariffs are listed.")]),
            "unknown",
        )

    def test_open_source_claim_is_free(self):
        self.assertEqual(
            classify_price([
                fact("Программа с открытым исходным кодом, бесплатно.",
                     "The software is open source and free.")
            ]),
            "free",
        )

    def test_detect_price_backward_compatible(self):
        raw = {"slug": "anything"}
        self.assertEqual(
            detect_price(raw, [fact("Бесплатно.", "It is free.")]), "free"
        )

    def test_all_classes_covered(self):
        self.assertEqual(
            set(PRICE_CLASSES), {"free", "freemium", "paid", "unknown"}
        )


class PriceTierFieldTests(unittest.TestCase):
    """Блок A: явное поле price_tier."""

    def test_explicit_price_tier_free(self):
        # Явное price_tier=free приоритетнее claims.
        facts = [fact("Тариф платный.", "The plan is paid.")]
        raw = {"slug": "anything", "price_tier": "free"}
        self.assertEqual(detect_price(raw, facts), "free")
        # price_tier на pricing-fact — приоритетнее уёрстинга claim.
        tier_fact = fact("Тариф платный.", "The plan is paid.",
                         price_tier="free")
        self.assertEqual(classify_price([tier_fact]), "free")

    def test_explicit_price_tier_paid(self):
        facts = [fact("Бесплатно.", "It is free.")]
        raw = {"slug": "x", "price_tier": "paid"}
        self.assertEqual(detect_price(raw, facts), "paid")

    def test_explicit_price_tier_invalid_ignored(self):
        # Невалидное значение price_tier игнорируется, классификация по claims.
        facts = [fact("Бесплатно.", "It is free.")]
        raw = {"slug": "x", "price_tier": "bogus"}
        self.assertEqual(detect_price(raw, facts), "free")

    def test_explicit_price_tier_unknown(self):
        raw = {"slug": "x", "price_tier": "unknown"}
        self.assertEqual(detect_price(raw, []), "unknown")

    def test_price_tier_in_fact(self):
        # price_tier на fact-приоритетнее уёрстинга claim.
        facts = [fact("Тариф платный.", "The plan is paid.", price_tier="free")]
        self.assertEqual(classify_price(facts), "free")


class PinnedFreeSlugTests(unittest.TestCase):
    """Блок A: закреплённые бесплатные продукты → free."""

    PINNED = ["thumbnail-title-lab", "nicheradar-ai",
              "content-repurposer", "koshorts-ai-studio"]

    def test_pinned_free_slugs(self):
        # Уётистинг claims может не дать free, но pinned-slug → free.
        for slug in self.PINNED:
            facts = [fact("Тариф описан.", "Tariff described.")]
            self.assertEqual(
                detect_price({"slug": slug}, facts), "free",
                f"pinned slug {slug} должен быть free",
            )

    def test_pinned_free_with_empty_facts(self):
        for slug in self.PINNED:
            self.assertEqual(
                detect_price({"slug": slug}, []), "free",
                f"pinned slug {slug} без facts должен быть free",
            )

    def test_non_pinned_slug_not_forced_free(self):
        # Не-pinned slug без доказательств → unknown, не free.
        self.assertEqual(detect_price({"slug": "other-slug"}, []), "unknown")
        facts = [fact("Тариф описан.", "Tariff described.")]
        self.assertEqual(detect_price({"slug": "other-slug"}, facts),
                         "unknown")

    def test_code_org_not_in_pinned(self):
        # code-org не в PINNED_FREE_SLUGS — классифицируется по claims.
        from scripts.price_classifier import PINNED_FREE_SLUGS
        self.assertNotIn("code-org", PINNED_FREE_SLUGS)


class CodeOrgRegressionTests(unittest.TestCase):
    """Регрессия на сохранённых данных прогона 2026-12-26 (fixture SHA
    e0eee53). Классификатор не должен выдавать paid без подтверждённой
    платности, и бейдж не должен быть «Платный».
    """

    FIXTURE = (
        Path("/tmp/kids-fixture/latest/kids-products/raw/approved/code-org")
        / "20261226-084110-292500"
    )

    def test_code_org_price_classification(self):
        bundle = json.loads(
            (self.FIXTURE / "evidence-store-bundle.json").read_text(encoding="utf-8")
        )
        # facts-формат approved-dataset: категория/statement/excerpt.
        facts = []
        ev_map = {e["id"]: e for e in bundle.get("evidence", [])}
        for c in bundle.get("claims", []):
            if c.get("category") != "pricing":
                continue
            ev_id = (c.get("evidenceIds") or [""])[0]
            excerpt = ev_map.get(ev_id, {}).get("excerpt", "")
            spans = c.get("evidence_spans") or []
            if spans and isinstance(spans[0], dict):
                excerpt = excerpt or spans[0].get("original_quote", "")
            facts.append({
                "id": c["id"],
                "category": c["category"],
                "statement": c["statement"],
                "evidenceClass": c.get("evidenceClass", "fact"),
                "excerpt": excerpt,
                "url": "",
            })
        self.assertTrue(facts, "fixture должен содержать pricing-claim")
        price = classify_price(facts)
        self.assertNotEqual(price, "paid", "code-org не должен классифицироваться как paid")
        self.assertIn(price, {"free", "freemium", "unknown"})
        # Утверждение о бесплатности подтверждено → free (scope = курсы
        # платформы, платность не подтверждена).
        self.assertEqual(price, "free")

    def test_code_org_badge_not_paid(self):
        """Полная цепочка: классификатор → бейдж. data-price != paid."""
        from scripts.price_classifier import PRICE_LABELS

        bundle = json.loads(
            (self.FIXTURE / "evidence-store-bundle.json").read_text(encoding="utf-8")
        )
        facts = []
        ev_map = {e["id"]: e for e in bundle.get("evidence", [])}
        for c in bundle.get("claims", []):
            if c.get("category") != "pricing":
                continue
            ev_id = (c.get("evidenceIds") or [""])[0]
            excerpt = ev_map.get(ev_id, {}).get("excerpt", "")
            spans = c.get("evidence_spans") or []
            if spans and isinstance(spans[0], dict):
                excerpt = excerpt or spans[0].get("original_quote", "")
            facts.append({
                "id": c["id"],
                "category": c["category"],
                "statement": c["statement"],
                "evidenceClass": c.get("evidenceClass", "fact"),
                "excerpt": excerpt,
                "url": "",
            })
        price = classify_price(facts)
        self.assertNotEqual(PRICE_LABELS[price], "Платный")
        self.assertNotEqual(price, "paid")


if __name__ == "__main__":
    unittest.main()
