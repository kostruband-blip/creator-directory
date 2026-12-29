"""AUD-10: тесты симметричного baseline/head comparator."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.compare_test_failures import (
    _classify, _norm_node_name, _venv_python, _python_deps_manifest,
    _pip_install_args, _create_python_env, DEFAULT_BASELINE_SHA,
)


class NormNodeNameTests(unittest.TestCase):
    def test_strips_numbering(self):
        self.assertEqual(
            _norm_node_name("8 buildAndWriteStaticSite writes ..."),
            "buildAndWriteStaticSite writes ...")

    def test_strips_range(self):
        self.assertEqual(
            _norm_node_name("133-137 stage14-site-generator: 5 tests"),
            "stage14-site-generator: 5 tests")

    def test_strips_dash_prefix(self):
        self.assertEqual(
            _norm_node_name("- R7-08 (R7-02): enforces ..."),
            "R7-08 (R7-02): enforces ...")


class ClassifyTests(unittest.TestCase):
    """Симметричная классификация suite."""

    def _base(self, failures=(), returncode_ok=None, tests=10):
        # returncode должен соответствовать наличию failure: есть failure
        # → ненулевой returncode (suite пробежала с падениями).
        if returncode_ok is None:
            returncode_ok = not failures
        return {"failures": list(failures), "returncode_ok": returncode_ok,
                "tests_detected": tests,
                "returncode": 0 if returncode_ok else 1}

    def test_pass(self):
        r = _classify("python", self._base(), self._base())
        self.assertEqual(r["status"], "PASS")

    def test_regression(self):
        b = self._base(failures=["test_a"])
        h = self._base(failures=["test_a", "test_new"])
        r = _classify("python", b, h)
        self.assertEqual(r["status"], "REGRESSION")
        self.assertIn("test_new", r["new_failures"])

    def test_baseline_failure(self):
        b = self._base(failures=["test_a"])
        h = self._base(failures=["test_a"])
        r = _classify("python", b, h)
        self.assertEqual(r["status"], "BASELINE_FAILURE")

    def test_fixed(self):
        b = self._base(failures=["test_a"])
        h = self._base(failures=[])
        r = _classify("python", b, h)
        self.assertEqual(r["status"], "FIXED")

    def test_infra_error(self):
        b = self._base()
        h = {"status": "INFRA_ERROR", "reason": "npm ci failed"}
        r = _classify("node", b, h)
        self.assertEqual(r["status"], "INFRA_ERROR")

    def test_inconclusive_zero_tests(self):
        # 0 обнаруженных тестов — не PASS.
        b = self._base(tests=0)
        h = self._base(tests=0)
        r = _classify("python", b, h)
        self.assertEqual(r["status"], "INCONCLUSIVE")

    def test_returncode_nonzero_with_failures_is_baseline_failure(self):
        # returncode != 0 при наличии failure — suite пробежала (не сбой).
        b = self._base(failures=["test_a"], returncode_ok=False)
        h = self._base(failures=["test_a"], returncode_ok=False)
        r = _classify("python", b, h)
        self.assertEqual(r["status"], "BASELINE_FAILURE")

    def test_nonzero_returncode_without_failures_is_inconclusive(self):
        # Ненулевой returncode, но нет распознанных FAIL-строк → не PASS.
        b = self._base(returncode_ok=False, tests=10)
        h = self._base(returncode_ok=False, tests=10)
        r = _classify("python", b, h)
        self.assertEqual(r["status"], "INCONCLUSIVE")
        self.assertIn("nonzero_returncode_without_failures", r["reason"])

    def test_zero_returncode_with_failures_is_inconclusive(self):
        # Нулевой returncode, но failure распознаны — несогласованность.
        b = self._base(failures=["test_a"], returncode_ok=True)
        h = self._base(failures=["test_a"], returncode_ok=True)
        r = _classify("python", b, h)
        self.assertEqual(r["status"], "INCONCLUSIVE")
        self.assertIn("zero_returncode_with_failures", r["reason"])


class PythonEnvTests(unittest.TestCase):
    """AUD-10: изолированные Python-окружения и детекция зависимостей."""

    def test_venv_python_posix(self):
        import os
        if os.name != "nt":
            py = _venv_python(Path("/tmp/venv"))
            self.assertEqual(py, Path("/tmp/venv/bin/python"))

    def test_venv_python_windows(self):
        import unittest.mock as mock
        # Path объект создаём до mock — на POSIX WindowsPath невозможен.
        vdir = Path("/tmp/venv")
        with mock.patch("scripts.compare_test_failures.os.name", "nt"):
            py_win = _venv_python(vdir)
        self.assertEqual(py_win, Path("/tmp/venv/Scripts/python.exe"))

    def test_deps_manifest_none(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path, kind = _python_deps_manifest(Path(d))
            self.assertIsNone(path)
            self.assertEqual(kind, "none")

    def test_deps_manifest_requirements(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            mc = Path(d)
            (mc / "requirements.txt").write_text("requests\n")
            path, kind = _python_deps_manifest(mc)
            self.assertEqual(path, mc / "requirements.txt")
            self.assertEqual(kind, "requirements")

    def test_pip_install_args_requirements(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            mc = Path(d)
            req = mc / "requirements.txt"
            req.write_text("requests\n")
            args = _pip_install_args("requirements", req, mc)
            self.assertIsNotNone(args)
            self.assertIn("-r", args)
            self.assertIn(str(req), args)

    def test_pip_install_args_pyproject(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            mc = Path(d)
            pp = mc / "pyproject.toml"
            pp.write_text("[project]\n")
            args = _pip_install_args("pyproject", pp, mc)
            self.assertIsNotNone(args)
            # pyproject → проектная установка (-e mc), не -r
            self.assertNotIn("-r", args)
            self.assertIn("-e", args)
            self.assertIn(str(mc), args)

    def test_create_python_env_installs_requirements(self):
        # Интеграционный: реально создаёт venv и устанавливает зависимость
        # из requirements.txt в изолированном окружении (AUD-10).
        import tempfile, os
        if os.name == "nt":
            self.skipTest("POSIX-venv path")
        with tempfile.TemporaryDirectory() as d:
            wt = Path(d) / "wt"
            mc = wt / "MegaCatalog-v2"
            mc.mkdir(parents=True)
            (mc / "requirements.txt").write_text("wheel\n")
            env = _create_python_env(wt)
            try:
                self.assertEqual(env["status"], "OK")
                self.assertEqual(env["deps_kind"], "requirements")
                self.assertNotEqual(env["deps_hash"], "stdlib-only")
                self.assertTrue(env["python"].startswith(str(mc)))
            finally:
                import shutil
                shutil.rmtree(wt, ignore_errors=True)

    def test_create_python_env_stdlib_only(self):
        # stdlib-only worktree — без requirements/pyproject.
        import tempfile, os
        if os.name == "nt":
            self.skipTest("POSIX-venv path")
        with tempfile.TemporaryDirectory() as d:
            wt = Path(d) / "wt"
            mc = wt / "MegaCatalog-v2"
            mc.mkdir(parents=True)
            env = _create_python_env(wt)
            try:
                self.assertEqual(env["status"], "OK")
                self.assertEqual(env["deps_kind"], "none")
                self.assertEqual(env["deps_hash"], "stdlib-only")
            finally:
                import shutil
                shutil.rmtree(wt, ignore_errors=True)

    def test_pip_install_args_unsupported(self):
        from pathlib import Path
        self.assertIsNone(_pip_install_args("unknown", Path("/x"), Path("/y")))

    def test_deps_manifest_requirements_family(self):
        # requirements-семейство: requirements-prod.txt тоже обнаруживается.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            mc = Path(d)
            (mc / "requirements-prod.txt").write_text("x\n")
            path, kind = _python_deps_manifest(mc)
            self.assertEqual(path, mc / "requirements-prod.txt")
            self.assertEqual(kind, "requirements")

    def test_deps_manifest_prioritizes_requirements_txt(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            mc = Path(d)
            (mc / "requirements-prod.txt").write_text("x\n")
            (mc / "requirements.txt").write_text("y\n")
            path, kind = _python_deps_manifest(mc)
            self.assertEqual(path, mc / "requirements.txt")

    def test_pip_freeze_failure_is_infra_error(self):
        # AUD-10: неудачный pip freeze → INFRA_ERROR, не условный хеш.
        import tempfile, os, unittest.mock as mock
        if os.name == "nt":
            self.skipTest("POSIX-venv path")
        with tempfile.TemporaryDirectory() as d:
            wt = Path(d) / "wt"
            mc = wt / "MegaCatalog-v2"
            mc.mkdir(parents=True)
            (mc / "requirements.txt").write_text("wheel\n")
            with mock.patch("scripts.compare_test_failures._run_python") as m:
                # первый вызов (pip install) успешен, второй (freeze) падает
                def fake(py, args, cwd, timeout=600):
                    if "freeze" in args:
                        return type("R", (), {"returncode": 1, "stderr": "boom"})()
                    return type("R", (), {"returncode": 0, "stdout": "",
                                          "stderr": ""})()
                m.side_effect = fake
                env = _create_python_env(wt)
                self.assertEqual(env["status"], "INFRA_ERROR")
                self.assertIn("pip freeze failed", env["reason"])

    def test_deps_manifest_pyproject(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            mc = Path(d)
            (mc / "pyproject.toml").write_text("[project]\n")
            path, kind = _python_deps_manifest(mc)
            self.assertEqual(path, mc / "pyproject.toml")
            self.assertEqual(kind, "pyproject")


class BaselineShaTests(unittest.TestCase):
    def test_default_sha_constant(self):
        self.assertEqual(DEFAULT_BASELINE_SHA,
                         "7b98569ff71e1c95a0618db6b436a3137619d1e0")


if __name__ == "__main__":
    unittest.main()
