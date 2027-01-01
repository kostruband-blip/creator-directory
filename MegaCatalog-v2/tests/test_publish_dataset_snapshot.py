"""PR-3: побайтовая копия датасета в снимке статуса и атомарная запись экспорта.

Все тесты работают во временных каталогах. Публикация запускается как настоящий процесс
scripts/publish-run-report.py, но git и rsync подменены заглушками в PATH: заглушка clone
создаёт локальный каталог, push только пишет строку в лог. Сеть и реальный server-status
не используются.
"""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from scripts import dataset_snapshot as ds

MEGA = Path(__file__).resolve().parents[1]
PUBLISH = MEGA / "scripts" / "publish-run-report.py"
EXPORT_MJS = MEGA / "scripts" / "export-approved-dataset.mjs"

FAKE_SHA = "a" * 40  # ожидаемое состояние удалённой server-status (ls-remote / rev-parse)
FAKE_GIT = textwrap.dedent('''\
    #!{py}
    import json, os, sys
    from pathlib import Path
    args = sys.argv[1:]
    with open(os.environ["FAKE_GIT_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps(args, ensure_ascii=False) + "\\n")
    if args[:1] == ["ls-remote"]:
        sys.stdout.write("{sha}\\trefs/heads/server-status\\n")
        sys.exit(0)
    if args[:1] == ["clone"]:
        dest = Path(args[-1])
        (dest / ".git").mkdir(parents=True, exist_ok=True)
        (dest / "latest").mkdir(exist_ok=True)   # существующий latest/ как в реальном server-status
        sys.exit(0)
    if args[:1] == ["-C"]:
        wt, sub = args[1], args[2:]
        if sub[:2] == ["rev-parse", "HEAD"]:
            sys.stdout.write("{sha}\\n")
            sys.exit(0)
        if sub[:1] == ["init"]:
            (Path(wt) / ".git").mkdir(parents=True, exist_ok=True)
        if sub[:2] == ["diff", "--cached"]:
            sys.exit(1)                           # есть изменения для коммита
    sys.exit(0)
''')
FAKE_RSYNC = "#!{py}\nimport sys\nsys.exit(0)\n"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class PublishFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pr3-"))
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name, body in (("git", FAKE_GIT), ("rsync", FAKE_RSYNC)):
            p = self.bin / name
            p.write_text(body.format(py=sys.executable, sha=FAKE_SHA), encoding="utf-8")
            p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.root = self.tmp / "root"          # MC_ROOT: живой код (минимум файлов)
        (self.root / "scripts").mkdir(parents=True)
        (self.root / "scripts" / "x.py").write_text("print(1)\n", encoding="utf-8")
        self.data = self.tmp / "data"          # MC_DATA
        (self.data / "research").mkdir(parents=True)
        self.work = self.tmp / "work"          # MC_STATUS_WORK_DIR (рабочие каталоги снимка)
        self.work.mkdir()
        self.log = self.tmp / "git.log"
        self.decoy_cwd = self.tmp / "cwd"
        self.decoy_cwd.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def env(self, **extra):
        env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "HOME": str(self.tmp),
            "PYTHONDONTWRITEBYTECODE": "1",
            "MC_ROOT": str(self.root),
            "MC_DATA": str(self.data),
            "MC_STATUS_WORK_DIR": str(self.work),
            "FAKE_GIT_LOG": str(self.log),
        }
        env.update(extra)
        return {k: v for k, v in env.items() if v is not None}

    def run_publish(self, env, cwd=None):
        return subprocess.run([sys.executable, str(PUBLISH), "REQ-PR3"], env=env,
                              cwd=str(cwd or self.decoy_cwd), capture_output=True, text=True, timeout=120)

    def git_calls(self):
        if not self.log.exists():
            return []
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]

    # dataset: нестандартное форматирование и не-ASCII, чтобы ловить повторную сериализацию
    DATASET = ('{"items":[{"slug":"alpha-tool","name":"Ålpha  Tool","x":1.50}],"note":"тест"}'
               '\n\n').encode("utf-8")


