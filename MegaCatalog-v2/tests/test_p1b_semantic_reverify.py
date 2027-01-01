"""P1-B: повторный verify_run_dir() — claim без валидного вердикта, история в attempts, согласованная запись.

Модель (generate_content) и trusted_claim_ids подменяются: это ответ модели и проверка
источников, сети нет. Формат файла, запись (scripts.atomic_io.atomic_replace) и история
попыток (поле attempts записи claim) реальные. Ошибка записи — имитация os.replace.
"""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from research import semantic_verifier as sv


def _reply(payload):
    return {"text": payload, "model": "test-model"}


def _results(*ids, verdict="entailed"):
    return json.dumps({"results": [{"id": i, "verdict": verdict, "reason": "ok"} for i in ids]})


def _claim(cid, statement="Tool exists for the item"):
    # Утверждение без цифр: иначе штатная проверка чисел понизит вердикт из-за id.
    return {"id": cid, "category": "capability", "statement": statement, "evidenceIds": ["e1"]}


def _claims(*ids):
    return [_claim(i) for i in ids]


class SemanticReverifyTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self._tmp.name) / "slug" / "gemini-runs" / "run1"
        self.run_dir.mkdir(parents=True)
        self.out = self.run_dir / "semantic-assessments.json"

    def tearDown(self):
        self._tmp.cleanup()

    def _write_bundle(self, claims):
        bundle = {"sources": [], "evidence": [{"id": "e1", "excerpt": "Tool exists for every item."}],
                  "claims": claims}
        (self.run_dir / "evidence-store-bundle.json").write_text(json.dumps(bundle), encoding="utf-8")

    def _write_state(self, state):
        self.out.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    def _run(self, claims, replies=(), *, force=False, raise_on_save=False):
        self._write_bundle(claims)
        ids = {c["id"] for c in claims}
        with mock.patch("research.source_materials.trusted_claim_ids", return_value=(ids, [])), \
             mock.patch("scripts.schema_version.validate_artifact_version"), \
             mock.patch.object(sv, "generate_content", side_effect=list(replies)) as gen:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                sv.verify_run_dir(self.run_dir, force=force)
        return json.loads(self.out.read_text(encoding="utf-8")), gen, buf.getvalue()

    def _prompt_ids(self, call):
        # Строки claim в промпте идут в json.dumps-формате: '[{"id": "...'. Пример в инструкции — без пробела.
        prompt = call.args[0]
        rows, _ = json.JSONDecoder().raw_decode(prompt, prompt.index('[{"id": "'))
        return [r["id"] for r in rows]


