"""ТЗ4 / P1-C: точечный повтор Editorial — research/editorial_writer.py.

Работают реальные retry_decision, retry_preflight и main(argv) (точка входа). Вызовы Gemini заменены
заглушкой generate_content; сеть не используется. Доверие материалов (trusted_claim_ids) заменяется
заглушкой, потому что его полная проверка SHA-256 требует проверенных тел материалов.
Discovery, collection, research и semantic verifier не вызываются.
"""
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from research import editorial_writer as ew

RUN = "20261229-100000-abc"
CID = "cand-001"
CLAIMS = [{"id": "c1", "category": "price", "statement": "Цена 5 долларов в месяц", "status": "supported", "evidenceIds": ["e1"]},
          {"id": "c2", "category": "age", "statement": "Для детей от 6 лет", "status": "supported", "evidenceIds": ["e1"]}]
GOOD_TEXT = json.dumps({"lead": "Сервис для детей. Простой.", "pros": ["Просто"], "tradeoffs": ["Есть лимит"],
                        "verdict": "Подойдёт семье.", "faq": [{"q": "Сколько стоит?", "a": "5 долларов."}]}, ensure_ascii=False)


import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parent))
from _t4_integrity_fixture import BODY as _FIXTURE_BODY, build as _fixture_build  # noqa: E402


def _w(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).exists() else None


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name)
        self.run_dir = self.data / "research" / "card-a" / "gemini-runs" / RUN
        self.run_dir.mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"MC_DATA": str(self.data)})
        self.env.start()
        self.stdin = mock.patch("sys.stdin", io.StringIO(""))
        self.stdin.start()
        self.trust = mock.patch("research.source_materials.trusted_claim_ids",
                                side_effect=lambda bundle, run_dir, loaded=None: ({"c1", "c2"}, []))
        self.trust.start()
        self.gen = mock.patch.object(ew, "generate_content", side_effect=AssertionError("network must not be called"))
        self.gen_mock = self.gen.start()
        self.sem = {"assessments": {"c1": {"verdict": "entailed"}, "c2": {"verdict": "entailed"}}}
        self.setup_artifacts()

    def tearDown(self):
        for m in (self.gen, self.trust, self.stdin, self.env):
            m.stop()
        self._tmp.cleanup()

    def setup_artifacts(self, *, report=True, report_cid=CID, sem=True, bundle=True, draft=None, editorial=None):
        """Полностью пересоздаёт артефакты запуска: сначала удаляет прежние, затем пишет указанные.

        Значение False — файл отсутствует. dict/str — записывается как есть (str — сырой текст)."""
        d = self.run_dir
        for name in ("report.json", "semantic-assessments.json", "evidence-store-bundle.json",
                     "draft-report.json", "editorial.json"):
            (d / name).unlink(missing_ok=True)
        _w(d / "stage4-dossier.json", {"schema_version": 1, "item": {"name": "Тест", "slug": "card-a"}})
        if report:
            rep = {"run_id": RUN, "fetch_summary": {}, "claims_accepted_after_exact_quote_check": 2}
            if report_cid is not None:
                rep["candidate_id"] = report_cid
            _w(d / "report.json", rep)
        if bundle is True:
            bundle = {"schema_version": 1, "claims": CLAIMS, "sources": [{"id": "s1", "url": "https://example.com/a"}],
                      "evidence": [{"id": "e1", "sourceId": "s1"}]}
        if bundle is not False:
            _w(d / "evidence-store-bundle.json", bundle)
        if sem is True:
            sem = self.sem
        if sem is not False:
            _w(d / "semantic-assessments.json", sem)
        if draft is None:
            draft = {"runId": RUN, "slug": "card-a", "editorial_status": "generation_failed",
                     "editorial_error_code": "EDITORIAL_JSON_DECODE_ERROR", "status": "QUARANTINED"}
        if draft is not False:
            _w(d / "draft-report.json", draft)
        if editorial is not None:
            _w(d / "editorial.json", editorial)

    def run_main(self, *flags, cid=CID):
        import contextlib
        args = ["card-a", RUN, *flags]
        if cid is not None:
            args += ["--candidate-id", cid]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()) as err:
            rc = ew.main(args)
        return rc, out.getvalue(), err.getvalue()

    def decision(self, cid=CID):
        return ew.retry_decision(self.run_dir, RUN, cid)

    def code(self, fn):
        with self.assertRaises(ew.EditorialRetryError) as cm:
            fn()
        return cm.exception.code