class SnapshotIdentityTests(PublishFixture):
    def _exports(self, data=None, name="exports"):
        d = self.tmp / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "auto-approved-dataset.json").write_bytes(self.DATASET if data is None else data)
        return d

    def test_copy_identity_and_three_hashes_main_catalog(self):
        exp = self._exports()
        src = exp / "auto-approved-dataset.json"
        before = src.read_bytes()
        r = self.run_publish(self.env(MC_EXPORTS_DIR=str(exp)))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(src.read_bytes(), before)                       # исходный файл не изменён
        copy = self.work / "mc-status-export" / "latest" / "exports" / "auto-approved-dataset.json"
        self.assertEqual(copy.read_bytes(), before)                       # побайтовая копия
        status = json.loads((self.work / "mc-status-export" / "latest" / "status.json").read_text("utf-8"))
        meta = status["dataset_snapshot"]
        self.assertEqual(meta["path"], "exports/auto-approved-dataset.json")
        self.assertEqual(meta["size_bytes"], len(before))
        self.assertEqual(len(meta["sha256"]), 64)
        digests = {sha(before), sha(copy.read_bytes()), meta["sha256"]}
        self.assertEqual(len(digests), 1, digests)                        # три SHA-256 совпадают
        # в клоне (заглушка git) копия тоже побайтовая; push только в лог
        wt_copy = self.work / "mc-status-wt" / "latest" / "exports" / "auto-approved-dataset.json"
        self.assertEqual(wt_copy.read_bytes(), before)
        pushes = [c for c in self.git_calls() if "push" in c]
        self.assertEqual(len(pushes), 1)

    def test_copy_identity_catalog_namespace(self):
        exp = self._exports()
        before = (exp / "auto-approved-dataset.json").read_bytes()
        r = self.run_publish(self.env(MC_EXPORTS_DIR=str(exp), MC_CATALOG="kids"))
        self.assertEqual(r.returncode, 0, r.stderr)
        copy = self.work / "mc-status-export" / "latest" / "kids" / "exports" / "auto-approved-dataset.json"
        self.assertEqual(copy.read_bytes(), before)
        wt_copy = self.work / "mc-status-wt" / "latest" / "kids" / "exports" / "auto-approved-dataset.json"
        self.assertEqual(wt_copy.read_bytes(), before)


class ExportsDirFallbackTests(PublishFixture):
    def test_resolve_exports_dir_rules(self):
        root = Path("/opt/x")
        self.assertEqual(ds.resolve_exports_dir({}, root, ""), root / "data" / "exports")
        self.assertEqual(ds.resolve_exports_dir({"MC_EXPORTS_DIR": ""}, root, ""), root / "data" / "exports")
        self.assertEqual(ds.resolve_exports_dir({"MC_EXPORTS_DIR": "   "}, root, ""), root / "data" / "exports")
        self.assertEqual(ds.resolve_exports_dir({"MC_EXPORTS_DIR": " "}, root, "kids"),
                         Path("/var/lib/megacatalog-kids/exports"))
        self.assertEqual(ds.resolve_exports_dir({}, root, "kids"), Path("/var/lib/megacatalog-kids/exports"))
        self.assertEqual(ds.resolve_exports_dir({"MC_EXPORTS_DIR": "/a/b"}, root, "kids"), Path("/a/b"))

    def test_blank_exports_dir_uses_root_fallback_not_cwd(self):
        # MC_ROOT/data/exports содержит датасет A; в cwd лежит декой B с другими байтами.
        fallback = self.root / "data" / "exports"
        fallback.mkdir(parents=True)
        a = self.DATASET
        (fallback / "auto-approved-dataset.json").write_bytes(a)
        (self.decoy_cwd / "auto-approved-dataset.json").write_bytes(
            b'{"items":[{"slug":"decoy"}]}')
        for blank in ("", "   "):
            with self.subTest(blank=repr(blank)):
                shutil.rmtree(self.work / "mc-status-export", ignore_errors=True)
                r = self.run_publish(self.env(MC_EXPORTS_DIR=blank))
                self.assertEqual(r.returncode, 0, r.stderr)
                copy = self.work / "mc-status-export" / "latest" / "exports" / "auto-approved-dataset.json"
                self.assertEqual(copy.read_bytes(), a)
                status = json.loads((self.work / "mc-status-export" / "latest" / "status.json").read_text("utf-8"))
                self.assertEqual(status["dataset_snapshot"]["sha256"], sha(a))


