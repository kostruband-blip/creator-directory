"""Исключения кандидатов в enqueue_batch: постоянный набор, env, карантин rejected-runs."""
import json
import os
import pathlib
import runpy
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from scripts import pipeline_guards as pg

ROOT = pathlib.Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)


def _run_dir_name(days_ago):
    return (NOW - timedelta(days=days_ago)).strftime("%Y%m%d-%H%M%SZ")


class ExclusionHelpersTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _reject(self, days_ago, slug):
        d = self.data / "rejected-runs" / _run_dir_name(days_ago) / slug
        d.mkdir(parents=True, exist_ok=True)

    def test_fresh_rejection_blocks_slug(self):
        self._reject(10, "fresh-fail")
        self.assertIn("fresh-fail", pg.rejected_cooldown_slugs(self.data, now=NOW, cooldown_days=90))

    def test_old_rejection_at_91_days_does_not_block(self):
        self._reject(91, "old-fail")
        self.assertNotIn("old-fail", pg.rejected_cooldown_slugs(self.data, now=NOW, cooldown_days=90))

    def test_boundary_exactly_90_days_does_not_block(self):
        self._reject(90, "edge-fail")
        self.assertNotIn("edge-fail", pg.rejected_cooldown_slugs(self.data, now=NOW, cooldown_days=90))

    def test_unparseable_run_dir_does_not_block(self):
        d = self.data / "rejected-runs" / "not-a-date" / "weird-fail"
        d.mkdir(parents=True)
        bad = self.data / "rejected-runs" / "20261399-999999Z" / "bad-date-fail"
        bad.mkdir(parents=True)
        self.assertEqual(pg.rejected_cooldown_slugs(self.data, now=NOW, cooldown_days=90), set())

    def test_cooldown_days_env_override(self):
        self._reject(10, "env-fail")
        env = {"MC_REJECTED_COOLDOWN_DAYS": "5"}
        self.assertEqual(pg.rejected_cooldown_days(env), 5)
        self.assertNotIn("env-fail", pg.rejected_cooldown_slugs(self.data, now=NOW, cooldown_days=pg.rejected_cooldown_days(env)))

    def test_default_cooldown_is_90(self):
        self.assertEqual(pg.rejected_cooldown_days({}), 90)

    def test_permanent_and_env_exclusions_are_independent_of_date(self):
        env = {"MC_EXCLUDED_SLUGS": " Extra-One , extra two"}
        blocked = pg.blocked_slugs(self.data, env=env, now=NOW)
        self.assertTrue({"khan-academy-kids", "scratchjr", "extra-one", "extra-two"} <= blocked)

    def test_new_candidates_pass_through(self):
        self._reject(91, "old-fail")
        items = [{"slug": "brand-new"}, {"slug": "old-fail"}, {"slug": "khan-academy-kids"}]
        kept, dropped = pg.drop_blocked_items(items, pg.blocked_slugs(self.data, env={}, now=NOW))
        self.assertEqual([x["slug"] for x in kept], ["brand-new", "old-fail"])
        self.assertEqual([x["slug"] for x in dropped], ["khan-academy-kids"])


class EnqueueIntegrationTest(unittest.TestCase):
    """Запускает enqueue_batch.py с подменённым Gemini и probe (без сети)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self._tmp.name)
        (self.data / "discovery").mkdir()
        self.prompts = []

    def tearDown(self):
        self._tmp.cleanup()

    def _gemini(self, prompt, **kwargs):
        self.prompts.append(prompt)
        payload = [
            {"name": "Fresh App", "slug": "fresh-app", "url": "https://fresh.example/"},
            {"name": "Khan Academy Kids", "slug": "khan-academy-kids", "url": "https://learn.khanacademy.org/khan-academy-kids/"},
            {"name": "Recent Fail", "slug": "recent-fail", "url": "https://recent.example/"},
            {"name": "Old Fail", "slug": "old-fail", "url": "https://old.example/"},
            {"name": "Scratch", "slug": "scratchjr", "url": "https://www.scratchjr.org/"},
        ]
        return {"text": json.dumps(payload)}

    def _run(self, env_extra=None):
        env = {"MC_DATA": str(self.data), "MC_COUNT": "5", "MC_TOPIC": "kids apps", **(env_extra or {})}
        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch("research.gemini_dispatcher.generate_content", side_effect=self._gemini), \
             mock.patch("scripts.pipeline_guards.probe_candidate_url", return_value=(True, "ok_2000")):
            runpy.run_path(str(ROOT / "scripts" / "enqueue_batch.py"), run_name="__enqueue_test__")
        return json.loads((self.data / "discovery" / "queue.json").read_text(encoding="utf-8"))

    def test_gemini_path_respects_all_exclusions(self):
        rj = self.data / "rejected-runs"
        (rj / _run_dir_name(10) / "recent-fail").mkdir(parents=True)
        (rj / _run_dir_name(91) / "old-fail").mkdir(parents=True)
        # Существующая очередь: khan уже лежит в queue.json и должен быть удалён.
        (self.data / "discovery" / "queue.json").write_text(json.dumps({
            "schema": "candidate-queue-v1",
            "items": [{"slug": "khan-academy-kids", "name": "Khan", "url": "https://learn.khanacademy.org/", "status": "queued"}],
        }), encoding="utf-8")
        queue = self._run()
        slugs = [x["slug"] for x in queue["items"]]
        self.assertIn("fresh-app", slugs)
        self.assertIn("old-fail", slugs)
        self.assertNotIn("khan-academy-kids", slugs)
        self.assertNotIn("scratchjr", slugs)
        self.assertNotIn("recent-fail", slugs)
        # Исключённые slug не передаются модели как допустимые кандидаты.
        self.assertTrue(self.prompts)
        self.assertIn("recent-fail", self.prompts[0])
        self.assertIn("scratchjr", self.prompts[0])

    def test_legacy_targets_path_respects_exclusions(self):
        rj = self.data / "rejected-runs"
        (rj / _run_dir_name(10) / "recent-fail").mkdir(parents=True)
        (self.data / "discovery" / "legacy-targets.json").write_text(json.dumps({"missing": [
            {"slug": "khan-academy-kids", "name": "Khan Academy Kids", "url": "https://learn.khanacademy.org/khan-academy-kids/"},
            {"slug": "recent-fail", "name": "Recent Fail", "url": "https://recent.example/"},
            {"slug": "fresh-app", "name": "Fresh App", "url": "https://fresh.example/"},
        ]}), encoding="utf-8")
        queue = self._run()
        slugs = [x["slug"] for x in queue["items"]]
        self.assertEqual(slugs, ["fresh-app"])


if __name__ == "__main__":
    unittest.main()
