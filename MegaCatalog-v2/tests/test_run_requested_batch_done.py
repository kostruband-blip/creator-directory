"""PR-2: маркер DONE и состояние выполнения в scripts/run-requested-batch.sh.

Запускается реальный run-requested-batch.sh в подпроцессах. Заглушки: run-batch.sh (партия),
publish-run-report.py, sudo, git, rsync. Сети, Gemini, деплоя и реального конвейера нет.
Совместимость со scheduler.py проверяется реальным scheduler.py на временных каталогах.
"""
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run-requested-batch.sh"
SCHEDULER = ROOT / "scripts" / "scheduler.py"
HELPER = ROOT / "scripts" / "batch_run_state.py"
REQ_ID = "REQ-D1"

STUB_BATCH = """#!/bin/bash
echo "BATCH $*" >> "$CALL_LOG"
if [ -e "$DONE_PATH" ]; then echo "DONE_DURING_BATCH=yes" >> "$CALL_LOG"; else echo "DONE_DURING_BATCH=no" >> "$CALL_LOG"; fi
: > "$BATCH_STARTED_FILE"
if [ -n "${BATCH_WAIT_FILE:-}" ]; then
  for i in $(seq 1 1200); do [ -e "$BATCH_WAIT_FILE" ] && break; sleep 0.05; done
fi
rc="${BATCH_RC_STUB:-0}"
if [ "$rc" = "0" ]; then echo "BATCH_RESULT: ok"; fi
exit "$rc"
"""

STUB_PUBLISH = """import os, sys
with open(os.environ["CALL_LOG"], "a", encoding="utf-8") as f:
    f.write("PUBLISH " + " ".join(sys.argv[1:]) + "\\n")
rc = int(os.environ.get("PUB_RC", "0"))
if rc == 0:
    print("REPORT_PUBLISHED: " + sys.argv[1])
else:
    print("PUBLISH_GIT_FAILED: injected", file=sys.stderr)
sys.exit(rc)
"""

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

STUB_NOOP = """#!/bin/bash
echo "$(basename "$0") $*" >> "$CALL_LOG"
exit 0
"""


class RunRequestedBatchDoneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pr2done-"))
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name, body in (("sudo", STUB_SUDO), ("git", STUB_NOOP), ("rsync", STUB_NOOP)):
            self._exe(self.bin / name, body)

        self.mc = self.tmp / "mc"
        (self.mc / "scripts").mkdir(parents=True)
        (self.mc / "deploy").mkdir()
        (self.mc / "data").mkdir()
        venv_bin = self.mc / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        os.symlink(sys.executable, venv_bin / "python")
        shutil.copy(HELPER, self.mc / "scripts" / "batch_run_state.py")
        shutil.copy(ROOT / "scripts" / "batch_alert.py", self.mc / "scripts" / "batch_alert.py")
        (self.mc / "scripts" / "publish-run-report.py").write_text(STUB_PUBLISH, encoding="utf-8")
        self._exe(self.mc / "scripts" / "run-batch.sh", STUB_BATCH)
        (self.mc / "deploy" / "batch-request.json").write_text(
            '{"id": "%s", "count": 1, "topic": "AI tools", "profile": "saas"}' % REQ_ID,
            encoding="utf-8")

        self.repo = self.tmp / "repo"
        (self.repo / ".git").mkdir(parents=True)
        self.data = self.tmp / "data"
        self.exports = self.tmp / "exports"
        self.call_log = self.tmp / "calls.log"
        self.done = self.data / ".last-batch-request-id"
        self.state = self.data / ".batch-run-state.json"
        self.started = self.tmp / "batch.started"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _exe(self, path, body):
        path.write_text(body, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def _env(self, **extra):
        env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(self.tmp),
            "LANG": "C.UTF-8",
            "MC_ROOT": str(self.mc),
            "MC_REPO_GIT": str(self.repo),
            "MC_DEPLOY_LOCK": str(self.tmp / "no-such-lock"),
            "MC_DATA": str(self.data),
            "MC_EXPORTS_DIR": str(self.exports),
            "MC_BATCH_RETRY_COOLDOWN_SEC": "0",
            "CALL_LOG": str(self.call_log),
            "DONE_PATH": str(self.done),
            "BATCH_STARTED_FILE": str(self.started),
            "BATCH_RC_STUB": "0",
            "PUB_RC": "0",
        }
        env.update(extra)
        return env

    def run_script(self, **extra):
        return subprocess.run(["bash", str(SCRIPT)], env=self._env(**extra), cwd=str(self.tmp),
                              capture_output=True, text=True, timeout=180)

    def popen_script(self, **extra):
        return subprocess.Popen(["bash", str(SCRIPT)], env=self._env(**extra), cwd=str(self.tmp),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                start_new_session=True)

    def batch_calls(self):
        if not self.call_log.exists():
            return []
        return [c for c in self.call_log.read_text(encoding="utf-8").splitlines() if c.startswith("BATCH ")]

    def log_lines(self):
        if not self.call_log.exists():
            return []
        return self.call_log.read_text(encoding="utf-8").splitlines()

    def done_value(self):
        return self.done.read_text(encoding="utf-8").strip() if self.done.exists() else None

    def state_value(self):
        import json
        return json.loads(self.state.read_text(encoding="utf-8")) if self.state.exists() else None

    def wait_started(self, proc, timeout=30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.started.exists():
                return
            if proc.poll() is not None:
                out = proc.stdout.read() if proc.stdout else ""
                self.fail(f"процесс завершился раньше партии: rc={proc.returncode}\n{out}")
            time.sleep(0.05)
        self.fail("партия не стартовала за отведённое время")

    # --- 1. успешное выполнение ---

    def test_success_writes_done_after_batch_and_repeat_is_skipped(self):
        r1 = self.run_script(BATCH_RC_STUB="0", PUB_RC="0")
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        self.assertEqual(self.done_value(), REQ_ID)
        self.assertIn("DONE_DURING_BATCH=no", self.log_lines())   # во время партии маркера ещё нет
        st = self.state_value()
        self.assertEqual((st["request_id"], st["state"], st["outcome"], st["attempts"]),
                         (REQ_ID, "finished", "ok", 1))
        self.assertIn("BATCH_FINALIZE: request_id=%s outcome=ok" % REQ_ID, r1.stdout)

        r2 = self.run_script(BATCH_RC_STUB="0", PUB_RC="0")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertEqual(len(self.batch_calls()), 1)               # повтор пропущен, партия не запущена

    # --- 2. ненулевой код партии ---

    def test_nonzero_batch_rc_no_done_and_retry_allowed(self):
        # Явно 2 попытки: дефолт теперь 1 (см. test_default_limit_exhausts_after_first_failure).
        r1 = self.run_script(BATCH_RC_STUB="4", PUB_RC="0", MC_BATCH_MAX_ATTEMPTS="2")
        self.assertEqual(r1.returncode, 4, r1.stdout + r1.stderr)
        self.assertIsNone(self.done_value())
        st = self.state_value()
        self.assertEqual((st["state"], st["outcome"], st["attempts"]), ("finished", "failed", 1))

        r2 = self.run_script(BATCH_RC_STUB="0", PUB_RC="0", MC_BATCH_MAX_ATTEMPTS="2")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertEqual(len(self.batch_calls()), 2)               # повтор разрешён
        self.assertIn("action=RETRY attempt=2", r2.stdout)
        self.assertEqual(self.done_value(), REQ_ID)

    def test_retry_limit_stops_repeated_failures(self):
        # Cron каждые 2 минуты: после исчерпания лимита партия не перезапускается.
        for _ in range(2):
            r = self.run_script(BATCH_RC_STUB="4", PUB_RC="0", MC_BATCH_MAX_ATTEMPTS="2")
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        r3 = self.run_script(BATCH_RC_STUB="0", PUB_RC="0", MC_BATCH_MAX_ATTEMPTS="2")
        self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
        self.assertIn("reason=retry_exhausted", r3.stdout)
        self.assertEqual(len(self.batch_calls()), 2)
        self.assertIsNone(self.done_value())

    def test_publish_failure_is_not_done(self):
        r1 = self.run_script(BATCH_RC_STUB="0", PUB_RC="6")
        self.assertEqual(r1.returncode, 6, r1.stdout + r1.stderr)
        self.assertIsNone(self.done_value())
        self.assertEqual(self.state_value()["outcome"], "failed")

    # --- 3. SIGTERM / SIGKILL посреди партии ---

    def _interrupt_and_recover(self, sig):
        # MC_BATCH_MAX_ATTEMPTS=2: при дефолте 1 прерванная партия уходит в EXHAUSTED (см. отчёт).
        proc = self.popen_script(BATCH_RC_STUB="0", PUB_RC="0", MC_BATCH_MAX_ATTEMPTS="2",
                                 BATCH_WAIT_FILE=str(self.tmp / "never-released"))
        self.wait_started(proc)
        os.killpg(proc.pid, sig)                                   # вся группа: скрипт, tee и партия
        proc.communicate(timeout=30)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIsNone(self.done_value())                       # DONE не записан
        st = self.state_value()
        self.assertEqual((st["request_id"], st["state"], st["outcome"]), (REQ_ID, "started", None))

        # Следующий запуск: flock свободен, state=started → восстановление и успешное завершение.
        self.started.unlink()
        r2 = self.run_script(BATCH_RC_STUB="0", PUB_RC="0", MC_BATCH_MAX_ATTEMPTS="2")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertIn("action=RECOVER attempt=2", r2.stdout)
        self.assertEqual(self.done_value(), REQ_ID)
        st2 = self.state_value()
        self.assertEqual((st2["state"], st2["outcome"], st2["attempts"]), ("finished", "ok", 2))
        self.assertEqual(len(self.batch_calls()), 2)

    def test_sigterm_mid_batch_keeps_started_and_recovers(self):
        self._interrupt_and_recover(signal.SIGTERM)

    def test_sigkill_mid_batch_keeps_started_and_recovers(self):
        self._interrupt_and_recover(signal.SIGKILL)

    # --- 4. два одновременных запуска ---

    def test_concurrent_start_does_not_overwrite_first_run_state(self):
        release = self.tmp / "release"
        first = self.popen_script(BATCH_RC_STUB="0", PUB_RC="0", BATCH_WAIT_FILE=str(release))
        try:
            self.wait_started(first)
            before = self.state.read_bytes()
            second = self.run_script(BATCH_RC_STUB="0", PUB_RC="0")
            self.assertNotEqual(second.returncode, 0, second.stdout + second.stderr)  # lock занят
            self.assertEqual(self.state.read_bytes(), before)                        # состояние не тронуто
            self.assertEqual(len(self.batch_calls()), 1)                             # второй партию не запускал
        finally:
            release.touch()
        out, _ = first.communicate(timeout=60)
        self.assertEqual(first.returncode, 0, out)
        self.assertEqual(self.done_value(), REQ_ID)
        st = self.state_value()
        self.assertEqual((st["state"], st["outcome"], st["attempts"]), ("finished", "ok", 1))

    # --- 5. совместимость со scheduler.py (контракт не меняется) ---

    def _run_scheduler(self):
        sched = self.mc / "deploy" / "schedule.json"
        sched.write_text('{"slots": [{"id": "slot-x", "at": "00:00", "profile": "saas", '
                         '"topic": "t", "count": 1, "catalog": ""}]}', encoding="utf-8")
        env = self._env()
        r = subprocess.run([sys.executable, str(SCHEDULER), str(self.mc / "deploy" / "batch-request.json")],
                           env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_scheduler_contract_done_unblocks_and_failure_blocks(self):
        # Успех: маркер совпадает с заявкой → scheduler не блокирует следующий слот.
        self.run_script(BATCH_RC_STUB="0", PUB_RC="0")
        self.assertIn("SCHEDULER_DISPATCHED: slot-x", self._run_scheduler())
        # Ошибка: маркера нет, заявка остаётся ожидающей → scheduler блокирует слот (прежний контракт).
        (self.data / ".last-batch-request-id").unlink()
        (self.data / ".scheduler-state.json").unlink()   # слот ещё не диспетчеризован (иначе был бы IDLE)
        (self.mc / "deploy" / "batch-request.json").write_text(
            '{"id": "%s", "count": 1, "topic": "AI tools", "profile": "saas"}' % REQ_ID, encoding="utf-8")
        self.assertIn(f"SCHEDULER_SKIP: pending request {REQ_ID} blocks slot slot-x", self._run_scheduler())


if __name__ == "__main__":
    unittest.main()
