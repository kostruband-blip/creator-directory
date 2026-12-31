"""Контракт run_id, раздельных статусов Use Case Agent и editorial (PR-171 follow-up)."""
import ast
import io
import json
import os
import pathlib
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_use_cases_fn(data_root):
    """Извлекает _load_use_cases из build-full-cards.py без запуска всего скрипта."""
    src = (ROOT / "scripts" / "build-full-cards.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef)
             and n.name in ("_load_use_cases", "_load_use_cases_status", "_reject_use_cases")]
    nodes += [n for n in tree.body if isinstance(n, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id.startswith("USE_CASES_") for t in n.targets)]
    mod = ast.Module(body=nodes, type_ignores=[])
    ns = {"json": __import__("json"), "sys": __import__("sys"),
          "mc_data": lambda: pathlib.Path(data_root)}
    exec(compile(mod, "build-full-cards.py", "exec"), ns)
    return ns["_load_use_cases"]


class RunIdStrictTests(unittest.TestCase):
    RUN = "20261228-213412-599956"

    def _write(self, root, payload_text):
        d = pathlib.Path(root) / "research" / "s1" / "gemini-runs" / self.RUN
        d.mkdir(parents=True)
        (d / "use-cases.json").write_text(payload_text, encoding="utf-8")

    def _load(self, root):
        buf = io.StringIO()
        with redirect_stderr(buf):
            out = _load_use_cases_fn(root)("s1", self.RUN)
        return out, buf.getvalue()

    def test_matching_run_id_accepted(self):
        with tempfile.TemporaryDirectory() as root:
            self._write(root, json.dumps({"run_id": self.RUN, "use_cases": [{"problem": "p"}]}))
            out, _ = self._load(root)
            self.assertEqual(len(out["use_cases"]), 1)

    def test_other_run_id_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            self._write(root, json.dumps({"run_id": "OTHER", "use_cases": [{"problem": "p"}]}))
            out, err = self._load(root)
            self.assertEqual(out["use_cases"], [])
            self.assertIn("RUN_ID_MISMATCH", err)

    def test_missing_null_empty_numeric_run_id_rejected(self):
        for bad in ({"use_cases": [{"problem": "p"}]}, {"run_id": None, "use_cases": [{"problem": "p"}]},
                    {"run_id": "", "use_cases": [{"problem": "p"}]}, {"run_id": 123, "use_cases": [{"problem": "p"}]}):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as root:
                self._write(root, json.dumps(bad))
                out, err = self._load(root)
                self.assertEqual(out["use_cases"], [])
                self.assertIn("MISSING_OR_INVALID_RUN_ID", err)

    def test_corrupt_json_is_safe_refusal(self):
        with tempfile.TemporaryDirectory() as root:
            self._write(root, "{not json")
            out, err = self._load(root)
            self.assertEqual(out["use_cases"], [])
            self.assertIn("CORRUPT_JSON", err)

    def test_missing_file_is_empty_without_error(self):
        with tempfile.TemporaryDirectory() as root:
            out, err = self._load(root)
            self.assertEqual(out, {"use_cases": [], "alternatives": []})
            self.assertEqual(err, "")


class UseCaseStatusTests(unittest.TestCase):
    def setUp(self):
        from research import use_case_status as m
        self.m = m

    def test_none_and_wrong_run_not_evaluated(self):
        self.assertEqual(self.m.summarize_research(None, "r1")["status"], "not_evaluated")
        self.assertEqual(self.m.summarize_research({"run_id": "r2", "use_cases": []}, "r1")["status"], "not_evaluated")

    def test_no_supported_is_insufficient_not_success(self):
        out = self.m.summarize_research({"run_id": "r1", "use_cases": [{"evidence_status": "partial", "missing_evidence": ["x"]}]}, "r1")
        self.assertEqual(out["status"], "insufficient")
        self.assertEqual(out["partial_workflow_count"], 1)

    def test_partial_when_some_supported_and_some_partial(self):
        out = self.m.summarize_research({"run_id": "r1", "use_cases": [
            {"evidence_status": "supported", "missing_evidence": []},
            {"evidence_status": "partial", "missing_evidence": ["partial_workflow_1_of_3"]}]}, "r1")
        self.assertEqual(out["status"], "partial")
        self.assertEqual((out["supported_workflow_count"], out["partial_workflow_count"]), (1, 1))

    def test_supported_with_gap_marker_is_not_counted_as_supported(self):
        out = self.m.summarize_research({"run_id": "r1", "use_cases": [
            {"evidence_status": "supported", "missing_evidence": ["step_not_supported:x"]}]}, "r1")
        self.assertEqual(out["supported_workflow_count"], 0)
        self.assertEqual(out["status"], "insufficient")

    def test_complete_only_when_all_supported(self):
        out = self.m.summarize_research({"run_id": "r1", "use_cases": [
            {"evidence_status": "supported", "missing_evidence": []}]}, "r1")
        self.assertEqual(out["status"], "complete")

    def test_record_execution_failure_keeps_research_failed_and_other_cards(self):
        with tempfile.TemporaryDirectory() as root:
            root = pathlib.Path(root)
            status = root / "use-case-stage-status.json"
            self.m.init_statuses(status, ["a", "b"])
            self.m.record(status, "a", 3, root)
            data = json.loads(status.read_text(encoding="utf-8"))
            self.assertEqual(data["schema_version"], "2")
            self.assertEqual(data["cards"]["a"]["execution"]["status"], "failed")
            self.assertEqual(data["cards"]["a"]["execution"]["exit_code"], 3)
            self.assertEqual(data["cards"]["a"]["research"]["status"], "failed")
            self.assertEqual(data["cards"]["b"]["execution"]["status"], "not_started")

    def test_record_success_without_run_is_not_evaluated_not_ok(self):
        with tempfile.TemporaryDirectory() as root:
            root = pathlib.Path(root)
            status = root / "s.json"
            self.m.record(status, "a", 0, root)
            entry = json.loads(status.read_text(encoding="utf-8"))["cards"]["a"]
            self.assertEqual(entry["execution"]["status"], "succeeded")
            self.assertEqual(entry["research"]["status"], "not_evaluated")