class DecisionTest(Base):
    def test_failed_generation_with_usable_data_is_regenerate(self):
        self.assertEqual(self.decision(), "regenerate")

    def test_already_generated_is_not_required(self):
        self.setup_artifacts(editorial={"run_id": RUN, "lead": "Готово."},
                             draft={"runId": RUN, "editorial_status": "ok", "seoDecision": "APPROVE"})
        self.assertEqual(self.decision(), "not_required")

    def test_interrupted_after_editorial_write_is_finalize_only(self):
        self.setup_artifacts(editorial={"run_id": RUN, "lead": "Готово."}, draft=False)
        self.assertEqual(self.decision(), "finalize")
        # Недописанный отчёт не разрешает автоматических действий (ТЗ): отказ, а не финализация.
        self.setup_artifacts(editorial={"run_id": RUN, "lead": "Готово."}, draft='{"runId": "')
        self.assertEqual(self.code(lambda: self.decision()), "ARTIFACT_UNREADABLE")

    def test_transient_generation_codes_allow_regeneration(self):
        for code in ("EDITORIAL_WRITER_FAILED", "EDITORIAL_WRITE_FAILED"):
            with self.subTest(code=code):
                self.setup_artifacts(draft={"runId": RUN, "editorial_status": "generation_failed", "editorial_error_code": code})
                self.assertEqual(self.decision(), "regenerate")

    def test_no_basis_is_refused(self):
        self.setup_artifacts(draft={"runId": RUN, "editorial_status": "generation_failed",
                                    "editorial_error_code": "EDITORIAL_VALIDATION_FAILED"})
        self.assertEqual(self.code(lambda: self.decision()), "NO_RETRY_BASIS")
        self.setup_artifacts(draft=False)
        self.assertEqual(self.code(lambda: self.decision()), "NO_RETRY_BASIS")

    def test_foreign_or_unreadable_draft_report_is_refused(self):
        self.setup_artifacts(draft={"runId": "OTHER", "editorial_status": "generation_failed",
                                    "editorial_error_code": "EDITORIAL_JSON_DECODE_ERROR"})
        self.assertEqual(self.code(lambda: self.decision()), "MIXED_RUNS")
        self.setup_artifacts(draft='{"runId": ')
        self.assertEqual(self.code(lambda: self.decision()), "ARTIFACT_UNREADABLE")


class IdentityTest(Base):
    def test_candidate_id_is_required(self):
        self.assertEqual(self.code(lambda: ew.retry_decision(self.run_dir, RUN, "")), "MISSING_CANDIDATE_ID")
        rc, _, err = self.run_main("--preflight", cid=None)
        self.assertEqual(rc, ew.EDITORIAL_PREFLIGHT_FAILED_EXIT)
        self.assertIn("MISSING_CANDIDATE_ID", err)

    def test_wrong_candidate_is_refused_without_changes(self):
        before = _digest(self.run_dir / "draft-report.json")
        rc, _, err = self.run_main("--retry", cid="someone-else")
        self.assertEqual(rc, 5)
        self.assertIn("IDENTITY_MISMATCH", err)
        self.assertEqual(before, _digest(self.run_dir / "draft-report.json"))
        self.assertFalse((self.run_dir / "editorial.json").exists())

    def test_unverified_identity_is_refused(self):
        self.setup_artifacts(report=False)
        self.assertEqual(self.code(lambda: self.decision()), "IDENTITY_UNVERIFIED")
        self.setup_artifacts(report_cid=None)
        self.assertEqual(self.code(lambda: self.decision()), "IDENTITY_UNVERIFIED")

    def test_missing_run_is_an_error(self):
        with self.assertRaises(SystemExit):
            ew.main(["card-a", "NO-SUCH-RUN", "--candidate-id", CID, "--preflight"])


