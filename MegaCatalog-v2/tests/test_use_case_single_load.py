"""run_for_slug: source-materials текущего run_id загружаются и проверяются один раз."""
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from research import source_materials, use_case_agent


def _make_run(root: pathlib.Path) -> pathlib.Path:
    run = root / "research" / "demo-item" / "gemini-runs" / "20261229-100000-000001"
    run.mkdir(parents=True)
    (run / "evidence-store-bundle.json").write_text(json.dumps({
        "itemName": "Demo", "sources": [], "claims": [], "evidence": [],
    }), encoding="utf-8")
    # Материал без проверяемого raw_http: отбрасывается с причиной, страниц нет,
    # поэтому run_for_slug завершается до любого вызова модели.
    (run / "source-materials.json").write_text(json.dumps([{
        "url": "https://example.test/a", "requested_url": "https://example.test/a",
        "final_url": "https://example.test/a", "text": "x" * 500, "usable": True,
        "request_id": "r1", "run_id": run.name,
        "raw_http": {"request_id": "r1", "sha256": "0" * 64, "body_file": "missing.body"},
    }]), encoding="utf-8")
    return run


class SingleLoadTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.run = _make_run(self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def test_run_for_slug_loads_run_materials_exactly_once(self):
        real = source_materials.load_run_materials
        calls = []

        def counting(run_dir):
            calls.append(pathlib.Path(run_dir).name)
            return real(run_dir)

        with mock.patch.dict(os.environ, {"MC_DATA": str(self.root)}), \
             mock.patch("scripts.schema_version.validate_artifact_version", lambda *a, **k: None), \
             mock.patch.object(source_materials, "load_run_materials", side_effect=counting):
            result = use_case_agent.run_for_slug("demo-item")

        self.assertEqual(calls, [self.run.name], "load_run_materials must run once per run_id")
        self.assertEqual(result.get("run_id"), self.run.name)
        payload = json.loads((self.run / "use-cases.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["run_id"], self.run.name)
        self.assertEqual(payload["use_cases"], [])

    def test_trusted_claim_ids_reuses_preloaded_result(self):
        loaded = source_materials.load_run_materials(self.run)
        with mock.patch.object(source_materials, "load_run_materials",
                               side_effect=AssertionError("must not reload")):
            trusted, diag = source_materials.trusted_claim_ids({"claims": []}, self.run, loaded=loaded)
        self.assertEqual(set(trusted), set())

    def test_pages_from_saved_run_reuses_preloaded_result(self):
        loaded = source_materials.load_run_materials(self.run)
        with mock.patch.object(source_materials, "load_run_materials",
                               side_effect=AssertionError("must not reload")):
            pages, diag = use_case_agent._pages_from_saved_run(self.run, loaded=loaded)
        self.assertEqual(pages, [])
        self.assertEqual(diag["materials_loaded"], len(loaded[0]))
        self.assertEqual(diag["rejected"], loaded[1])

    def test_default_call_without_loaded_still_works(self):
        trusted, _ = source_materials.trusted_claim_ids({"claims": []}, self.run)
        pages, _ = use_case_agent._pages_from_saved_run(self.run)
        self.assertEqual(set(trusted), set())
        self.assertEqual(pages, [])


if __name__ == "__main__":
    unittest.main()
