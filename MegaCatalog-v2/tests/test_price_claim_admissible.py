"""_claim_is_admissible: сохранённый вердикт конвейера приоритетнее локального верификатора."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import price_classifier as pc  # noqa: E402


def _fact(**extra):
    base = {
        "category": "pricing",
        "evidenceClass": "fact",
        "statement": "Subscription costs 9.99 USD per month.",
        "excerpt": "Subscription costs 9.99 USD per month.",
        "quote": "Subscription costs 9.99 USD per month.",
    }
    base.update(extra)
    return base


class ClaimAdmissibleSavedVerdictTests(unittest.TestCase):
    def test_saved_entailed_is_admissible_without_local_verifier(self):
        fact = _fact(semanticAssessment="entailed")
        with mock.patch.object(pc, "semantic_verifier") as local:
            self.assertTrue(pc._claim_is_admissible(fact))
            local.assert_not_called()

    def test_saved_semantic_verdict_key_is_accepted(self):
        self.assertTrue(pc._claim_is_admissible(_fact(semantic_verdict="entailed")))

    def test_saved_contradicted_or_insufficient_is_rejected(self):
        for verdict in ("contradicted", "insufficient", "inconclusive"):
            with self.subTest(verdict=verdict):
                fact = _fact(semanticAssessment=verdict)
                with mock.patch.object(pc, "semantic_verifier", return_value="entailed") as local:
                    self.assertFalse(pc._claim_is_admissible(fact))
                    local.assert_not_called()

    def test_not_provided_falls_back_to_local_verifier(self):
        fact = _fact(semanticAssessment="not_provided")
        with mock.patch.object(pc, "semantic_verifier", return_value="entailed") as local:
            self.assertTrue(pc._claim_is_admissible(fact))
            local.assert_called_once()

    def test_fallback_without_saved_field_uses_local_verifier(self):
        with mock.patch.object(pc, "semantic_verifier", return_value="insufficient") as local:
            self.assertFalse(pc._claim_is_admissible(_fact()))
            local.assert_called_once()
        with mock.patch.object(pc, "semantic_verifier", return_value="entailed"):
            self.assertTrue(pc._claim_is_admissible(_fact()))

    def test_requires_fact_class_and_non_empty_quote(self):
        self.assertFalse(pc._claim_is_admissible(_fact(semanticAssessment="entailed", evidenceClass="inference")))
        self.assertFalse(pc._claim_is_admissible(_fact(semanticAssessment="entailed", excerpt="", quote="   ")))


if __name__ == "__main__":
    unittest.main()
