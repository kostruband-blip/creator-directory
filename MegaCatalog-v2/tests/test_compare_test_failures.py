"""AUD-10: тесты сравнения прогона тестов с baseline."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.compare_test_failures import (
    classify, parse_baseline, _norm_node_name, STATUSES,
)


BASELINE = """BASELINE 2026-12-28T08:01:08Z branch fix/megacatalog-v2-pipeline-hardening HEAD 5de4e3e
compileall: PASS (exit 0)
python unittest: 356 tests, 1 failure
  FAIL: test_r415_item_identity_and_unique_canonical_source_urls (test_research_engine.py:280)
node: 147 tests, 139 pass, 8 fail:
  8 buildAndWriteStaticSite writes deterministic bundle and refuses non-empty outDir
  121 buildStaticSiteFromExportDir verifies export directory before building site
  125 R7-08 (R7-02): enforces all Claim reference integrity and malformed element checks
  133-137 stage14-site-generator: 5 tests (locales/slug/sitemap/origin/utf8)
"""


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


class ParseBaselineTests(unittest.TestCase):
    def test_python_failures(self):
        b = parse_baseline(BASELINE)
        self.assertIn("test_r415_item_identity_and_unique_canonical_source_urls",
                      b["python"])

    def test_node_failures(self):
        b = parse_baseline(BASELINE)
        self.assertIn(
            "buildAndWriteStaticSite writes deterministic bundle and "
            "refuses non-empty outDir", b["node"])
        self.assertTrue(any("stage14-site-generator: 5 tests" in n
                            for n in b["node"]))


class ClassifyTests(unittest.TestCase):
    def _base(self):
        return parse_baseline(BASELINE)

    def test_all_pass(self):
        b = self._base()
        cur = {"status": "PASS", "tests": 430, "failures": []}
        r = classify("python", b, cur, ran=True)
        self.assertEqual(r["status"], "FIXED")
        self.assertEqual(len(r["fixed_failures"]), 1)

    def test_baseline_failure_present(self):
        b = self._base()
        cur = {"status": "RUN", "tests": 431,
               "failures": ["test_r415_item_identity_and_unique_canonical_source_urls"]}
        r = classify("python", b, cur, ran=True)
        self.assertEqual(r["status"], "BASELINE_FAILURE")

    def test_new_failure(self):
        b = self._base()
        cur = {"status": "RUN", "tests": 431,
               "failures": ["test_new_failure_xyz"]}
        r = classify("python", b, cur, ran=True)
        self.assertEqual(r["status"], "NEW_FAILURE")

    def test_infra_error(self):
        b = self._base()
        cur = {"status": "INFRA_ERROR", "reason": "npm ci failed",
               "tests": 0, "failures": []}
        r = classify("node", b, cur, ran=True)
        self.assertEqual(r["status"], "INFRA_ERROR")

    def test_not_run(self):
        b = self._base()
        r = classify("node", b, {}, ran=False)
        self.assertEqual(r["status"], "NOT_RUN")

    def test_stage14_aggregation_match(self):
        b = self._base()
        cur = {"status": "RUN", "tests": 147,
               "failures": ["stage14-site-generator: deterministic locales"]}
        r = classify("node", b, cur, ran=True)
        self.assertEqual(r["status"], "BASELINE_FAILURE")


class StatusesTests(unittest.TestCase):
    def test_all_statuses_present(self):
        expected = {"PASS", "BASELINE_FAILURE", "NEW_FAILURE", "FIXED",
                    "INFRA_ERROR", "NOT_RUN"}
        self.assertEqual(set(STATUSES), expected)


if __name__ == "__main__":
    unittest.main()
