"""enqueue_batch.py: проверка датасета auto-approved, строгий флаг update, нормализация ключей.

Gemini и проба URL подменены (сети нет). Датасет и очередь — во временном каталоге.
"""
import contextlib
import io
import json
import os
import pathlib
import runpy
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]


class EnqueueDatasetTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self._tmp.name) / "data"
        self.exports = pathlib.Path(self._tmp.name) / "exports"
        (self.data / "discovery").mkdir(parents=True)
        self.exports.mkdir(parents=True)
        self.dataset = self.exports / "auto-approved-dataset.json"
        self.candidates = []

    def tearDown(self):
        self._tmp.cleanup()

    def _gemini(self, prompt, **kwargs):
        return {"text": json.dumps(self.candidates)}

    def _run(self, count=1):
        env = {"MC_DATA": str(self.data), "MC_EXPORTS_DIR": str(self.exports),
               "MC_COUNT": str(count), "MC_TOPIC": "kids apps"}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch("research.gemini_dispatcher.generate_content", side_effect=self._gemini), \
             mock.patch("scripts.pipeline_guards.probe_candidate_url", return_value=(True, "ok_2000")), \
             contextlib.redirect_stdout(out):
            runpy.run_path(str(ROOT / "scripts" / "enqueue_batch.py"), run_name="__enqueue_dataset_test__")
        queue_path = self.data / "discovery" / "queue.json"
        queue = json.loads(queue_path.read_text(encoding="utf-8")) if queue_path.exists() else None
        return queue, out.getvalue()

    def _slugs(self, queue):
        return [x["slug"] for x in queue["items"]] if queue else []

    def _cand(self, slug, **extra):
        return {"name": slug.replace("-", " ").title(), "slug": slug, "url": f"https://{slug}.example/", **extra}

    def _dataset(self, payload):
        self.dataset.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")

    # --- отсутствие файла: прежнее поведение
    def test_missing_dataset_keeps_previous_behaviour(self):
        self.candidates = [self._cand("fresh-app")]
        queue, out = self._run()
        self.assertEqual(self._slugs(queue), ["fresh-app"])
        self.assertIn("BATCH QUEUED: 1", out)

    # --- битый датасет: явная ошибка до любой записи очереди
    def test_broken_dataset_stops_step_with_explicit_error(self):
        self.candidates = [self._cand("fresh-app")]
        self._dataset("{broken")
        with self.assertRaises(SystemExit) as cm:
            self._run()
        self.assertEqual(cm.exception.code, 2)
        self.assertFalse((self.data / "discovery" / "queue.json").exists())

    def test_wrong_top_level_structure_stops_step(self):
        self.candidates = [self._cand("fresh-app")]
        self._dataset([{"slug": "fresh-app"}])
        with self.assertRaises(SystemExit):
            self._run()
        self.assertFalse((self.data / "discovery" / "queue.json").exists())

    # --- существующий slug без update отклоняется; со строгим update проходит дальше
    def test_existing_slug_without_operation_is_skipped_existing(self):
        self._dataset({"items": [{"slug": "fresh-app"}]})
        self.candidates = [self._cand("fresh-app"), self._cand("other-app")]
        queue, out = self._run(count=1)
        self.assertEqual(self._slugs(queue), ["other-app"])
        stats = json.loads(next(l for l in out.splitlines() if l.startswith("ENQUEUE_STATS: "))[len("ENQUEUE_STATS: "):])
        self.assertEqual(stats["skipped_existing"], 1)

    def test_non_exact_operation_values_are_rejected(self):
        for op in ("UPDATE", " update ", True):
            with self.subTest(op=op):
                self._dataset({"items": [{"slug": "fresh-app"}]})
                self.candidates = [self._cand("fresh-app", operation=op)]
                queue, _ = self._run(count=1)
                self.assertNotIn("fresh-app", self._slugs(queue))
                # очередь не создаётся заново между подтестами
                (self.data / "discovery" / "queue.json").unlink(missing_ok=True)

    def test_exact_update_passes_through_update_path(self):
        self._dataset({"items": [{"slug": "fresh-app"}]})
        self.candidates = [self._cand("fresh-app", operation="update")]
        queue, out = self._run(count=1)
        self.assertEqual(self._slugs(queue), ["fresh-app"])
        self.assertIn("BATCH QUEUED: 1", out)

    # --- нормализация ключей: регистр, пробелы, нестроковые записи датасета
    def test_dataset_slug_matches_candidate_after_canonicalisation(self):
        self._dataset({"items": [{"slug": " FRESH-APP "}]})
        self.candidates = [self._cand("fresh-app"), self._cand("other-app")]
        queue, _ = self._run(count=1)
        self.assertEqual(self._slugs(queue), ["other-app"])

    def test_queue_key_matches_candidate_after_canonicalisation(self):
        self.candidates = [self._cand("starfall"), self._cand("other-app")]
        (self.data / "discovery" / "queue.json").write_text(json.dumps({
            "schema": "candidate-queue-v1",
            "items": [{"slug": "STARFALL", "name": "Star Fall", "url": "https://starfall.example/", "status": "queued"}],
        }), encoding="utf-8")
        queue, _ = self._run(count=1)
        self.assertEqual(self._slugs(queue), ["STARFALL", "other-app"])

    def test_invalid_dataset_records_do_not_create_fake_blocks(self):
        self._dataset({"items": [{"slug": None}, {"slug": ""}, {"slug": 42}, "x", {"name": "no slug"}]})
        self.candidates = [self._cand("fresh-app")]
        queue, _ = self._run(count=1)
        self.assertEqual(self._slugs(queue), ["fresh-app"])


if __name__ == "__main__":
    unittest.main()
