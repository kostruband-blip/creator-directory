"""Сквозной контракт статуса partial (без сети, без Gemini, на production-функциях).

Парная JS-сторона: tests/semantic-partial.test.mjs. Оба файла используют один и тот же набор
«Infinite Painter»: 25 уникальных claims = 14 entailed + 1 inconclusive + 10 assessment_failed.
"""
import json
import tempfile
import unittest
from pathlib import Path

from research import editorial_writer as ew
from research import semantic_summary as ss
from research import semantic_verifier as sv
from scripts import batch_waves as bw

RUN = "20261229-120000-000001"
STARTED = "2026-12-29T09:00:00Z"
EVALUATED = "2026-12-29T10:00:00Z"


def ip_claims():
    """25 уникальных claim с разным текстом."""
    return [{"id": f"ip-{i:02d}", "category": "capability", "statement": f"Утверждение {i}"} for i in range(1, 26)]


def ip_file():
    """Состояние файла как после верификатора: 14 entailed, 1 inconclusive, 10 assessment_failed."""
    claims = ip_claims()
    assessments = {}
    diagnostics = {}
    for i, c in enumerate(claims):
        cid = c["id"]
        if i < 14:
            assessments[cid] = {"verdict": "entailed", "reason": "ок"}
        elif i == 14:
            assessments[cid] = {"verdict": "inconclusive", "reason": "нет"}
        else:
            diagnostics[cid] = {"status": "assessment_failed", "reason": "model_unparsed"}
    counts = {"entailed": 14, "inconclusive": 1}
    return {
        "run_id": RUN,
        "model": "test",
        "counts": counts,
        "assessments": assessments,
        "diagnostics": diagnostics,
        "claim_count": 25,
        "unassessed_count": 10,
        "assessment_failed_count": 10,
    }


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write_assess(self, data):
        (self.run_dir / "semantic-assessments.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def bundle(self, claims=None):
        return {"schema_version": 1, "claims": claims if claims is not None else ip_claims(),
                "sources": [], "evidence": []}


class StatusTests(Base):
    def test_all_entailed_is_verified(self):
        status = ss.semantic_status_for(claim_count=25, structurally_eligible_count=25,
                                        verifier_failed=False, entailed_count=25, unassessed_count=0)
        self.assertEqual(status, "verified")

    def test_infinite_painter_is_partial(self):
        status = ss.semantic_status_for(claim_count=25, structurally_eligible_count=25,
                                        verifier_failed=False, entailed_count=14, unassessed_count=10)
        self.assertEqual(status, "partial")

    def test_all_unassessed_is_not_verified(self):
        status = ss.semantic_status_for(claim_count=25, structurally_eligible_count=25,
                                        verifier_failed=False, entailed_count=0, unassessed_count=25)
        self.assertNotIn(status, ("verified", "verified_zero_entailed", "partial"))
        self.assertEqual(status, "verifier_technical_failure")

    def test_counts_out_of_range_are_rejected(self):
        with self.assertRaises(ValueError):
            ss.semantic_status_for(claim_count=25, structurally_eligible_count=25,
                                   verifier_failed=False, entailed_count=20, unassessed_count=10)

    def test_summary_of_infinite_painter(self):
        summary = ss.summarize_assessments([c["id"] for c in ip_claims()], ip_file())
        self.assertEqual(summary["claim_count"], 25)
        self.assertEqual(summary["entailed_count"], 14)
        self.assertEqual(summary["unassessed_count"], 10)
        self.assertEqual(summary["assessment_failed_count"], 10)
        self.assertFalse(summary["inconsistent"])


class RepeatAndDuplicateTests(Base):
    def test_repeat_replaces_assessment_failed_without_double_count(self):
        data = ip_file()
        # повторная успешная оценка ip-16: вердикт записан, диагностика снята (как в verify_run_dir)
        data["assessments"]["ip-16"] = {"verdict": "entailed", "reason": "повтор"}
        del data["diagnostics"]["ip-16"]
        # устаревшие счётчики файла после повтора помечаются как несогласованные
        self.assertTrue(ss.summarize_assessments([c["id"] for c in ip_claims()], data)["inconsistent"])
        # верификатор пересчитывает счётчики при записи
        data["counts"] = {"entailed": 15, "inconclusive": 1}
        data["unassessed_count"] = 9
        data["assessment_failed_count"] = 9
        summary = ss.summarize_assessments([c["id"] for c in ip_claims()], data)
        self.assertEqual(summary["claim_count"], 25)
        self.assertEqual(summary["entailed_count"], 15)
        self.assertEqual(summary["unassessed_count"], 9)
        self.assertEqual(summary["assessment_failed_count"], 9)
        self.assertFalse(summary["inconsistent"])

    def test_duplicate_claim_entries_count_once(self):
        claims = ip_claims() + [dict(ip_claims()[15])]
        unique, repeats, conflicts = sv._unique_claims(claims)
        self.assertEqual(len(unique), 25)
        self.assertEqual(repeats, 1)
        self.assertEqual(conflicts, set())
        summary = ss.summarize_assessments([c["id"] for c in claims], ip_file())
        self.assertEqual(summary["claim_count"], 25)

    def test_same_text_different_ids_are_not_merged(self):
        claims = [
            {"id": "same-a", "category": "capability", "statement": "Один и тот же текст"},
            {"id": "same-b", "category": "capability", "statement": "Один и тот же текст"},
        ]
        unique, repeats, _ = sv._unique_claims(claims)
        self.assertEqual([c["id"] for c in unique], ["same-a", "same-b"])
        self.assertEqual(repeats, 0)

    def test_save_writes_counts_and_drops_failed_record_on_success(self):
        data = ip_file()
        out = self.run_dir / "semantic-assessments.json"
        sv._save(out, "test", data["counts"], data["assessments"], data["diagnostics"],
                 claim_ids=[c["id"] for c in ip_claims()])
        saved = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(saved["claim_count"], 25)
        self.assertEqual(saved["unassessed_count"], 10)
        self.assertEqual(saved["assessment_failed_count"], 10)
        self.assertEqual(saved["counts"], {"entailed": 14, "inconclusive": 1})


class ConsumerTests(Base):
    def test_batch_stage_semantic_partial_is_ok_with_counts(self):
        self.write_assess(ip_file())
        stage = bw._stage_semantic(self.run_dir, [c["id"] for c in ip_claims()])
        self.assertEqual(stage["status"], "ok")
        self.assertTrue(stage["partial"])
        self.assertEqual(stage["unassessed_count"], 10)

    def test_batch_stage_all_failed_is_failed_not_ok(self):
        data = {"run_id": RUN, "counts": {}, "assessments": {},
                "diagnostics": {c["id"]: {"status": "assessment_failed", "reason": "x"} for c in ip_claims()},
                "claim_count": 25, "unassessed_count": 25, "assessment_failed_count": 25}
        self.write_assess(data)
        stage = bw._stage_semantic(self.run_dir, [c["id"] for c in ip_claims()])
        self.assertEqual(stage, {"status": "failed", "code": "assessment_failed"})

    def test_batch_stage_inconsistent_counts_unknown(self):
        data = ip_file()
        data["assessment_failed_count"] = 3
        self.write_assess(data)
        stage = bw._stage_semantic(self.run_dir, [c["id"] for c in ip_claims()])
        self.assertEqual(stage["status"], "unknown")

    def test_classify_partial_report_is_not_blocked_by_semantic(self):
        report = {"runId": RUN, "evaluatedAt": EVALUATED, "semantic_status": "partial",
                  "semanticVerifierFailed": False, "editorial_status": "ok", "status": "AUTO_APPROVED",
                  "seoDecision": "APPROVE", "qualityGateDecision": "APPROVE", "indexabilityPassed": True}
        state, _ = bw.classify_report(report, RUN, STARTED, decide=lambda _: {"autoApproved": True})
        self.assertEqual(state, "auto_approved")

    def test_classify_unknown_semantic_status_is_not_success(self):
        report = {"runId": RUN, "evaluatedAt": EVALUATED, "semantic_status": "mostly_fine",
                  "semanticVerifierFailed": False, "editorial_status": "ok", "status": "AUTO_APPROVED",
                  "seoDecision": "APPROVE", "qualityGateDecision": "APPROVE", "indexabilityPassed": True}
        state, reason = bw.classify_report(report, RUN, STARTED, decide=lambda _: {"autoApproved": True})
        self.assertEqual(state, "unresolved")
        self.assertEqual(reason, "semantic_status_unknown")

    def test_editorial_partial_reads_and_maps_to_completed(self):
        self.write_assess(ip_file())
        payload = {"semantic_status": "partial", "claims_total": 25}
        data = ew.load_semantic_assessments(self.run_dir, RUN, self.bundle(), payload)
        self.assertEqual(ew.SEMANTIC_STATUS_TO_WRITER["partial"], "completed")
        self.assertEqual(sum(1 for a in data.values() if a.get("verdict") == "entailed"), 14)

    def test_editorial_unknown_status_refused(self):
        self.write_assess(ip_file())
        with self.assertRaises(ew.SemanticContractError) as cm:
            ew.load_semantic_assessments(self.run_dir, RUN, self.bundle(), {"semantic_status": "mostly_fine", "claims_total": 25})
        self.assertEqual(cm.exception.code, "STATUS_UNKNOWN")

    def test_editorial_counts_mismatch_refused(self):
        data = ip_file()
        data["unassessed_count"] = 0
        self.write_assess(data)
        with self.assertRaises(ew.SemanticContractError) as cm:
            ew.load_semantic_assessments(self.run_dir, RUN, self.bundle(), {"semantic_status": "partial", "claims_total": 25})
        self.assertEqual(cm.exception.code, "COUNTS_MISMATCH")

    def test_legacy_file_without_counts_still_reads(self):
        legacy = {"run_id": RUN, "model": "old", "counts": {"entailed": 14, "inconclusive": 1},
                  "assessments": ip_file()["assessments"], "diagnostics": ip_file()["diagnostics"]}
        self.write_assess(legacy)
        summary = ss.summarize_assessments([c["id"] for c in ip_claims()], legacy)
        self.assertFalse(summary["inconsistent"])
        self.assertEqual(summary["entailed_count"], 14)
        stage = bw._stage_semantic(self.run_dir, [c["id"] for c in ip_claims()])
        self.assertEqual(stage["status"], "ok")
        self.assertTrue(stage["partial"])

    def test_legacy_file_without_failure_records_is_incomplete_not_partial(self):
        legacy = {"run_id": RUN, "model": "old", "counts": {"entailed": 14, "inconclusive": 1},
                  "assessments": ip_file()["assessments"]}
        self.write_assess(legacy)
        stage = bw._stage_semantic(self.run_dir, [c["id"] for c in ip_claims()])
        self.assertEqual(stage, {"status": "unknown", "reason": "verdicts_incomplete"})


if __name__ == "__main__":
    unittest.main()