class ExactRunIdStatusTests(unittest.TestCase):
    """Статус use_case_status пишется строго по переданному run_id, а не по «последнему» каталогу."""
    OLD = "20261228-100000-000001"
    NEW = "20261228-200000-000002"

    def setUp(self):
        from research import use_case_status as m
        self.m = m
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.status = self.root / "use-case-stage-status.json"

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, run_id, payload_text, bundle=True):
        d = self.root / "research" / "s1" / "gemini-runs" / run_id
        d.mkdir(parents=True, exist_ok=True)
        if bundle:
            (d / "evidence-store-bundle.json").write_text("{}", encoding="utf-8")
        if payload_text is not None:
            (d / "use-cases.json").write_text(payload_text, encoding="utf-8")

    def _entry(self):
        return json.loads(self.status.read_text(encoding="utf-8"))["cards"]["s1"]

    def test_status_written_for_first_run_even_if_newer_run_appears_before_record(self):
        complete = json.dumps({"run_id": self.OLD, "use_cases": [{"evidence_status": "supported", "missing_evidence": []}]})
        self._run(self.OLD, complete)
        self.m.init_statuses(self.status, ["s1"])
        # Более новый запуск появляется до record(): статус не должен переключиться на него.
        newer = json.dumps({"run_id": self.NEW, "use_cases": []})
        self._run(self.NEW, newer)
        self.m.record(self.status, "s1", 0, self.root, self.OLD)
        entry = self._entry()
        self.assertEqual(entry["research"]["run_id"], self.OLD)
        self.assertEqual(entry["research"]["status"], "complete")
        self.assertEqual(entry["research"]["supported_workflow_count"], 1)

    def test_no_run_id_reported_is_not_evaluated(self):
        self._run(self.OLD, json.dumps({"run_id": self.OLD, "use_cases": []}))
        self.m.record(self.status, "s1", 0, self.root, None)
        self.assertEqual(self._entry()["research"]["status"], "not_evaluated")

    def test_run_id_payload_mismatch_is_not_evaluated(self):
        self._run(self.OLD, json.dumps({"run_id": self.NEW, "use_cases": [{"evidence_status": "supported", "missing_evidence": []}]}))
        self.m.record(self.status, "s1", 0, self.root, self.OLD)
        self.assertEqual(self._entry()["research"]["status"], "not_evaluated")

    def test_corrupt_json_is_not_evaluated(self):
        self._run(self.OLD, "{broken")
        self.m.record(self.status, "s1", 0, self.root, self.OLD)
        self.assertEqual(self._entry()["research"]["status"], "not_evaluated")

    def test_missing_use_cases_file_is_not_evaluated(self):
        self._run(self.OLD, None)
        self.m.record(self.status, "s1", 0, self.root, self.OLD)
        self.assertEqual(self._entry()["research"]["status"], "not_evaluated")

    def test_latest_selection_removed(self):
        self.assertFalse(hasattr(self.m, "_latest_run_id"))
        self.assertFalse(hasattr(self.m, "research_for_slug"))