class ChainTest(Base):
    def test_dangling_evidence_reference_is_schema_error(self):
        bad = [dict(CLAIMS[0], evidenceIds=["e9"]), CLAIMS[1]]
        self.setup_artifacts(bundle={"schema_version": 1, "claims": bad,
                                     "sources": [{"id": "s1", "url": "https://example.com/a"}],
                                     "evidence": [{"id": "e1", "sourceId": "s1"}]})
        self.assertEqual(self.code(lambda: ew.retry_preflight(self.run_dir, RUN, CID)), "SCHEMA_INCOMPATIBLE")

    def test_confirmed_claim_without_evidence_is_evidence_missing(self):
        bad = [dict(CLAIMS[0], evidenceIds=[]), CLAIMS[1]]
        self.setup_artifacts(bundle={"schema_version": 1, "claims": bad,
                                     "sources": [{"id": "s1", "url": "https://example.com/a"}],
                                     "evidence": [{"id": "e1", "sourceId": "s1"}]})
        self.assertEqual(self.code(lambda: ew.retry_preflight(self.run_dir, RUN, CID)), "EVIDENCE_MISSING")

    def test_damaged_material_for_entailed_claim_blocks_retry(self):
        with mock.patch("research.source_materials.trusted_claim_ids",
                        return_value=({"c2"}, [{"reason": "invalid_material"}])):
            self.assertEqual(self.code(lambda: ew.retry_preflight(self.run_dir, RUN, CID)), "EVIDENCE_INTEGRITY_FAILED")

    def test_evidence_check_failure_blocks_retry(self):
        with mock.patch("research.source_materials.trusted_claim_ids", side_effect=OSError("disk")):
            self.assertEqual(self.code(lambda: ew.retry_preflight(self.run_dir, RUN, CID)), "EVIDENCE_INTEGRITY_FAILED")

    def test_untrusted_claim_without_damage_is_not_passed_to_generator(self):
        with mock.patch("research.source_materials.trusted_claim_ids", return_value=({"c1"}, [])):
            out = ew.retry_preflight(self.run_dir, RUN, CID)
        self.assertEqual(out["confirmed_claim_ids"], ["c1"])

    def test_only_entailed_claims_are_confirmed(self):
        for verdict in ("assessment_failed", "pending", "inconclusive", "insufficient", "contradicted"):
            with self.subTest(verdict=verdict):
                self.sem = {"assessments": {"c1": {"verdict": verdict}, "c2": {"verdict": verdict}}}
                self.setup_artifacts()
                self.assertEqual(self.code(lambda: ew.retry_preflight(self.run_dir, RUN, CID)), "NO_CONFIRMED_CLAIMS")

    def test_missing_semantic_or_broken_claims_are_refused(self):
        self.setup_artifacts(sem=False)
        self.assertEqual(self.code(lambda: ew.retry_preflight(self.run_dir, RUN, CID)), "ARTIFACT_MISSING")
        self.setup_artifacts(bundle={"schema_version": 1, "claims": "x", "sources": [], "evidence": []})
        self.assertEqual(self.code(lambda: ew.retry_preflight(self.run_dir, RUN, CID)), "SCHEMA_INCOMPATIBLE")

    def test_semantic_run_mismatch_is_mixed_runs(self):
        self.sem = {"run_id": "OTHER", "assessments": {"c1": {"verdict": "entailed"}}}
        self.setup_artifacts()
        self.assertEqual(self.code(lambda: ew.retry_preflight(self.run_dir, RUN, CID)), "MIXED_RUNS")


class RetryExecutionTest(Base):
    def test_successful_regeneration_writes_current_run_only(self):
        draft_before = _digest(self.run_dir / "draft-report.json")
        with mock.patch.object(ew, "generate_content", return_value={"text": GOOD_TEXT, "model": "m1"}):
            rc, out, _ = self.run_main("--retry")
        self.assertEqual(rc, 0)
        self.assertIn("EDITORIAL_RETRY_DECISION=regenerate", out)
        ed = json.loads((self.run_dir / "editorial.json").read_text(encoding="utf-8"))
        self.assertEqual(ed["run_id"], RUN)
        self.assertEqual(draft_before, _digest(self.run_dir / "draft-report.json"))
        self.assertTrue((self.run_dir / ".editorial-retry.lock").exists())

    def test_model_failure_does_not_overwrite_existing_editorial(self):
        # Прежний корректный editorial.json текущего run_id дал бы finalize, а не генерацию.
        # Для проверки сбоя генерации используем legacy-файл (без run_id): он регенерируется,
        # и при сбое модели остаётся на месте без изменений.
        legacy = json.dumps({"lead": "Старый текст без run_id.", "published": True}, ensure_ascii=False)
        (self.run_dir / "editorial.json").write_text(legacy, encoding="utf-8")
        before = _digest(self.run_dir / "editorial.json")
        with mock.patch.object(ew, "generate_content", return_value={"text": "не json", "model": "m"}):
            rc, _, err = self.run_main("--retry")
        self.assertEqual(rc, ew.EDITORIAL_PARSE_FAILED_EXIT, err)
        self.assertEqual(before, _digest(self.run_dir / "editorial.json"))

    def test_write_failure_keeps_previous_editorial(self):
        legacy = json.dumps({"lead": "Старый текст без run_id."}, ensure_ascii=False)
        (self.run_dir / "editorial.json").write_text(legacy, encoding="utf-8")
        before = _digest(self.run_dir / "editorial.json")
        with mock.patch.object(ew, "generate_content", return_value={"text": GOOD_TEXT, "model": "m"}), \
                mock.patch("research.editorial_writer.os.replace", side_effect=OSError("disk full")):
            rc, _, err = self.run_main("--retry")
        self.assertEqual(rc, ew.EDITORIAL_WRITE_FAILED_EXIT, err)
        self.assertEqual(before, _digest(self.run_dir / "editorial.json"))

    def test_repeat_after_success_returns_not_required_without_generation(self):
        with mock.patch.object(ew, "generate_content", return_value={"text": GOOD_TEXT, "model": "m1"}):
            self.assertEqual(self.run_main("--retry")[0], 0)
        ed_before = _digest(self.run_dir / "editorial.json")
        draft = {"runId": RUN, "editorial_status": "ok", "seoDecision": "APPROVE"}
        _w(self.run_dir / "draft-report.json", draft)
        rc, out, _ = self.run_main("--retry")  # generate_content здесь заглушка с AssertionError
        self.assertEqual(rc, 0)
        self.assertIn("EDITORIAL_RETRY_DECISION=not_required", out)
        self.assertEqual(ed_before, _digest(self.run_dir / "editorial.json"))

    def test_interrupted_run_is_finalized_without_regeneration(self):
        _w(self.run_dir / "editorial.json", {"run_id": RUN, "lead": "Записан до прерывания."})
        before = _digest(self.run_dir / "editorial.json")
        rc, out, _ = self.run_main("--retry")  # отчёт не обновлён → finalize, генерации нет
        self.assertEqual(rc, 0)
        self.assertIn("EDITORIAL_RETRY_DECISION=finalize", out)
        self.assertEqual(before, _digest(self.run_dir / "editorial.json"))

    def test_regeneration_drops_legacy_status_fields(self):
        legacy = {"lead": "Старый.", "auto_approved": True, "published": True, "seoDecision": "APPROVE"}
        _w(self.run_dir / "editorial.json", legacy)
        with mock.patch.object(ew, "generate_content", return_value={"text": GOOD_TEXT, "model": "m"}):
            self.assertEqual(self.run_main("--retry")[0], 0)
        ed = json.loads((self.run_dir / "editorial.json").read_text(encoding="utf-8"))
        for key in ("auto_approved", "published", "seoDecision"):
            self.assertNotIn(key, ed)
        self.assertEqual(ed["run_id"], RUN)

    def test_preflight_mode_writes_nothing(self):
        before = {p.name: _digest(p) for p in self.run_dir.iterdir() if p.is_file()}
        rc, out, _ = self.run_main("--preflight")
        self.assertEqual(rc, 0)
        self.assertIn("EDITORIAL_RETRY_DECISION=regenerate", out)
        after = {p.name: _digest(p) for p in self.run_dir.iterdir() if p.is_file()}
        self.assertEqual(before, after)


