"""Контракт semantic verdict, Python-сторона (общие случаи: tests/fixtures/semantic-verdict-contract.json)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import research.editorial_writer as ew
from research.semantic_verdict_contract import CANONICAL_VERDICTS, normalize_verdict
from scripts.price_classifier import _claim_is_admissible

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "semantic-verdict-contract.json").read_text(encoding="utf-8"))
RUN = "20261229-114504-793934"
QUOTE = "The starter plan costs $29 per month."
STATEMENT = "Тариф стоит 29 долларов в месяц."


class NormalizeContract(unittest.TestCase):
    def test_fixture_cases_normalize_as_declared(self):
        for case in FIXTURE["cases"]:
            with self.subTest(case=case["name"]):
                got = normalize_verdict(case["raw"])
                if case["expected"] in CANONICAL_VERDICTS:
                    self.assertEqual(got, case["expected"])
                else:
                    self.assertIsNone(got)

    def test_canonical_set_is_exactly_three_values(self):
        self.assertEqual(CANONICAL_VERDICTS, frozenset({"entailed", "inconclusive", "contradicted"}))


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name)
        self.run_dir = self.data / "research" / "card-a" / "gemini-runs" / RUN
        self.run_dir.mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"MC_DATA": str(self.data)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self._tmp.cleanup()

    def write(self, payload):
        (self.run_dir / "semantic-assessments.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def load(self, payload=None, status="verified", claims_total=1):
        claims = [{"id": "c1", "category": "pricing", "statement": STATEMENT}]
        bundle = {"schema_version": 1, "claims": claims, "sources": [], "evidence": []}
        if payload is not None:
            self.write(payload)
        return ew.load_semantic_assessments(self.run_dir, RUN, bundle,
                                            {"semantic_status": status, "claims_total": claims_total})


class WriterReadContract(Base):
    def test_fixture_cases_through_writer(self):
        for case in FIXTURE["cases"]:
            with self.subTest(case=case["name"]):
                entry = {} if case["raw"] is None else {"verdict": case["raw"]}
                payload = {"run_id": RUN, "assessments": {"c1": entry}}
                if case["expected"] == "absent" or case["expected"] == "invalid":
                    with self.assertRaises(ew.SemanticContractError) as ctx:
                        self.load(payload)
                    self.assertEqual(ctx.exception.code, "ASSESSMENTS_SCHEMA")
                else:
                    self.assertIn("c1", self.load(payload))

    def test_foreign_run_id_is_mixed_runs(self):
        with self.assertRaises(ew.SemanticContractError) as ctx:
            self.load({"run_id": "other-run", "assessments": {"c1": {"verdict": "entailed"}}})
        self.assertEqual(ctx.exception.code, "MIXED_RUNS")

    def test_old_report_without_run_id_is_read(self):
        self.assertIn("c1", self.load({"assessments": {"c1": {"verdict": "inconclusive", "reason": "x"}}}))

    def test_broken_json_is_unreadable(self):
        (self.run_dir / "semantic-assessments.json").write_text("{broken", encoding="utf-8")
        with self.assertRaises(ew.SemanticContractError) as ctx:
            self.load()
        self.assertEqual(ctx.exception.code, "ASSESSMENTS_UNREADABLE")

    def test_not_required_zero_claims_without_file_is_empty(self):
        bundle = {"schema_version": 1, "claims": [], "sources": [], "evidence": []}
        self.assertEqual(ew.load_semantic_assessments(self.run_dir, RUN, bundle,
                                                      {"semantic_status": "not_required", "claims_total": 0}), {})

    def test_not_required_zero_claims_with_file_is_rejected(self):
        bundle = {"schema_version": 1, "claims": [], "sources": [], "evidence": []}
        self.write({"run_id": RUN, "assessments": {}})
        with self.assertRaises(ew.SemanticContractError) as ctx:
            ew.load_semantic_assessments(self.run_dir, RUN, bundle,
                                         {"semantic_status": "not_required", "claims_total": 0})
        self.assertEqual(ctx.exception.code, "UNEXPECTED_ASSESSMENTS")


class ClassifierAdmissibilityContract(unittest.TestCase):
    """Только сохранённый вердикт: значения без вердикта (absent, пусто) не проверяем,
    чтобы не запускать локальный fallback-верификатор."""

    def test_fixture_cases_admit_only_entailed(self):
        for case in FIXTURE["cases"]:
            if case["raw"] is None or case["raw"] == "":
                continue
            with self.subTest(case=case["name"]):
                fact = {"evidenceClass": "fact", "statement": STATEMENT, "excerpt": QUOTE,
                        "semanticAssessment": case["raw"]}
                self.assertIs(_claim_is_admissible(fact), case["expected"] == "entailed")


if __name__ == "__main__":
    unittest.main()