class CurrentResultsAndRequestSelectionTest(SemanticReverifyTest):
    def test_only_failed_and_missing_claims_are_sent_valid_kept(self):
        # claim-1 entailed (валиден), claim-2 assessment_failed, claim-3 отсутствует, claim-4 contradicted.
        self._write_state({"model": "old", "counts": {"entailed": 1, "contradicted": 1},
                           "assessments": {"claim-1": {"verdict": "entailed", "reason": "a"},
                                           "claim-4": {"verdict": "contradicted", "reason": "d"}},
                           "diagnostics": {"claim-2": {"status": "assessment_failed", "reason": "no_verdict_in_chunk"}}})
        saved, gen, _ = self._run(_claims("claim-1", "claim-2", "claim-3", "claim-4"),
                                  [_reply(_results("claim-2", "claim-3"))])
        self.assertEqual(gen.call_count, 1)
        self.assertEqual(self._prompt_ids(gen.call_args_list[0]), ["claim-2", "claim-3"])
        self.assertEqual(saved["assessments"]["claim-1"], {"verdict": "entailed", "reason": "a"})
        self.assertEqual(saved["assessments"]["claim-4"], {"verdict": "contradicted", "reason": "d"})
        # claim-1, claim-2, claim-3 — entailed; claim-4 — contradicted: по одному на claim.
        self.assertEqual(saved["counts"], {"entailed": 3, "contradicted": 1})

    def test_all_valid_no_request_and_file_not_rewritten(self):
        state = {"model": "old", "counts": {"entailed": 1, "inconclusive": 1},
                 "assessments": {"c1": {"verdict": "entailed", "reason": "a", "note": "keep"},
                                 "c2": {"verdict": "inconclusive", "reason": "b"}},
                 "diagnostics": {}}
        self._write_state(state)
        before = self.out.read_bytes()
        _, gen, _ = self._run(_claims("c1", "c2"), [])
        self.assertEqual(gen.call_count, 0)
        self.assertEqual(self.out.read_bytes(), before)  # ни пустой, ни неполный ответ не записан

    def test_inconclusive_is_valid_and_counted(self):
        self._write_state({"model": "old", "counts": {"inconclusive": 1},
                           "assessments": {"c1": {"verdict": "inconclusive", "reason": "x"}}, "diagnostics": {}})
        saved, gen, _ = self._run(_claims("c1"), [])
        self.assertEqual(gen.call_count, 0)
        self.assertEqual(saved["counts"], {"inconclusive": 1})

    def test_invalid_verdict_contract_is_reverified(self):
        self._write_state({"model": "old", "counts": {},
                           "assessments": {"c1": {"verdict": "insufficient", "reason": "x"},
                                           "c2": {"verdict": "entailed"}},  # без reason
                           "diagnostics": {}})
        saved, gen, _ = self._run(_claims("c1", "c2"), [_reply(_results("c1", "c2"))])
        self.assertEqual(self._prompt_ids(gen.call_args_list[0]), ["c1", "c2"])
        self.assertEqual(saved["counts"], {"entailed": 2})


class HistoryTest(SemanticReverifyTest):
    def test_success_moves_prior_failure_into_claim_attempts_with_all_fields(self):
        prior = {"status": "assessment_failed", "reason": "no_verdict_in_chunk",
                 "initial_cause": "missing_id_in_chunk", "retry_cause": "retry_missing_id",
                 "attempted_at": "2026-12-29T10:00:00Z"}
        self._write_state({"model": "old", "counts": {}, "assessments": {}, "diagnostics": {"c1": prior}})
        saved, _, _ = self._run(_claims("c1", "c2"), [_reply(_results("c1", "c2"))])
        self.assertNotIn("c1", saved["diagnostics"])  # успешный claim не числится неуспешным
        rec = saved["assessments"]["c1"]
        self.assertEqual(rec["verdict"], "entailed")
        self.assertEqual(rec["attempts"], [prior])  # все исходные поля сохранены без сокращения
        self.assertEqual(saved["counts"], {"entailed": 2})

    def test_repeat_failure_keeps_prior_history_and_appends_new_attempt(self):
        earlier = {"status": "assessment_failed", "reason": "no_verdict_in_chunk", "marker": "first"}
        current = {"status": "assessment_failed", "reason": "no_verdict_in_chunk", "marker": "second"}
        self._write_state({"model": "old", "counts": {}, "assessments": {},
                           "diagnostics": {"c1": {**current, "attempts": [earlier]}}})
        saved, gen, _ = self._run(_claims("c1"), [_reply("{not json")])
        diag = saved["diagnostics"]["c1"]
        self.assertEqual(diag["status"], "assessment_failed")
        self.assertEqual(diag["attempts"][0], earlier)                 # прежняя история нетронута
        self.assertEqual(diag["attempts"][1]["marker"], "second")      # прежняя текущая попытка — в историю
        self.assertEqual(len(diag["attempts"]), 2)
        self.assertEqual(saved["counts"], {})                          # неуспех не даёт вердикта

    def test_chunk_error_keeps_valid_results_and_history(self):
        prior_rec = {"verdict": "entailed", "reason": "ok", "attempts": [{"status": "assessment_failed", "reason": "old"}]}
        self._write_state({"model": "old", "counts": {"entailed": 1},
                           "assessments": {"c1": prior_rec}, "diagnostics": {}})
        saved, _, _ = self._run(_claims("c1", "c2"), [ConnectionError("down")])
        self.assertEqual(saved["assessments"]["c1"], prior_rec)        # валидный результат не тронут
        self.assertEqual(saved["diagnostics"]["c2"]["status"], "assessment_failed")
        self.assertEqual(saved["counts"], {"entailed": 1})

    def test_one_current_result_per_claim_separate_from_history(self):
        self._write_state({"model": "old", "counts": {}, "assessments": {},
                           "diagnostics": {"c1": {"status": "assessment_failed", "reason": "r"}}})
        saved, _, _ = self._run(_claims("c1"), [_reply(_results("c1"))])
        self.assertEqual(sorted(saved["assessments"]), ["c1"])
        self.assertEqual(saved["assessments"]["c1"]["verdict"], "entailed")
        self.assertEqual(saved["assessments"]["c1"]["attempts"], [{"status": "assessment_failed", "reason": "r"}])


