"""AUD-07/08: доказательная независимость альтернатив и семантическая
проверка use-case шагов (без лексического совпадения как доказательства)."""
import unittest

from research.use_case_agent import (
    _independence_confirmed,
    _semantic_supports_step,
    _split_step_components,
    classify_alternative,
    validate_use_case,
)


class SplitStepComponentsTests(unittest.TestCase):
    def test_extracts_action_and_object(self):
        action, obj, _ = _split_step_components(
            "Родитель создает подписи к видео")
        self.assertTrue(action)
        self.assertTrue(obj)

    def test_empty_step(self):
        self.assertEqual(_split_step_components(""), ("", "", ""))
        self.assertEqual(_split_step_components(None), ("", "", ""))

    def test_single_token_step_has_no_object(self):
        action, obj, _ = _split_step_components("Запустить")
        self.assertTrue(action)
        self.assertEqual(obj, "")


class SemanticSupportTests(unittest.TestCase):
    def test_no_verifier_not_supported(self):
        ok, reason = _semantic_supports_step(
            "Создает подписи к видео", "Создает подписи к видео.",
            "https://x", claim_id="c1", verifier=None)
        self.assertFalse(ok)
        self.assertEqual(reason, "verifier_not_available")

    def test_missing_action_or_object_not_supported(self):
        # Непустой шаг, но компоненты неполны — не supported.
        ok, reason = _semantic_supports_step(
            "Запустить", "Запустить.", "https://x", claim_id="c1",
            verifier=lambda s, q, u, claim_id=None: "entailed")
        self.assertFalse(ok)
        self.assertEqual(reason, "action_or_object_not_identified")

    def test_entailed_confirms_only_with_verifier(self):
        verifier = lambda s, q, u, claim_id=None: "entailed"
        ok, reason = _semantic_supports_step(
            "Создает подписи к видео", "Создает подписи к видео.",
            "https://x", claim_id="c1", verifier=verifier)
        self.assertTrue(ok)
        self.assertEqual(reason, "semantic_supported")

    def test_inconclusive_not_supported(self):
        verifier = lambda s, q, u, claim_id=None: "inconclusive"
        ok, reason = _semantic_supports_step(
            "Создает подписи к видео", "Создает подписи к видео.",
            "https://x", claim_id="c1", verifier=verifier)
        self.assertFalse(ok)
        self.assertIn("verifier_", reason)

    def test_contradicted_not_supported(self):
        verifier = lambda s, q, u, claim_id=None: "contradicted"
        ok, _ = _semantic_supports_step(
            "Создает подписи к видео", "Создает подписи к видео.",
            "https://x", claim_id="c1", verifier=verifier)
        self.assertFalse(ok)

    def test_no_response_not_supported(self):
        verifier = lambda s, q, u, claim_id=None: None
        ok, reason = _semantic_supports_step(
            "Создает подписи к видео", "Создает подписи к видео.",
            "https://x", claim_id="c1", verifier=verifier)
        self.assertFalse(ok)
        self.assertEqual(reason, "verifier_no_response")

    def test_missing_source_binding_not_supported(self):
        ok, reason = _semantic_supports_step(
            "Создает подписи к видео", "Создает подписи к видео.",
            "", claim_id="c1", verifier=lambda s, q, u, claim_id=None: "entailed")
        self.assertFalse(ok)
        self.assertEqual(reason, "quote_source_not_bound")


class IndependenceConfirmedTests(unittest.TestCase):
    def test_confirmed_when_bound_to_candidate(self):
        ok, kind = _independence_confirmed(
            "KiwiCo", "KiwiCo is an alternative to ABCmouse.",
            "KiwiCo", "https://x", "KiwiCo is an alternative to ABCmouse.")
        self.assertTrue(ok)
        self.assertEqual(kind, "independence_statement_bound_to_candidate")

    def test_candidate_not_in_quote(self):
        ok, kind = _independence_confirmed(
            "KiwiCo", "SomeOther is a competitor to ABCmouse.",
            "KiwiCo", "https://x", "text")
        self.assertFalse(ok)
        self.assertEqual(kind, "candidate_not_in_quote")

    def test_negated_not_confirmed(self):
        ok, kind = _independence_confirmed(
            "KiwiCo", "KiwiCo is not an alternative to ABCmouse.",
            "KiwiCo", "https://x", "text")
        self.assertFalse(ok)
        self.assertEqual(kind, "negated_in_quote")

    def test_foreign_attribution_not_confirmed(self):
        ok, kind = _independence_confirmed(
            "KiwiCo", "KiwiCo is a competitor, they say.",
            "KiwiCo", "https://x", "text")
        self.assertFalse(ok)
        self.assertEqual(kind, "foreign_attribution_only")

    def test_no_marker_not_confirmed(self):
        ok, kind = _independence_confirmed(
            "KiwiCo", "KiwiCo is a great product.",
            "KiwiCo", "https://x", "text")
        self.assertFalse(ok)
        self.assertEqual(kind, "no_independence_statement_in_quote")


