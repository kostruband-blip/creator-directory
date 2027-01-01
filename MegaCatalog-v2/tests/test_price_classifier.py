"""Тесты для scripts/price_classifier.py (Блок A).

Классификация цены ведётся только по подтверждённым pricing-claims
с доказательной цепочкой (evidenceClass "fact"). Проверяются:
- подтверждённая бесплатность → free
- подтверждённая платность → paid
- free + paid-функции → freemium
- противоречащие claims → freemium
- неподтверждённые claims (experience/inference) → unknown
- бесплатная функция платного продукта (scoped-free) → не free
- бесплатная подписка / пробный период → не free
- open-source облачный сервис (подписка + open-source) → не free
- закреплённый реестр с corroboration (pinned slug + confirmed free) → free
- закреплённый slug без corroboration → не free
- price_tier доверяется только на подтверждённом fact → не перекрывает
  подтверждённую платность
- regression на self-contained code-org fixture: scope (бесплатные курсы
  ≠ бесплатный продукт)
"""

import os
import unittest

from scripts.price_classifier import (
    PRICE_LABELS,
    PRICE_CLASSES,
    _claim_is_admissible,
    _classify_claim,
    classify_price,
    detect_price,
    product_tariff_price_match,
    semantic_verifier,
)

_HERE = os.path.dirname(os.path.abspath(__file__))
_CODE_ORG_FIXTURE = os.path.join(_HERE, "data", "code-org-evidence-store.json")


def claim(cid, statement, evidence_class="fact", excerpt=None, price_tier=None):
    f = {
        "id": cid,
        "category": "pricing",
        "statement": statement,
        "evidenceClass": evidence_class,
    }
    # Цитата по умолчанию mirrors утверждение: semantic_verifier
    # подтверждает смысл (entailed) — claim допустим.
    if excerpt is None:
        excerpt = statement
    if excerpt:
        f["excerpt"] = excerpt
    if price_tier:
        f["price_tier"] = price_tier
    return f


def non_pricing_fact(cid, statement):
    return {"id": cid, "category": "feature", "statement": statement,
            "evidenceClass": "fact"}


class PriceLabelTests(unittest.TestCase):
    """Проверка констант и структуры."""

    def test_all_price_classes_have_labels(self):
        self.assertEqual(len(PRICE_CLASSES), 4)
        for cls in PRICE_CLASSES:
            self.assertIn(cls, PRICE_LABELS)
            self.assertIsInstance(PRICE_LABELS[cls], str)
            self.assertTrue(PRICE_LABELS[cls].strip())

    def test_label_semantics(self):
        self.assertEqual(PRICE_LABELS["free"], "Бесплатно")
        self.assertEqual(PRICE_LABELS["paid"], "Платный")
        self.assertEqual(PRICE_LABELS["freemium"], "Freemium")
        self.assertEqual(PRICE_LABELS["unknown"], "Неизвестно")


class ConfirmedClassificationTests(unittest.TestCase):
    """Классификация по подтверждённым pricing-claims (evidenceClass fact)."""

    def test_confirmed_free_product_is_free(self):
        facts = [claim("f1", "The product is free to use.")]
        self.assertEqual(classify_price(facts), "free")

    def test_confirmed_paid_product_is_paid(self):
        facts = [claim("f1", "The product requires a paid subscription.")]
        self.assertEqual(classify_price(facts), "paid")

    def test_confirmed_freemium_is_freemium(self):
        facts = [
            claim("f1", "The product is free to use."),
            claim("f2", "Paid features are available for a subscription."),
        ]
        self.assertEqual(classify_price(facts), "freemium")

    def test_mixed_free_and_paid_freemium(self):
        # Бесплатный тариф + платные тарифы (paid_plans) → freemium.
        facts = [
            claim("f1", "The basic plan is free."),
            claim("f2", "Paid plans are available."),
        ]
        self.assertEqual(classify_price(facts), "freemium")


class ConflictingClaimsTests(unittest.TestCase):
    """Противоречивые claims (free + mandatory) → unknown, не freemium/paid."""

    def test_conflicting_claims_unknown(self):
        # Бесплатный продукт + обязательная оплата — противоречие → unknown.
        facts = [
            claim("f1", "The whole product is free."),
            claim("f2", "The product requires payment."),
        ]
        self.assertEqual(classify_price(facts), "unknown")

    def test_conflicting_claims_not_paid_default(self):
        facts = [
            claim("f1", "Бесплатный доступ к продукту."),
            claim("f2", "Платный доступ к продукту."),
        ]
        self.assertEqual(classify_price(facts), "unknown")