class DuplicatesForeignAndCountsTest(SemanticReverifyTest):
    def test_identical_duplicates_without_prior_verdict_not_repeated(self):
        saved, gen, out = self._run(_claims("c1", "c2") + _claims("c1"), [_reply(_results("c1", "c2"))])
        self.assertEqual(gen.call_count, 1)
        self.assertEqual(self._prompt_ids(gen.call_args_list[0]), ["c1", "c2"])
        self.assertEqual(saved["counts"], {"entailed": 2})
        self.assertIn("duplicate_claims=1", out)

    def test_conflicting_duplicates_without_prior_verdict_are_not_sent_or_picked(self):
        claims = [_claim("c1", "Tool exists for the item"), _claim("c1", "Other claim text"), _claim("c2")]
        saved, gen, out = self._run(claims, [_reply(_results("c2"))])
        self.assertEqual(self._prompt_ids(gen.call_args_list[0]), ["c2"])  # c1 не выбирается произвольно
        self.assertNotIn("c1", saved["assessments"])
        self.assertEqual(saved["diagnostics"]["c1"]["reason"], "conflicting_duplicate_claim")
        self.assertEqual(saved["counts"], {"entailed": 1})
        self.assertIn("conflicting_claims=1", out)

    def test_conflicting_duplicates_with_prior_valid_verdict_stay_untouched(self):
        valid = {"verdict": "contradicted", "reason": "kept"}
        self._write_state({"model": "old", "counts": {"contradicted": 1},
                           "assessments": {"c1": valid}, "diagnostics": {}})
        claims = [_claim("c1", "Tool exists for the item"), _claim("c1", "Different text")]
        saved, gen, _ = self._run(claims, [])
        self.assertEqual(gen.call_count, 0)
        self.assertEqual(saved["assessments"]["c1"], valid)
        self.assertEqual(saved["counts"], {"contradicted": 1})

    def test_ambiguous_response_for_one_id_is_not_picked_and_retried(self):
        ambiguous = json.dumps({"results": [
            {"id": "c1", "verdict": "entailed", "reason": "a"},
            {"id": "c1", "verdict": "contradicted", "reason": "b"},
            {"id": "c2", "verdict": "entailed", "reason": "ok"}]})
        saved, gen, _ = self._run(_claims("c1", "c2"), [_reply(ambiguous), _reply(_results("c1"))])
        self.assertEqual(gen.call_count, 2)
        self.assertEqual(self._prompt_ids(gen.call_args_list[1]), ["c1"])  # в дозапрос ушёл только неоднозначный
        self.assertEqual(saved["assessments"]["c1"]["verdict"], "entailed")
        self.assertEqual(saved["counts"], {"entailed": 2})

    def test_foreign_claim_ids_dropped_and_other_results_unchanged(self):
        other = {"verdict": "entailed", "reason": "exact", "extra": 1}
        self._write_state({"model": "old", "counts": {"entailed": 2},
                           "assessments": {"c1": other, "ghost": {"verdict": "contradicted", "reason": "x"}},
                           "diagnostics": {"ghost": {"status": "assessment_failed", "reason": "x"}}})
        saved, gen, out = self._run(_claims("c1"), [])
        self.assertEqual(gen.call_count, 0)
        self.assertEqual(saved["assessments"], {"c1": other})
        self.assertEqual(saved["diagnostics"], {})
        self.assertEqual(saved["counts"], {"entailed": 1})
        self.assertIn("dropped_foreign=1", out)
        self.assertNotIn("ghost", json.dumps(saved))

    def test_response_items_for_foreign_ids_are_ignored(self):
        saved, _, _ = self._run(_claims("c1"), [_reply(_results("c1", "zz"))])
        self.assertEqual(set(saved["assessments"]), {"c1"})
        self.assertEqual(saved["counts"], {"entailed": 1})