class ClassifyAlternativeTests(unittest.TestCase):
    def setUp(self):
        self.source_map = {
            "https://x": "KiwiCo is an alternative to ABCmouse for kids.",
        }

    def test_accepted_preserves_evidence(self):
        alt = {"name": "KiwiCo", "exact_quote":
               "KiwiCo is an alternative to ABCmouse",
               "source_url": "https://x"}
        res = classify_alternative(alt, "ABCmouse", "ABCmouse",
                                   self.source_map)
        self.assertEqual(res["decision"], "accepted")
        self.assertEqual(res["source_url"], "https://x")
        self.assertIn("quote", res)
        self.assertIn("evidence_kind", res)
        self.assertIn("accept_reason", res)

    def test_independence_unverified(self):
        source_map = {"https://x": "KiwiCo is a great learning product."}
        alt = {"name": "KiwiCo", "exact_quote":
               "KiwiCo is a great learning product",
               "source_url": "https://x"}
        res = classify_alternative(alt, "ABCmouse", "ABCmouse",
                                   source_map)
        self.assertEqual(res["decision"], "rejected")
        self.assertEqual(res["reason"], "independence_unverified")

    def test_ownership_unverified_not_auto_accepted(self):
        # Кандидат того же бренда без подтверждённой принадлежности.
        alt = {"name": "ABCmouse Math", "exact_quote":
               "ABCmouse Math is great.", "source_url": "https://x"}
        res = classify_alternative(alt, "ABCmouse", "ABCmouse",
                                   self.source_map)
        self.assertEqual(res["decision"], "rejected")
        self.assertEqual(res["reason"], "ownership_unverified")

    def test_brand_mention_without_ownership_not_confirmed(self):
        # Упоминание brand/company без ЯВНОго ownership-отношения к
        # конкретному кандидату НЕ подтверждает принадлежность (AUD-07).
        from research.use_case_agent import _brand_ownership_confirmed
        text = "ABCmouse Math has a great brand and company."
        self.assertFalse(
            _brand_ownership_confirmed("ABCmouse Math", "ABCmouse", [text]))
        # Явное ownership-отношение подтверждает.
        text2 = "ABCmouse Math is a product of ABCmouse."
        self.assertTrue(
            _brand_ownership_confirmed("ABCmouse Math", "ABCmouse", [text2]))

    def test_quote_not_in_source(self):
        alt = {"name": "KiwiCo", "exact_quote":
               "KiwiCo is an alternative to ABCmouse.",
               "source_url": "https://missing"}
        res = classify_alternative(alt, "ABCmouse", "ABCmouse",
                                   self.source_map)
        self.assertEqual(res["decision"], "rejected")
        self.assertEqual(res["reason"], "not_comparable")


class ValidateUseCaseSemanticTests(unittest.TestCase):
    def _uc(self, workflow):
        return {"problem": "p", "workflow": workflow,
                "evidence": [{"source_url": "https://x",
                              "exact_quote": "Создает подписи к видео.",
                              "supports": "Создает подписи к видео",
                              "claim_id": "c1"}]}

    def _index(self):
        return {"https://x/": {"url": "https://x",
                              "text": "Создает подписи к видео.",
                              "conflict": False, "conflicts": []}}

    def test_no_action_no_supported_uses_nonempty_step(self):
        # Непустой шаг с неполными компонентами — не supported.
        uc = self._uc(["Запустить"])
        status, miss = validate_use_case(
            uc, ["создает подписи к видео"],
            canonical_index=self._index(),
            verifier=lambda s, q, u, claim_id=None: "entailed")
        self.assertNotEqual(status, "supported")

    def test_lexical_overlap_alone_not_supported(self):
        # Слова совпадают лексически, но verifier — inconclusive.
        uc = self._uc(["Создает подписи к видео"])
        status, _ = validate_use_case(
            uc, ["создает подписи к видео"],
            canonical_index=self._index(),
            verifier=lambda s, q, u, claim_id=None: "inconclusive")
        self.assertNotEqual(status, "supported")

    def test_verifier_entailed_supported(self):
        uc = self._uc(["Создает подписи к видео"])
        status, _ = validate_use_case(
            uc, ["создает подписи к видео"],
            canonical_index=self._index(),
            verifier=lambda s, q, u, claim_id=None: "entailed")
        self.assertEqual(status, "supported")

    def test_invalid_source_url_insufficient(self):
        uc = {"problem": "p", "workflow": ["Создает подписи к видео"],
              "evidence": [{"source_url": "not a url",
                            "exact_quote": "Создает подписи к видео.",
                            "supports": "x"}]}
        index = self._index()
        status, _ = validate_use_case(uc, [], canonical_index=index,
                                     verifier=lambda s, q, u, claim_id=None: "entailed")
        self.assertEqual(status, "insufficient")


if __name__ == "__main__":
    unittest.main()
