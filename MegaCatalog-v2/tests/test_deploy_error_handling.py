"""P1: обработка ошибок деплоя и проверка заголовка x-vercel-error.

Запускаются настоящие scripts/run-batch.sh и scripts/redeploy-site.sh. Окружение без сети:
  * VERCEL CLI заменён заглушкой npx (код выхода задаётся STUB_NPX_RC);
  * этапы конвейера (batch_waves, pipeline_guards, build-full-cards) заменены заглушкой Python,
    остальные вызовы Python (heredoc-проверки, parse_deploy_output) идут в реальный python3;
  * production URL — локальный HTTP-сервер на 127.0.0.1 с управляемым ответом.

Проверяется: ненулевой код CLI доходит до статуса failed и возвращает ненулевой код; HTTP 200
с x-vercel-error отвергается (даже с пустым телом); обычный HTTP 200 проходит.

Запуск: из MegaCatalog-v2:  python3 -m unittest tests.test_deploy_error_handling -v
"""
import json
import os
import shutil
import stat
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_BATCH = ROOT / "scripts" / "run-batch.sh"
REDEPLOY = ROOT / "scripts" / "redeploy-site.sh"

# Заглушка Python: этапы конвейера и сборка сайта — no-op; остальное — реальный python3.
FAKE_PYTHON = """#!/bin/bash
echo "PY $*" >> "$CALL_LOG"
case "$*" in
  *batch_waves*|*pipeline_guards*|*build-full-cards*) exit 0 ;;
  *) exec python3 "$@" ;;
esac
"""

# Заглушка VERCEL CLI: печатает строки Inspect/Production и завершается с кодом STUB_NPX_RC.
FAKE_NPX = """#!/bin/bash
echo "NPX $*" >> "$CALL_LOG"
echo "Inspect    https://vercel.com/team/proj/dep_test123 [1s]"
echo "Production https://proj-test.vercel.app [1s]"
exit "${STUB_NPX_RC:-0}"
"""


def _exe(path, text):
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class _Handler(BaseHTTPRequestHandler):
    # mode: "plain" — HTTP 200 без заголовка; "vercel_empty" — HTTP 200, x-vercel-error: NOT_FOUND, пустое тело;
    # "vercel_body" — HTTP 200, x-vercel-error: NOT_FOUND, обычное тело.
    mode = "plain"

    def do_GET(self):
        body = b"" if self.mode == "vercel_empty" else b"<html><body>MegaCatalog</body></html>"
        self.send_response(200)
        if self.mode in ("vercel_empty", "vercel_body"):
            self.send_header("x-vercel-error", "NOT_FOUND")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # тишина в выводе тестов
        pass


class _DeployTestBase(unittest.TestCase):
    script = None
    status_name = ".last-deploy-status.json"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.root = base / "root"
        (self.root / ".venv" / "bin").mkdir(parents=True)
        (self.root / "scripts").mkdir(parents=True)
        shutil.copy(ROOT / "scripts" / "parse_deploy_output.py", self.root / "scripts" / "parse_deploy_output.py")
        _exe(self.root / ".venv" / "bin" / "python", FAKE_PYTHON)
        self.bin = base / "bin"
        self.bin.mkdir()
        _exe(self.bin / "npx", FAKE_NPX)
        self.data = base / "data"
        self.exports = self.data / "exports"
        (self.exports / "site-live").mkdir(parents=True)
        (self.exports / "auto-approved-dataset.json").write_text('{"items": []}\n', encoding="utf-8")
        self.log = base / "calls.log"

        _Handler.mode = "plain"
        self.server = HTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self._tmp.cleanup()

    def run_script(self, npx_rc=0, mode="plain"):
        _Handler.mode = mode
        env = {k: v for k, v in os.environ.items()
               if k not in ("MC_PUBLISH_STATUS", "VERCEL_TOKEN", "SITE_ORIGIN", "MC_CATALOG", "MC_PROFILE")}
        env.update({
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "MC_ROOT": str(self.root),
            "MC_PYTHON": str(self.root / ".venv" / "bin" / "python"),
            "MC_DATA": str(self.data),
            "MC_EXPORTS_DIR": str(self.exports),
            "VERCEL_PROJECT": "megacatalog-test",
            "VERCEL_TOKEN": "test-token",
            "SITE_ORIGIN": f"http://127.0.0.1:{self.port}",
            "STUB_NPX_RC": str(npx_rc),
            "CALL_LOG": str(self.log),
        })
        return subprocess.run(["bash", str(self.script), "topic", "1"] if self.script == RUN_BATCH else ["bash", str(self.script)],
                              env=env, cwd=str(self.root), capture_output=True, text=True, timeout=120)

    def status(self):
        return json.loads((self.data / self.status_name).read_text(encoding="utf-8"))


class RunBatchDeployErrorTest(_DeployTestBase):
    script = RUN_BATCH

    def test_cli_nonzero_exit_reaches_failed_status(self):
        r = self.run_script(npx_rc=7)
        self.assertEqual(r.returncode, 7, r.stdout + r.stderr)
        self.assertIn("DEPLOY_FAILED: rc=7", r.stdout)
        st = self.status()
        self.assertEqual(st["vercel_deploy_status"], "failed")
        self.assertFalse(st["production_verified"])
        self.assertIn("rc=7", st["deployment_error"])

    def test_http_200_with_vercel_error_header_empty_body_fails(self):
        r = self.run_script(npx_rc=0, mode="vercel_empty")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("DEPLOY_VERIFY_FAILED", r.stdout)
        st = self.status()
        self.assertEqual(st["vercel_deploy_status"], "failed")
        self.assertFalse(st["production_verified"])
        self.assertIn("x-vercel-error=NOT_FOUND", r.stderr)

    def test_http_200_with_vercel_error_header_and_body_fails(self):
        r = self.run_script(npx_rc=0, mode="vercel_body")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.status()["vercel_deploy_status"], "failed")

    def test_plain_http_200_without_header_passes(self):
        r = self.run_script(npx_rc=0, mode="plain")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("DEPLOY_OK", r.stdout)
        st = self.status()
        self.assertEqual(st["vercel_deploy_status"], "deployed")
        self.assertTrue(st["production_verified"])


class RedeployDeployErrorTest(_DeployTestBase):
    script = REDEPLOY

    def test_cli_nonzero_exit_reaches_failed_status(self):
        r = self.run_script(npx_rc=7)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ERROR: vercel deploy упал", r.stdout)
        st = self.status()
        self.assertEqual(st["vercel_deploy_status"], "failed")
        self.assertIn("rc=7", st["deployment_error"])

    def test_http_200_with_vercel_error_header_empty_body_fails(self):
        r = self.run_script(npx_rc=0, mode="vercel_empty")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("проверка production не прошла", r.stdout)
        st = self.status()
        self.assertEqual(st["vercel_deploy_status"], "failed")
        self.assertFalse(st["production_verified"])
        self.assertIn("x-vercel-error=NOT_FOUND", r.stderr)

    def test_http_200_with_vercel_error_header_and_body_fails(self):
        r = self.run_script(npx_rc=0, mode="vercel_body")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.status()["vercel_deploy_status"], "failed")

    def test_plain_http_200_without_header_passes(self):
        r = self.run_script(npx_rc=0, mode="plain")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("REDEPLOY_OK", r.stdout)
        st = self.status()
        self.assertEqual(st["vercel_deploy_status"], "deployed")
        self.assertTrue(st["production_verified"])


if __name__ == "__main__":
    unittest.main()
