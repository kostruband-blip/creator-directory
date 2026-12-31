"""Доставка по США с промежуточными словами не даёт free.

Реальные цитаты из датасета kids-products (прогон 2026-12-31-kids-4-verify-pr3):
kiwico-koala-crate, kiwico-eureka-crate, hooked-on-phonics. Фраза «Free U.S.
shipping» раньше проходила мимо исключения неценовых конструкций, потому что
между «free» и «shipping» стояло «U.S.» / «standard U.S.».
"""

import unittest

from scripts.price_classifier import classify_price


def claim(cid, statement, excerpt=None):
    f = {
        "id": cid,
        "category": "pricing",
        "statement": statement,
        "evidenceClass": "fact",
        "excerpt": excerpt if excerpt is not None else statement,
        # Как в датасете: сохранённый вердикт конвейера (не локальный fallback).
        "semanticAssessment": "entailed",
    }
    return f


class UsShippingNotFreeTests(unittest.TestCase):
    def _not_free(self, *facts):
        result = classify_price(list(facts))
        self.assertNotIn(result, ("free", "freemium"), result)

    def test_koala_us_shipping_over_threshold_not_free(self):
        self._not_free(claim(
            "k1",
            "Бесплатная доставка по США доступна для всех подписных заказов и заказов в магазине на сумму более 75 долларов.",
            "Free U.S. shipping is available on all subscription orders and on store orders over $ 75 .",
        ))

    def test_koala_standard_us_shipping_not_free(self):
        self._not_free(claim(
            "k2",
            "Активные участники пользуются бесплатной стандартной доставкой по США для всех заказов KiwiCo.",
            "Active members enjoy free standard U.S. shipping on all KiwiCo orders.",
        ))

    def test_hooked_on_phonics_us_shipping_not_free(self):
        self._not_free(claim(
            "h1",
            "Для всех тарифных планов предоставляется бесплатная доставка по территории США.",
            "Support from phonics experts 30-day money back guarantee Free U.S. shipping",
        ))

    def test_english_us_and_uk_variants_not_free(self):
        for text in (
            "Free US shipping on all orders.",
            "Free U.S. delivery on every order.",
            "Free standard U.S. shipping.",
            "Free express U.S. shipping for members.",
            "Free UK Mainland delivery on orders over £20.",
        ):
            with self.subTest(text=text):
                self._not_free(claim("e", text))


class UsShippingControlTests(unittest.TestCase):
    """Контроли: настоящие бесплатные тарифы и пробные периоды не ломаются."""

    def test_real_free_trial_still_free(self):
        # Реальный факт homer (датасет): пробный период остаётся free по правилам ТЗ.
        self.assertIn(
            classify_price([claim(
                "t",
                "Программа предлагает 30-дневную бесплатную пробную версию.",
                "30-DAY FREE TRIAL",
            )]),
            ("free", "freemium"),
        )

    def test_free_plan_next_to_us_shipping_keeps_free(self):
        combo = ("Бесплатный базовый тариф для всех пользователей. "
                 "Free U.S. shipping on all orders.")
        self.assertIn(classify_price([claim("c", combo)]), ("free", "freemium"))


if __name__ == "__main__":
    unittest.main()
