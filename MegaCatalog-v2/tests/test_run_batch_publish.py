"""ТЗ4, раздел 3: опциональная публикация снимка в scripts/run-batch.sh.

Запускается реальный scripts/run-batch.sh. Python и sudo заменены заглушками: они пишут журнал
вызовов и ничего не публикуют. Сети, git push и деплоя нет (VERCEL_TOKEN не задан).
"""
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run-batch.sh"

# Заглушка Python: журналирует вызов; publish-run-report.py падает с кодом из FAKE_PUBLISH_RC.
FAKE_PYTHON = """#!/bin/bash
echo "PY $*" >> "$CALL_LOG"
case "$*" in
  *publish-run-report.py*) exit "${FAKE_PUBLISH_RC:-0}" ;;
  *) exit 0 ;;
esac
"""
# Заглушка sudo: отбрасывает свои опции и запускает команду после слова env.
FAKE_SUDO = """#!/bin/bash
echo "SUDO $*" >> "$CALL_LOG"
while [ $# -gt 0 ] && [ "$1" != "env" ]; do shift; done
exec "$@"
"""


def _exe(path, text):
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class RunBatchPublishTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.root = base / "root"
        (self.root / ".venv" / "bin").mkdir(parents=True)
        (self.root / "scripts").mkdir(parents=True)
        _exe(self.root / ".venv" / "bin" / "python", FAKE_PYTHON)
        self.bin = base / "bin"
        self.bin.mkdir()
        _exe(self.bin / "sudo", FAKE_SUDO)
        self.data = base / "data"
        self.data.mkdir()
        # Каталог сайта создаёт штатный экспорт; здесь он нужен только для записи vercel.json.
        (self.data / "exports" / "site-live").mkdir(parents=True)
        self.log = base / "calls.log"

    def tearDown(self):
        self._tmp.cleanup()

    def run_batch(self, extra_env=None):
        env = {k: v for k, v in os.environ.items() if k not in ("MC_PUBLISH_STATUS", "VERCEL_TOKEN", "SITE_ORIGIN")}
        env.update({
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "MC_ROOT": str(self.root), "MC_DATA": str(self.data), "MC_EXPORTS_DIR": str(self.data / "exports"),
            "MC_RUN_ID": "20261229-100000-abc", "CALL_LOG": str(self.log),
        })
        env.update(extra_env or {})
        return subprocess.run(["bash", str(SCRIPT), "topic", "1"], env=env, cwd=str(self.root),
                              capture_output=True, text=True, timeout=120)

    def calls(self):
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def publish_calls(self):
        # Считаем только реальные вызовы Python-заглушки, а не строки журнала sudo.
        return [c for c in self.calls() if c.startswith("PY ") and "publish-run-report.py" in c]

    def test_publish_is_off_by_default(self):
        r = self.run_batch()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.publish_calls(), [])

    def test_only_exact_one_enables_publish(self):
        for value in ("true", "yes", "0", ""):
            with self.subTest(value=value):
                self.log.unlink(missing_ok=True)
                r = self.run_batch({"MC_PUBLISH_STATUS": value})
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(self.publish_calls(), [])

    def test_publish_runs_exactly_once_after_batch_on_clean_finish(self):
        r = self.run_batch({"MC_PUBLISH_STATUS": "1"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.publish_calls()), 1)
        self.assertIn("PUBLISH_STATUS_OK", r.stdout)
        calls = self.calls()
        batch_idx = max(i for i, c in enumerate(calls) if "batch_waves run" in c)
        publish_idx = calls.index(self.publish_calls()[0])
        self.assertGreater(publish_idx, batch_idx)
        self.assertTrue(any(c.startswith("SUDO ") and "publish-run-report.py" in c for c in calls))

    def test_publish_failure_has_own_exit_code_and_no_retry(self):
        r = self.run_batch({"MC_PUBLISH_STATUS": "1", "FAKE_PUBLISH_RC": "7"})
        self.assertEqual(r.returncode, 4, r.stderr + r.stdout)
        self.assertIn("PUBLISH_STATUS_FAILED: rc=7", r.stdout)
        self.assertEqual(len(self.publish_calls()), 1)
        self.assertTrue(any("batch_waves run" in c for c in self.calls()))

    def test_batch_failure_skips_publish(self):
        # Ошибка до публикации (validate) — штатного завершения нет, публикации быть не должно.
        (self.root / ".venv" / "bin" / "python").write_text(
            "#!/bin/bash\necho \"PY $*\" >> \"$CALL_LOG\"\ncase \"$*\" in *validate*) exit 3;; *) exit 0;; esac\n",
            encoding="utf-8")
        r = self.run_batch({"MC_PUBLISH_STATUS": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.publish_calls(), [])


if __name__ == "__main__":
    unittest.main()
