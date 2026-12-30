"""prepare_clean_start() + blocked_slugs(): карантин rejected-runs по возрасту каталога (UTC)."""
import contextlib
import io
import json
import os
import pathlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from scripts import pipeline_guards as pg

NOW = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)


def _run_dir_name(days_ago):
    return (NOW - timedelta(days=days_ago)).strftime("%Y%m%d-%H%M%SZ")


class CleanStartCooldownTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self._tmp.name)
        self._env = mock.patch.dict(os.environ, {"MC_DATA": str(self.data)})
        self._env.start()
        os.environ.pop("MC_REJECTED_COOLDOWN_DAYS", None)

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def _mk(self, dir_name, slug="slug-fail"):
        d = self.data / "rejected-runs" / dir_name / slug
        d.mkdir(parents=True, exist_ok=True)
        return d.parent

    def _write_queue(self, entries):
        qdir = self.data / "discovery"
        qdir.mkdir(parents=True, exist_ok=True)
        (qdir / "queue.json").write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")

    def _clean(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            res = pg.prepare_clean_start(now=NOW)
        return res, buf.getvalue()

    def _blocked(self):
        return pg.blocked_slugs(self.data, env={}, now=NOW)

    def test_10_days_kept_and_blocked(self):
        run = self._mk(_run_dir_name(10), "ten-fail")
        res, _ = self._clean()
        self.assertTrue(run.exists())
        self.assertEqual(res["archive_wiped"], 0)
        self.assertIn("ten-fail", self._blocked())

    def test_exactly_90_days_kept_and_blocked(self):
        run = self._mk(_run_dir_name(90), "edge-fail")
        res, _ = self._clean()
        self.assertTrue(run.exists())
        self.assertEqual(res["archive_wiped"], 0)
        self.assertIn("edge-fail", self._blocked())

    def test_91_days_deleted_and_counted(self):
        run = self._mk(_run_dir_name(91), "old-fail")
        res, _ = self._clean()
        self.assertFalse(run.exists())
        self.assertEqual(res["archive_wiped"], 1)
        self.assertNotIn("old-fail", self._blocked())

    def test_mixed_ages_counts_only_deleted(self):
        self._mk(_run_dir_name(10), "a-fail")
        self._mk(_run_dir_name(90), "b-fail")
        self._mk(_run_dir_name(91), "c-fail")
        res, _ = self._clean()
        self.assertEqual(res["archive_wiped"], 1)
        self.assertEqual(res["archive_kept"], 2)
        self.assertEqual({"a-fail", "b-fail"} & self._blocked(), {"a-fail", "b-fail"})
        self.assertNotIn("c-fail", self._blocked())

    def test_env_cooldown_override_applies_to_clean_start(self):
        run = self._mk(_run_dir_name(10), "env-fail")
        os.environ["MC_REJECTED_COOLDOWN_DAYS"] = "5"
        try:
            res, _ = self._clean()
        finally:
            os.environ.pop("MC_REJECTED_COOLDOWN_DAYS", None)
        self.assertFalse(run.exists())
        self.assertEqual(res["archive_wiped"], 1)

    def test_invalid_name_is_kept_with_diagnostic(self):
        bad = self.data / "rejected-runs" / "not-a-date"
        (bad / "weird-fail").mkdir(parents=True)
        res, out = self._clean()
        self.assertTrue(bad.exists())
        self.assertEqual(res["archive_wiped"], 0)
        self.assertIn("REJECTED_RUN_KEPT: invalid_name not-a-date", out)

    def test_impossible_date_is_kept_with_diagnostic(self):
        bad = self.data / "rejected-runs" / "20261399-999999Z"
        (bad / "bad-date-fail").mkdir(parents=True)
        res, out = self._clean()
        self.assertTrue(bad.exists())
        self.assertEqual(res["archive_wiped"], 0)
        self.assertIn("REJECTED_RUN_KEPT: invalid_date 20261399-999999Z", out)

    def test_failed_delete_is_not_counted(self):
        run = self._mk(_run_dir_name(91), "stuck-fail")
        with mock.patch.object(pg.shutil, "rmtree", side_effect=OSError("busy")):
            res, out = self._clean()
        self.assertTrue(run.exists())
        self.assertEqual(res["archive_wiped"], 0)
        self.assertIn("REJECTED_RUN_KEPT: delete_failed", out)


    def test_archive_kept_is_int_and_counts_saved_dirs(self):
        self._mk(_run_dir_name(10), "t-fail")
        self._mk(_run_dir_name(90), "n-fail")
        self._mk(_run_dir_name(91), "o-fail")
        res, _ = self._clean()
        self.assertIsInstance(res["archive_kept"], int)
        self.assertIsInstance(res["archive_wiped"], int)
        self.assertEqual(res["archive_kept"], 2)
        self.assertEqual(res["archive_wiped"], 1)

    def test_one_wiped_three_kept_with_queue_present(self):
        self._mk(_run_dir_name(10), "a-fail")
        self._mk(_run_dir_name(90), "b-fail")
        bad = self.data / "rejected-runs" / "not-a-date"
        (bad / "weird-fail").mkdir(parents=True)
        self._mk(_run_dir_name(91), "c-fail")
        self._write_queue([{"slug": "q1", "status": "ok"}])
        res, _ = self._clean()
        self.assertIsInstance(res["archive_kept"], int)
        self.assertEqual(res["archive_wiped"], 1)
        self.assertEqual(res["archive_kept"], 3)

    def test_deleting_old_archive_does_not_increase_archive_kept(self):
        self._mk(_run_dir_name(91), "only-old-fail")
        res, _ = self._clean()
        self.assertEqual(res["archive_wiped"], 1)
        self.assertEqual(res["archive_kept"], 0)

    def test_failed_delete_does_not_increase_archive_wiped(self):
        run = self._mk(_run_dir_name(91), "stuck2-fail")
        with mock.patch.object(pg.shutil, "rmtree", side_effect=OSError("busy")):
            res, _ = self._clean()
        self.assertTrue(run.exists())
        self.assertEqual(res["archive_wiped"], 0)
        self.assertEqual(res["archive_kept"], 1)

    def test_queue_kept_is_list_of_remaining_entries(self):
        self._mk(_run_dir_name(10), "keep-fail")
        self._write_queue([
            {"slug": "alpha", "status": "ok"},
            {"slug": "beta", "status": "failed"},
            {"slug": "gamma", "status": "processing"},
            {"slug": "delta", "status": "pending"},
        ])
        res, out = self._clean()
        self.assertIsInstance(res["archive_kept"], int)
        self.assertEqual(res["archive_kept"], 1)
        self.assertIsInstance(res["queue_kept"], list)
        self.assertEqual([x["slug"] for x in res["queue_kept"]], ["alpha", "delta"])
        self.assertEqual(res["stale_queue_removed"], 2)
        self.assertIn('"queue_kept": 2', out)
        saved = json.loads((self.data / "discovery" / "queue.json").read_text(encoding="utf-8"))
        self.assertEqual([x["slug"] for x in saved], ["alpha", "delta"])


if __name__ == "__main__":
    unittest.main()