class IntegrityChainTest(Base):
    """Сквозная проверка контрольных сумм: реальный trusted_claim_ids на изолированной копии артефактов.

    Подмена заглушки доверия: здесь проверяется настоящая цепочка source-materials → raw-http → SHA-256.
    Сеть не используется; тело страницы записано в временный каталог запуска.
    """

    def setUp(self):
        super().setUp()
        self.trust.stop()
        self.trust = mock.MagicMock()  # Base.tearDown вызывает stop(); заглушка безопасна
        self.sem = {"assessments": {"c1": {"verdict": "entailed"}}}
        self.setup_artifacts()
        _fixture_build(self.run_dir)

    def test_clean_copy_confirms_the_entailed_claim(self):
        out = ew.retry_preflight(self.run_dir, RUN, CID)
        self.assertEqual(out["confirmed_claim_ids"], ["c1"])

    def test_tampered_body_fails_checksum_and_blocks_retry(self):
        body = self.run_dir / "raw-http" / "bodies" / "b1.html"
        body.write_bytes(_FIXTURE_BODY.replace("тестовым".encode(), "чужим!".encode()))
        self.assertEqual(self.code(lambda: ew.retry_preflight(self.run_dir, RUN, CID)), "EVIDENCE_INTEGRITY_FAILED")

    def test_tampered_body_never_reaches_generator_and_keeps_editorial(self):
        body = self.run_dir / "raw-http" / "bodies" / "b1.html"
        body.write_bytes(_FIXTURE_BODY.replace("тестовым".encode(), "чужим!".encode()))
        (self.run_dir / "editorial.json").write_text(GOOD_TEXT, encoding="utf-8")
        before = _digest(self.run_dir / "editorial.json")
        self.assertEqual(self.code(lambda: ew.retry_preflight(self.run_dir, RUN, CID)), "EVIDENCE_INTEGRITY_FAILED")
        self.gen_mock.assert_not_called()
        self.assertEqual(before, _digest(self.run_dir / "editorial.json"))

    def test_foreign_run_material_is_not_accepted(self):
        mats = json.loads((self.run_dir / "source-materials.json").read_text(encoding="utf-8"))
        mats[0]["run_id"] = "20261229-110000-xyz"
        (self.run_dir / "source-materials.json").write_text(json.dumps(mats), encoding="utf-8")
        self.assertEqual(self.code(lambda: ew.retry_preflight(self.run_dir, RUN, CID)), "EVIDENCE_INTEGRITY_FAILED")


if __name__ == "__main__":
    unittest.main()