class UcRunIdChainTests(unittest.TestCase):
    """Сквозная передача UC_RUN_ID: печать агента -> разбор -> запись статуса именно этого запуска."""
    RUN = "20261228-100000-000001"

    def setUp(self):
        from research import use_case_status as m
        from research import use_case_agent as agent
        self.m, self.agent = m, agent
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_print_parse_record_chain_writes_status_for_this_run(self):
        from contextlib import redirect_stdout
        d = self.root / "research" / "s1" / "gemini-runs" / self.RUN
        d.mkdir(parents=True)
        (d / "use-cases.json").write_text(json.dumps({"run_id": self.RUN, "use_cases": [
            {"evidence_status": "supported", "missing_evidence": []}]}), encoding="utf-8")
        out = io.StringIO()
        with mock.patch.object(self.agent, "run_for_slug", return_value={"slug": "s1", "run_id": self.RUN}), redirect_stdout(out):
            self.assertEqual(self.agent.main(["s1"]), 0)
        run_id = self.m.extract_run_id(out.getvalue())
        self.assertEqual(run_id, self.RUN)
        status = self.root / "use-case-stage-status.json"
        self.m.init_statuses(status, ["s1"])
        self.m.record(status, "s1", 0, self.root, run_id)
        entry = json.loads(status.read_text(encoding="utf-8"))["cards"]["s1"]
        self.assertEqual(entry["research"]["run_id"], self.RUN)
        self.assertEqual(entry["research"]["status"], "complete")

    def test_no_run_result_prints_nothing_and_extracts_empty(self):
        from contextlib import redirect_stdout
        out = io.StringIO()
        with mock.patch.object(self.agent, "run_for_slug", return_value={"slug": "s1", "status": "no_bundle"}), redirect_stdout(out):
            self.agent.main(["s1"])
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(self.m.extract_run_id(out.getvalue()), "")

    def test_extraction_cases(self):
        cases = {
            "absent": ("some log line\n", ""),
            "empty_value": ("UC_RUN_ID=\n", ""),
            "duplicate_identical": (f"UC_RUN_ID={self.RUN}\nUC_RUN_ID={self.RUN}\n", self.RUN),
            "duplicate_conflicting": (f"UC_RUN_ID={self.RUN}\nUC_RUN_ID=20261229-000000-000009\n", ""),
            "invalid_format": ("UC_RUN_ID=../../etc\n", ""),
            "invalid_with_space": ("UC_RUN_ID=a b\n", ""),
            "valid_single": (f"x\nUC_RUN_ID={self.RUN}\ny\n", self.RUN),
        }
        for name, (text, expected) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(self.m.extract_run_id(text), expected)

    def test_run_batch_extraction_command_matches_helper(self):
        # Та же команда, что в scripts/run-batch.sh: printf | python -m ... extract-run-id
        import subprocess, sys
        text = f"log\nUC_RUN_ID={self.RUN}\n"
        r = subprocess.run([sys.executable, "-u", "-m", "research.use_case_status", "extract-run-id"],
                           input=text, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), self.RUN)

    def test_invalid_run_id_and_slug_never_leave_archive(self):
        for bad_run in ["../x", "a/b", "a\\b", "..", "", "x\ny", ".hidden"]:
            with self.subTest(run_id=bad_run):
                out = self.m.research_for_run("s1", bad_run, self.root)
                self.assertEqual(out["status"], "not_evaluated")
        out = self.m.research_for_run("../s1", self.RUN, self.root)
        self.assertEqual(out["status"], "not_evaluated")


class EditorialContractTests(unittest.TestCase):
    RUN = "20261228-213412-599956"

    def _run(self, root, use_cases):
        from research import editorial_writer as ew
        run_dir = pathlib.Path(root) / self.RUN
        run_dir.mkdir(parents=True)
        reply = {"lead": "Сервис помогает семье.", "pros": ["Просто"], "tradeoffs": ["Есть лимит"],
                 "verdict": "Подходит.", "faq": [{"q": "Цена?", "a": "Есть бесплатный план."}, {"q": "Возраст?", "a": "С 5 лет."}]}
        fake = {"text": json.dumps(reply, ensure_ascii=False), "model": "fake"}
        claims = [{"id": "c1", "category": "pricing", "statement": "Есть бесплатный план"}]
        with mock.patch.object(ew, "generate_content", return_value=fake):
            ew.write_editorial(run_dir, claims, "Item", 2, "2026-12-28", use_cases)
        return json.loads((run_dir / "editorial.json").read_text(encoding="utf-8")), run_dir

    def test_no_verified_steps_no_reassurance_phrase(self):
        with tempfile.TemporaryDirectory() as root:
            data, run_dir = self._run(root, {"run_id": self.RUN, "use_cases": [{"evidence_status": "partial"}]})
            self.assertNotIn("сверен", data["disclosure"].lower())
            self.assertIn("Подтверждённых шагов сценариев нет", data["disclosure"])
            self.assertEqual(data["run_id"], self.RUN)
            self.assertFalse((run_dir / "editorial.json.tmp").exists())

    def test_steps_from_other_run_are_ignored(self):
        with tempfile.TemporaryDirectory() as root:
            data, _ = self._run(root, {"run_id": "OTHER", "use_cases": [
                {"evidence_status": "supported", "missing_evidence": [], "workflow": ["a"], "problem": "p"}]})
            self.assertEqual(data["verified_workflow_steps"], 0)

    def test_no_humanization_status_written_by_writer(self):
        with tempfile.TemporaryDirectory() as root:
            data, _ = self._run(root, None)
            self.assertNotIn("humanization_status", data)

    def test_cli_requires_explicit_run_id(self):
        import subprocess, sys
        r = subprocess.run([sys.executable, "-m", "research.editorial_writer", "s1"], cwd=ROOT,
                           capture_output=True, text=True, env=dict(os.environ, MC_DATA=tempfile.mkdtemp()))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("explicit run_id required", r.stderr)


if __name__ == "__main__":
    unittest.main()