class InvalidDatasetTests(PublishFixture):
    def _case(self, name, write):
        exp = self.tmp / f"exp-{name}"
        exp.mkdir()
        if write is not None:
            (exp / "auto-approved-dataset.json").write_bytes(write)
        r = self.run_publish(self.env(MC_EXPORTS_DIR=str(exp)))
        return exp, r

    def test_invalid_inputs_fail_with_code_7_without_copy_or_commit(self):
        cases = {
            "missing": None,
            "empty": b"",
            "bad_json": b'{"items": [',
            "bad_schema": b'{"items": "not-a-list"}',
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                self.git_log_reset()
                exp, r = self._case(name, payload)
                self.assertEqual(r.returncode, 7, (r.returncode, r.stdout, r.stderr))
                self.assertIn("SNAPSHOT_DATASET_INVALID", r.stderr)
                self.assertFalse((self.work / "mc-status-export" / "latest" / "exports" /
                                  "auto-approved-dataset.json").exists())
                self.assertFalse((self.work / "mc-status-export" / "latest" / "status.json").exists())
                self.assertEqual([c for c in self.git_calls() if c[:1] == ["clone"] or "push" in c
                                  or "commit" in c], [])
                if payload is not None:
                    self.assertEqual((exp / "auto-approved-dataset.json").read_bytes(), payload)

    def git_log_reset(self):
        if self.log.exists():
            self.log.unlink()
        shutil.rmtree(self.work / "mc-status-export", ignore_errors=True)


class HelperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pr3h-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_read_once_returns_original_bytes_and_full_sha(self):
        p = self.tmp / "a.json"
        raw = '{"items":[{"slug":"a"}]}  \n'.encode("utf-8")
        p.write_bytes(raw)
        data, digest, obj = ds.read_dataset_once(p)
        self.assertEqual(data, raw)
        self.assertEqual(digest, sha(raw))
        self.assertEqual(len(digest), 64)
        self.assertEqual(ds.dataset_items(obj), [{"slug": "a"}])

    def test_read_once_rejects_each_invalid_kind(self):
        cases = {
            "dataset_missing": None,
            "dataset_empty": b"",
            "dataset_invalid_json": b"{nope",
            "dataset_invalid_schema": b'{"items": 5}',
        }
        for code, payload in cases.items():
            with self.subTest(code=code):
                p = self.tmp / f"{code}.json"
                if payload is not None:
                    p.write_bytes(payload)
                with self.assertRaises(ds.DatasetSnapshotError) as cm:
                    ds.read_dataset_once(p)
                self.assertEqual(cm.exception.reason, code)

    def test_copy_mismatch_removes_partial_copy(self):
        dst = self.tmp / "snap" / "exports" / "auto-approved-dataset.json"
        data = b'{"items":[]}'
        with self.assertRaises(ds.DatasetSnapshotError) as cm:
            ds.write_snapshot_copy(data, sha(b"other"), dst)
        self.assertEqual(cm.exception.reason, "copy_mismatch")
        self.assertFalse(dst.exists())

    def test_copy_success_is_bytewise_identical(self):
        dst = self.tmp / "snap" / "auto-approved-dataset.json"
        data = '{"items":[{"slug":"ü"}]}\r\n'.encode("utf-8")
        ds.write_snapshot_copy(data, sha(data), dst)
        self.assertEqual(dst.read_bytes(), data)
        self.assertEqual(ds.snapshot_metadata(len(data), sha(data)),
                         {"path": "exports/auto-approved-dataset.json", "sha256": sha(data),
                          "size_bytes": len(data)})


class ExportAtomicWriteTests(unittest.TestCase):
    """export-approved-dataset.mjs: запись через временный файл и renameSync."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pr3e-"))
        (self.tmp / "research").mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_export(self, exp):
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(self.tmp),
            "MC_DATA": str(self.tmp),
            "MC_EXPORTS_DIR": str(exp),
            "MC_ROOT": str(MEGA),
            "NODE_OPTIONS": "--experimental-strip-types",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        return subprocess.run(["node", str(EXPORT_MJS)], env=env, cwd=str(MEGA),
                              capture_output=True, text=True, timeout=300)

    def test_export_replaces_file_atomically_and_stays_valid_json(self):
        exp = self.tmp / "exports"
        r1 = self._run_export(exp)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        target = exp / "auto-approved-dataset.json"
        ino1 = target.stat().st_ino
        json.loads(target.read_text(encoding="utf-8"))                 # валидный JSON
        r2 = self._run_export(exp)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        # rename даёт новый inode; прямая перезапись сохранила бы его.
        self.assertNotEqual(target.stat().st_ino, ino1)
        doc = json.loads(target.read_text(encoding="utf-8"))
        self.assertIn("items", doc)
        self.assertIn("quarantined", doc)
        self.assertEqual([p.name for p in exp.iterdir() if ".tmp-" in p.name], [])


if __name__ == "__main__":
    unittest.main()
