"""ТЗ4 / P1-C: сводка восьми этапов по паре (candidate_id, run_id) — scripts/batch_waves.py.

Работают реальные summarize_run / summarize_pairs. Файлы — в форматах проекта (report.json,
discovery-manifest.json, evidence-store-bundle.json, semantic-assessments.json, draft-report.json).
Сеть не вызывается. Проверяется, что сводка не вызывает кэширующую функцию trusted_claim_ids.
"""
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from scripts import batch_waves as bw

RUN = "20261229-100000-abc"
CID = "cand-001"
CLAIMS = [{"id": "c1", "category": "price", "statement": "Цена 5 долларов", "status": "supported", "evidenceIds": ["e1"]},
          {"id": "c2", "category": "age", "statement": "Для детей от 6 лет", "status": "supported", "evidenceIds": ["e1"]}]


def _w(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _digest(root):
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            out[str(p)] = (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
    return out


class RunFixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.run_dir = self.root / "card-a" / "gemini-runs" / RUN
        self.run_dir.mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def full_run(self, *, report_cid=CID, report_run=RUN, editorial=None, draft=None, sem=None,
                 bundle=None, collection=True, discovery=True, human=None):
        d = self.run_dir
        if discovery:
            _w(d / "discovery-files.json", [])
            _w(d / "discovery-manifest.json", {"schema_version": 1, "run_id": RUN, "files": ["discovery-files.json"]})
        if collection:
            _w(d / "report.json", {"candidate_id": report_cid, "run_id": report_run, "fetch_summary": {},
                                   "claims_accepted_after_exact_quote_check": 2})
        _w(d / "source-materials.json", [])
        _w(d / "evidence-store-bundle.json", bundle if bundle is not None else
           {"schema_version": 1, "claims": CLAIMS, "sources": [], "evidence": [{"id": "e1"}]})
        _w(d / "semantic-assessments.json", sem if sem is not None else
           {"assessments": {"c1": {"verdict": "entailed"}, "c2": {"verdict": "inconclusive"}}})
        if draft is not None:
            _w(d / "draft-report.json", draft)
        if editorial is not None:
            _w(d / "editorial.json", editorial)
        if human is not None:
            _w(d / "human-reviews.json", human)

    def failed_draft(self, code="EDITORIAL_JSON_DECODE_ERROR", **extra):
        rep = {"slug": "card-a", "runId": RUN, "status": "QUARANTINED", "editorial_status": "generation_failed",
               "editorial_error_code": code, "publishable": False}
        rep.update(extra)
        return rep

    def summary(self, cid=CID):
        return bw.summarize_run(self.run_dir, run_id=RUN, expected_candidate_id=cid)


class RetryRuleTest(RunFixture):
    def test_json_decode_error_with_usable_data_is_retryable_from_editorial(self):
        self.full_run(draft=self.failed_draft())
        s = self.summary()
        self.assertEqual(s["stages"]["editorial"], {"status": "failed", "code": "EDITORIAL_JSON_DECODE_ERROR"})
        self.assertEqual(s["retry_blockers"], [])
        self.assertTrue(s["retryable"])
        self.assertEqual(s["retry_from_stage"], "editorial")
        self.assertEqual(s["stages"]["seo_review"]["status"], "not_run")
        self.assertEqual(s["stages"]["quality_gate"]["status"], "not_run")

    def test_other_editorial_codes_are_not_retryable(self):
        for code in ("EDITORIAL_WRITER_FAILED", "EDITORIAL_VALIDATION_FAILED", "EDITORIAL_RUN_ID_MISMATCH"):
            with self.subTest(code=code):
                self.full_run(draft=self.failed_draft(code=code))
                s = self.summary()
                self.assertFalse(s["retryable"])
                self.assertIsNone(s["retry_from_stage"])

    def test_json_error_in_other_stage_does_not_enable_retry(self):
        self.full_run(draft=self.failed_draft(), sem="{broken")
        s = self.summary()
        self.assertFalse(s["retryable"])
        self.assertIn("upstream_semantic_verification_unknown", s["retry_blockers"])

    def test_corrupt_or_missing_claims_block_retry(self):
        self.full_run(draft=self.failed_draft(), bundle="{not json")
        self.assertFalse(self.summary()["retryable"])
        self.assertIn("claims_missing_or_corrupt", self.summary()["retry_blockers"])
        self.full_run(draft=self.failed_draft(), bundle={"schema_version": 1, "claims": "x", "sources": [], "evidence": []})
        self.assertIn("claims_missing_or_corrupt", self.summary()["retry_blockers"])

    def test_final_rejection_blocks_retry(self):
        self.full_run(draft=self.failed_draft(seoDecision="REJECT"))
        s = self.summary()
        self.assertFalse(s["retryable"])
        self.assertIn("final_rejection", s["retry_blockers"])

    def test_no_confirmed_claims_blocks_retry(self):
        self.full_run(draft=self.failed_draft(),
                      sem={"assessments": {"c1": {"verdict": "contradicted"}, "c2": {"verdict": "inconclusive"}}})
        s = self.summary()
        self.assertFalse(s["retryable"])
        self.assertIn("no_confirmed_claims", s["retry_blockers"])

    def test_no_usable_collection_blocks_retry(self):
        self.full_run(draft=self.failed_draft(), collection=False)
        _w(self.run_dir / "report.json", {"run_id": RUN, "status": "no_usable_sources"})
        s = self.summary()
        self.assertEqual(s["stages"]["collection"], {"status": "failed", "code": "no_usable_sources"})
        self.assertFalse(s["retryable"])


class IdentityTest(RunFixture):
    def test_candidate_id_mismatch_marks_everything_unknown(self):
        self.full_run(draft=self.failed_draft(), report_cid="other")
        s = self.summary()
        self.assertEqual(s["identity"]["status"], "mismatch")
        self.assertTrue(all(v["status"] == "unknown" for v in s["stages"].values()))
        self.assertFalse(s["retryable"])

    def test_run_id_mismatch_in_report_is_identity_mismatch(self):
        self.full_run(draft=self.failed_draft(), report_run="OTHER-RUN")
        self.assertEqual(self.summary()["identity"]["reason"], "run_id_mismatch")

    def test_report_without_candidate_id_is_unverified_and_not_retryable(self):
        self.full_run(draft=self.failed_draft(), report_cid=None)
        s = self.summary()
        self.assertEqual(s["identity"]["status"], "unverified")
        self.assertFalse(s["retryable"])
        self.assertIn("identity_unverified", s["retry_blockers"])

    def test_same_slug_two_runs_are_separate_records(self):
        self.full_run(draft=self.failed_draft())
        other = self.root / "card-a" / "gemini-runs" / "20261229-110000-xyz"
        other.mkdir(parents=True)
        _w(other / "report.json", {"candidate_id": CID, "run_id": "20261229-110000-xyz"})
        recs = bw.summarize_pairs([(self.run_dir, RUN, CID), (other, "20261229-110000-xyz", CID)])
        self.assertEqual(len(recs), 2)
        self.assertEqual({r["run_id"] for r in recs}, {RUN, "20261229-110000-xyz"})

    def test_duplicate_pair_is_not_merged(self):
        self.full_run(draft=self.failed_draft())
        recs = bw.summarize_pairs([(self.run_dir, RUN, CID), (self.run_dir, RUN, CID)])
        self.assertEqual(len(recs), 2)
        self.assertTrue(all(r["retry_blockers"] == ["duplicate_pair"] for r in recs))
        self.assertFalse(any(r["retryable"] for r in recs))

    def test_foreign_draft_report_is_not_used(self):
        self.full_run(draft={"runId": "OTHER", "seoDecision": "APPROVE", "qualityGateDecision": "APPROVE"})
        s = self.summary()
        self.assertEqual(s["stages"]["seo_review"]["reason"], "draft_report_foreign_run")
        self.assertEqual(s["stages"]["seo_review"]["status"], "unknown")


class StageSourcesTest(RunFixture):
    def test_empty_run_dir_is_not_run_everywhere_but_editorial_is_not_run(self):
        s = self.summary()
        self.assertEqual(s["stages"]["discovery"]["status"], "not_run")
        self.assertEqual(s["stages"]["editorial"]["status"], "not_run")

    def test_partial_run_is_unknown_not_not_run(self):
        self.full_run(draft=None, discovery=False)
        self.assertEqual(self.summary()["stages"]["discovery"]["status"], "unknown")

    def test_manifest_with_missing_listed_file_is_unknown(self):
        self.full_run(draft=None)
        (self.run_dir / "discovery-files.json").unlink()
        self.assertEqual(self.summary()["stages"]["discovery"], {"status": "unknown", "reason": "manifest_files_missing"})

    def test_collection_success_needs_fields_not_just_file(self):
        self.full_run(draft=None)
        _w(self.run_dir / "report.json", {"candidate_id": CID, "run_id": RUN})
        self.assertEqual(self.summary()["stages"]["collection"]["status"], "unknown")

    def test_assessment_failed_is_failed_and_missing_verdict_is_unknown(self):
        # assessment_failed при пригодном вердикте другого claim: partial, стадия ok (не блокирует капабилити)
        self.full_run(draft=None, sem={"assessments": {"c1": {"verdict": "assessment_failed"}, "c2": {"verdict": "entailed"}}})
        self.assertEqual(self.summary()["stages"]["semantic_verification"]["status"], "ok")
        self.assertTrue(self.summary()["stages"]["semantic_verification"].get("partial"))
        # только assessment_failed: ни одного пригодного вердикта — failed
        self.full_run(draft=None, sem={"assessments": {"c1": {"verdict": "assessment_failed"}, "c2": {"verdict": "assessment_failed"}}})
        self.assertEqual(self.summary()["stages"]["semantic_verification"]["status"], "failed")
        self.full_run(draft=None, sem={"assessments": {"c1": {"verdict": "entailed"}}})
        self.assertEqual(self.summary()["stages"]["semantic_verification"]["reason"], "verdicts_incomplete")

    def test_invalid_verdict_is_unknown(self):
        self.full_run(draft=None, sem={"assessments": {"c1": {"verdict": "maybe"}, "c2": {"verdict": "entailed"}}})
        self.assertEqual(self.summary()["stages"]["semantic_verification"]["reason"], "verdict_unknown_or_invalid")

    def test_editorial_ok_needs_matching_run_id(self):
        self.full_run(draft={"runId": RUN, "seoDecision": "APPROVE", "qualityGateDecision": "APPROVE"},
                      editorial={"run_id": "OTHER", "lead": "x"})
        self.assertEqual(self.summary()["stages"]["editorial"]["status"], "unknown")
        self.full_run(draft={"runId": RUN, "seoDecision": "APPROVE", "qualityGateDecision": "APPROVE"},
                      editorial={"run_id": RUN, "lead": "x"})
        s = self.summary()
        self.assertEqual(s["stages"]["editorial"]["status"], "ok")
        self.assertEqual(s["stages"]["seo_review"], {"status": "ok", "value": "APPROVE"})
        self.assertEqual(s["stages"]["human_review"]["status"], "pending")

    def test_human_review_states(self):
        self.full_run(draft={"runId": RUN, "seoDecision": "APPROVE", "qualityGateDecision": "APPROVE"},
                      human=[{"stage": "human_review", "decision": "APPROVE"}])
        self.assertEqual(self.summary()["stages"]["human_review"], {"status": "ok", "value": "APPROVE"})
        self.full_run(draft={"runId": RUN, "seoDecision": "APPROVE", "qualityGateDecision": "APPROVE"},
                      human=[{"stage": "human_review", "decision": "APPROVE"}, {"stage": "human_review", "decision": "REJECT"}])
        self.assertEqual(self.summary()["stages"]["human_review"]["reason"], "human_review_conflict")

    def test_stage_order_is_fixed(self):
        self.full_run(draft=None)
        self.assertEqual(list(self.summary()["stages"]), list(bw.STAGE_ORDER))


class ReadOnlyAndDeterminismTest(RunFixture):
    def test_repeated_summary_is_identical_and_changes_nothing(self):
        self.full_run(draft=self.failed_draft())
        before = _digest(self.root)
        time.sleep(0.01)
        first = bw.summarize_pairs([(self.run_dir, RUN, CID)])
        second = bw.summarize_pairs([(self.run_dir, RUN, CID)])
        self.assertEqual(first, second)
        self.assertEqual(before, _digest(self.root))

    def test_summary_never_calls_caching_trust_function(self):
        self.full_run(draft=self.failed_draft())
        with mock.patch("research.source_materials.trusted_claim_ids", side_effect=AssertionError("must not run")) as tc:
            self.summary()
        tc.assert_not_called()


if __name__ == "__main__":
    unittest.main()
