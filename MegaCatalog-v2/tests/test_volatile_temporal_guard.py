"""Защита признака volatile (research/gemini_pipeline.py) без сети и без модели."""
import unittest

from research import gemini_pipeline as gp


class VolatileFlagTests(unittest.TestCase):
    def vol(self, claim, category, statement, quote=""):
        return gp._claim_volatile(claim, category, statement, quote)

    # --- временные сроки -> True, даже если модель отдала false ---

    def test_holiday_and_deadline_phrases_en_set_volatile(self):
        cases = [
            ("Holiday shipping cutoff applies to US orders.", "Holiday shipping"),
            ("Christmas delivery is guaranteed for orders placed early.", "Christmas delivery"),
            ("Offer is valid through the end of the season.", "valid through"),
            ("Pricing is valid until the promotion ends.", "valid until"),
            ("This is a limited-time bundle for families.", "limited-time"),
            ("The discount expires at midnight.", "expires"),
            ("Shipping deadline: 12/16", "12/16"),
            ("Last day to order for the holidays is listed on the page.", "last day to order"),
        ]
        for statement, quote in cases:
            with self.subTest(statement=statement):
                self.assertTrue(self.vol({"volatile": False}, "limit", statement, quote))

    def test_holiday_and_deadline_phrases_ru_set_volatile(self):
        cases = [
            "Праздничная доставка действует для заказов до 16 декабря.",
            "Срок заказа для доставки к празднику указан на странице.",
            "Предложение действует до конца месяца.",
        ]
        for statement in cases:
            with self.subTest(statement=statement):
                self.assertTrue(self.vol({"volatile": False}, "pricing", statement, ""))

    def test_calendar_dates_in_delivery_context_set_volatile(self):
        self.assertTrue(self.vol({"volatile": False}, "limit",
                                 "Orders placed by Dec 14 arrive before Christmas.", ""))
        self.assertTrue(self.vol({"volatile": False}, "limit",
                                 "Delivery is guaranteed for orders placed by December 24.", ""))
        self.assertTrue(self.vol({"volatile": False}, "limit",
                                 "Plan ships on this date.", "Order by 12/16 for delivery"))

    def test_temporal_marker_in_quote_is_detected(self):
        self.assertTrue(self.vol({"volatile": False}, "limit",
                                 "Shipping is free this season.", "Free shipping valid through Dec 16"))

    # --- постоянные формулировки -> False при volatile=false ---

    def test_permanent_age_range_stays_false(self):
        self.assertFalse(self.vol({"volatile": False}, "audience", "Ages 9–12", "Ages 9–12"))
        self.assertFalse(self.vol({"volatile": False}, "capability", "Ages 9–12", ""))

    def test_permanent_shipping_without_date_stays_false(self):
        self.assertFalse(self.vol({"volatile": False}, "pricing",
                                  "Free U.S. shipping is available on all subscription orders",
                                  "Free U.S. shipping is available on all subscription orders"))

    def test_numeric_description_without_temporal_context_stays_false(self):
        self.assertFalse(self.vol({"volatile": False}, "capability", "12/16 components included", ""))

    # --- булев флаг модели и категорийный default ---

    def test_model_true_is_kept_for_permanent_text(self):
        self.assertTrue(self.vol({"volatile": True}, "audience", "Ages 9–12", ""))

    def test_string_false_falls_back_to_category_default(self):
        self.assertTrue(self.vol({"volatile": "false"}, "pricing", "Pricing is listed per plan.", ""))
        self.assertFalse(self.vol({"volatile": "false"}, "audience", "Ages 9–12", ""))

    def test_missing_key_uses_category_default(self):
        self.assertTrue(self.vol({}, "limit", "Delivery regions are listed.", ""))
        self.assertFalse(self.vol({}, "capability", "Offers coding lessons.", ""))

    # --- безопасность входных значений ---

    def test_none_and_empty_inputs_are_safe(self):
        self.assertFalse(gp._is_temporally_sensitive(None, None))
        self.assertFalse(gp._is_temporally_sensitive("", ""))
        self.assertFalse(gp._is_temporally_sensitive(None, ""))
        self.assertFalse(self.vol({"volatile": False}, "capability", None, None))
        # Булев False от модели уважается даже для pricing (default применяется только к небулевым).
        self.assertFalse(self.vol({"volatile": False}, "pricing", None, None))
        self.assertTrue(self.vol({"volatile": "false"}, "pricing", None, None))


if __name__ == "__main__":
    unittest.main()
