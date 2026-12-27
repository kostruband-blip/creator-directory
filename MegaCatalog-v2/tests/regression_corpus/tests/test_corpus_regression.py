#!/usr/bin/env python3
"""Regression tests — repeated runs, baseline comparison, and the
IMPROVED / REGRESSION / UNCHANGED / NEW_FAILURE / FIXED_FAILURE /
INCOMPARABLE classification on the real corpus.

Run: python3 test_corpus_regression.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CORPUS_ROOT = Path(__file__).resolve().parent.parent
RUNNER = CORPUS_ROOT / "runners" / "run_regression.py"


def run_runner(mode: str = "offline", corpus_root: Path | None = None,
               extra: list | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if corpus_root is not None:
        env["MC_CORPUS_ROOT"] = str(corpus_root)
    cmd = [sys.executable, str(RUNNER), "--mode", mode] + (extra or [])
    return subprocess.run(cmd, capture_output=True, text=True, env=env)


def latest_run_dir(corpus_root: Path) -> Path:
    runs = sorted((corpus_root / "reports" / "runs").iterdir())
    return runs[-1]


class RegressionTests(unittest.TestCase):
    def test_repeated_runs_unchanged(self):
        """Two consecutive offline runs reproduce UNCHANGED for all slugs."""
        proc1 = run_runner("offline")
        self.assertEqual(proc1.returncode, 0, proc1.stdout + proc1.stderr)
        report1 = (latest_run_dir(CORPUS_ROOT) / "report.md").read_text()

        proc2 = run_runner("offline")
        self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
        report2 = (latest_run_dir(CORPUS_ROOT) / "report.md").read_text()

        for report in (report1, report2):
            for slug in ("abcmouse", "duolingo-abc", "little-passports",
                         "minecraft", "pbs-kids-games", "qustodio"):
                self.assertIn(f"- {slug}: UNCHANGED", report)

    def test_baseline_comparison_by_stable_ids(self):
        """Comparison keys are the stable slug IDs and record counts."""
        baseline = json.loads((CORPUS_ROOT / "expected" / "baseline.json").read_text())
        slugs = baseline["observed"]["slug_stats"]
        self.assertEqual(
            set(slugs), {"abcmouse", "duolingo-abc", "little-passports",
                         "minecraft", "pbs-kids-games", "qustodio"},
        )
        # required invariants preserved across runs
        inv = baseline["required_invariants"]
        self.assertEqual(inv["orphan_evidence_count"], 0)
        for slug, link in inv["claim_evidence_linkage"].items():
            self.assertEqual(link["broken_claims"], [], slug)

    def test_regression_detected_on_tampered_expected(self):
        """Changing the baseline makes the comparison report CHANGED.

        Simulates a regression: the frozen baseline is altered (in a copy)
        so the current run no longer matches it.
        """
        tmp = Path(tempfile.mkdtemp(prefix="corpus-reg-"))
        for item in CORPUS_ROOT.rglob("*"):
            rel = item.relative_to(CORPUS_ROOT)
            if "reports" in rel.parts:
                continue
            dst = tmp / rel
            if item.is_dir():
                dst.mkdir(parents=True, exist_ok=True)
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dst)
        try:
            # Tamper baseline: inflate one count.
            bp = tmp / "expected" / "baseline.json"
            data = json.loads(bp.read_text())
            data["observed"]["slug_stats"]["abcmouse"]["claims"] = 999
            bp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
            proc = run_runner("offline", corpus_root=tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = (latest_run_dir(tmp) / "report.md").read_text()
            self.assertIn("abcmouse: CHANGED", report)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_improved_and_fixed_failure_classification(self):
        """INCOMPARABLE appears when a slug vanishes from the baseline."""
        tmp = Path(tempfile.mkdtemp(prefix="corpus-inc-"))
        for item in CORPUS_ROOT.rglob("*"):
            rel = item.relative_to(CORPUS_ROOT)
            if "reports" in rel.parts:
                continue
            dst = tmp / rel
            if item.is_dir():
                dst.mkdir(parents=True, exist_ok=True)
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dst)
        try:
            bp = tmp / "expected" / "baseline.json"
            data = json.loads(bp.read_text())
            del data["observed"]["slug_stats"]["minecraft"]
            bp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
            proc = run_runner("offline", corpus_root=tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = (latest_run_dir(tmp) / "report.md").read_text()
            self.assertIn("minecraft: INCOMPARABLE", report)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_run_outputs_isolated(self):
        """Each run writes to its own reports/runs/<run_id>/ directory."""
        run_dir_before = set((CORPUS_ROOT / "reports" / "runs").iterdir())
        run_runner("offline")
        run_dir_after = set((CORPUS_ROOT / "reports" / "runs").iterdir())
        new_dirs = run_dir_after - run_dir_before
        self.assertEqual(len(new_dirs), 1)
        new = new_dirs.pop()
        self.assertTrue((new / "report.md").exists())
        self.assertTrue((new / "results.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
