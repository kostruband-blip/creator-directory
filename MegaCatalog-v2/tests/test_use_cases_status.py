"""_load_use_cases_status: статусы loaded / missing / rejected, fail-closed."""
import ast
import io
import json
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stderr

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUN = "20261229-213000-000111"
OTHER = "20261229-200000-000222"


def _load_ns(data_root):
    """Извлекает константы и функции use-cases из build-full-cards.py без запуска всего скрипта."""
    src = (ROOT / "scripts" / "build-full-cards.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    wanted = {"_load_use_cases_status", "_load_use_cases", "_reject_use_cases"}
    nodes = []
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and n.name in wanted:
            nodes.append(n)
        elif isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id.startswith("USE_CASES_") for t in n.targets
        ):
            nodes.append(n)
    mod = ast.Module(body=nodes, type_ignores=[])
    ns = {"json": json, "sys": sys, "mc_data": lambda: pathlib.Path(data_root)}
    exec(compile(mod, "build-full-cards.py", "exec"), ns)
    return ns


def _load_status_fn(data_root):
    ns = _load_ns(data_root)
    return ns["_load_use_cases_status"], ns["_load_use_cases"]


class UseCasesStatusTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.fn, self.legacy = _load_status_fn(self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, run_dir, payload_text):
        d = self.root / "research" / "s1" / "gemini-runs" / run_dir
        d.mkdir(parents=True, exist_ok=True)
        (d / "use-cases.json").write_text(payload_text, encoding="utf-8")

    def _call(self, run_id):
        buf = io.StringIO()
        with redirect_stderr(buf):
            payload, status, reason = self.fn("s1", run_id)
        return payload, status, reason, buf.getvalue()

    def test_loaded_when_file_run_id_matches(self):
        self._write(RUN, json.dumps({"run_id": RUN, "use_cases": [{"problem": "p"}]}))
        payload, status, reason, err = self._call(RUN)
        self.assertEqual(status, "loaded")
        self.assertEqual(reason, "OK")
        self.assertEqual(len(payload["use_cases"]), 1)
        self.assertEqual(err, "")

    def test_missing_when_file_absent_is_empty_and_silent(self):
        payload, status, reason, err = self._call(RUN)
        self.assertEqual(status, "missing")
        self.assertEqual(reason, "FILE_MISSING")
        self.assertEqual(payload, {"use_cases": [], "alternatives": []})
        self.assertEqual(err, "")

    def test_rejected_on_run_id_mismatch_fail_closed(self):
        self._write(RUN, json.dumps({"run_id": OTHER, "use_cases": [{"problem": "p"}]}))
        payload, status, reason, err = self._call(RUN)
        self.assertEqual(status, "rejected")
        self.assertIn("RUN_ID_MISMATCH", reason)
        self.assertEqual(payload["use_cases"], [])
        self.assertIn("RUN_ID_MISMATCH", err)

    def test_rejected_when_card_run_id_missing(self):
        self._write(RUN, json.dumps({"run_id": RUN, "use_cases": [{"problem": "p"}]}))
        for bad in (None, "", "   ", 123):
            with self.subTest(card_run_id=bad):
                payload, status, reason, err = self._call(bad)
                self.assertEqual(status, "rejected")
                self.assertIn("MISSING_OR_INVALID_RUN_ID", reason)
                self.assertEqual(payload["use_cases"], [])

    def test_rejected_when_file_run_id_missing_or_corrupt(self):
        self._write(RUN, json.dumps({"use_cases": [{"problem": "p"}]}))
        _, status, reason, _ = self._call(RUN)
        self.assertEqual((status, "MISSING_OR_INVALID_RUN_ID" in reason), ("rejected", True))
        self._write(RUN, "{broken")
        payload, status, reason, _ = self._call(RUN)
        self.assertEqual(status, "rejected")
        self.assertIn("CORRUPT_JSON", reason)
        self.assertEqual(payload["use_cases"], [])

    def test_legacy_wrapper_keeps_payload_contract(self):
        self._write(RUN, json.dumps({"run_id": RUN, "use_cases": [{"problem": "p"}]}))
        out = self.legacy("s1", RUN)
        self.assertEqual(len(out["use_cases"]), 1)
        self.assertEqual(self.legacy("s1", OTHER), {"use_cases": [], "alternatives": []})


class UseCasesDiagnosticsTests(unittest.TestCase):
    """USE_CASES_REJECTED пишет reason и file_run_id в диагностику; публикация не меняется."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.ns = _load_ns(self.root)
        self.fn = self.ns["_load_use_cases_status"]

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, run_dir, payload_text):
        d = self.root / "research" / "s1" / "gemini-runs" / run_dir
        d.mkdir(parents=True, exist_ok=True)
        (d / "use-cases.json").write_text(payload_text, encoding="utf-8")

    def _call(self, run_id):
        buf = io.StringIO()
        with redirect_stderr(buf):
            payload, status, reason = self.fn("s1", run_id)
        return payload, status, reason, buf.getvalue()

    def test_run_id_mismatch_records_file_run_id_and_reason(self):
        self._write(RUN, json.dumps({"run_id": OTHER, "use_cases": [{"problem": "p"}]}))
        payload, status, reason, err = self._call(RUN)
        diag = self.ns["USE_CASES_DIAGNOSTICS"]
        self.assertEqual(len(diag), 1)
        self.assertEqual(diag[0]["file_run_id"], OTHER)
        self.assertEqual(diag[0]["card_run_id"], RUN)
        self.assertEqual(diag[0]["reason"], reason)
        self.assertIn("RUN_ID_MISMATCH", diag[0]["reason"])
        self.assertEqual(diag[0]["use_cases_status"], "rejected")
        # Публикация: набор пуст, лог-строка прежняя.
        self.assertEqual(payload["use_cases"], [])
        self.assertIn("USE_CASES_REJECTED s1: reason=RUN_ID_MISMATCH", err)

    def test_corrupt_json_records_reason_without_file_run_id(self):
        self._write(RUN, "{broken")
        _, status, reason, _ = self._call(RUN)
        diag = self.ns["USE_CASES_DIAGNOSTICS"]
        self.assertEqual(len(diag), 1)
        self.assertIsNone(diag[0]["file_run_id"])
        self.assertIn("CORRUPT_JSON", diag[0]["reason"])
        self.assertEqual(status, "rejected")

    def test_file_run_id_missing_records_reason_with_null_file_run_id(self):
        self._write(RUN, json.dumps({"use_cases": [{"problem": "p"}]}))
        self._call(RUN)
        diag = self.ns["USE_CASES_DIAGNOSTICS"]
        self.assertEqual(len(diag), 1)
        self.assertIsNone(diag[0]["file_run_id"])
        self.assertIn("MISSING_OR_INVALID_RUN_ID", diag[0]["reason"])

    def test_loaded_and_missing_are_not_recorded_as_rejected(self):
        self._write(RUN, json.dumps({"run_id": RUN, "use_cases": [{"problem": "p"}]}))
        self._call(RUN)
        self._call(OTHER)  # файла нет -> missing
        self.assertEqual(self.ns["USE_CASES_DIAGNOSTICS"], [])

    def test_publication_rule_unchanged_empty_set_for_rejected(self):
        self._write(RUN, json.dumps({"run_id": OTHER, "use_cases": [{"problem": "p"}]}))
        payload, status, _, _ = self._call(RUN)
        self.assertEqual(payload, {"use_cases": [], "alternatives": []})
        self.assertEqual(status, "rejected")


if __name__ == "__main__":
    unittest.main()