class UnconfirmedClaimsTests(unittest.TestCase):
    """Неподтверждённые claims (не evidenceClass fact) не участвуют."""

    def test_experience_claim_not_admissible(self):
        facts = [claim("f1", "I think the product is free.",
                       evidence_class="experience")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_inference_claim_not_admissible(self):
        facts = [claim("f1", "The product is probably paid.",
                       evidence_class="inference")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_no_evidence_class_not_admissible(self):
        facts = [claim("f1", "The product is free.", evidence_class=None)]
        self.assertEqual(classify_price(facts), "unknown")

    def test_only_unconfirmed_free_claim_unknown(self):
        facts = [
            claim("f1", "The product is free.", evidence_class="experience"),
            claim("f2", "The product is paid.", evidence_class="experience"),
        ]
        self.assertEqual(classify_price(facts), "unknown")

    def test_unconfirmed_free_with_confirmed_paid_paid(self):
        facts = [
            claim("f1", "The product is free.", evidence_class="experience"),
            claim("f2", "The product requires payment.", evidence_class="fact"),
        ]
        self.assertEqual(classify_price(facts), "paid")

    def test_no_pricing_claims_unknown(self):
        facts = [non_pricing_fact("g1", "It has a nice design.")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_empty_facts_unknown(self):
        self.assertEqual(classify_price([]), "unknown")


class ScopedFreeTests(unittest.TestCase):
    """Scope-учёт: бесплатная часть ≠ бесплатный весь продукт."""

    def test_free_course_of_paid_product_not_free(self):
        # free-courses (scoped) + обязательная оплата → paid (mandatory
        # доминирует; scoped-free не делает продукт бесплатным).
        facts = [
            claim("f1", "The courses are free."),
            claim("f2", "The product requires a paid subscription."),
        ]
        self.assertEqual(classify_price(facts), "paid")

    def test_free_feature_only_unknown(self):
        facts = [claim("f1", "The free feature is available.")]
        # Бесплатная функция без платности продукта — не доказывает
        # бесплатность всего продукта → unknown.
        self.assertEqual(classify_price(facts), "unknown")

    def test_free_feature_with_paid_product_paid(self):
        # Бесплатная функция (scoped) + обязательная оплата → paid.
        facts = [
            claim("f1", "The free feature is available."),
            claim("f2", "The product requires a paid subscription."),
        ]
        self.assertEqual(classify_price(facts), "paid")

    def test_scoped_free_without_paid_unknown(self):
        facts = [claim("f1", "The free courses are available.")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_scoped_free_with_paid_plans_unknown(self):
        # Бесплатные курсы (scoped) + платные тарифы — не freemium
        # (бесплатность не подтверждена для всего продукта).
        facts = [
            claim("f1", "The free courses are available."),
            claim("f2", "Paid plans are available."),
        ]
        self.assertEqual(classify_price(facts), "unknown")

    def test_free_functionality_of_paid_product(self):
        # Бесплатный функционал (scoped) + обязательная оплата → paid.
        facts = [
            claim("f1", "Бесплатный функционал доступен."),
            claim("f2", "Для использования нужна оплата."),
        ]
        self.assertEqual(classify_price(facts), "paid")


class NonPriceFreeConstructionTests(unittest.TestCase):
    """Неценовые конструкции (бесплатная доставка / возврат / беспроцентная
    рассрочка) не означают бесплатность продукта. Соседние самостоятельные
    утверждения о бесплатном плане/доступе сохраняются."""

    # Реальные цитаты Toniebox (каждая отдельно и вместе).
    TONIE_SHIPPING = "Free standard shipping on orders over $45 (excluding gift cards)."
    TONIE_INTEREST = "4 interest-free payments. Available for orders above $35."
    TONIE_SUB_SHIPPING = "Shipping is free with every Subscription order."

    def _unknown(self, text):
        self.assertFalse(_classify_claim({"statement": text})["free"], text)
        self.assertEqual(classify_price([claim("x", text)]), "unknown", text)

    def test_toniebox_quote_1_free_shipping_not_free(self):
        self._unknown(self.TONIE_SHIPPING)

    def test_toniebox_quote_2_interest_free_not_free(self):
        self._unknown(self.TONIE_INTEREST)

    def test_toniebox_quote_3_subscription_shipping_not_free(self):
        self._unknown(self.TONIE_SUB_SHIPPING)

    def test_toniebox_each_quote_admission_and_aggregate_unknown(self):
        # Путь допуска: statement — парафраз утверждения, excerpt — реальная цитата.
        pairs = [
            ("Toniebox offers free shipping.", self.TONIE_SHIPPING),
            ("Toniebox offers interest-free payments.", self.TONIE_INTEREST),
            ("Shipping is free for Subscription orders.", self.TONIE_SUB_SHIPPING),
        ]
        facts = []
        for i, (stmt, quote) in enumerate(pairs):
            f = claim(f"t{i}", stmt, excerpt=quote)
            facts.append(f)
            # Парафраз с цитатой Toniebox не проходит семантическое соответствие:
            # такой claim не допускается и не даёт free ни при каком исходе.
            self.assertFalse(_claim_is_admissible(f), stmt)
            self.assertFalse(_classify_claim(f)["free"], stmt)
        self.assertEqual(classify_price(facts), "unknown")
        # Те же цитаты как утверждения (statement == excerpt) — итог тот же.
        facts2 = [claim(f"q{i}", q) for i, q in enumerate(
            (self.TONIE_SHIPPING, self.TONIE_INTEREST, self.TONIE_SUB_SHIPPING))]
        self.assertEqual(classify_price(facts2), "unknown")

    def test_russian_delivery_return_installment_without_product_free_unknown(self):
        for text in (
            "Бесплатная доставка от 3000 рублей.",
            "Доставка бесплатно по всей России.",
            "Доставка бесплатна при заказе от 1500 рублей.",
            "Бесплатный возврат в течение 30 дней.",
            "Возврат бесплатный в течение 14 дней.",
            "Бесплатный возврат товара в течение 30 дней.",
            "Беспроцентная рассрочка на 6 месяцев.",
            "Рассрочка без процентов на 12 месяцев.",
            "Без переплат — оплата частями.",
        ):
            with self.subTest(text=text):
                self._unknown(text)

    def test_english_variants_punctuation_and_case(self):
        for text in (
            "FREE-SHIPPING on all orders.",
            "Free-Express Shipping over $50.",
            "Free returns within 30 days.",
            "Interest free financing available.",
            "0 % interest on 3 installments.",
        ):
            with self.subTest(text=text):
                self._unknown(text)

    def test_free_base_plan_kept_before_shipping_sentence(self):
        text = "Бесплатный базовый план для всех пользователей. Бесплатная доставка при заказе от 1000 рублей."
        self.assertTrue(_classify_claim({"statement": text})["free"])
        self.assertEqual(classify_price([claim("x", text)]), "free")

    def test_free_base_plan_kept_after_shipping_sentence(self):
        text = "Бесплатная доставка при заказе от 1000 рублей. Бесплатный базовый план для всех пользователей."
        self.assertTrue(_classify_claim({"statement": text})["free"])
        self.assertEqual(classify_price([claim("x", text)]), "free")

    def test_free_base_plan_kept_in_same_sentence_as_shipping(self):
        text = "Бесплатный базовый план и бесплатная доставка при заказе от 1000 рублей."
        self.assertTrue(_classify_claim({"statement": text})["free"])
        self.assertEqual(classify_price([claim("x", text)]), "free")

    def test_free_plan_kept_with_interest_free_financing(self):
        text = "Бесплатный базовый план. Беспроцентная рассрочка для Pro-тарифа."
        self.assertEqual(classify_price([claim("x", text)]), "free")

    def test_english_free_plan_kept_with_free_shipping_and_returns(self):
        text = "Free plan with basic features. Free shipping and free returns on all orders."
        self.assertEqual(classify_price([claim("x", text)]), "free")

    def test_free_plan_with_paid_tariffs_freemium_when_shipping_before(self):
        facts = [
            claim("f1", "Бесплатная доставка при заказе от 1000 рублей. Бесплатный базовый план."),
            claim("f2", "Платные тарифы доступны."),
        ]
        self.assertEqual(classify_price(facts), "freemium")

    def test_free_plan_with_paid_tariffs_freemium_when_returns_in_same_claim(self):
        text = "Free plan. Free returns. Paid plans are available."
        self.assertEqual(classify_price([claim("x", text)]), "freemium")

    def test_free_plan_with_paid_features_freemium_when_interest_free_present(self):
        text = "Бесплатный базовый план. Беспроцентная рассрочка. Платные функции доступны."
        self.assertEqual(classify_price([claim("x", text)]), "freemium")

    def test_negation_of_free_product_still_not_free(self):
        self.assertEqual(classify_price([claim("x", "No free plan. Free shipping on all orders.")]), "unknown")


class TrialAndSubscriptionTests(unittest.TestCase):
    """Бесплатная подписка / пробный период не являются free."""

    def test_free_trial_not_free(self):
        facts = [claim("f1", "A free trial is available.")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_free_trial_with_paid_subscription_paid(self):
        # Пробный период + платная подписка обязательна — продукт платный.
        facts = [claim("f1", "A free trial is available, then a paid subscription is required.")]
        self.assertEqual(classify_price(facts), "paid")

    def test_free_subscription_plan_with_paid_plans_freemium(self):
        # Бесплатный тариф + платные тарифы → freemium.
        facts = [
            claim("f1", "A free subscription plan exists."),
            claim("f2", "Paid plans are available."),
        ]
        self.assertEqual(classify_price(facts), "freemium")

    def test_subscription_alone_not_paid(self):
        # Подписка без явной оплаты — weak-signal, не доказывает платность.
        facts = [claim("f1", "The product offers a subscription.")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_paid_subscription_is_paid(self):
        facts = [claim("f1", "A paid subscription is required.")]
        self.assertEqual(classify_price(facts), "paid")


class OpenSourceTests(unittest.TestCase):
    """Open-source НЕ является автоматическим доказательством бесплатности."""

    def test_open_source_cloud_subscription_not_free(self):
        facts = [
            claim("f1", "The cloud service is open source."),
            claim("f2", "The product requires a paid subscription."),
        ]
        self.assertEqual(classify_price(facts), "paid")

    def test_open_source_cloud_free_tier_is_freemium(self):
        # Бесплатный тариф + платные тарифы → freemium.
        facts = [
            claim("f1", "The open-source cloud service has a free tier."),
            claim("f2", "Paid plans are available."),
        ]
        self.assertEqual(classify_price(facts), "freemium")

    def test_open_source_alone_unknown(self):
        facts = [claim("f1", "The product is open source.")]
        self.assertEqual(classify_price(facts), "unknown")


class ExplicitPriceTierTests(unittest.TestCase):
    """price_tier: не самостоятельное доказательство, согласование с
    семантически подтверждённым содержанием claim."""

    def test_free_claim_with_paid_tier_unknown(self):
        # Противоречие: цитата подтверждает бесплатность, price_tier=paid.
        facts = [claim("f1", "The product is free.", price_tier="paid")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_paid_claim_with_free_tier_unknown(self):
        # Противоречие: цитата подтверждает обязательную оплату,
        # price_tier=free.
        facts = [claim("f1", "The product requires payment.",
                       price_tier="free")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_paid_plans_with_paid_tier_unknown(self):
        # Наличие платных тарифов НЕ доказывает обязательную оплату:
        # price_tier=paid не может превратить paid_plans в paid.
        facts = [claim("f1", "Paid plans are available.",
                       price_tier="paid")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_consistent_free_tier_free(self):
        facts = [claim("f1", "The product is free.", price_tier="free")]
        self.assertEqual(classify_price(facts), "free")

    def test_consistent_paid_tier_paid(self):
        facts = [claim("f1", "The product requires payment.",
                       price_tier="paid")]
        self.assertEqual(classify_price(facts), "paid")

    def test_consistent_freemium_tier_freemium(self):
        facts = [
            claim("f1", "The basic plan is free; paid plans are available.",
                  price_tier="freemium"),
        ]
        self.assertEqual(classify_price(facts), "freemium")

    def test_paid_tier_with_insufficient_evidence_unknown(self):
        # Недостаточно подтверждённых сведений, price_tier=paid → unknown.
        facts = [claim("f1", "The product offers a subscription.",
                       price_tier="paid")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_raw_price_tier_not_trusted(self):
        facts = [
            claim("f1", "The product is free to use."),
        ]
        raw = {"name": "X", "slug": "x", "price_tier": "paid"}
        # price_tier из raw НЕ доверяется — подтверждённый free-claim.
        self.assertEqual(detect_price(raw, facts), "free")

    def test_raw_price_tier_paid_with_no_confirmed_claims_unknown(self):
        raw = {"name": "X", "slug": "x", "price_tier": "paid"}
        # price_tier из raw не доверяется, claims нет → unknown, не paid.
        self.assertEqual(detect_price(raw, []), "unknown")

    def test_unconfirmed_fact_price_tier_not_trusted(self):
        facts = [claim("f1", "The product is free.",
                       evidence_class="experience", price_tier="paid")]
        # price_tier на неподтверждённом fact не доверяется → unknown.
        self.assertEqual(classify_price(facts), "unknown")

    def test_invalid_price_tier_ignored(self):
        facts = [claim("f1", "The product is free.", price_tier="bogus")]
        # Недопустимое значение игнорируется.
        self.assertEqual(classify_price(facts), "free")


class PinnedRegistryTests(unittest.TestCase):
    """Закреплённый реестр с corroboration-проверкой."""

    def test_pinned_slug_with_confirmed_free_is_free(self):
        facts = [claim("f1", "The product is free to use.")]
        raw = {"name": "Thumbnail Title Lab", "slug": "thumbnail-title-lab"}
        self.assertEqual(detect_price(raw, facts), "free")

    def test_pinned_slug_free_with_mandatory_payment_unknown(self):
        # Pinned slug НЕ обходит проверку противоречий: подтверждённая
        # бесплатность + подтверждённая обязательная оплата → unknown,
        # независимо от slug.
        raw = {"name": "Thumbnail Title Lab", "slug": "thumbnail-title-lab"}
        facts = [
            claim("f1", "The product is free."),
            claim("f2", "The product requires payment."),
        ]
        self.assertEqual(detect_price(raw, facts), "unknown")
        self.assertEqual(classify_price(facts), "unknown")

    def test_detect_price_equals_classify_price_without_precheck(self):
        # detect_price больше не агрегирует сигналы отдельно: противоречие free + mandatory
        # обрабатывает classify_price (_classify_from_signals). Результаты обязаны совпадать.
        raw = {"name": "Thumbnail Title Lab", "slug": "thumbnail-title-lab"}
        sets = [
            [],
            [claim("f1", "The product is free.")],
            [claim("f1", "The product requires payment.")],
            [claim("f1", "The product is free."), claim("f2", "The product requires payment.")],
            [claim("f1", "The product is free."), claim("f2", "Paid plans are available.")],
        ]
        for facts in sets:
            self.assertEqual(detect_price(raw, facts), classify_price(facts), facts)
        self.assertEqual(detect_price(raw, sets[3]), "unknown")

    def test_pinned_slug_free_with_paid_plans_freemium(self):
        # Pinned slug + подтверждённый free claim + paid plans → freemium.
        raw = {"name": "Thumbnail Title Lab", "slug": "thumbnail-title-lab"}
        facts = [
            claim("f1", "The product is free."),
            claim("f2", "Paid plans are available."),
        ]
        self.assertEqual(detect_price(raw, facts), "freemium")

    def test_pinned_slug_unconfirmed_free_with_mandatory_not_free(self):
        # Неподтверждённый free claim не влияет на результат: обязательная
        # оплата → paid, pinned не перекрывает.
        raw = {"name": "Thumbnail Title Lab", "slug": "thumbnail-title-lab"}
        facts = [
            claim("f1", "The product is free.", evidence_class="experience"),
            claim("f2", "The product requires payment."),
        ]
        self.assertEqual(detect_price(raw, facts), "paid")

    def test_pinned_slug_without_corroboration_not_free(self):
        # Pinned slug без подтверждённого free-claim — не free.
        # Обязательная оплата → paid (не free по pinned-slug).
        raw = {"name": "Thumbnail Title Lab", "slug": "thumbnail-title-lab"}
        facts = [claim("f1", "The product requires a paid subscription.")]
        self.assertEqual(detect_price(raw, facts), "paid")

    def test_pinned_slug_with_paid_plans_only_unknown(self):
        # Pinned slug + только платные тарифы (paid_plans) — не free,
        # не paid (paid_plans не доказывает mandatory_payment).
        raw = {"name": "Thumbnail Title Lab", "slug": "thumbnail-title-lab"}
        facts = [claim("f1", "Paid plans are available.")]
        self.assertEqual(detect_price(raw, facts), "unknown")

    def test_pinned_slug_with_unconfirmed_free_not_free(self):
        raw = {"name": "Thumbnail Title Lab", "slug": "thumbnail-title-lab"}
        facts = [claim("f1", "The product is free.", evidence_class="experience")]
        self.assertEqual(detect_price(raw, facts), "unknown")

    def test_unpinned_slug_not_forced_free(self):
        facts = [claim("f1", "The product requires payment.")]
        raw = {"name": "Some Product", "slug": "some-product"}
        self.assertEqual(detect_price(raw, facts), "paid")

    def test_pinned_slug_scoped_free_not_free(self):
        # Pinned slug + scoped-free claim → corroboration не подтверждена.
        raw = {"name": "Thumbnail Title Lab", "slug": "thumbnail-title-lab"}
        facts = [claim("f1", "The courses are free.")]
        self.assertEqual(detect_price(raw, facts), "unknown")


class DetectPriceFallbackTests(unittest.TestCase):
    """detect_price дефолты и смешанные inputs."""

    def test_detect_price_fallback(self):
        self.assertEqual(detect_price({}, []), "unknown")
        self.assertEqual(detect_price("not a dict", []), "unknown")
        self.assertEqual(detect_price(None, None), "unknown")

    def test_detect_price_paid(self):
        facts = [claim("f1", "The product requires a paid subscription.")]
        raw = {"name": "X", "slug": "x"}
        self.assertEqual(detect_price(raw, facts), "paid")

    def test_detect_price_freemium(self):
        facts = [
            claim("f1", "The product is free to use."),
            claim("f2", "Paid features are available."),
        ]
        self.assertEqual(detect_price({"slug": "x"}, facts), "freemium")

    def test_non_pricing_claims_ignored(self):
        facts = [
            non_pricing_fact("g1", "Great design."),
            claim("f1", "The product is free to use."),
        ]
        self.assertEqual(classify_price(facts), "free")

    def test_multiple_facts_same_claim_deduplicated_ok(self):
        facts = [
            claim("f1", "The product is free."),
            claim("f1b", "The product is free to use."),
        ]
        self.assertEqual(classify_price(facts), "free")


class SemanticVerifierTests(unittest.TestCase):
    """Проверка смысловой связи утверждения с цитатой.

    Точное совпадение цитаты подтверждает наличие цитаты, но НЕ
    семантическую истинность утверждения. semantic_verifier
    разделяет: entailed / contradicted / insufficient.
    """

    def test_trial_quote_does_not_entail_full_free(self):
        # Цитата «7-day free trial» — утверждение «полностью бесплатный»
        # не следует (trial ≠ free product).
        status = semantic_verifier(
            "Сервис полностью бесплатный.",
            "Free trial available for 7 days.")
        self.assertEqual(status, "insufficient")

    def test_scoped_quote_does_not_entail_whole_product_free(self):
        # Цитата «free courses» — утверждение «весь сервис бесплатный»
        # не следует (scope mismatch / overgeneralization).
        status = semantic_verifier(
            "Весь сервис бесплатный.",
            "Free courses are available.")
        self.assertEqual(status, "insufficient")

    def test_free_plan_quote_entails_free_plan_statement(self):
        status = semantic_verifier(
            "Есть бесплатный тариф.",
            "Free plan available.")
        self.assertEqual(status, "entailed")

    def test_paid_plans_quote_entails_paid_plans_statement(self):
        status = semantic_verifier(
            "Есть платные тарифы.",
            "Paid plans available.")
        self.assertEqual(status, "entailed")

    def test_no_free_plan_contradicts_free_statement(self):
        # Цитата «No free plan» — утверждение «есть бесплатный тариф»
        # противоречит.
        status = semantic_verifier(
            "Есть бесплатный тариф.",
            "No free plan available.")
        self.assertEqual(status, "contradicted")

    def test_quote_without_price_info_insufficient(self):
        status = semantic_verifier(
            "Сервис бесплатный.",
            "The company was founded in 2020.")
        self.assertEqual(status, "insufficient")

    def test_empty_quote_insufficient(self):
        self.assertEqual(
            semantic_verifier("Сервис бесплатный.", ""), "insufficient")

    def test_paid_statement_contradicts_free_quote(self):
        status = semantic_verifier(
            "Сервис платный.",
            "The product is free to use.")
        self.assertEqual(status, "contradicted")

    def test_admissible_requires_quote_and_entailed(self):
        # evidenceClass=fact, но цитата отсутствует → не допускается.
        facts = [{"id": "f1", "category": "pricing",
                  "statement": "The product is free.",
                  "evidenceClass": "fact"}]
        self.assertEqual(classify_price(facts), "unknown")

    def test_admissible_requires_entailed_semantics(self):
        # evidenceClass=fact, цитата есть, но смысл не подтверждён
        # (trial-цитата, утверждение full-free) → не допускается.
        facts = [{"id": "f1", "category": "pricing",
                  "statement": "The product is completely free.",
                  "excerpt": "A free trial is available for 7 days.",
                  "evidenceClass": "fact"}]
        self.assertEqual(classify_price(facts), "unknown")

    def test_fact_without_semantic_status_not_auto_accepted(self):
        # Claim с evidenceClass=fact, но без семантического подтверждения
        # (цитата не соответствует утверждению) — не auto-accept.
        facts = [{"id": "f1", "category": "pricing",
                  "statement": "The whole product is free.",
                  "excerpt": "Paid plans start at $10.",
                  "evidenceClass": "fact"}]
        self.assertEqual(classify_price(facts), "unknown")

    def test_entailed_free_claim_classified_free(self):
        facts = [claim("f1", "The product is free to use.")]
        self.assertEqual(classify_price(facts), "free")

    def test_contradicted_claim_not_used(self):
        # Противоречивая цитата (paid) при утверждении free — claim
        # не допускается, не влияет на классификацию.
        facts = [
            claim("f1", "The product is completely free.",
                  excerpt="The product requires a paid subscription."),
        ]
        self.assertEqual(classify_price(facts), "unknown")


class PaidPlansClassificationTests(unittest.TestCase):
    """Регрессионные тесты: платные тарифы ≠ обязательная оплата.

    Наличие платных тарифов (paid_plans) не доказывает, что продукт
    исключительно платный. Только обязательная оплата → paid.
    """

    def test_paid_plans_available_unknown(self):
        # Только наличие платных тарифов — unknown (не paid).
        facts = [claim("f1", "Paid plans are available.")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_paid_plans_not_entail_mandatory_payment(self):
        # «Paid plans available» не подтверждает «продукт полностью платный».
        status = semantic_verifier(
            "Продукт полностью платный.",
            "Paid plans available.")
        self.assertEqual(status, "insufficient")
        facts = [claim("f1", "Продукт полностью платный.",
                       excerpt="Paid plans available.")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_subscription_required_paid(self):
        facts = [claim("f1", "Subscription required.")]
        self.assertEqual(classify_price(facts), "paid")

    def test_payment_required_to_use_paid(self):
        facts = [claim("f1", "Payment required to use the product.")]
        self.assertEqual(classify_price(facts), "paid")

    def test_free_plan_available_free(self):
        facts = [claim("f1", "Free plan available.")]
        self.assertEqual(classify_price(facts), "free")

    def test_free_plan_and_paid_plans_freemium(self):
        facts = [
            claim("f1", "Free plan available."),
            claim("f2", "Paid plans are available."),
        ]
        self.assertEqual(classify_price(facts), "freemium")

    def test_no_free_plan_does_not_give_free(self):
        # «No free plan available» не даёт ошибочный free.
        facts = [claim("f1", "No free plan available.")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_price_mention_without_obligation_unknown(self):
        # Упоминание цены без обязательности оплаты → unknown.
        facts = [claim("f1", "The price is $10 per month.")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_paid_feature_without_free_product_unknown(self):
        # Платная дополнительная функция без доказанного бесплатного
        # основного продукта → unknown.
        facts = [claim("f1", "Paid features are available.")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_contradictory_claims_not_paid_or_free(self):
        # Противоречивые claims не приводят к необоснованному paid/free.
        facts = [
            claim("f1", "The product is completely free.",
                  excerpt="The product requires payment."),
        ]
        self.assertEqual(classify_price(facts), "unknown")

    def test_paid_plans_verifier_entailed_for_plans_statement(self):
        # semantic_verifier: «Paid plans available» подтверждает только
        # утверждение о наличии платных тарифов (entailed), но не
        # обязательную оплату.
        plans_status = semantic_verifier(
            "Есть платные тарифы.", "Paid plans available.")
        self.assertEqual(plans_status, "entailed")
        mandatory_status = semantic_verifier(
            "Для использования нужна оплата.",
            "Paid plans available.")
        self.assertEqual(mandatory_status, "insufficient")


class PriceTierInteractionTests(unittest.TestCase):
    """Взаимодействие нескольких claims и цепочка классификации.

    Цепочка: pricing claim → quote validation → semantic_verifier →
    _claim_is_admissible → _trusted_price_tier → classify_price →
    detect_price. price_tier нигде не обходит доказательную логику.
    """

    def test_single_consistent_claim(self):
        facts = [claim("f1", "The product is free.", price_tier="free")]
        self.assertEqual(classify_price(facts), "free")

    def test_multiple_consistent_claims(self):
        facts = [
            claim("f1", "The product is free.", price_tier="free"),
            claim("f2", "The product is free to use.", price_tier="free"),
        ]
        self.assertEqual(classify_price(facts), "free")

    def test_two_conflicting_price_tiers_unknown(self):
        # Два подтверждённых claim с противоречащими price_tier.
        facts = [
            claim("f1", "The product is free.", price_tier="free"),
            claim("f2", "The product is free.", price_tier="paid"),
        ]
        self.assertEqual(classify_price(facts), "unknown")

    def test_free_claim_and_mandatory_payment_claim_unknown(self):
        # Подтверждённый free claim + подтверждённый mandatory-payment
        # claim — противоречие → unknown.
        facts = [
            claim("f1", "The product is free."),
            claim("f2", "The product requires payment."),
        ]
        self.assertEqual(classify_price(facts), "unknown")

    def test_paid_plans_without_mandatory_payment_unknown(self):
        # Paid plans без mandatory-payment — не доказательство платности.
        facts = [
            claim("f1", "Paid plans are available."),
            claim("f2", "Paid tiers are offered."),
        ]
        self.assertEqual(classify_price(facts), "unknown")

    def test_scoped_free_without_whole_product_free_unknown(self):
        # Scoped-free без доказательства бесплатности всего продукта.
        facts = [claim("f1", "A free course is available.")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_inference_evidence_tier_not_trusted(self):
        # Недопустимый claim с evidenceClass="inference".
        facts = [claim("f1", "The product is free.",
                       evidence_class="inference", price_tier="free")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_missing_quote_tier_not_trusted(self):
        # Claim с отсутствующей цитатой — недопустим, tier не доверяется.
        facts = [{
            "id": "f1", "category": "pricing",
            "statement": "The product is free.",
            "evidenceClass": "fact", "price_tier": "free",
        }]
        self.assertEqual(classify_price(facts), "unknown")

    def test_insufficient_semantic_status_tier_not_trusted(self):
        # Claim с семантическим статусом insufficient — недопустим.
        facts = [claim(
            "f1", "The product is completely free.",
            excerpt="A free trial is available for 7 days.",
            price_tier="free")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_raw_price_tier_no_priority_over_claims(self):
        # raw.price_tier не получает приоритет — подтверждённый claim.
        facts = [claim("f1", "The product is free.")]
        raw = {"name": "X", "slug": "x", "price_tier": "paid"}
        self.assertEqual(detect_price(raw, facts), "free")

    def test_freemium_not_upgraded_to_paid(self):
        # Freemium не превращается в paid.
        facts = [
            claim("f1", "Free plan available."),
            claim("f2", "Paid plans are available."),
        ]
        self.assertEqual(classify_price(facts), "freemium")

    def test_mandatory_payment_not_lost(self):
        # Обязательная оплата не теряется при наличии бесплатных mentions.
        facts = [
            claim("f1", "A free trial is available."),
            claim("f2", "A paid subscription is required."),
        ]
        self.assertEqual(classify_price(facts), "paid")

    def test_free_with_consistent_tier_plus_mandatory_unknown(self):
        # free + price_tier=free + mandatory payment без tier → unknown.
        # price_tier согласуется с одним claim, но глобальная агрегация
        # видит противоречие — tier не обходит его.
        facts = [
            claim("f1", "The product is free.", price_tier="free"),
            claim("f2", "The product requires payment."),
        ]
        self.assertEqual(classify_price(facts), "unknown")

    def test_free_mandatory_with_any_consistent_local_tier_unknown(self):
        # free + mandatory payment с любым согласованным локальным
        # price_tier → unknown (глобальное противоречие победит).
        facts = [
            claim("f1", "The product is free.", price_tier="free"),
            claim("f2", "The product requires payment.", price_tier="paid"),
        ]
        self.assertEqual(classify_price(facts), "unknown")

    def test_free_with_consistent_tier_plus_paid_plans_freemium(self):
        # free + price_tier=free + paid plans → freemium (tier=free
        # согласуется с итоговой категорией freemium).
        facts = [
            claim("f1", "The product is free.", price_tier="free"),
            claim("f2", "Paid plans are available."),
        ]
        self.assertEqual(classify_price(facts), "freemium")

    def test_free_with_consistent_tier_plus_paid_features_freemium(self):
        # free + price_tier=free + paid features → freemium.
        facts = [
            claim("f1", "The product is free.", price_tier="free"),
            claim("f2", "Paid features are available."),
        ]
        self.assertEqual(classify_price(facts), "freemium")

    def test_paid_plans_with_paid_tier_unknown_global(self):
        # paid plans + price_tier=paid → unknown: tier не доказывает
        # mandatory_payment, итог по агрегации — unknown.
        facts = [claim("f1", "Paid plans are available.",
                       price_tier="paid")]
        self.assertEqual(classify_price(facts), "unknown")

    def test_two_consistent_free_claims_free(self):
        # Два согласованных free claims → free.
        facts = [
            claim("f1", "The product is free.", price_tier="free"),
            claim("f2", "The product is free to use.", price_tier="free"),
        ]
        self.assertEqual(classify_price(facts), "free")

    def test_conflicting_price_tiers_on_different_claims_unknown(self):
        # Противоречащие price_tier на разных claims → unknown.
        facts = [
            claim("f1", "The product is free.", price_tier="free"),
            claim("f2", "The product is free.", price_tier="paid"),
        ]
        self.assertEqual(classify_price(facts), "unknown")

    def test_pinned_slug_does_not_bypass_tier_contradiction(self):
        # PINNED slug не обходит глобальную проверку: free + price_tier
        # + mandatory payment → unknown, независимо от slug.
        raw = {"name": "Thumbnail Title Lab", "slug": "thumbnail-title-lab"}
        facts = [
            claim("f1", "The product is free.", price_tier="free"),
            claim("f2", "The product requires payment."),
        ]
        self.assertEqual(detect_price(raw, facts), "unknown")

    def test_pinned_slug_does_not_bypass_tier_paid_plans(self):
        # PINNED slug + paid plans + price_tier=paid → unknown.
        raw = {"name": "Thumbnail Title Lab", "slug": "thumbnail-title-lab"}
        facts = [claim("f1", "Paid plans are available.",
                       price_tier="paid")]
        self.assertEqual(detect_price(raw, facts), "unknown")


class CodeOrgRegressionTests(unittest.TestCase):
    """Regression на self-contained code-org fixture (tests/data).

    фикстура хранит подтверждённые факты структуры
    evidence-store-bundle.json: бесплатные курсы + платное обучение +
    counter-facts. Классификация должна быть freemium, а не free —
    бесплатные курсы ≠ бесплатный весь продукт (scope).
    """

    @classmethod
    def setUpClass(cls):
        import json
        with open(_CODE_ORG_FIXTURE, encoding="utf-8") as fh:
            cls.bundle = json.load(fh)
        cls.facts = [
            f for f in cls.bundle.get("facts", [])
            if f.get("category") == "pricing"
        ]

    def test_fixture_has_pricing_facts(self):
        self.assertTrue(self.facts)
        self.assertTrue(all(f.get("evidenceClass") == "fact"
                            for f in self.facts))

    def test_code_org_is_freemium_not_free(self):
        tier = classify_price(self.facts)
        # Бесплатные курсы (scoped-free) + платное обучение → freemium.
        self.assertEqual(tier, "freemium")

    def test_code_org_scope_free_courses_not_whole_product(self):
        # Подтверждённое free-claim — это курсы (scoped), не весь продукт.
        tier = classify_price(self.facts)
        self.assertNotEqual(tier, "free")

    def test_code_org_paid_coaching_confirmed(self):
        # Платное обучение подтверждено.
        tier = classify_price(self.facts)
        self.assertIn(tier, ("paid", "freemium"))

    def test_detect_price_code_org_fixture(self):
        raw = {"name": "Code.org", "slug": "code-org"}
        self.assertEqual(detect_price(raw, self.facts), "freemium")


class AuditDefect2RoleBasedClassificationTests(unittest.TestCase):
    """Регрессионные тесты Дефекта 2 (audit 2026-12-27-kids-6-check-05):
    классификация цены по смысловой роли утверждения.

    - shipping / trial / scholarship_or_grant НЕ классифицируют
      продукт как free;
    - подтверждённая цена самого продукта (product_subscription /
      product_one_time) или явное отрицание бесплатности продукта
      (negated_product_free) → paid (freemium при одновременном
      подтверждённом бесплатном тарифе самого продукта);
    - закреплённые free-продукты владельца сохраняют контракт free.
    """

    # Reading Eggs: отрицание бесплатности продукта + цена подписки.
    def test_reading_eggs_paid_by_negation_and_subscription(self):
        facts = [
            claim("f1", "The program isn't a free program.",
                  excerpt="The program isn't a free program."),
            claim("f2", "Annual subscription is £39.99.",
                  excerpt="Annual subscription is £39.99."),
        ]
        tier = classify_price(facts)
        self.assertEqual(tier, "paid")

    # Mystery Science: подтверждённые платные тарифы продукта +
    # ограниченная стипендия (scholarship_or_grant) — стипендия не
    # делает продукт free, tariff продукта → paid.
    def test_mystery_science_paid_with_scholarship_not_free(self):
        facts = [
            claim("f1", "Classroom subscription costs $2250 per year.",
                  excerpt="Classroom subscription costs $2250 per year."),
            claim("f2", "Free scholarships are available for eligible schools.",
                  excerpt="Free scholarships are available for eligible schools."),
        ]
        tier = classify_price(facts)
        self.assertEqual(tier, "paid")

    # KiwiCo: free shipping — не подтверждение бесплатности продукта.
    # Без цены продукта → unknown (не free).
    def test_kiwico_free_shipping_not_free_product(self):
        facts = [
            claim("f1", "Free shipping is included with every order.",
                  excerpt="Free shipping is included with every order."),
        ]
        tier = classify_price(facts)
        self.assertNotEqual(tier, "free")
        self.assertEqual(tier, "unknown")

    # KiwiCo (продолжение): плоская подписка без цены → не free.
    def test_kiwico_trial_and_shipping_do_not_give_free(self):
        facts = [
            claim("f1", "Try it free for the first month, free shipping included.",
                  excerpt="Try it free for the first month, free shipping included."),
        ]
        tier = classify_price(facts)
        # Trial + shipping — не подтверждённая бесплатность продукта.
        self.assertNotEqual(tier, "free")

    # Free tariff самого продукта + подтверждённая цена подписки → freemium.
    def test_freemium_with_confirmed_subscription_price(self):
        facts = [
            claim("f1", "The basic plan of the product is free.",
                  excerpt="The basic plan of the product is free."),
            claim("f2", "The premium subscription is $9.99 per month.",
                  excerpt="The premium subscription is $9.99 per month."),
        ]
        tier = classify_price(facts)
        self.assertEqual(tier, "freemium")

    # Закреплённые free-продукты владельца сохраняют контракт free
    # (thumbnail-title-lab, nicheradar-ai, content-repurposer, koshorts-ai-studio).
    def test_pinned_free_slugs_keep_contract(self):
        for slug in ("thumbnail-title-lab", "nicheradar-ai",
                     "content-repurposer", "koshorts-ai-studio"):
            facts = [claim("f1", "The product is free to use.",
                           excerpt="The product is free to use.")]
            raw = {"name": slug, "slug": slug}
            tier = detect_price(raw, facts)
            self.assertEqual(tier, "free", f"pinned slug {slug} must stay free")

    # Pinned slug с подтверждённым free-claim → контракт free сохраняется
    # (закреплённые бесплатные продукты владельца не ломаются новым
    # role-based классификатором).
    def test_pinned_slug_confirmed_free_keeps_free(self):
        for slug in ("thumbnail-title-lab", "nicheradar-ai",
                     "content-repurposer", "koshorts-ai-studio"):
            facts = [claim("f1", "The product is free to use.",
                           excerpt="The product is free to use.")]
            raw = {"name": slug, "slug": slug}
            self.assertEqual(detect_price(raw, facts), "free",
                             f"pinned slug {slug} must stay free")


class AuditSupplementTariffNameGapTests(unittest.TestCase):
    """Дополнение к разделу 4 (аудитор SHA 20b45ca): распознавание роли
    регулярной подписки/членства с названием продукта/тарифа/аудитории
    между термином тарифа и признаком стоимости в пределах одного
    простого предложения.

    Проверяется, что оба реальных класса утверждений проходят
    semantic_verifier(statement, quote) как entailed и дают paid, и что
    проверка отрицаний и платных доп. функций не ослаблена.
    """

    # Класс A: подписка с названием продукта между существительным и
    # глаголом стоимости (кейс Reading Eggs из аудита 20b45ca).
    def test_subscription_with_product_name_between_noun_and_cost_verb(self):
        facts = [claim(
            "f1",
            "Стандартная подписка Reading Eggs стоит 9,99 фунтов в месяц",
            excerpt="A standard Reading Eggs subscription costs £9.99 per month",
        )]
        self.assertEqual(
            semantic_verifier(facts[0]["statement"], facts[0]["excerpt"]),
            "entailed",
        )
        self.assertEqual(classify_price(facts), "paid")

    # Класс A (EN): название продукта между subscription и costs.
    def test_subscription_en_product_name_between_terms(self):
        facts = [claim(
            "f1",
            "The Pro plan subscription costs $19.99 per month",
            excerpt="The Pro plan subscription costs $19.99 per month",
        )]
        self.assertEqual(classify_price(facts), "paid")

    # Класс B: школьное/домашнее/годовое членство с суммой доступа
    # (кейс Mystery Science из аудита 20b45ca).
    def test_membership_with_access_amount_paid(self):
        facts = [claim(
            "f1",
            "Школьное членство стоит 2199 долларов в год",
            excerpt="School membership costs $2199 per year",
        )]
        self.assertEqual(
            semantic_verifier(facts[0]["statement"], facts[0]["excerpt"]),
            "entailed",
        )
        self.assertEqual(classify_price(facts), "paid")

    # Класс B (EN): годовое членство.
    def test_annual_membership_en_paid(self):
        facts = [claim(
            "f1",
            "Annual membership is £59.00 per year",
            excerpt="Annual membership is £59.00 per year",
        )]
        self.assertEqual(classify_price(facts), "paid")

    # Пожертвования не подтверждают цену тарифа/членства самого продукта.
    def test_donations_do_not_fire_tariff_role(self):
        facts = [claim(
            "f1",
            "Пожертвования от 25 до 500 долларов принимаются",
            excerpt="Donations from $25 to $500 are accepted",
        )]
        self.assertNotEqual(classify_price(facts), "paid")
        self.assertEqual(classify_price(facts), "unknown")

    # Доставка не подтверждает цену тарифа/членства самого продукта.
    def test_shipping_does_not_fire_tariff_role(self):
        facts = [claim(
            "f1",
            "Бесплатная доставка при подписке",
            excerpt="Free shipping is included with the subscription",
        )]
        self.assertNotEqual(classify_price(facts), "paid")

    # Скидки не подтверждают цену тарифа/членства самого продукта.
    def test_discount_does_not_fire_tariff_role(self):
        facts = [claim(
            "f1",
            "Скидка 20% на подписку",
            excerpt="20% discount on the subscription",
        )]
        self.assertNotEqual(classify_price(facts), "paid")

    # Пробный период не подтверждает цену регулярной подписки.
    def test_trial_period_does_not_fire_tariff_role(self):
        facts = [claim(
            "f1",
            "Пробный период подписки длится 30 дней",
            excerpt="The subscription trial lasts 30 days",
        )]
        self.assertNotEqual(classify_price(facts), "paid")

    # Пробная подписка (trial subscription) не подтверждает регулярную
    # цену подписки — роль тарифа не срабатывает.
    def test_trial_subscription_does_not_fire_tariff_role(self):
        facts = [claim(
            "f1",
            "Trial subscription costs $5 for the first month",
            excerpt="Trial subscription costs $5 for the first month",
        )]
        tier = classify_price(facts)
        # Роль product_subscription не сработала — без подтверждённой
        # цены регулярной подписки итог не paid.
        self.assertNotEqual(tier, "paid")

    # Простое упоминание подписки без цены — не paid.
    def test_bare_subscription_mention_not_paid(self):
        facts = [claim(
            "f1",
            "Продукт предлагает подписку",
            excerpt="The product offers a subscription",
        )]
        self.assertEqual(classify_price(facts), "unknown")

    # Проверка отрицания не ослаблена: отрицание бесплатности продукта
    # по-прежнему даёт paid.
    def test_negation_check_not_weakened(self):
        facts = [claim(
            "f1",
            "The program isn't a free program.",
            excerpt="The program isn't a free program.",
        )]
        self.assertEqual(classify_price(facts), "paid")

    # Проверка платных доп. функций не ослаблена: платные функции без
    # бесплатного тарифа и без цены продукта — не paid.
    def test_paid_features_alone_not_paid(self):
        facts = [claim(
            "f1",
            "Платные дополнительные функции доступны",
            excerpt="Paid additional features are available",
        )]
        self.assertEqual(classify_price(facts), "unknown")

    # Бесплатный тариф самого продукта + цена подписки с названием
    # между термином и глаголом → freemium (роль тарифа работает в
    # сочетании с free).
    def test_free_tier_with_named_subscription_price_freemium(self):
        facts = [
            claim("f1", "Основной тариф продукта бесплатный",
                  excerpt="The basic plan of the product is free"),
            claim("f2", "Подписка Pro стоит 9,99 долларов в месяц",
                  excerpt="The Pro subscription costs $9.99 per month"),
        ]
        self.assertEqual(classify_price(facts), "freemium")


class AuditSupplementTariffBoundaryTests(unittest.TestCase):
    """Границы предложений и исключающие конструкции (дополнение к
    разделу 4, аудит SHA 20b45ca): окно между термином тарифа и
    признаком стоимости корректно обрабатывает десятичные значения,
    аббревиатуры и пунктуацию, не объединяя разные предложения, и не
     fires на смешанные конструкции со пробным периодом/доставкой/
     скидками в области между термином и ценой.
    """

    # Десятичная точка не разрывает окно: $9.99 — одна сумма.
    def test_decimal_point_not_sentence_boundary(self):
        self.assertTrue(product_tariff_price_match(
            "the subscription costs $9.99 per month"))
        self.assertTrue(product_tariff_price_match(
            "the subscription is £9.99"))
        self.assertTrue(product_tariff_price_match(
            "subscription costs 9.99 dollars"))

    # Цена в первом предложении; второе предложение не влияет.
    def test_price_in_first_sentence_second_unaffected(self):
        self.assertTrue(product_tariff_price_match(
            "the subscription costs $9.99. free shipping is included."))

    # Стоимость во втором предложении — окно не объединяется.
    def test_cost_in_second_sentence_not_merged(self):
        self.assertFalse(product_tariff_price_match(
            "the subscription is available. it costs $9.99."))

    # Аббревиатура с точкой не разрывает окно.
    def test_abbreviation_not_sentence_boundary(self):
        self.assertTrue(product_tariff_price_match(
            "the subscription, e.g. the pro plan, costs $9.99"))
        self.assertTrue(product_tariff_price_match(
            "the subscription, i.e. the pro plan, costs $9.99"))
        self.assertTrue(product_tariff_price_match(
            "the u.s. edition subscription costs $9.99"))

    # Запятая и сложное название в пределах одного предложения.
    def test_comma_and_long_name_within_sentence(self):
        self.assertTrue(product_tariff_price_match(
            "the subscription, which costs $9.99, is popular"))
        self.assertTrue(product_tariff_price_match(
            "the enterprise plan for the global education subscription "
            "offering costs $1999 per year"))
        self.assertTrue(product_tariff_price_match(
            "the subscription of the international edition for the global "
            "school district program costs $2999 per year"))

    # Смешанное предложение: цена подписки + упоминание доставки ПОСЛЕ
    # цены — цена тарифа подтверждена.
    def test_subscription_price_with_shipping_after_price(self):
        self.assertTrue(product_tariff_price_match(
            "the subscription costs $9.99, and free shipping is included"))

    # Доставка в области между термином и ценой — не подтверждение цены
    # тарифа.
    def test_shipping_in_gap_not_confirmed(self):
        self.assertFalse(product_tariff_price_match(
            "the subscription with free shipping costs $9.99"))

    # Доставка ДО термина тарифа — цена подписки подтверждена.
    def test_shipping_before_term_price_confirmed(self):
        self.assertTrue(product_tariff_price_match(
            "free shipping for the subscription costs $9.99"))

    # Пробный период в области между термином и ценой — не подтверждение
    # регулярной цены.
    def test_trial_in_gap_not_confirmed(self):
        self.assertFalse(product_tariff_price_match(
            "paid subscription is required, and a free trial is available"))

    # Пробная подписка — не регулярная цена.
    def test_trial_subscription_not_confirmed(self):
        self.assertFalse(product_tariff_price_match(
            "trial subscription costs $5 for the first month"))

    # Скидка в области между термином и ценой — не подтверждение цены.
    def test_discount_in_gap_not_confirmed(self):
        self.assertFalse(product_tariff_price_match(
            "subscription with a 20% discount costs $9.99"))

    # Пожертвования ПОСЛЕ приведённой цены подписки — цена подтверждена.
    def test_donations_after_price_still_confirmed(self):
        self.assertTrue(product_tariff_price_match(
            "donations fund the subscription, which costs $9.99"))

    # Подписка без суммы — не подтверждение цены.
    def test_subscription_without_amount_not_confirmed(self):
        self.assertFalse(product_tariff_price_match(
            "the subscription is free"))


class TrustedTierSignatureTests(unittest.TestCase):
    """_trusted_price_tier: обратная совместимость сигнатуры и pre_filtered."""

    def test_raw_facts_are_filtered_by_default(self):
        from scripts.price_classifier import _trusted_price_tier
        facts = [claim("f1", "The product is free to use.", price_tier="free"),
                 claim("f2", "The product is free to use.", evidence_class="experience", price_tier="paid")]
        # Недопустимый claim (experience) с price_tier не должен влиять.
        self.assertEqual(_trusted_price_tier(facts), "free")

    def test_pre_filtered_matches_default_on_admissible_claims(self):
        from scripts.price_classifier import _trusted_price_tier, _admissible_pricing_claims
        facts = [claim("f1", "The product is free to use.", price_tier="free"),
                 claim("f2", "The product is free to use.", evidence_class="experience", price_tier="paid")]
        pricing = _admissible_pricing_claims(facts)
        self.assertEqual(_trusted_price_tier(pricing, pre_filtered=True),
                         _trusted_price_tier(facts))


class TemporaryTrialClassificationTests(unittest.TestCase):
    """Временный пробный доступ (срок 7/14/30 дней) не даёт free.

    Удаляется только конструкция «бесплатность + срок [+ слово о пробном
    периоде]»; самостоятельные бесплатные тарифы и подписки сохраняются.
    """

    def _classify(self, statement):
        return classify_price([claim("f1", statement)])

    def test_temporary_trial_only_is_unknown(self):
        for statement in (
            "Start a free 7-day trial of the full product.",
            "Get a 14-day free trial.",
            "Try it free for 30 days.",
            "Free for 14 days, no card needed.",
            "Бесплатный 7-дневный пробный период.",
            "Пробный период 14 дней бесплатно.",
            "Бесплатно на 30 дней.",
        ):
            with self.subTest(statement=statement):
                self.assertEqual(self._classify(statement), "unknown")

    def test_trial_with_paid_subscription_is_paid(self):
        self.assertEqual(self._classify(
            "Premium subscription costs $9.99 per month. "
            "Start a free 7-day trial."), "paid")
        self.assertEqual(self._classify(
            "Подписка стоит 9.99 долларов в месяц. "
            "Бесплатный 14-дневный пробный период."), "paid")

    def test_free_tariff_with_trial_and_paid_subscription_is_freemium(self):
        self.assertEqual(self._classify(
            "Free plan for one child. Subscription costs $9.99 per month. "
            "Start a free 7-day trial."), "freemium")
        self.assertEqual(self._classify(
            "Бесплатный тариф для одного ребенка. "
            "Подписка стоит 9.99 долларов в месяц. "
            "Бесплатный 14-дневный пробный период."), "freemium")

    def test_standalone_free_plan_without_trial_is_free(self):
        self.assertEqual(self._classify("The basic plan is free forever."), "free")
        self.assertEqual(self._classify("Базовый тариф бесплатный навсегда."), "free")

    def test_free_base_plan_sentence_survives_adjacent_trial(self):
        # Соседнее самостоятельное предложение о бесплатном базовом плане
        # не удаляется вместе с пробным сроком.
        self.assertEqual(self._classify(
            "The basic plan is free forever and includes a 7-day free trial "
            "of Premium."), "free")
        self.assertEqual(self._classify(
            "Бесплатный базовый план без ограничений. "
            "Бесплатный 7-дневный пробный период Premium."), "free")


class RussianDeliveryPhraseTests(unittest.TestCase):
    """Русские фразы о бесплатной доставке с промежуточными словами не дают free.
    Соседние самостоятельные утверждения о бесплатном тарифе сохраняются."""

    DELIVERY = [
        "Бесплатная быстрая доставка по всей России.",
        "Бесплатная экспресс-доставка для всех заказов.",
        "Бесплатная курьерская доставка при заказе от 2000 рублей.",
        "Доставка будет бесплатной при заказе от 1500 рублей.",
        "Доставка станет бесплатной для вас в этом месяце.",
        "Доставка по России бесплатная для постоянных клиентов.",
        "Доставка от 500 руб. бесплатная.",
        "Доставим заказ бесплатно в течение недели.",
        "Доставляем бесплатно по городу.",
        "Бесплатная доставка и возврат в течение 14 дней.",
        "Доставка в пункт выдачи бесплатная.",
        "Бесплатная стандартная доставка.",
        "Бесплатная доставка заказов.",
        "Доставка осуществляется бесплатно.",
        "Доставка предоставляется бесплатно.",
        "Стандартная доставка предоставляется бесплатно.",
        "Для заказов доступна бесплатная доставка.",
    ]

    FREE_PLAN = [
        "Бесплатный базовый тариф для всех пользователей.",
        "Бесплатный план доступен без оплаты.",
        "Есть бесплатный тариф с ограниченным функционалом.",
        "Бесплатная версия доступна навсегда.",
    ]

    def test_delivery_phrases_are_not_free(self):
        for text in self.DELIVERY:
            with self.subTest(text=text):
                self.assertFalse(_classify_claim({"statement": text})["free"], text)
                self.assertEqual(classify_price([claim("d", text)]), "unknown", text)

    def test_free_plan_statements_stay_free(self):
        for text in self.FREE_PLAN:
            with self.subTest(text=text):
                self.assertEqual(classify_price([claim("p", text)]), "free", text)

    def test_free_plan_and_delivery_in_one_sentence_keeps_free(self):
        self.assertEqual(classify_price([claim("s1", "Бесплатный тариф и бесплатная доставка.")]), "free")

    def test_delivery_next_to_free_plan_keeps_free_plan(self):
        combo = "Бесплатная быстрая доставка по всей России. Бесплатный базовый тариф для всех пользователей."
        self.assertEqual(classify_price([claim("c", combo)]), "free")
        combo2 = "Бесплатный базовый тариф для всех пользователей. Бесплатная курьерская доставка при заказе от 1000 рублей."
        self.assertEqual(classify_price([claim("c2", combo2)]), "free")


class NamedDeliveryCasesTests(unittest.TestCase):
    """Семь поимённых кейсов доставки из ТЗ (каждый — отдельный тест)."""

    def _not_free(self, text):
        self.assertFalse(_classify_claim({"statement": text})["free"], text)
        self.assertNotEqual(classify_price([claim("n", text)]), "free", text)

    def test_case1_standard_delivery_free_is_not_free(self):
        self._not_free("Бесплатная стандартная доставка.")

    def test_case2_free_delivery_of_orders_is_not_free(self):
        self._not_free("Бесплатная доставка заказов.")

    def test_case3_delivery_is_carried_out_free_is_not_free(self):
        self._not_free("Доставка осуществляется бесплатно.")

    def test_case4_delivery_is_provided_free_is_not_free(self):
        self._not_free("Доставка предоставляется бесплатно.")

    def test_case5_standard_delivery_is_provided_free_is_not_free(self):
        self._not_free("Стандартная доставка предоставляется бесплатно.")

    def test_case6_free_delivery_available_for_orders_is_not_free(self):
        self._not_free("Для заказов доступна бесплатная доставка.")

    def test_case7_free_plan_and_free_delivery_only_delivery_excluded(self):
        text = "Бесплатный тариф и бесплатная доставка."
        signals = _classify_claim({"statement": text})
        # Сигнал бесплатного тарифа сохраняется, доставка выделяется отдельно.
        self.assertTrue(signals["free"])
        self.assertTrue(signals["shipping"])
        self.assertEqual(classify_price([claim("c7", text)]), "free")
        # Без тарифной части одна доставка не даёт free: исключается именно доставка.
        self.assertNotEqual(classify_price([claim("c7d", "Бесплатная доставка и возврат.")]), "free")



def _wonder_fact(cid, statement, excerpt):
    """Реальные pricing-claims wonder-workshop-dash-robot из снимка server-status fd30ee40
    (latest/kids-products/raw/approved/wonder-workshop-dash-robot/20270101-023017-977618).
    Текст цитаты дословный; вердикт semantic-assessments.json — entailed."""
    return {"id": cid, "category": "pricing", "evidenceClass": "fact", "semanticAssessment": "entailed",
            "statement": statement, "excerpt": excerpt, "quote": excerpt, "url": "https://example.com/pricing"}


WONDER_FREE_TIER = _wonder_fact(
    "clm-beeb6cd38646",
    "Базовый тарифный план Make Wonder Free Tier предоставляется бесплатно для использования до 35 учениками, 1 учителем и в 1 классе.",
    "Make Wonder Free Tier Free - Up to 35 Students 1 Teacher 1 Classroom")
WONDER_PAID_PERIODS = [
    _wonder_fact("clm-123cd4350b0d",
                 "План Make Wonder STEM Homeschool стоит 125 долларов в год и рассчитан на срок до 5 учеников и 1 учителя или родителя.",
                 "Make Wonder STEM Homeschool $ 125 Year Up to 5 Students 1 Teacher/Parent 1 Classroom of 5 Students"),
    _wonder_fact("clm-a900fbf82e97",
                 "План Make Wonder STEM Classroom стоит 199 долларов в год и рассчитан на 1 учителя и до 35 учеников в одном классе.",
                 "Make Wonder STEM Classroom $ 199 Year Up to 35 Students 1 Teacher 1 Classroom of 35 Students"),
    _wonder_fact("clm-c7d3bc4ef9b0",
                 "Тарифный план Make Wonder STEM Center стоит 1,495 долларов в год и поддерживает до 300 учеников и до 3 учителей во всех классах.",
                 "Make Wonder STEM Center $ 1,495 Year Up to 300 Students Up to 3 Teachers All Classrooms"),
]


class PaidPeriodTierTests(unittest.TestCase):
    """Платные периоды вида «$ 125 Year» при бесплатном тарифе дают freemium (регрессия wonder-workshop-dash-robot)."""

    def test_wonder_real_quotes_with_free_tier_are_freemium(self):
        self.assertEqual(classify_price([WONDER_FREE_TIER] + WONDER_PAID_PERIODS), "freemium")

    def test_wonder_free_tier_alone_stays_free(self):
        self.assertEqual(classify_price([WONDER_FREE_TIER]), "free")

    def test_wonder_paid_periods_without_free_are_not_free_or_paid(self):
        self.assertEqual(classify_price(WONDER_PAID_PERIODS), "unknown")

    def test_wonder_paid_period_claims_carry_paid_plans_signal(self):
        for f in WONDER_PAID_PERIODS:
            with self.subTest(claim=f["id"]):
                s = _classify_claim(f)
                self.assertTrue(s["paid_plans"])
                self.assertFalse(s["mandatory_payment"])

    def test_period_with_per_or_slash_is_not_matched_by_new_rule(self):
        # «per month» и «/year» сохраняют прежнюю классификацию (paid_weak), без paid_plans.
        for statement in ("Pro plan is $5 per month.", "Pro plan costs $5/year."):
            with self.subTest(statement=statement):
                s = _classify_claim({"statement": statement, "excerpt": statement, "evidenceClass": "fact"})
                self.assertFalse(s["paid_plans"])
                self.assertTrue(s["paid_weak"])


# Реальные pricing-факты из снимка 697a0a73 (exports/auto-approved-dataset.json), встроены как фикстуры.
KIWICO_KIWI_CRATE_PRICING = [
    {
        "id": 'clm-84ca193a0f18',
        "category": "pricing",
        "statement": 'Для подписчиков из США предоставляется бесплатная доставка.',
        "excerpt": 'FREE shipping for U.S. subscribers',
        "evidenceClass": "fact",
        "semanticAssessment": 'entailed',
    },
    {
        "id": 'clm-f632202c9e85',
        "category": "pricing",
        "statement": 'Бесплатная доставка по США доступна для всех заказов по подписке и для заказов в магазине на сумму более 75 долларов.',
        "excerpt": 'Free U.S. shipping is available on all subscription orders and on store orders over $ 75 .',
        "evidenceClass": "fact",
        "semanticAssessment": 'entailed',
    },
    {
        "id": 'clm-6f031aec2713',
        "category": "pricing",
        "statement": 'Активные участники пользуются бесплатной стандартной доставкой по США для всех заказов KiwiCo.',
        "excerpt": 'Active members enjoy free standard U.S. shipping on all KiwiCo orders.',
        "evidenceClass": "fact",
        "semanticAssessment": 'entailed',
    },
    {
        "id": 'clm-74c580401a35',
        "category": "pricing",
        "statement": 'Для Гавайев, Аляски, адресов APO/FPO/DPO AE и Пуэрто-Рико доставка бесплатная при соблюдении праздничного графика.',
        "excerpt": 'Hawaii, Alaska Dec 16, 8:59pm PST / 11:59pm EST FREE',
        "evidenceClass": "fact",
        "semanticAssessment": 'entailed',
    },
    {
        "id": 'clm-d57b0124026a',
        "category": "pricing",
        "statement": 'Участники клуба Kiwi Crate получают скидку 10% на каждый заказ.',
        "excerpt": '10% off every order',
        "evidenceClass": "fact",
        "semanticAssessment": 'entailed',
    },
    {
        "id": 'clm-83b25bde9785',
        "category": "pricing",
        "statement": 'Участники клуба Kiwi Crate получают бесплатную доставку для любых заказов в США.',
        "excerpt": 'Free shipping on any U.S. order',
        "evidenceClass": "fact",
        "semanticAssessment": 'entailed',
    },
]

TODOIST_PRICING = [
    {
        "id": 'clm-e1e88775559c',
        "category": "pricing",
        "statement": 'Тариф Beginner в Todoist является бесплатным и обойдется пользователям в 0 долларов США.',
        "excerpt": 'Beginner US $0 US $0 Get started Manage subscription',
        "evidenceClass": "fact",
        "semanticAssessment": 'entailed',
    },
    {
        "id": 'clm-d208ec335fcc',
        "category": "pricing",
        "statement": 'Тариф Pro стоит 5 долларов США в месяц при условии ежегодного выставления счетов (60 долларов в год) или 7 долларов США при ежемесячной оплате.',
        "excerpt": 'Pro US $5 per month $60 billed yearly US $7 per month billed monthly',
        "evidenceClass": "fact",
        "semanticAssessment": 'entailed',
    },
    {
        "id": 'clm-a9f4c5e97121',
        "category": "pricing",
        "statement": 'Тариф Business стоит 8 долларов США плюс местный налог за пользователя в месяц при ежегодном выставлении счетов (96 долларов в год) или 10 долларов США плюс местный налог за пользователя при ежемесячной оплате.',
        "excerpt": 'Business US $8 plus local tax per user/month, $96 billed yearly US $10 plus local tax per user/month, billed monthly',
        "evidenceClass": "fact",
        "semanticAssessment": 'entailed',
    },
]

class RealSnapshotRegressionTests(unittest.TestCase):
    """Регрессия на реальные pricing-факты (встроены, без чтения ветки server-status).

    kiwico-kiwi-crate: единственный free-сигнал был в хвосте графика доставки («… EST FREE»),
    итог должен быть unknown, а не free.
    todoist: бесплатный Beginner + именованные платные тарифы Pro/Business с ценой и периодом → freemium.
    """

    def test_kiwico_kiwi_crate_delivery_schedule_is_not_free(self):
        self.assertEqual(classify_price(KIWICO_KIWI_CRATE_PRICING), "unknown")

    def test_todoist_free_plus_named_paid_tiers_is_freemium(self):
        self.assertEqual(classify_price(TODOIST_PRICING), "freemium")

    def test_synthetic_free_delivery_and_free_tariff_stays_free(self):
        facts = [claim("s1", "Бесплатная доставка и бесплатный тариф Beginner.")]
        self.assertEqual(classify_price(facts), "free")
        self.assertTrue(_classify_claim({"statement": "Доставка и бесплатный тариф Beginner."})["free"])

    def test_inverted_delivery_phrase_and_schedule_tail_are_not_free(self):
        self.assertFalse(_classify_claim({"statement": "Доставка в США бесплатная."})["free"])
        tail = "Hawaii, Alaska Dec 16, 8:59pm PST / 11:59pm EST FREE"
        self.assertFalse(_classify_claim({"statement": tail, "excerpt": tail, "evidenceClass": "fact"})["free"])

    def test_named_paid_tier_alone_does_not_make_freemium(self):
        facts = [claim("p1", "Pro US $5 per month billed yearly.")]
        self.assertNotEqual(classify_price(facts), "freemium")

    def test_named_tier_needs_nonzero_price_and_billing_period(self):
        # Ноль в цене и отсутствие периода оплаты не дают именованного платного тарифа.
        zero = [claim("z1", "The plan is free."), claim("z2", "Pro US $0 billed yearly.")]
        self.assertEqual(classify_price(zero), "free")
        no_period = [claim("n1", "The plan is free."), claim("n2", "Pro costs $5 for the team.")]
        self.assertEqual(classify_price(no_period), "free")

    def test_general_per_month_rule_is_unchanged(self):
        facts = [claim("g1", "A free plan is available."), claim("g2", "Pro plan is $5 per month.")]
        self.assertEqual(classify_price(facts), "free")


if __name__ == "__main__":
    unittest.main()
