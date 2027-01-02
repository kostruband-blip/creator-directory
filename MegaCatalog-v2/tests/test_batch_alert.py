"""Оповещение о сбое партии и лимит попыток по умолчанию (run-requested-batch.sh, batch_alert.py).

Запускается реальный run-requested-batch.sh с заглушками sudo, git, rsync, scheduler.py,
publish-run-report.py и run-batch.sh. Оповещения уходят на локальный HTTP-сервер 127.0.0.1
(Telegram API подменяется через MC_ALERT_TG_API_BASE). Внешней сети нет.
"""
import http.server
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run-requested-batch.sh"
ALERT_PY = ROOT / "scripts" / "batch_alert.py"
REQ_ID = "REQ-ALERT-1"
TG_TOKEN = "TGSECRET-4242"

STUB_SCHEDULER = """import sys
print("SCHEDULER_IDLE")
sys.exit(0)
"""

STUB_PUBLISH = """import os, sys
rc = int(os.environ.get("PUB_RC", "0"))
if rc == 0:
    print("REPORT_PUBLISHED: " + sys.argv[1])
else:
    print("PUBLISH_GIT_FAILED: injected rc=" + str(rc), file=sys.stderr)
sys.exit(rc)
"""

STUB_BATCH = """#!/bin/bash
echo "BATCH $*" >> "$CALL_LOG"
rc="${BATCH_RC_STUB:-0}"
if [ "$rc" = "0" ]; then echo "BATCH_RESULT: ok"; fi
exit "$rc"
"""

STUB_SUDO = """#!/bin/bash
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
exit 0
"""


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        srv = self.server
        srv.requests.append({"path": self.path, "body": body.decode("utf-8"),
                             "ctype": self.headers.get("Content-Type", "")})
        status = srv.fail_status or 200
        payload = b'{"ok": true}' if status == 200 else b'{"ok": false}'
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):  # тишина в выводе тестов
        pass


class _LocalServer:
    def __init__(self):
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.requests = []
        self.httpd.fail_status = None
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    @property
    def requests(self):
        return self.httpd.requests

    @property
    def fail_status(self):
        return self.httpd.fail_status

    @fail_status.setter
    def fail_status(self, value):
        self.httpd.fail_status = value


def _closed_port_url():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}/hook"


class BatchAlertTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alert-t-"))
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self._exe(self.bin / "sudo", STUB_SUDO)
        self._exe(self.bin / "git", STUB_NOOP)
        self._exe(self.bin / "rsync", STUB_NOOP)

        self.mc = self.tmp / "mc"
        (self.mc / "scripts").mkdir(parents=True)
        (self.mc / "deploy").mkdir()
        (self.mc / "data").mkdir()
        venv_bin = self.mc / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        os.symlink(sys.executable, venv_bin / "python")
        (self.mc / "scripts" / "scheduler.py").write_text(STUB_SCHEDULER, encoding="utf-8")
        (self.mc / "scripts" / "publish-run-report.py").write_text(STUB_PUBLISH, encoding="utf-8")
        shutil.copy(ROOT / "scripts" / "batch_run_state.py", self.mc / "scripts" / "batch_run_state.py")
        shutil.copy(ALERT_PY, self.mc / "scripts" / "batch_alert.py")
        self._exe(self.mc / "scripts" / "run-batch.sh", STUB_BATCH)
        (self.mc / "deploy" / "batch-request.json").write_text(
            '{"id": "%s", "count": 1, "topic": "AI tools", "profile": "saas"}' % REQ_ID, encoding="utf-8")

        self.repo = self.tmp / "repo"
        (self.repo / ".git").mkdir(parents=True)
        self.data = self.tmp / "data"
        self.call_log = self.tmp / "calls.log"
        self.server = _LocalServer().start()

    def tearDown(self):
        self.server.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _exe(self, path, body):
        path.write_text(body, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def run_script(self, **extra):
        # Окружение собирается с нуля: переменные хоста (в т.ч. MC_ALERT_*) не просачиваются.
        env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(self.tmp),
            "LANG": "C.UTF-8",
            "MC_ROOT": str(self.mc),
            "MC_REPO_GIT": str(self.repo),
            "MC_DEPLOY_LOCK": str(self.tmp / "no-such-lock"),
            "MC_DATA": str(self.data),
            "MC_EXPORTS_DIR": str(self.tmp / "exports"),
            "MC_BATCH_RETRY_COOLDOWN_SEC": "1800",
            "CALL_LOG": str(self.call_log),
            "BATCH_RC_STUB": "0",
            "PUB_RC": "0",
        }
        env.update(extra)
        return subprocess.run(["bash", str(SCRIPT)], env=env, cwd=str(self.tmp),
                              capture_output=True, text=True, timeout=120)

    def run_log(self):
        p = self.data / f"run-{REQ_ID}.log"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def batch_calls(self):
        if not self.call_log.exists():
            return []
        return [c for c in self.call_log.read_text(encoding="utf-8").splitlines() if c.startswith("BATCH ")]

    # --- лимит попыток по умолчанию ---

    def test_default_limit_exhausts_after_first_failure(self):
        r1 = self.run_script(BATCH_RC_STUB="4")
        self.assertEqual(r1.returncode, 4, r1.stdout + r1.stderr)
        self.assertEqual(len(self.batch_calls()), 1)

        # Повторный запуск cron сразу после сбоя (cooldown 1800 с не истёк): без второй попытки.
        r2 = self.run_script(BATCH_RC_STUB="0")
        out = r2.stdout + r2.stderr
        self.assertEqual(r2.returncode, 0, out)
        self.assertIn("reason=retry_exhausted attempts=1 max=1", r2.stdout)
        self.assertNotIn("reason=cooldown", r2.stdout)
        self.assertEqual(len(self.batch_calls()), 1)               # вторая попытка не запущена
        self.assertFalse((self.data / ".last-batch-request-id").exists())

    def test_limit_override_restores_retry(self):
        r1 = self.run_script(BATCH_RC_STUB="4")
        self.assertEqual(r1.returncode, 4, r1.stdout + r1.stderr)
        r2 = self.run_script(BATCH_RC_STUB="0", MC_BATCH_MAX_ATTEMPTS="2",
                             MC_BATCH_RETRY_COOLDOWN_SEC="0")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertIn("action=RETRY attempt=2", r2.stdout)
        self.assertEqual(len(self.batch_calls()), 2)

    # --- доставка оповещения ---

    def test_webhook_delivers_request_and_codes_without_secrets(self):
        hook = self.server.base + "/hook"
        r = self.run_script(BATCH_RC_STUB="4", PUB_RC="0", MC_ALERT_WEBHOOK_URL=hook)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 4, out)                     # исходный код партии сохранён
        self.assertEqual(len(self.server.requests), 1)
        req = self.server.requests[0]
        self.assertEqual(req["path"], "/hook")
        self.assertIn("application/json", req["ctype"])
        payload = json.loads(req["body"])
        self.assertEqual(payload["request_id"], REQ_ID)
        self.assertEqual(payload["batch_rc"], "4")
        self.assertEqual(payload["publish_rc"], "0")
        self.assertEqual(payload["reason"], "batch_failed")
        self.assertIn("BATCH_ALERT_SENT: channel=webhook", out)
        self.assertIn("BATCH_ALERT_SENT: channel=webhook", self.run_log())

    def test_telegram_delivers_message_without_token_in_output(self):
        r = self.run_script(BATCH_RC_STUB="0", PUB_RC="6", MC_ALERT_TG_TOKEN=TG_TOKEN,
                            MC_ALERT_TG_CHAT_ID="-100500",
                            MC_ALERT_TG_API_BASE=self.server.base)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 6, out)                     # код публикации сохранён
        self.assertEqual(len(self.server.requests), 1)
        req = self.server.requests[0]
        self.assertEqual(req["path"], f"/bot{TG_TOKEN}/sendMessage")
        payload = json.loads(req["body"])
        self.assertEqual(payload["chat_id"], "-100500")
        text = payload["text"]
        self.assertIn(f"request_id={REQ_ID}", text)
        self.assertIn("batch_rc=0", text)
        self.assertIn("publish_rc=6", text)
        self.assertIn("BATCH_ALERT_SENT: channel=telegram", out)
        # Токен есть только в URL запроса; в выводе и журнале его нет.
        self.assertNotIn(TG_TOKEN, out)
        self.assertNotIn(TG_TOKEN, self.run_log())

    def test_telegram_http_error_does_not_leak_token(self):
        self.server.fail_status = 500
        r = self.run_script(BATCH_RC_STUB="4", MC_ALERT_TG_TOKEN=TG_TOKEN,
                            MC_ALERT_TG_CHAT_ID="-100500", MC_ALERT_TG_API_BASE=self.server.base)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 4, out)
        self.assertIn("BATCH_ALERT_SEND_FAILED: channel=telegram reason=HTTPError http=500", self.run_log())
        self.assertNotIn(TG_TOKEN, out + self.run_log())

    def test_success_sends_no_alert(self):
        r = self.run_script(BATCH_RC_STUB="0", PUB_RC="0",
                            MC_ALERT_WEBHOOK_URL=self.server.base + "/hook")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.server.requests, [])
        self.assertNotIn("BATCH_ALERT_", self.run_log())

    # --- сбои доставки и отсутствие настроек: код возврата не меняется ---

    def test_unreachable_endpoint_keeps_batch_rc(self):
        r = self.run_script(BATCH_RC_STUB="4", PUB_RC="0", MC_ALERT_WEBHOOK_URL=_closed_port_url())
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 4, out)
        self.assertIn("BATCH_ALERT_SEND_FAILED: channel=webhook reason=URLError", self.run_log())
        self.assertIn("RUN_RESULT: failed batch_rc=4 publish_rc=0", self.run_log())
        self.assertNotIn("Traceback", out)

    def test_unreachable_endpoint_keeps_publish_rc(self):
        r = self.run_script(BATCH_RC_STUB="0", PUB_RC="6", MC_ALERT_WEBHOOK_URL=_closed_port_url())
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        self.assertIn("BATCH_ALERT_SEND_FAILED", self.run_log())
        self.assertIn("RUN_RESULT: failed publish_rc=6", self.run_log())

    def test_unconfigured_alert_is_explicit_and_keeps_batch_rc(self):
        r = self.run_script(BATCH_RC_STUB="4", PUB_RC="0")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("BATCH_ALERT_UNCONFIGURED", self.run_log())
        self.assertNotIn("BATCH_ALERT_SENT", self.run_log())

    def test_helper_cli_contract(self):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"}
        bad = subprocess.run([sys.executable, str(ALERT_PY), "only-one-arg"],
                             env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(bad.returncode, 2)
        none = subprocess.run([sys.executable, str(ALERT_PY), REQ_ID, "main", "4", "0"],
                              env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(none.returncode, 0)
        self.assertIn("BATCH_ALERT_UNCONFIGURED", none.stdout)
        self.assertNotIn("Traceback", none.stderr)


if __name__ == "__main__":
    unittest.main()
