"""P1-B: повторный verify_run_dir() проверяет только claim без валидного вердикта.

- валидные вердикты сохраняются без повторного вызова модели;
- прежний assessment_failed после успешного дозапроса переходит в attempt_history;
- повторные claim_id в bundle и чужие claim_id (нет в bundle) отбрасываются;
- counts пересчитываются из текущих валидных вердиктов (без двойного учёта).
Модель и trusted_claim_ids подменяются; сети нет.
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research import semantic_verifier as sv  # noqa: E402


def _reply(payload):
    return {"text": payload, "model": "test-model"}


def _results(*ids, verdict="entailed"):
    return json.dumps({"results": [{"id": i, "verdict": verdict, "reason": "ok"} for i in ids]})


def _claims(*ids):
    # Утверждение без цифр: иначе штатная проверка чисел понизит вердикт из-за id вроде «c1».
    return [{"id": i, "category": "capability", "statement": "Tool exists for the item", "evidenceIds": ["e1"]}
            for i in ids]


class ReverifyTests(unittest.TestCase):
    def _run(self, claims, old_state=None, replies=(), force=False):
        """Прогон verify_run_dir; old_state — содержимое semantic-assessments.json до запуска."""
        bundle = {"sources": [], "evidence": [{"id": "e1", "excerpt": "Tool exists for every id."}],
                  "claims": claims}
        with tempfile.TemporaryDirectory() as d:
            run_dir = Path(d) / "slug" / "gemini-runs" / "run1"
            run_dir.mkdir(parents=True)
            (run_dir / "evidence-store-bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
            if old_state is not None:
                (run_dir / "semantic-assessments.json").write_text(json.dumps(old_state), encoding="utf-8")
            ids = {c["id"] for c in claims}
            with mock.patch("research.source_materials.trusted_claim_ids", return_value=(ids, [])), \
                 mock.patch("scripts.schema_version.validate_artifact_version"), \
                 mock.patch.object(sv, "generate_content", side_effect=list(replies)) as gen:
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    out = sv.verify_run_dir(run_dir, force=force)
                saved = json.loads(Path(out).read_text(encoding="utf-8"))
        return saved, gen, buf.getvalue()

    def _state(self, assessments, diagnostics=None, counts=None):
        return {"model": "old", "counts": counts or {}, "assessments": assessments,
                "diagnostics": diagnostics or {}}

    def test_valid_verdicts_are_kept_and_only_missing_claim_is_sent(self):
        old = self._state({"c1": {"verdict": "entailed", "reason": "ok"}},
                          {"c2": {"status": "assessment_failed", "reason": "no_verdict_in_chunk"}},
                          {"entailed": 1})
        saved, gen, _ = self._run(_claims("c1", "c2"), old, [_reply(_results("c2"))])
        self.assertEqual(gen.call_count, 1)
        prompt = gen.call_args_list[0].args[0]
        self.assertIn('"id": "c2"', prompt)
        self.assertNotIn('"id": "c1"', prompt)  # валидный вердикт не переоценивается
        self.assertEqual(saved["assessments"]["c1"]["verdict"], "entailed")
        self.assertEqual(saved["counts"], {"entailed": 2})

    def test_prior_assessment_failed_moves_to_history_after_success(self):
        prior = {"status": "assessment_failed", "reason": "no_verdict_in_chunk"}
        old = self._state({}, {"c1": prior, "c2": {"status": "assessment_failed", "reason": "x"}})
        saved, _, _ = self._run(_claims("c1", "c2"), old, [_reply(_results("c1", "c2"))])
        self.assertEqual(saved["diagnostics"], {})  # успешные claim не числятся как failed
        self.assertEqual(saved["attempt_history"]["c1"], [prior])
        self.assertEqual(len(saved["attempt_history"]["c2"]), 1)
        self.assertEqual(saved["counts"], {"entailed": 2})

    def test_invalid_old_verdict_is_reverified(self):
        old = self._state({"c1": {"verdict": "bogus"}, "c2": "not-a-dict"}, {}, {"bogus": 1})
        saved, gen, _ = self._run(_claims("c1", "c2"), old,
                                  [_reply(_results("c1", "c2", verdict="inconclusive"))])
        self.assertEqual(gen.call_count, 1)
        self.assertEqual(saved["assessments"]["c1"]["verdict"], "inconclusive")
        self.assertEqual(saved["counts"], {"inconclusive": 2})

    def test_foreign_claim_ids_are_dropped_and_not_counted(self):
        old = self._state(
            {"c1": {"verdict": "entailed"}, "ghost": {"verdict": "contradicted"}},
            {"ghost": {"status": "assessment_failed", "reason": "x"}},
            {"entailed": 1, "contradicted": 1})
        saved, gen, out = self._run(_claims("c1"), old, [])
        self.assertEqual(gen.call_count, 0)
        self.assertEqual(set(saved["assessments"]), {"c1"})
        self.assertEqual(saved["diagnostics"], {})
        self.assertEqual(saved["counts"], {"entailed": 1})
        self.assertIn("dropped_foreign=1", out)
        self.assertNotIn("ghost", json.dumps(saved))

    def test_duplicate_claim_ids_in_bundle_are_counted_once(self):
        claims = _claims("c1", "c2") + _claims("c1")
        saved, gen, out = self._run(claims, None, [_reply(_results("c1", "c2"))])
        self.assertEqual(gen.call_count, 1)
        prompt = gen.call_args_list[0].args[0]
        self.assertEqual(prompt.count('"id": "c1"'), 1)  # повтор не отправляется модели дважды
        self.assertEqual(saved["counts"], {"entailed": 2})
        self.assertIn("duplicate_claims=1", out)

    def test_repeat_run_does_not_double_count(self):
        claims = _claims("c1", "c2")
        first, _, _ = self._run(claims, None, [_reply(_results("c1", "c2"))])
        # Повторный запуск на готовом файле: модель не вызывается, counts не растут.
        saved, gen, _ = self._run(claims, first, [])
        self.assertEqual(gen.call_count, 0)
        self.assertEqual(saved["counts"], {"entailed": 2})

    def test_repeated_failure_archives_previous_attempt(self):
        first_failure = {"status": "assessment_failed", "reason": "no_verdict_in_chunk"}
        old = self._state({}, {"c1": first_failure, "c2": {"status": "assessment_failed", "reason": "x"}})
        # c1 снова без вердикта, c2 получает вердикт; батч из двух claim -> дозапроса нет
        # (retry только при len(chunk) > 1), поэтому используем один батч из двух.
        saved, _, _ = self._run(_claims("c1", "c2"), old, [_reply(_results("c2"))])
        self.assertEqual(saved["diagnostics"]["c1"]["status"], "assessment_failed")
        self.assertEqual(saved["attempt_history"]["c1"], [first_failure])
        self.assertNotIn("c2", saved["diagnostics"])
        self.assertEqual(saved["attempt_history"]["c2"][0]["reason"], "x")
        self.assertEqual(saved["counts"], {"entailed": 1})

    def test_chunk_error_archives_previous_failure(self):
        prior = {"status": "assessment_failed", "reason": "no_verdict_in_chunk"}
        old = self._state({}, {"c1": prior})
        bundle_claims = _claims("c1")
        with tempfile.TemporaryDirectory() as d:
            run_dir = Path(d) / "slug" / "gemini-runs" / "run1"
            run_dir.mkdir(parents=True)
            bundle = {"sources": [], "evidence": [{"id": "e1", "excerpt": "x"}], "claims": bundle_claims}
            (run_dir / "evidence-store-bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
            (run_dir / "semantic-assessments.json").write_text(json.dumps(old), encoding="utf-8")
            with mock.patch("research.source_materials.trusted_claim_ids", return_value=({"c1"}, [])), \
                 mock.patch("scripts.schema_version.validate_artifact_version"), \
                 mock.patch.object(sv, "generate_content", side_effect=ConnectionError("down")):
                with contextlib.redirect_stdout(io.StringIO()):
                    out = sv.verify_run_dir(run_dir)
            saved = json.loads(Path(out).read_text(encoding="utf-8"))
        self.assertEqual(saved["diagnostics"]["c1"]["status"], "assessment_failed")
        self.assertIn("chunk_error:ConnectionError", saved["diagnostics"]["c1"]["reason"])
        self.assertEqual(saved["attempt_history"]["c1"], [prior])
        self.assertEqual(saved["counts"], {})


if __name__ == "__main__":
    unittest.main()
