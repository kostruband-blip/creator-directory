"""PR-4: прозрачная обработка ошибок в scripts/run-requested-batch.sh.

Запускается реальный run-requested-batch.sh. Подменяются: scheduler.py, publish-run-report.py и
run-batch.sh (заглушки в временном MC_ROOT), а также sudo, rsync и git (заглушки в PATH).
Переменные MC_REPO_GIT, MC_DEPLOY_LOCK указывают на временные пути; без них поведение прежнее.
Сети, git push, деплоя и реального конвейера нет.
"""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run-requested-batch.sh"
REQ_ID = "REQ-T1"

# Заглушка scheduler.py: режим SCHED_MODE = skip | fail | idle.
STUB_SCHEDULER = """import os, sys
with open(os.environ["CALL_LOG"], "a", encoding="utf-8") as f:
    f.write("SCHEDULER " + " ".join(sys.argv[1:]) + "\\n")
mode = os.environ.get("SCHED_MODE", "idle")
if mode == "skip":
    print("SCHEDULER_SKIP: pending request OLD blocks slot 2026-12-31T04:09")
    sys.exit(0)
if mode == "fail":
    print("Traceback (most recent call last):", file=sys.stderr)
    print("RuntimeError: injected scheduler failure", file=sys.stderr)
    sys.exit(3)
print("SCHEDULER_IDLE")
sys.exit(0)
"""

# Заглушка publish-run-report.py: PUB_RC задаёт код выхода; при 0 печатает REPORT_PUBLISHED.
STUB_PUBLISH = """import os, sys
with open(os.environ["CALL_LOG"], "a", encoding="utf-8") as f:
    f.write("PUBLISH " + " ".join(sys.argv[1:]) + "\\n")
rc = int(os.environ.get("PUB_RC", "0"))
if rc == 0:
    print("REPORT_PUBLISHED: " + sys.argv[1] + " catalog: main")
else:
    print("PUBLISH_GIT_FAILED: injected rc=" + str(rc), file=sys.stderr)
sys.exit(rc)
"""

# Заглушка run-batch.sh: BATCH_RC_STUB задаёт код; всегда печатает BATCH_RESULT: ok при 0.
STUB_BATCH = """#!/bin/bash
echo "BATCH $*" >> "$CALL_LOG"
rc="${BATCH_RC_STUB:-0}"
if [ "$rc" = "0" ]; then echo "BATCH_RESULT: ok"; fi
exit "$rc"
"""

# Заглушка sudo: логирует вызов, отбрасывает -u/--preserve-env и запускает команду.
STUB_SUDO = """#!/bin/bash
echo "SUDO $*" >> "$CALL_LOG"
while [ $# -gt 0 ]; do
  case "$1" in
    -u) shift 2 ;;
    --preserve-env=*) shift ;;
    *) break ;;
  esac
done
exec "$@"
"""

# Заглушки git и rsync: успешный no-op с журналом (синхронизация и fetch не нужны тесту).
STUB_NOOP = """#!/bin/bash
echo "$(basename "$0") $*" >> "$CALL_LOG"
exit 0
"""


class RunRequestedBatchErrorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pr4rrb-"))
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self._stub_exe("sudo", STUB_SUDO)
        self._stub_exe("git", STUB_NOOP)
        self._stub_exe("rsync", STUB_NOOP)

        self.mc = self.tmp / "mc"
        (self.mc / "scripts").mkdir(parents=True)
        (self.mc / "deploy").mkdir()
        (self.mc / "data").mkdir()
        venv_bin = self.mc / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        py = shutil.which("python3") or "/usr/bin/python3"
        os.symlink(py, venv_bin / "python")
        (self.mc / "scripts" / "scheduler.py").write_text(STUB_SCHEDULER, encoding="utf-8")
        (self.mc / "scripts" / "publish-run-report.py").write_text(STUB_PUBLISH, encoding="utf-8")
        # PR-2: run-requested-batch.sh вызывает помощник состояния из того же каталога scripts/.
        shutil.copy(ROOT / "scripts" / "batch_run_state.py", self.mc / "scripts" / "batch_run_state.py")
        shutil.copy(ROOT / "scripts" / "batch_alert.py", self.mc / "scripts" / "batch_alert.py")
        self._write_exe(self.mc / "scripts" / "run-batch.sh", STUB_BATCH)
        (self.mc / "deploy" / "batch-request.json").write_text(
            '{"id": "%s", "count": 1, "topic": "AI tools", "profile": "saas"}' % REQ_ID,
            encoding="utf-8")

        self.repo = self.tmp / "repo"
        (self.repo / ".git").mkdir(parents=True)
        self.data = self.tmp / "data"
        self.exports = self.tmp / "exports"
        self.call_log = self.tmp / "calls.log"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_exe(self, path, body):
        path.write_text(body, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def _stub_exe(self, name, body):
        self._write_exe(self.bin / name, body)

    def run_script(self, **extra):
        env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(self.tmp),
            "LANG": "C.UTF-8",
            "MC_ROOT": str(self.mc),
            "MC_REPO_GIT": str(self.repo),
            "MC_DEPLOY_LOCK": str(self.tmp / "no-such-lock"),
            "MC_DATA": str(self.data),
            "MC_EXPORTS_DIR": str(self.exports),
            "CALL_LOG": str(self.call_log),
        }
        env.update(extra)
        return subprocess.run(["bash", str(SCRIPT)], env=env, cwd=str(self.tmp),
                              capture_output=True, text=True, timeout=120)

    def calls(self, prefix):
        if not self.call_log.exists():
            return []
        return [c for c in self.call_log.read_text(encoding="utf-8").splitlines() if c.startswith(prefix)]

    def sched_log(self):
        p = self.mc / "data" / "scheduler.log"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def run_log(self):
        p = self.data / f"run-{REQ_ID}.log"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    # --- тесты ---

    def test_scheduler_skip_is_normal_and_logged(self):
        r = self.run_script(SCHED_MODE="skip", PUB_RC="0")
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        self.assertIn("SCHEDULER_SKIP", self.sched_log())
        self.assertIn("SCHEDULER_DONE: rc=0", self.sched_log())
        self.assertNotIn("SCHEDULER_FAILED", out)
        self.assertEqual(len(self.calls("BATCH ")), 1)

    def test_scheduler_failure_is_logged_and_not_masked(self):
        r = self.run_script(SCHED_MODE="fail", PUB_RC="0")
        out = r.stdout + r.stderr
        # Код tee (0) не должен подменить код scheduler.py (3).
        self.assertEqual(r.returncode, 3, out)
        self.assertIn("SCHEDULER_FAILED: rc=3", self.sched_log())
        self.assertIn("SCHEDULER_FAILED: rc=3", out)
        self.assertNotIn("RUN_RESULT: ok", out)
        self.assertEqual(self.calls("BATCH "), [])       # запуск не продолжался
        self.assertEqual(self.calls("PUBLISH "), [])

    def test_publish_failure_is_not_masked_and_status_not_ok(self):
        r = self.run_script(SCHED_MODE="idle", PUB_RC="6", BATCH_RC_STUB="0")
        out = r.stdout + r.stderr
        self.assertNotEqual(r.returncode, 0, out)
        self.assertEqual(r.returncode, 6, out)
        self.assertEqual(len(self.calls("PUBLISH ")), 1)
        self.assertIn(f"PUBLISH_FAILED: request_id={REQ_ID} rc=6", self.run_log())
        self.assertIn("RUN_RESULT: failed publish_rc=6", self.run_log())
        self.assertNotIn("RUN_RESULT: ok", out + self.run_log())
        self.assertNotIn("PUBLISH_CONFIRMED", out + self.run_log())

    def test_successful_publish_has_confirmation_line(self):
        r = self.run_script(SCHED_MODE="idle", PUB_RC="0", BATCH_RC_STUB="0")
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        log = self.run_log()
        self.assertIn(f"PUBLISH_CONFIRMED: request_id={REQ_ID} rc=0", out)
        self.assertIn(f"PUBLISH_CONFIRMED: request_id={REQ_ID} rc=0", log)
        self.assertIn("PUBLISH_START: name=publish-run-report.py", log)
        self.assertIn(f"request_id={REQ_ID}", log)
        self.assertIn("RUN_RESULT: ok", log)
        # В журнале нет значений окружения (токены и пр.).
        self.assertNotIn("VERCEL_TOKEN", log)

    def test_batch_failure_keeps_batch_rc_and_still_publishes(self):
        r = self.run_script(SCHED_MODE="idle", PUB_RC="0", BATCH_RC_STUB="4")
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 4, out)
        self.assertEqual(len(self.calls("PUBLISH ")), 1)       # отчёт публикуется и при сбое партии
        self.assertIn("RUN_RESULT: failed batch_rc=4 publish_rc=0", self.run_log())
        self.assertNotIn("RUN_RESULT: ok", self.run_log())

    def test_no_silent_or_true_on_scheduler_and_publish(self):
        src = SCRIPT.read_text(encoding="utf-8").splitlines()
        for ln in src:
            code = ln.strip()
            if code.startswith("#"):
                continue  # комментарии с упоминанием «|| true» не считаются кодом
            if "scheduler.py" in code or "publish-run-report.py" in code:
                self.assertNotIn("|| true", ln, ln)

    def test_bash_syntax_is_valid(self):
        r = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
