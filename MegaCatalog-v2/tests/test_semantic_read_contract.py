"""Строгое чтение semantic-assessments.json в основном пути editorial_writer (без сети и API)."""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import research.editorial_writer as ew

RUN = "20261229-114504-793934"
SLUG = "card-a"
CLAIMS = [{"id": "c1", "category": "pricing", "statement": "Цена 5"}, {"id": "c2", "category": "limit", "statement": "Лимит"}]
ASSESS_OK = {"run_id": RUN, "assessments": {"c1": {"verdict": "entailed", "reason": "ок"}, "c2": {"verdict": "inconclusive", "reason": "нет"}}}


def bundle(claims=CLAIMS):
    return {"schema_version": 1, "claims": claims, "sources": [{"id": "s1", "url": "https://example.com/a"}],
            "evidence": []}


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name)
        self.run_dir = self.data / "research" / SLUG / "gemini-runs" / RUN
        self.run_dir.mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"MC_DATA": str(self.data)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self._tmp.cleanup()

    def write_assess(self, obj=None, raw=None):
        p = self.run_dir / "semantic-assessments.json"
        p.write_text(raw if raw is not None else json.dumps(obj if obj is not None else ASSESS_OK), encoding="utf-8")
        return p

    def contract(self, status, claims_total=2):
        return {"semantic_status": status, "claims_total": claims_total}

    def load(self, payload, b=None):
        return ew.load_semantic_assessments(self.run_dir, RUN, b if b is not None else bundle(), payload)

    def code(self, payload, b=None):
        with self.assertRaises(ew.SemanticContractError) as cm:
            self.load(payload, b)
        return cm.exception


class MatrixTest(Base):
    def test_not_required_zero_claims_without_file_is_empty_set(self):
        self.assertEqual(self.load(self.contract("not_required", 0), bundle([])), {})
        self.assertFalse((self.run_dir / "semantic-assessments.json").exists())

    def test_not_required_zero_claims_with_valid_file_is_integrity_error(self):
        self.write_assess()
        self.assertEqual(self.code(self.contract("not_required", 0), bundle([])).code, "UNEXPECTED_ASSESSMENTS")

    def test_not_required_zero_claims_with_corrupt_file_is_integrity_error(self):
        self.write_assess(raw="{broken")
        self.assertEqual(self.code(self.contract("not_required", 0), bundle([])).code, "UNEXPECTED_ASSESSMENTS")

    def test_not_required_with_claims_is_integrity_error(self):
        self.assertEqual(self.code(self.contract("not_required", 2)).code, "NOT_REQUIRED_WITH_CLAIMS")

    def test_completed_with_valid_file_is_standard(self):
        self.write_assess()
        self.assertEqual(self.load(self.contract("verified", 2))["c1"]["verdict"], "entailed")

    def test_verified_zero_entailed_maps_to_completed(self):
        self.write_assess({"run_id": RUN, "assessments": {"c1": {"verdict": "inconclusive"}}})
        self.assertIn("c1", self.load(self.contract("verified_zero_entailed", 2)))

    def test_completed_with_missing_file_is_integrity_error(self):
        self.assertEqual(self.code(self.contract("verified", 2)).code, "ASSESSMENTS_MISSING")

    def test_completed_with_partial_file_is_integrity_error(self):
        self.write_assess(raw='{"run_id": "x", "assessments": {"c1": {"verdict": "ent')
        self.assertEqual(self.code(self.contract("verified", 2)).code, "ASSESSMENTS_UNREADABLE")

    def test_completed_zero_claims_is_impossible(self):
        self.write_assess()
        self.assertEqual(self.code(self.contract("verified", 0), bundle([])).code, "COMPLETED_WITHOUT_CLAIMS")

    def test_verifier_technical_failure_stops_even_with_valid_file(self):
        self.write_assess()
        self.assertEqual(self.code(self.contract("verifier_technical_failure", 2)).code, "SEMANTIC_FAILED")
        # Повторное чтение не превращает failed в completed.
        self.assertEqual(self.code(self.contract("verifier_technical_failure", 2)).code, "SEMANTIC_FAILED")

    def test_all_rejected_pre_verifier_stops(self):
        self.assertEqual(self.code(self.contract("all_rejected_pre_verifier", 2)).code, "SEMANTIC_FAILED")

    def test_unknown_status_is_integrity_error(self):
        self.write_assess()
        self.assertEqual(self.code(self.contract("weird", 2)).code, "STATUS_UNKNOWN")

    def test_invalid_claims_total_types_are_integrity_errors(self):
        self.write_assess()
        for bad in ("0", None, True, False, -1, 1.0):
            with self.subTest(claims_total=bad):
                self.assertEqual(self.code({"semantic_status": "verified", "claims_total": bad}).code,
                                 "CLAIMS_TOTAL_INVALID")

    def test_claims_total_mismatch_with_bundle(self):
        self.write_assess()
        self.assertEqual(self.code(self.contract("verified", 3)).code, "CLAIMS_TOTAL_MISMATCH")

    def test_legacy_run_without_contract_reads_old_schema(self):
        self.write_assess()
        self.assertEqual(self.load(None)["c1"]["verdict"], "entailed")
        self.assertEqual(self.load({"supported_claim_ids": ["c1"]})["c1"]["verdict"], "entailed")

    def test_legacy_run_missing_file_is_integrity_error(self):
        self.assertEqual(self.code(None).code, "ASSESSMENTS_MISSING")

    def test_claims_total_without_status_is_incomplete_contract(self):
        self.write_assess()
        self.assertEqual(self.code({"claims_total": 2}).code, "CONTRACT_INCOMPLETE")

    def test_foreign_run_id_is_rejected(self):
        self.write_assess({"run_id": "other-run", "assessments": {}})
        self.assertEqual(self.code(self.contract("verified", 2)).code, "MIXED_RUNS")

    def test_schema_violations(self):
        cases = {
            "list_top": [1, 2],
            "no_assessments": {"run_id": RUN},
            "bad_verdict": {"run_id": RUN, "assessments": {"c1": {"verdict": "maybe"}}},
            "non_dict_item": {"run_id": RUN, "assessments": {"c1": "entailed"}},
        }
        for name, obj in cases.items():
            with self.subTest(case=name):
                self.write_assess(obj)
                self.assertEqual(self.code(self.contract("verified", 2)).code, "ASSESSMENTS_SCHEMA")

    def test_error_message_has_identity_status_reason_and_path(self):
        exc = self.code(self.contract("verified", 2))
        msg = str(exc)
        self.assertIn(RUN, msg)
        self.assertIn("'verified'", msg)
        self.assertIn("reason=", msg)
        self.assertIn("semantic-assessments.json", msg)

    def test_repeated_read_is_deterministic_and_does_not_write(self):
        p = self.write_assess()
        before = (p.read_bytes(), p.stat().st_mtime_ns)
        first = self.load(self.contract("verified", 2))
        second = self.load(self.contract("verified", 2))
        self.assertEqual(first, second)
        self.assertEqual((p.read_bytes(), p.stat().st_mtime_ns), before)


