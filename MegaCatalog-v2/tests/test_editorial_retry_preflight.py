"""ТЗ4, раздел 2: точечный повтор Editorial (research/editorial_writer.py).

Работают реальные retry_preflight, write_editorial и точка входа `python -m research.editorial_writer
<slug> <run_id> --preflight`. Вызовы Gemini заменены заглушкой generate_content; сети нет.
Discovery, collection, research и semantic verifier в этих тестах не вызываются.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from research import editorial_writer as ew

ROOT = Path(__file__).resolve().parents[1]
RUN = "20261229-100000-abc"
CLAIMS = [{"id": "c1", "category": "price", "statement": "Цена 5 долларов в месяц", "status": "supported"},
          {"id": "c2", "category": "age", "statement": "Для детей от 6 лет", "status": "supported"}]
GOOD_EDITORIAL = {"lead": "Сервис для детей. Понятный и простой.", "pros": ["Просто"], "tradeoffs": ["Есть лимит"],
                  "verdict": "Подойдёт семье.", "faq": [{"q": "Сколько стоит?", "a": "5 долларов."}]}


def _w(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name) / "research" / "card-a" / "gemini-runs"
        self.run_dir = self.base / RUN
        self.trusted = mock.patch("research.source_materials.trusted_claim_ids",
                                  side_effect=lambda bundle, run_dir, loaded=None: ({"c1", "c2"}, []))
        self.trusted.start()
        self.sem = {"assessments": {"c1": {"verdict": "entailed"}, "c2": {"verdict": "entailed"}}}
        self.make()

    def tearDown(self):
        self.trusted.stop()
        self._tmp.cleanup()

    def make(self, *, dossier=True, bundle=True, sem=True):
        d = self.run_dir
        if dossier:
            _w(d / "stage4-dossier.json", {"schema_version": 1, "item": {"name": "Тест", "slug": "card-a"}})
        if bundle is True:
            _w(d / "evidence-store-bundle.json", {"schema_version": 1, "claims": CLAIMS, "sources": [], "evidence": []})
        elif isinstance(bundle, str):
            _w(d / "evidence-store-bundle.json", bundle)
        if sem is True:
            _w(d / "semantic-assessments.json", self.sem)
        elif isinstance(sem, str):
            _w(d / "semantic-assessments.json", sem)

    def code_of(self, run_id=RUN):
        with self.assertRaises(ew.EditorialRetryError) as cm:
            ew.retry_preflight(self.run_dir, run_id)
        return cm.exception.code

    def test_valid_run_returns_confirmed_claims(self):
        out = ew.retry_preflight(self.run_dir, RUN)
        self.assertEqual(out["confirmed_claim_ids"], ["c1", "c2"])

    def test_missing_bundle(self):
        (self.run_dir / "evidence-store-bundle.json").unlink()
        self.make(bundle=False)
        self.assertEqual(self.code_of(), "ARTIFACT_MISSING")

    def test_missing_semantic_assessments(self):
        (self.run_dir / "semantic-assessments.json").unlink()
        self.make(sem=False)
        self.assertEqual(self.code_of(), "ARTIFACT_MISSING")

    def test_broken_json_is_unreadable(self):
        self.make(bundle="{broken")
        self.assertEqual(self.code_of(), "ARTIFACT_UNREADABLE")

    def test_incompatible_schema_claims(self):
        _w(self.run_dir / "evidence-store-bundle.json", {"schema_version": 1, "claims": "not-a-list", "sources": []})
        self.assertEqual(self.code_of(), "SCHEMA_INCOMPATIBLE")

    def test_run_id_mismatch(self):
        self.assertEqual(self.code_of(run_id="OTHER-RUN"), "RUN_ID_MISMATCH")

    def test_mixed_runs_in_draft_report(self):
        _w(self.run_dir / "draft-report.json", {"runId": "OTHER-RUN"})
        self.assertEqual(self.code_of(), "MIXED_RUNS")

    def test_mixed_runs_in_bundle(self):
        _w(self.run_dir / "evidence-store-bundle.json", {"schema_version": 1, "run_id": "OTHER-RUN", "claims": CLAIMS, "sources": [], "evidence": []})
        self.assertEqual(self.code_of(), "MIXED_RUNS")

    def test_not_confirmed_verdicts_are_refused(self):
        for verdict in ("assessment_failed", "pending", "inconclusive", "insufficient", "contradicted"):
            with self.subTest(verdict=verdict):
                self.sem = {"assessments": {"c1": {"verdict": verdict}, "c2": {"verdict": verdict}}}
                self.make()
                self.assertEqual(self.code_of(), "NO_CONFIRMED_CLAIMS")

    def test_entailed_but_untrusted_claim_is_not_confirmed(self):
        self.trusted.stop()
        with mock.patch("research.source_materials.trusted_claim_ids", return_value=({"c2"}, [])):
            self.assertEqual(ew.retry_preflight(self.run_dir, RUN)["confirmed_claim_ids"], ["c2"])
        self.trusted.start()

    def test_missing_run_dir(self):
        with self.assertRaises(ew.EditorialRetryError) as cm:
            ew.retry_preflight(self.base / "nope", "nope")
        self.assertEqual(cm.exception.code, "ARTIFACT_MISSING")


class WriterFailureTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self._tmp.name) / RUN
        self.run_dir.mkdir()
        self.old = json.dumps({"run_id": RUN, "lead": "Прежний корректный текст."}, ensure_ascii=False)
        (self.run_dir / "editorial.json").write_text(self.old, encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_unparseable_model_answer_raises_parse_error(self):
        with mock.patch.object(ew, "generate_content", return_value={"text": "не json", "model": "m"}) as gen:
            with self.assertRaises(ew.EditorialParseError):
                ew.write_editorial(self.run_dir, [dict(CLAIMS[0])], "Тест", 0, "2026-12-29")
        self.assertEqual(gen.call_count, 2)
        self.assertEqual((self.run_dir / "editorial.json").read_text(encoding="utf-8"), self.old)

    def test_write_failure_keeps_previous_editorial(self):
        ok = {"text": json.dumps(GOOD_EDITORIAL, ensure_ascii=False), "model": "m"}
        with mock.patch.object(ew, "generate_content", return_value=ok), \
                mock.patch("research.editorial_writer.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(ew.EditorialWriteError):
                ew.write_editorial(self.run_dir, [dict(CLAIMS[0])], "Тест", 0, "2026-12-29")
        self.assertEqual((self.run_dir / "editorial.json").read_text(encoding="utf-8"), self.old)

    def test_successful_generation_sets_run_id(self):
        ok = {"text": json.dumps(GOOD_EDITORIAL, ensure_ascii=False), "model": "m"}
        with mock.patch.object(ew, "generate_content", return_value=ok):
            data = ew.write_editorial(self.run_dir, [dict(CLAIMS[0])], "Тест", 0, "2026-12-29")
        self.assertEqual(data["run_id"], RUN)
        saved = json.loads((self.run_dir / "editorial.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["run_id"], RUN)
        self.assertFalse((self.run_dir / "editorial.json.tmp").exists())


class EntryPointTest(unittest.TestCase):
    """Реальная точка входа `python -m research.editorial_writer <slug> <run_id> --preflight`."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args):
        env = {**os.environ, "MC_DATA": str(self.data), "PYTHONPATH": str(ROOT)}
        return subprocess.run([sys.executable, "-m", "research.editorial_writer", *args],
                              cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=120)

    def test_preflight_refuses_missing_artifacts_with_code_and_exit_5(self):
        run_dir = self.data / "research" / "card-a" / "gemini-runs" / RUN
        run_dir.mkdir(parents=True)
        before = sorted(p.name for p in run_dir.iterdir())
        r = self.run_cli("card-a", RUN, "--preflight")
        self.assertEqual(r.returncode, 5, r.stderr)
        self.assertIn("EDITORIAL_RETRY_PREFLIGHT_FAILED ARTIFACT_MISSING", r.stderr)
        self.assertEqual(sorted(p.name for p in run_dir.iterdir()), before)

    def test_missing_run_id_is_rejected(self):
        r = self.run_cli("card-a")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("explicit run_id required", r.stderr)


if __name__ == "__main__":
    unittest.main()
