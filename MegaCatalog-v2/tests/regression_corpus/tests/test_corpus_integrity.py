#!/usr/bin/env python3
"""Corpus integrity tests — tamper detection on the immutable V1 corpus.

Each test mutates a COPY of the corpus (or runs the integrity checker
against mutated data) and asserts the runner detects the tampering.
Raw corpus files are never modified.

Run: python3 test_corpus_integrity.py
"""
from __future__ import annotations

import hashlib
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
REPO_ROOT = CORPUS_ROOT.parents[2]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def run_runner(mode: str = "integrity", corpus_root: Path | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if corpus_root is not None:
        env["MC_CORPUS_ROOT"] = str(corpus_root)
    return subprocess.run(
        [sys.executable, str(RUNNER), "--mode", mode],
        capture_output=True, text=True, env=env,
    )


def make_tampered_copy(mutator) -> Path:
    """Copy the corpus to a temp dir and mutate one raw file."""
    tmp = Path(tempfile.mkdtemp(prefix="corpus-tamper-"))
    for item in CORPUS_ROOT.rglob("*"):
        rel = item.relative_to(CORPUS_ROOT)
        if "reports" in rel.parts:
            continue  # skip run outputs
        dst = tmp / rel
        if item.is_dir():
            dst.mkdir(parents=True, exist_ok=True)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dst)
    mutator(tmp)
    return tmp


class CorpusIntegrityTests(unittest.TestCase):
    def test_clean_corpus_passes_integrity(self):
        proc = run_runner("integrity")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK: version/manifest/SHA-256/completeness verified", proc.stdout)

    def test_changed_byte_detected(self):
        def mutate(tmp: Path):
            f = tmp / "raw" / "kids-6" / "20261224-155238Z" / "abcmouse" / \
                "gemini-runs" / "20261224-152002-285012" / "editorial.json"
            data = f.read_bytes()
            f.write_bytes(data[:-1] + bytes([(data[-1] + 1) % 256]))
        tampered = make_tampered_copy(mutate)
        try:
            proc = run_runner("integrity", tampered)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("SHA-256 mismatch", proc.stdout)
        finally:
            shutil.rmtree(tampered, ignore_errors=True)

    def test_deleted_file_detected(self):
        def mutate(tmp: Path):
            f = tmp / "raw" / "kids-6" / "20261224-155238Z" / "qustodio" / \
                "gemini-runs" / "20261224-152624-644775" / "use-cases.json"
            f.unlink()
        tampered = make_tampered_copy(mutate)
        try:
            proc = run_runner("integrity", tampered)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("checksum entries for unknown files", proc.stdout)
        finally:
            shutil.rmtree(tampered, ignore_errors=True)

    def test_unknown_file_detected(self):
        def mutate(tmp: Path):
            extra = tmp / "raw" / "kids-6" / "20261224-155238Z" / "abcmouse" / \
                "gemini-runs" / "20261224-152002-285012" / "intruder.json"
            extra.write_text(json.dumps({"intruder": True}))
        tampered = make_tampered_copy(mutate)
        try:
            proc = run_runner("integrity", tampered)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("without checksum record", proc.stdout)
        finally:
            shutil.rmtree(tampered, ignore_errors=True)

    def test_wrong_sha_detected(self):
        def mutate(tmp: Path):
            checksums = tmp / "checksums.sha256"
            lines = checksums.read_text().splitlines()
            lines[0] = "0" * 64 + "  " + lines[0].split("  ", 1)[1]
            checksums.write_text("\n".join(lines) + "\n")
        tampered = make_tampered_copy(mutate)
        try:
            proc = run_runner("integrity", tampered)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("SHA-256 mismatch", proc.stdout)
        finally:
            shutil.rmtree(tampered, ignore_errors=True)

    def test_manifest_mismatch_detected(self):
        def mutate(tmp: Path):
            m = tmp / "manifest.json"
            data = json.loads(m.read_text())
            data["raw"]["total_files"] = data["raw"]["total_files"] + 5
            m.write_text(json.dumps(data, ensure_ascii=False, indent=2))
        tampered = make_tampered_copy(mutate)
        try:
            proc = run_runner("integrity", tampered)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("manifest total_files", proc.stdout)
        finally:
            shutil.rmtree(tampered, ignore_errors=True)

    def test_corrupted_json_detected(self):
        def mutate(tmp: Path):
            f = tmp / "raw" / "kids-6" / "20261224-155238Z" / "minecraft" / \
                "gemini-runs" / "20261224-152309-658604" / "stage4-dossier.json"
            f.write_text('{"broken": ')
        tampered = make_tampered_copy(mutate)
        try:
            # JSON content changed -> checksum mismatch on the raw file.
            proc = run_runner("integrity", tampered)
            self.assertNotEqual(proc.returncode, 0)
        finally:
            shutil.rmtree(tampered, ignore_errors=True)

    def test_version_incompatibility_detected(self):
        def mutate(tmp: Path):
            cv = tmp / "corpus-version.json"
            data = json.loads(cv.read_text())
            data["version"] = "9.9.9"
            cv.write_text(json.dumps(data, ensure_ascii=False, indent=2))
        tampered = make_tampered_copy(mutate)
        try:
            proc = run_runner("integrity", tampered)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("version mismatch", proc.stdout)
        finally:
            shutil.rmtree(tampered, ignore_errors=True)

    def test_raw_unchanged_after_runs(self):
        """Running the runner never modifies raw or expected."""
        before = {
            p: sha256(p) for p in (CORPUS_ROOT / "raw").rglob("*") if p.is_file()
        }
        run_runner("offline")
        after = {
            p: sha256(p) for p in (CORPUS_ROOT / "raw").rglob("*") if p.is_file()
        }
        self.assertEqual(before, after, "raw corpus changed after runner execution")


if __name__ == "__main__":
    unittest.main(verbosity=2)