class MainPathTest(Base):
    def setUp(self):
        super().setUp()
        (self.run_dir / "draft-report.json").write_text(
            json.dumps({"itemName": "Тест", "evaluatedAt": "2026-12-29T10:00:00Z", "runId": RUN}), encoding="utf-8")
        (self.run_dir / "evidence-store-bundle.json").write_text(json.dumps(bundle()), encoding="utf-8")

    def run_main(self, payload_obj, *, trusted=("c1", "c2")):
        stdin = "" if payload_obj is None else json.dumps(payload_obj)
        with mock.patch("sys.stdin", io.StringIO(stdin)), \
             mock.patch("research.source_materials.trusted_claim_ids", return_value=(set(trusted), [])), \
             mock.patch.object(ew, "write_editorial", return_value={}) as wr, \
             mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            rc = ew.main([SLUG, RUN])
        return rc, wr, err.getvalue()

    def test_not_required_without_file_passes_with_empty_claims(self):
        (self.run_dir / "evidence-store-bundle.json").write_text(json.dumps(bundle([])), encoding="utf-8")
        rc, wr, _ = self.run_main({"supported_claim_ids": [], "semantic_status": "not_required", "claims_total": 0})
        self.assertEqual(rc, 0)
        self.assertEqual(wr.call_count, 1)
        self.assertEqual(wr.call_args.args[1], [])
        self.assertFalse((self.run_dir / "semantic-assessments.json").exists())

    def test_failed_status_stops_without_writer(self):
        self.write_assess()
        rc, wr, err = self.run_main({"supported_claim_ids": ["c1"], "semantic_status": "verifier_technical_failure", "claims_total": 2})
        self.assertEqual(rc, ew.SEMANTIC_INTEGRITY_FAILED_EXIT)
        self.assertEqual(wr.call_count, 0)
        self.assertIn("SEMANTIC_FAILED", err)

    def test_invalid_contract_stops_without_writer(self):
        self.write_assess()
        rc, wr, err = self.run_main({"supported_claim_ids": ["c1"], "semantic_status": "verified", "claims_total": "2"})
        self.assertEqual(rc, ew.SEMANTIC_INTEGRITY_FAILED_EXIT)
        self.assertEqual(wr.call_count, 0)
        self.assertIn("CLAIMS_TOTAL_INVALID", err)

    def test_completed_uses_only_entailed_trusted_and_allowlisted(self):
        self.write_assess()
        rc, wr, _ = self.run_main({"supported_claim_ids": ["c1", "c2"], "semantic_status": "verified", "claims_total": 2})
        self.assertEqual(rc, 0)
        self.assertEqual([c["id"] for c in wr.call_args.args[1]], ["c1"])

    def test_untrusted_entailed_claim_is_not_passed(self):
        self.write_assess()
        rc, wr, _ = self.run_main({"supported_claim_ids": ["c1"], "semantic_status": "verified", "claims_total": 2}, trusted=())
        self.assertEqual(rc, 0)
        self.assertEqual(wr.call_args.args[1], [])

    def test_legacy_run_without_stdin_uses_old_schema(self):
        self.write_assess()
        rc, wr, _ = self.run_main(None)
        self.assertEqual(rc, 0)
        self.assertEqual([c["id"] for c in wr.call_args.args[1]], ["c1"])

    def test_repeat_run_with_same_artifacts_is_stable(self):
        self.write_assess()
        payload = {"supported_claim_ids": ["c1", "c2"], "semantic_status": "verified", "claims_total": 2}
        r1 = self.run_main(payload)
        r2 = self.run_main(payload)
        self.assertEqual(r1[0], 0)
        self.assertEqual(r2[0], 0)
        self.assertEqual(r1[1].call_args.args[1], r2[1].call_args.args[1])


if __name__ == "__main__":
    unittest.main()
