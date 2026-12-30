"""Фиксы по разбору прогона kids-4-grow-09 (без сети, без реальных моделей).

(а) semantic_verifier: батч без вердикта (включая битый JSON -> {}) получает
    ровно один дозапрос для пропущенных claim группами <= 5; повторный пропуск
    остаётся no_verdict_in_chunk (fail-closed, без фиктивных entailed).
(б) gemini_pipeline: битая строка discovery-urls.jsonl не роняет
    _status_count_in_jsonl(); необработанное исключение process_one() пишет
    pipeline-error.json в каталог запуска.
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
from research import gemini_pipeline as gp  # noqa: E402
from research import semantic_verifier as sv  # noqa: E402


def _reply(payload):
    return {"text": payload, "model": "test-model"}


def _results(*ids, verdict="entailed"):
    return json.dumps({"results": [{"id": i, "verdict": verdict, "reason": "ok"} for i in ids]})


class SemanticVerifierRetryTests(unittest.TestCase):
    def _run(self, n_claims, replies):
        """Прогон verify_run_dir на n_claims claim с заранее заданными ответами модели."""
        claims = [
            {"id": f"c{i}", "category": "capability", "statement": f"Tool {'abcdefghijklmnopqrstuvwxyz'[i - 1]} exists",
             "evidenceIds": ["e1"]}
            for i in range(1, n_claims + 1)
        ]
        bundle = {"sources": [], "evidence": [{"id": "e1", "excerpt": "Tool exists for every i."}],
                  "claims": claims}
        with tempfile.TemporaryDirectory() as d:
            run_dir = Path(d) / "slug" / "gemini-runs" / "run1"
            run_dir.mkdir(parents=True)
            (run_dir / "evidence-store-bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
            with mock.patch("research.source_materials.trusted_claim_ids",
                            return_value=({c["id"] for c in claims}, [])), \
                 mock.patch("scripts.schema_version.validate_artifact_version"), \
                 mock.patch.object(sv, "generate_content", side_effect=replies) as gen:
                with contextlib.redirect_stdout(io.StringIO()):
                    out = sv.verify_run_dir(run_dir)
                saved = json.loads(Path(out).read_text(encoding="utf-8"))
        return saved, gen

    def test_broken_batch_json_retried_once_in_one_group(self):
        # Батч вернул битый JSON -> _parse_results -> {}; дозапрос по 3 id = одна группа.
        saved, gen = self._run(3, [_reply("{not json"), _reply(_results("c1", "c2", "c3"))])
        self.assertEqual(gen.call_count, 2)
        retry_prompt = gen.call_args_list[1].args[0]
        self.assertIn('Required claim ids: return exactly one result for each of these ids: ["c1", "c2", "c3"]',
                      retry_prompt)
        self.assertEqual({k: v["verdict"] for k, v in saved["assessments"].items()},
                         {"c1": "entailed", "c2": "entailed", "c3": "entailed"})
        self.assertEqual(saved["diagnostics"], {})

    def test_retry_only_for_missing_and_repeated_miss_stays_no_verdict(self):
        # Батч вернул c1; дозапрос тоже вернул только c1 -> c2, c3 остаются без вердикта.
        saved, gen = self._run(3, [_reply(_results("c1")), _reply(_results("c1", "c2"))])
        self.assertEqual(gen.call_count, 2)
        retry_prompt = gen.call_args_list[1].args[0]
        self.assertIn('["c2", "c3"]', retry_prompt)  # в дозапрос ушли только пропущенные
        self.assertNotIn('"c1"]', retry_prompt.split("Required claim ids")[1])
        self.assertEqual(set(saved["assessments"]), {"c1", "c2"})
        self.assertEqual(saved["diagnostics"]["c3"]["status"], "assessment_failed")
        self.assertEqual(saved["diagnostics"]["c3"]["reason"], "no_verdict_in_chunk")
        self.assertEqual(saved["diagnostics"]["c3"]["initial_cause"], "missing_id_in_chunk")
        self.assertEqual(saved["diagnostics"]["c3"]["retry_cause"], "retry_missing_id")
        self.assertNotIn("c3", saved["assessments"])  # без фиктивного entailed

    def test_retry_groups_are_at_most_five(self):
        # CHUNK_SIZE=9 claim, батч пустой -> дозапрос группами 5 и 4 (ровно 2 вызова сверх батча).
        replies = [_reply("{broken")] + [_reply(_results(*[f"c{i}" for i in range(1, 6)])),
                                         _reply(_results("c6", "c7", "c8", "c9"))]
        saved, gen = self._run(9, replies)
        self.assertEqual(gen.call_count, 3)
        for call in gen.call_args_list[1:]:
            ids = json.loads(call.args[0].split("ids: ")[-1])
            self.assertLessEqual(len(ids), 5)
        self.assertEqual(len(saved["assessments"]), 9)

    def test_single_claim_chunk_is_not_retried(self):
        saved, gen = self._run(1, [_reply("{broken")])
        self.assertEqual(gen.call_count, 1)
        self.assertEqual(saved["diagnostics"]["c1"]["reason"], "no_verdict_in_chunk")

    def test_retry_failure_is_fail_closed(self):
        # Дозапрос упал исключением: прогон не падает, claim без вердикта.
        replies = [_reply("{broken"), RuntimeError("quota")]
        saved, gen = self._run(2, replies)
        self.assertEqual(saved["assessments"], {})
        self.assertEqual(saved["diagnostics"]["c1"]["reason"], "no_verdict_in_chunk")
        self.assertEqual(saved["diagnostics"]["c2"]["reason"], "no_verdict_in_chunk")
        self.assertEqual(gen.call_count, 2)  # второго уровня нет

    def test_retry_exception_recorded_as_retry_cause(self):
        saved, gen = self._run(2, [_reply("{broken"), ConnectionError("boom")])
        self.assertEqual(gen.call_count, 2)
        self.assertEqual(saved["diagnostics"]["c1"]["retry_cause"], "retry_exception:ConnectionError")
        self.assertEqual(saved["diagnostics"]["c1"]["initial_cause"], "json_decode_error")

    def test_incomplete_retry_answer_does_not_trigger_second_level(self):
        # Батч: c1 ok, c2/c3 пропущены. Дозапрос вернул JSON без c3 -> второго уровня нет.
        saved, gen = self._run(3, [_reply(_results("c1")), _reply(_results("c2"))])
        self.assertEqual(gen.call_count, 2)
        self.assertEqual(set(saved["assessments"]), {"c1", "c2"})
        c3 = saved["diagnostics"]["c3"]
        self.assertEqual(c3["reason"], "no_verdict_in_chunk")
        self.assertEqual(c3["initial_cause"], "missing_id_in_chunk")
        self.assertEqual(c3["retry_cause"], "retry_missing_id")
        self.assertNotIn("c3", saved["assessments"])

    def test_initial_causes_are_distinguished(self):
        # c1 пропущен при валидном JSON батча -> missing_id_in_chunk;
        # батч с битым JSON -> json_decode_error. Дозапрос ни для кого не дал вердикт.
        saved_missing, _ = self._run(2, [_reply(_results("c2")), _reply("{broken")])
        self.assertEqual(saved_missing["diagnostics"]["c1"]["initial_cause"], "missing_id_in_chunk")
        self.assertEqual(saved_missing["diagnostics"]["c1"]["retry_cause"], "retry_json_decode_error")
        saved_broken, _ = self._run(2, [_reply("{broken"), _reply("{broken")])
        self.assertEqual(saved_broken["diagnostics"]["c1"]["initial_cause"], "json_decode_error")
        self.assertEqual(saved_broken["diagnostics"]["c1"]["retry_cause"], "retry_json_decode_error")
        for saved in (saved_missing, saved_broken):
            self.assertNotIn("c1", saved["assessments"])  # без фиктивного entailed
        self.assertEqual(saved_missing["assessments"]["c2"]["verdict"], "entailed")

    def test_single_claim_no_retry_keeps_initial_cause_only(self):
        saved, gen = self._run(1, [_reply("{broken")])
        self.assertEqual(gen.call_count, 1)
        diag = saved["diagnostics"]["c1"]
        self.assertEqual(diag["initial_cause"], "json_decode_error")
        self.assertNotIn("retry_cause", diag)


class PipelineRegistryAndErrorTests(unittest.TestCase):
    def test_broken_registry_line_is_skipped_with_stderr_note(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "discovery-urls.jsonl"
            path.write_text(
                json.dumps({"fetch_status": "not_selected"}) + "\n"
                + '{"fetch_status": "not_sel\n'
                + json.dumps({"fetch_status": "not_selected"}) + "\n"
                + json.dumps({"fetch_status": "fetched"}) + "\n",
                encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                count = gp._status_count_in_jsonl(path, "not_selected")
        self.assertEqual(count, 2)
        self.assertIn("REGISTRY_LINE_SKIPPED: discovery-urls.jsonl:2", err.getvalue())

    def test_process_one_exception_writes_pipeline_error_json(self):
        bad_doc = '{"a": 1, "b": "unterminated'
        exc = json.JSONDecodeError("Unterminated string", bad_doc, 6)
        item = {"candidate_id": "cand-1", "name": "Item",
                "discovered_data": {"source_record": {"id": "item1"}}}
        queue = mock.Mock()
        queue.claim_next.return_value = item
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(gp, "CandidateQueue", return_value=queue), \
                 mock.patch.object(gp, "app_data_root", return_value=Path(d)), \
                 mock.patch.object(gp, "_collect_candidate_urls", return_value=[]), \
                 mock.patch.object(gp, "_collect_run_pages", side_effect=exc), \
                 contextlib.redirect_stderr(io.StringIO()):
                rc = gp.process_one()
            self.assertEqual(rc, 1)
            files = list(Path(d).glob("item1/gemini-runs/*/pipeline-error.json"))
            self.assertEqual(len(files), 1)
            payload = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual(payload["stage"], "collect")
        self.assertEqual(payload["error_type"], "JSONDecodeError")
        self.assertEqual(payload["input_len"], len(bad_doc))
        self.assertEqual(payload["input_sha256"], __import__("hashlib").sha256(bad_doc.encode()).hexdigest())
        self.assertEqual((payload["lineno"], payload["colno"], payload["pos"]), (1, 7, 6))
        self.assertIn('"unterminated', payload["fragment"])  # фрагмент входа вокруг pos
        self.assertIn("Traceback", payload["traceback"])

    def test_registry_bad_line_does_not_drop_not_selected_count_in_process_one(self):
        # Реальный путь code-org: реестр с битой строкой, затем падение без страниц.
        def collect(item, record, root, run_id):
            (root / "discovery-urls.jsonl").write_text(
                json.dumps({"fetch_status": "not_selected"}) + "\n" + "{broken\n", encoding="utf-8")
            return [], None, [], {}
        item = {"candidate_id": "cand-2", "name": "Item",
                "discovered_data": {"source_record": {"id": "item2"}}}
        queue = mock.Mock()
        queue.claim_next.return_value = item
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(gp, "CandidateQueue", return_value=queue), \
                 mock.patch.object(gp, "app_data_root", return_value=Path(d)), \
                 mock.patch.object(gp, "_collect_candidate_urls", return_value=[]), \
                 mock.patch.object(gp, "_collect_run_pages", side_effect=collect), \
                 contextlib.redirect_stderr(io.StringIO()):
                rc = gp.process_one()
            self.assertEqual(rc, 1)
            (run_dir,) = list(Path(d).glob("item2/gemini-runs/*"))
            report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["fetch_summary"]["not_selected_candidates"], 1)
            payload = json.loads((run_dir / "pipeline-error.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["error_type"], "RuntimeError")
        self.assertEqual(payload["stage"], "collect")


if __name__ == "__main__":
    unittest.main()
