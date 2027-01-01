"""PR-3: безопасная публикация server-status на реальном git (локальный bare-репозиторий).

Сети и GitHub нет: SSH-URL публикации подменяется через GIT_CONFIG_GLOBAL (insteadOf) на путь
временного bare-репозитория. В PATH первым стоит обёртка `git`: она пишет каждый вызов в лог и
по переменным окружения имитирует сбой clone/push/ls-remote или гонку (ветка сдвигается до push).
Реальный git вызывается по абсолютному пути из REAL_GIT.
"""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

MEGA = Path(__file__).resolve().parents[1]
PUBLISH = MEGA / "scripts" / "publish-run-report.py"
REAL_GIT = shutil.which("git")
SSH_URL = "git@creator-directory-mega:kostruband-blip/creator-directory.git"
DATASET = ('{"items":[{"slug":"alpha-tool","name":"Alpha"}],"note":"тест"}\n').encode("utf-8")

WRAPPER_GIT = textwrap.dedent('''\
    #!/bin/sh
    printf '%s\\n' "$*" >> "$PUBLISH_GIT_LOG"
    sub="$1"
    if [ "$1" = "-C" ]; then sub="$3"; fi
    case "$sub" in
      ls-remote)
        if [ -n "$FAIL_LSREMOTE" ]; then echo "fatal: injected ls-remote failure" >&2; exit 128; fi ;;
      clone)
        if [ -n "$FAIL_CLONE" ]; then echo "fatal: injected clone failure" >&2; exit 128; fi ;;
      push)
        if [ -n "$RACE_REMOTE" ] && [ ! -e "$RACE_MARK" ]; then
          : > "$RACE_MARK"
          T="$(mktemp -d)"
          "$REAL_GIT" clone -q "$RACE_REMOTE" "$T/c" >/dev/null 2>&1
          cd "$T/c" && echo foreign2 > other.txt && "$REAL_GIT" add other.txt \\
            && "$REAL_GIT" -c user.name=other -c user.email=other@local commit -qm foreign2 \\
            && "$REAL_GIT" push -q origin HEAD:refs/heads/server-status >/dev/null 2>&1
          cd /
          rm -rf "$T"
        fi
        if [ -n "$FAIL_PUSH" ]; then
          echo "fatal: unable to access 'https://github.com/x/y': Could not resolve host" >&2
          exit 128
        fi ;;
    esac
    exec "$REAL_GIT" "$@"
''')
FAKE_RSYNC = "#!{py}\nimport sys\nsys.exit(0)\n"