class AtomicWriteTest(SemanticReverifyTest):
    def test_failed_write_leaves_old_file_intact_and_next_run_continues(self):
        old_rec = {"verdict": "entailed", "reason": "old"}
        old_failure = {"status": "assessment_failed", "reason": "no_verdict_in_chunk"}
        self._write_state({"model": "old", "counts": {"entailed": 1},
                           "assessments": {"c1": old_rec}, "diagnostics": {"c2": old_failure}})
        before = self.out.read_bytes()
        self._write_bundle(_claims("c1", "c2"))
        with mock.patch("research.source_materials.trusted_claim_ids", return_value=({"c1", "c2"}, [])), \
             mock.patch("scripts.schema_version.validate_artifact_version"), \
             mock.patch.object(sv, "generate_content", side_effect=[_reply(_results("c2"))]), \
             mock.patch("scripts.atomic_io.os.replace", side_effect=OSError("disk full")), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(OSError):
                sv.verify_run_dir(self.run_dir)
        # На диске — прежний файл целиком: старый результат и старая неуспешная запись.
        self.assertEqual(self.out.read_bytes(), before)
        json.loads(self.out.read_text(encoding="utf-8"))  # нет частично записанного JSON
        self.assertEqual(sorted(p.name for p in self.run_dir.iterdir()),
                         ["evidence-store-bundle.json", "semantic-assessments.json"])  # временных файлов нет
        # Следующий запуск (без сбоя) корректно доделывает c2.
        saved, gen, _ = self._run(_claims("c1", "c2"), [_reply(_results("c2"))])
        self.assertEqual(self._prompt_ids(gen.call_args_list[0]), ["c2"])
        self.assertEqual(saved["assessments"]["c1"], old_rec)
        self.assertEqual(saved["assessments"]["c2"]["attempts"], [old_failure])
        self.assertEqual(saved["counts"], {"entailed": 2})

    def test_failed_write_does_not_report_success(self):
        self._write_state({"model": "old", "counts": {}, "assessments": {}, "diagnostics": {}})
        self._write_bundle(_claims("c1"))
        buf = io.StringIO()
        with mock.patch("research.source_materials.trusted_claim_ids", return_value=({"c1"}, [])), \
             mock.patch("scripts.schema_version.validate_artifact_version"), \
             mock.patch.object(sv, "generate_content", side_effect=[_reply(_results("c1"))]), \
             mock.patch("scripts.atomic_io.os.replace", side_effect=OSError("boom")), \
             contextlib.redirect_stdout(buf):
            with self.assertRaises(OSError):
                sv.verify_run_dir(self.run_dir)
        self.assertNotIn("-> semantic-assessments.json", buf.getvalue())  # ложного признака успеха нет


if __name__ == "__main__":
    unittest.main()
