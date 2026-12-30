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

    def test_boundary_exactly_90_days_blocks(self):
        self._reject(90, "edge-fail")
        self.assertIn("edge-fail", pg.rejected_cooldown_slugs(self.data, now=NOW, cooldown_days=90))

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
        # Первый шаг дал fresh-app; добор (added < count) может добавить другие кандидаты,
        # но заблокированные legacy-записи в очередь не попадают.
        self.assertEqual(slugs[0], "fresh-app")
        self.assertNotIn("khan-academy-kids", slugs)
        self.assertNotIn("recent-fail", slugs)


if __name__ == "__main__":
    unittest.main()


def _stats_from(stdout):
    lines = [ln for ln in stdout.splitlines() if ln.startswith("ENQUEUE_STATS: ")]
    assert len(lines) == 1, stdout
    return json.loads(lines[0][len("ENQUEUE_STATS: "):])


class EnqueueRefillTest(unittest.TestCase):
    """Добор до count: ровно один дополнительный запрос, взаимоисключающие счётчики."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self._tmp.name)
        (self.data / "discovery").mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, responses, count="4", probe=None):
        import contextlib
        import io
        calls = []

        def gemini(prompt, **kwargs):
            calls.append(prompt)
            payload = responses[min(len(calls), len(responses)) - 1]
            return {"text": json.dumps(payload)}

        def default_probe(url):
            return (True, "ok_2000")

        env = {"MC_DATA": str(self.data), "MC_COUNT": count, "MC_TOPIC": "kids apps"}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch("research.gemini_dispatcher.generate_content", side_effect=gemini), \
             mock.patch("scripts.pipeline_guards.probe_candidate_url", side_effect=probe or default_probe), \
             contextlib.redirect_stdout(out):
            runpy.run_path(str(ROOT / "scripts" / "enqueue_batch.py"), run_name="__enqueue_refill__")
        queue = json.loads((self.data / "discovery" / "queue.json").read_text(encoding="utf-8"))
        return queue, _stats_from(out.getvalue()), calls, out.getvalue()

    @staticmethod
    def _identity(stats):
        return stats["generated"] == (stats["added"] + stats["skipped_invalid"] + stats["skipped_existing"]
                                      + stats["skipped_blocked"] + stats["skipped_duplicate"])

    def test_refill_runs_exactly_once_and_stats_are_exclusive(self):
        first = [
            {"name": "Fresh One", "slug": "fresh-one", "url": "https://one.example/"},
            {"name": "Bad", "slug": "", "url": "https://bad.example/"},                 # invalid
            {"name": "Khan", "slug": "khan-academy-kids", "url": "https://khan.example/"},  # blocked
            {"name": "Fresh One", "slug": "fresh-one", "url": "https://one.example/"},  # duplicate
        ]
        second = [
            {"name": "Fresh Two", "slug": "fresh-two", "url": "https://two.example/"},
            {"name": "Fresh Three", "slug": "fresh-three", "url": "https://three.example/"},
            {"name": "Scratch", "slug": "scratchjr", "url": "https://scratch.example/"},  # blocked on refill
        ]
        queue, stats, calls, _ = self._run([first, second], count="4")
        self.assertEqual(len(calls), 2)  # ровно один добор, третьего запроса нет
        self.assertEqual(stats["requested"], 4)
        self.assertEqual(stats["refill_attempted"], 1)
        self.assertEqual(stats["refill_requested"], 3)  # count - added после первого шага
        self.assertEqual(stats["added"], 3)
        self.assertEqual(stats["refill_added"], 2)
        self.assertEqual(stats["skipped_invalid"], 1)
        self.assertEqual(stats["skipped_blocked"], 2)
        self.assertEqual(stats["skipped_duplicate"], 1)
        self.assertEqual(stats["generated"], 7)
        self.assertTrue(self._identity(stats))
        slugs = [x["slug"] for x in queue["items"]]
        self.assertEqual(sorted(slugs), ["fresh-one", "fresh-three", "fresh-two"])

    def test_refill_prompt_excludes_first_step_names_and_blocked(self):
        first = [{"name": "Fresh One", "slug": "fresh-one", "url": "https://one.example/"}]
        _, _, calls, _ = self._run([first, []], count="3")
        self.assertEqual(len(calls), 2)
        self.assertIn("fresh-one", calls[1])
        self.assertIn("khan-academy-kids", calls[1])
        self.assertIn("scratchjr", calls[1])

    def test_no_refill_when_count_reached(self):
        first = [{"name": "Fresh One", "slug": "fresh-one", "url": "https://one.example/"},
                 {"name": "Fresh Two", "slug": "fresh-two", "url": "https://two.example/"}]
        queue, stats, calls, _ = self._run([first], count="2")
        self.assertEqual(len(calls), 1)
        self.assertEqual(stats["refill_attempted"], 0)
        self.assertEqual(stats["refill_requested"], 0)
        self.assertEqual(stats["refill_added"], 0)
        self.assertEqual(stats["added"], 2)
        self.assertTrue(self._identity(stats))

    def test_probe_failure_is_counted_as_invalid(self):
        first = [{"name": "Dead", "slug": "dead-one", "url": "https://dead.example/"},
                 {"name": "Alive", "slug": "alive-one", "url": "https://alive.example/"}]

        def probe(url):
            return (False, "fetch_err_timeout") if "dead" in url else (True, "ok_2000")

        queue, stats, calls, _ = self._run([first, []], count="2", probe=probe)
        self.assertEqual(stats["skipped_invalid"], 1)
        self.assertEqual(stats["added"], 1)
        self.assertTrue(self._identity(stats))
        self.assertEqual([x["slug"] for x in queue["items"]], ["alive-one"])