@unittest.skipUnless(REAL_GIT, "git не найден")
class PublishPushLeaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pr3lease-"))
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name, body in (("git", WRAPPER_GIT), ("rsync", FAKE_RSYNC)):
            p = self.bin / name
            p.write_text(body.format(py=sys.executable) if name == "rsync" else body, encoding="utf-8")
            p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.remote = self.tmp / "remote.git"
        self.seed = self.tmp / "seed"
        self._make_remote()
        self.gitconfig = self.tmp / "gitconfig"
        self.gitconfig.write_text(
            f'[url "{self.remote}"]\n\tinsteadOf = {SSH_URL}\n', encoding="utf-8")
        self.root = self.tmp / "root"
        (self.root / "scripts").mkdir(parents=True)
        (self.root / "scripts" / "x.py").write_text("print(1)\n", encoding="utf-8")
        self.data = self.tmp / "data"
        (self.data / "research").mkdir(parents=True)
        self.exports = self.tmp / "exports"
        self.exports.mkdir()
        (self.exports / "auto-approved-dataset.json").write_bytes(DATASET)
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.log = self.tmp / "git.log"
        self.cwd = self.tmp / "cwd"
        self.cwd.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # --- helpers ---

    def git(self, *args, cwd=None, gitdir=None):
        cmd = [REAL_GIT]
        if gitdir is not None:
            cmd += ["--git-dir", str(gitdir)]
        cmd += ["-c", "user.name=t", "-c", "user.email=t@local", *args]
        r = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, (args, r.stderr))
        return r.stdout.strip()

    def _make_remote(self):
        self.git("init", "-q", "--bare", str(self.remote))
        self.git("symbolic-ref", "HEAD", "refs/heads/server-status", gitdir=self.remote)
        self.git("init", "-q", str(self.seed))
        (self.seed / "latest" / "kids-products").mkdir(parents=True)
        (self.seed / "latest" / "kids-products" / "report.txt").write_text("foreign\n", encoding="utf-8")
        self.git("add", "-A", cwd=self.seed)
        self.git("commit", "-qm", "foreign report", cwd=self.seed)
        self.git("push", "-q", str(self.remote), "HEAD:refs/heads/server-status", cwd=self.seed)
        self.foreign_sha = self.remote_head()

    def remote_head(self):
        return self.git("rev-parse", "refs/heads/server-status", gitdir=self.remote)

    def remote_blob(self, path):
        return self.git("show", f"refs/heads/server-status:{path}", gitdir=self.remote)

    def env(self, **extra):
        env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "HOME": str(self.tmp),
            "GIT_CONFIG_GLOBAL": str(self.gitconfig),
            "GIT_CONFIG_NOSYSTEM": "1",
            "REAL_GIT": REAL_GIT,
            "PUBLISH_GIT_LOG": str(self.log),
            "PYTHONDONTWRITEBYTECODE": "1",
            "MC_ROOT": str(self.root),
            "MC_DATA": str(self.data),
            "MC_EXPORTS_DIR": str(self.exports),
            "MC_STATUS_WORK_DIR": str(self.work),
        }
        env.update(extra)
        return env

    def run_publish(self, **extra):
        return subprocess.run([sys.executable, str(PUBLISH), "REQ-PR3"], env=self.env(**extra),
                              cwd=str(self.cwd), capture_output=True, text=True, timeout=180)

    def calls(self):
        if not self.log.exists():
            return []
        return self.log.read_text(encoding="utf-8").splitlines()

    def push_calls(self):
        return [c for c in self.calls() if " push " in f" {c} " or c.startswith("push ")]

    # --- tests ---

    def test_expected_sha_matches_push_uses_lease_and_keeps_history(self):
        r = self.run_publish()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("REPORT_PUBLISHED", r.stdout)
        pushes = self.push_calls()
        self.assertEqual(len(pushes), 1, pushes)
        self.assertIn(f"--force-with-lease=refs/heads/server-status:{self.foreign_sha}", pushes[0])
        for c in self.calls():
            self.assertNotIn(" --force ", f" {c} ")
        new_head = self.remote_head()
        self.assertNotEqual(new_head, self.foreign_sha)
        parent = self.git("rev-parse", f"{new_head}^", gitdir=self.remote)
        self.assertEqual(parent, self.foreign_sha)                       # история сохранена
        self.assertEqual(self.remote_blob("latest/kids-products/report.txt"), "foreign")  # чужой каталог цел

    def test_remote_moved_before_push_is_rejected_with_code_6(self):
        mark = self.tmp / "race.mark"
        r = self.run_publish(RACE_REMOTE=str(self.remote), RACE_MARK=str(mark))
        self.assertEqual(r.returncode, 6, (r.returncode, r.stdout, r.stderr))
        self.assertIn("PUBLISH_LEASE_CONFLICT", r.stderr)
        self.assertNotIn("REPORT_PUBLISHED", r.stdout)
        head_after = self.remote_head()
        self.assertEqual(self.git("show", "-s", "--format=%s", head_after, gitdir=self.remote), "foreign2")
        self.assertEqual(self.remote_blob("other.txt"), "foreign2")       # чужой коммит сохранён
        self.assertEqual(self.git("rev-parse", f"{head_after}^", gitdir=self.remote), self.foreign_sha)
        self.assertEqual(len(self.push_calls()), 1, self.push_calls())    # один наш push, без повтора

    def test_clone_failure_exits_without_init_or_push(self):
        r = self.run_publish(FAIL_CLONE="1")
        self.assertEqual(r.returncode, 6, (r.returncode, r.stderr))
        self.assertIn("PUBLISH_GIT_FAILED", r.stderr)
        calls = self.calls()
        self.assertFalse(any(c.split()[-1:] == ["init"] or " init " in f" {c} " for c in calls), calls)
        self.assertFalse(any("remote add" in c for c in calls), calls)
        self.assertEqual(self.push_calls(), [])
        self.assertEqual(self.remote_head(), self.foreign_sha)

    def test_network_push_error_exits_nonzero_without_force_fallback(self):
        r = self.run_publish(FAIL_PUSH="1")
        self.assertEqual(r.returncode, 6, (r.returncode, r.stderr))
        self.assertIn("PUBLISH_GIT_FAILED", r.stderr)
        pushes = self.push_calls()
        self.assertEqual(len(pushes), 1, pushes)                         # ровно одна попытка
        for c in self.calls():
            self.assertNotIn(" --force ", f" {c} ")
        self.assertEqual(self.remote_head(), self.foreign_sha)

    def test_ls_remote_failure_stops_before_clone(self):
        r = self.run_publish(FAIL_LSREMOTE="1")
        self.assertEqual(r.returncode, 6, (r.returncode, r.stderr))
        self.assertFalse(any(c.startswith("clone") for c in self.calls()), self.calls())
        self.assertEqual(self.push_calls(), [])


if __name__ == "__main__":
    unittest.main()
