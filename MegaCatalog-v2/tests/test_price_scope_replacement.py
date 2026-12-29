"""Бесплатная замена деталей / игровых элементов — scope, не бесплатность всего продукта.

Четыре pricing-claims play-osmo взяты дословно из реального снимка
server-status b2fb30381900a0ce6320d82093d4f809acba3b29, run 20261229-114504-793934
(evidence-store-bundle.json). Имя продукта в правилах не используется.
"""
import unittest

from scripts import price_classifier as pc

OSMO_PRICING = [
    ("clm-1003bcb9d214", "На заказы по США на сумму свыше 30 долларов предоставляется бесплатная доставка."),
    ("clm-172ea07c33d1", "Компания осуществляет доставку продукции в любые точки Соединенных Штатов Америки и Канады."),
    ("clm-2c6c9d88b9a8", "Стоимость доставки рассчитывается и отображается при оформлении заказа перед его завершением."),
    ("clm-720f98f5a6c9", "Утерянные или поврежденные игровые элементы заменяются бесплатно в разумных пределах в течение первых 90 дней."),
]


def _fact(cid, text, status="supported"):
    return {"id": cid, "statement": text, "category": "pricing", "status": status}


class OsmoPricingClaimsTests(unittest.TestCase):
    def test_full_classification_of_four_real_claims_is_unknown_not_free(self):
        facts = [_fact(cid, text) for cid, text in OSMO_PRICING]
        self.assertEqual(pc.classify_price(facts), "unknown")

    def test_replacement_claim_alone_is_unknown_not_free(self):
        self.assertEqual(pc.classify_price([_fact(*OSMO_PRICING[3])]), "unknown")

    def test_replacement_claim_signals_scoped_free_not_whole_free(self):
        sig = pc._classify_claim({"id": OSMO_PRICING[3][0], "statement": OSMO_PRICING[3][1],
                                  "category": "pricing", "status": "supported"})
        self.assertTrue(sig["free_scoped"])
        self.assertFalse(sig["free"])

    def test_shipping_claims_do_not_produce_whole_free(self):
        for cid, text in OSMO_PRICING[:3]:
            with self.subTest(claim=cid):
                sig = pc._classify_claim({"id": cid, "statement": text, "category": "pricing", "status": "supported"})
                self.assertFalse(sig["free"])


class ScopePatternTests(unittest.TestCase):
    def _sig(self, text):
        return pc._classify_claim({"id": "x", "statement": text, "category": "pricing", "status": "supported"})

    def test_english_replacement_variants_are_scoped(self):
        for text in [
            "Lost or damaged game pieces are replaced free of charge within 90 days.",
            "Free replacement of spare parts for the kit.",
            "We will replace missing parts free of charge.",
            "Worn cards are replaced free of charge for owners.",
        ]:
            with self.subTest(text=text):
                sig = self._sig(text)
                self.assertTrue(sig["free_scoped"], text)
                self.assertFalse(sig["free"], text)

    def test_russian_replacement_variants_are_scoped(self):
        for text in [
            "Бесплатная замена потерянных деталей в течение года.",
            "Замена деталей выполняется бесплатно.",
            "Бесплатно заменяем комплектующие набора.",
        ]:
            with self.subTest(text=text):
                sig = self._sig(text)
                self.assertTrue(sig["free_scoped"], text)
                self.assertFalse(sig["free"], text)

    def test_whole_product_free_still_free(self):
        # Контроль: бесплатность всего продукта по-прежнему даёт whole free.
        sig = self._sig("The app is free to use for all families.")
        self.assertTrue(sig["free"])
        self.assertFalse(sig["free_scoped"])


if __name__ == "__main__":
    unittest.main()
