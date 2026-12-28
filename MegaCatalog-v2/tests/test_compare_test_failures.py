"""AUD-10: тесты симметричного baseline/head comparator."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.compare_test_failures import (
    _classify, _norm_node_name, DEFAULT_BASELINE_SHA,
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


class BaselineShaTests(unittest.TestCase):
    def test_default_sha_constant(self):
        self.assertEqual(DEFAULT_BASELINE_SHA,
                         "7b98569ff71e1c95a0618db6b436a3137619d1e0")


if __name__ == "__main__":
    unittest.main()
