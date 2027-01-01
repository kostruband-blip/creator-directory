"""Волны партии не запускают run-draft-pipeline.mjs без явного списка slug.

Проверяется реальный SubprocessRunner.run_draft; subprocess.run подменён, конвейер не
запускается, сеть, Gemini и деплой не вызываются.
"""
import shutil
import tempfile
import unittest
from unittest import mock

from scripts import batch_waves as bw


class RunDraftGuardTest(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp(prefix="rdguard-")
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)

    def _runner(self, draft_flags=()):
        return bw.SubprocessRunner(self.data, draft_flags=draft_flags)

    def test_empty_slug_list_never_invokes_pipeline(self):
        runner = self._runner()
        with mock.patch.object(bw.subprocess, "run") as run:
            rc = runner.run_draft([])
        self.assertEqual(rc, 2)
        run.assert_not_called()

    def test_explicit_slugs_are_passed_in_order_with_draft_flags(self):
        runner = self._runner(draft_flags=("--refresh-editorial",))
        completed = mock.Mock(returncode=0)
        with mock.patch.object(bw.subprocess, "run", return_value=completed) as run:
            rc = runner.run_draft(["choremonster", "cozi", "ourfamilywizard"])
        self.assertEqual(rc, 0)
        run.assert_called_once()
        argv = run.call_args.args[0]
        self.assertEqual(argv[0], "node")
        self.assertTrue(argv[1].endswith("run-draft-pipeline.mjs"))
        self.assertEqual(argv[2:], ["choremonster", "cozi", "ourfamilywizard", "--refresh-editorial"])

    def test_single_slug_is_passed_not_dropped(self):
        runner = self._runner()
        completed = mock.Mock(returncode=0)
        with mock.patch.object(bw.subprocess, "run", return_value=completed) as run:
            runner.run_draft(["carcassonne-junior"])
        self.assertEqual(run.call_args.args[0][2:], ["carcassonne-junior"])


if __name__ == "__main__":
    unittest.main()
