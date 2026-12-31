"""ТЗ4, раздел 1: сводка фактических состояний восьми этапов по кандидату (scripts/batch_waves.py).

Работают реальные функции candidate_stage_summary / candidate_stage_summaries. Внешних сетевых
вызовов нет. Доверенный набор claims (trusted_claim_ids) заменён заглушкой: он читает
проверенные тела материалов с SHA-256, которые в этих тестах не строятся.
"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import batch_waves as bw

RUN = "20261229-100000-abc"
CLAIMS = [{"id": "c1", "category": "price", "statement": "Цена 5 долларов", "status": "supported"},
          {"id": "c2", "category": "age", "statement": "Для детей от 6 лет", "status": "supported"}]


def _w(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _digest(root):
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class StageSummaryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.research = Path(self._tmp.name) / "research"
        self.trusted = mock.patch("research.source_materials.trusted_claim_ids",
                                  side_effect=lambda bundle, run_dir, loaded=None: ({"c1", "c2"}, []))
        self.trusted.start()

    def tearDown(self):
        self.trusted.stop()
        self._tmp.cleanup()

    def run_dir(self, slug="card-a", run_id=RUN):
        return self.research / slug / "gemini-runs" / run_id

    def make(self, *, slug="card-a", run_id=RUN, bundle=True, sem=None, report=None, editorial=None,
             discovery=True, collection=True, human=None):
        d = self.run_dir(slug, run_id)
        if discovery:
            _w(d / "discovery-manifest.json", {"schema_version": 1})
        if collection:
            _w(d / "collection-report.json", {"schema_version": 1})
        if bundle is True:
            _w(d / "evidence-store-bundle.json", {"claims": CLAIMS, "sources": [], "evidence": []})
        elif isinstance(bundle, str):
            _w(d / "evidence-store-bundle.json", bundle)
        if sem is None:
            sem = {"assessments": {"c1": {"verdict": "entailed"}, "c2": {"verdict": "inconclusive"}}}
        if sem is not False:
            _w(d / "semantic-assessments.json", sem)
        if report is not None:
            _w(d / "draft-report.json", report)
        if editorial is not None:
            _w(d / "editorial.json", editorial)
        if human is not None:
            _w(d / "human-reviews.json", human)
        return d

    def summary(self, slug="card-a", run_id=RUN):
        return bw.candidate_stage_summary(self.run_dir(slug, run_id), slug, run_id)

    def failed_report(self, code="EDITORIAL_JSON_DECODE_ERROR", run_id=RUN, **extra):
        rep = {"slug": "card-a", "runId": run_id, "status": "QUARANTINED", "editorial_status": "generation_failed",
               "editorial_error_code": code, "publishable": False}
        rep.update(extra)
        return rep

    # --- обязательный случай ТЗ4
    def test_json_decode_error_with_usable_data_is_retryable_from_editorial(self):
        self.make(report=self.failed_report())
        s = self.summary()
        self.assertEqual(s["stages"]["editorial"], {"status": "failed", "code": "EDITORIAL_JSON_DECODE_ERROR"})
        self.assertTrue(s["retryable"])
        self.assertEqual(s["retry_from_stage"], "editorial")
        self.assertEqual(s["retry_blockers"], [])

    def test_corrupt_bundle_is_not_retryable(self):
        self.make(bundle="{not json", report=self.failed_report())
        s = self.summary()
        self.assertFalse(s["retryable"])
        self.assertIsNone(s["retry_from_stage"])
        self.assertIn("claims_missing_or_corrupt", s["retry_blockers"])
        self.assertEqual(s["stages"]["research"]["status"], "unknown")

    def test_missing_bundle_is_not_retryable(self):
        self.make(bundle=False, report=self.failed_report())
        s = self.summary()
        self.assertFalse(s["retryable"])
        self.assertEqual(s["stages"]["research"]["status"], "not_run")
        self.assertIn("claims_missing_or_corrupt", s["retry_blockers"])

    def test_final_rejection_is_not_retryable(self):
        self.make(report=self.failed_report(seoDecision="REJECT"))
        s = self.summary()
        self.assertFalse(s["retryable"])
        self.assertIn("final_rejection", s["retry_blockers"])

    def test_no_confirmed_claims_is_not_retryable(self):
        self.make(sem={"assessments": {"c1": {"verdict": "contradicted"}, "c2": {"verdict": "inconclusive"}}},
                  report=self.failed_report())
        s = self.summary()
        self.assertFalse(s["retryable"])
        self.assertIn("no_confirmed_claims", s["retry_blockers"])

    def test_other_error_code_is_not_retryable(self):
        self.make(report=self.failed_report(code="EDITORIAL_WRITER_FAILED"))
        s = self.summary()
        self.assertEqual(s["stages"]["editorial"]["code"], "EDITORIAL_WRITER_FAILED")
        self.assertFalse(s["retryable"])

    def test_contradiction_between_semantic_and_editorial_blocks_retry(self):
        self.make(sem="{broken", report=self.failed_report())
        s = self.summary()
        self.assertFalse(s["retryable"])
        self.assertIn("semantic_verification_contradiction", s["retry_blockers"])

    # --- статусы этапов: not_run и unknown различаются, без fallback на чужие артефакты
    def test_not_run_and_unknown_are_distinct(self):
        self.make(discovery=False, collection=True, sem=False, report=None)
        s = self.summary()
        self.assertEqual(s["stages"]["discovery"]["status"], "not_run")
        self.assertEqual(s["stages"]["semantic_verification"]["status"], "not_run")
        self.assertEqual(s["stages"]["collection"]["status"], "ok")

    def test_unreadable_artifact_is_unknown_not_not_run(self):
        self.make(collection=False, report=None)
        _w(self.run_dir() / "collection-report.json", "{broken")
        s = self.summary()
        self.assertEqual(s["stages"]["collection"]["status"], "unknown")

    def test_draft_report_of_other_run_is_not_used(self):
        self.make(report={"slug": "card-a", "runId": "OTHER-RUN", "seoDecision": "APPROVE",
                          "qualityGateDecision": "APPROVE"})
        s = self.summary()
        self.assertEqual(s["stages"]["seo_review"]["status"], "unknown")
        self.assertEqual(s["stages"]["quality_gate"]["status"], "unknown")
        self.assertEqual(s["stages"]["seo_review"].get("reason"), "draft_report_foreign_run")

    def test_seo_and_qg_values_come_from_current_report(self):
        self.make(report={"slug": "card-a", "runId": RUN, "seoDecision": "APPROVE",
                          "qualityGateDecision": "APPROVE", "editorial_status": "ok"},
                  editorial={"run_id": RUN, "lead": "x"})
        s = self.summary()
        self.assertEqual(s["stages"]["seo_review"], {"status": "ok", "value": "APPROVE"})
        self.assertEqual(s["stages"]["quality_gate"], {"status": "ok", "value": "APPROVE"})
        self.assertEqual(s["stages"]["editorial"]["status"], "ok")
        self.assertEqual(s["stages"]["human_review"]["status"], "pending")
        self.assertFalse(s["retryable"])

    def test_editorial_with_foreign_run_id_is_unknown(self):
        self.make(report=None, editorial={"run_id": "OTHER-RUN", "lead": "x"})
        s = self.summary()
        self.assertEqual(s["stages"]["editorial"]["status"], "unknown")

    def test_editorial_absent_is_not_run(self):
        self.make(report=None)
        self.assertEqual(self.summary()["stages"]["editorial"]["status"], "not_run")

    def test_stage_order_and_names_are_fixed(self):
        self.make(report=None)
        s = self.summary()
        self.assertEqual(list(s["stages"]), list(bw.STAGE_ORDER))
        self.assertEqual(len(s["stages"]), 8)

    def test_human_review_decision_is_read_from_current_run(self):
        self.make(report={"slug": "card-a", "runId": RUN, "seoDecision": "APPROVE", "qualityGateDecision": "APPROVE"},
                  human=[{"stage": "human_review", "decision": "APPROVE"}])
        self.assertEqual(self.summary()["stages"]["human_review"], {"status": "ok", "value": "APPROVE"})

    # --- список кандидатов: без дублей, только чтение
    def test_candidates_are_not_duplicated(self):
        self.make(report=self.failed_report())
        out = bw.candidate_stage_summaries(self.research, ["card-a", "card-a"], RUN)
        self.assertEqual([x["slug"] for x in out], ["card-a"])

    def test_summary_does_not_modify_artifacts(self):
        self.make(report=self.failed_report())
        before = _digest(self.research)
        bw.candidate_stage_summaries(self.research, ["card-a"], RUN)
        self.assertEqual(before, _digest(self.research))


if __name__ == "__main__":
    unittest.main()
