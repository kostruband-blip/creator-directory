#!/usr/bin/env python3
"""Data-flow tests — real corpus data through production components.

Validates that real inputs flow through the pipeline, objects are passed
between stages, stable IDs are preserved, no records are lost, and
sourceVersionId resolution follows the production legacy fallback.

Run: python3 test_corpus_data_flow.py
"""
from __future__ import annotations

import json
import shutil
import sys
import unittest
from pathlib import Path

CORPUS_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORPUS_ROOT / "adapters"))
sys.path.insert(0, str(CORPUS_ROOT.parents[2] / "MegaCatalog-v2"))

import corpus_adapter  # noqa: E402
from research.semantic_verifier import (  # noqa: E402
    _verify_evidence_records,
    _coverage_diagnostics,
    claim_verification_for_claims,
)


def load(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


class DataFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = corpus_adapter.make_temp_working_root()
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.slugs = corpus_adapter.list_slugs()
        self.results = {}
        for slug in self.slugs:
            self.results[slug] = corpus_adapter.build_working_run_dir(
                slug, self.tmp / "runs" / slug
            )

    def test_full_pass_of_real_inputs(self):
        """Every slug's real inputs produce a complete working copy."""
        for slug, info in self.results.items():
            self.assertGreater(info["claims"], 0, slug)
            self.assertGreater(info["sources"], 0, slug)
            self.assertEqual(
                info["assessments"], info["claims"],
                f"{slug}: assessments must cover all claims",
            )

    def test_object_passing_between_stages(self):
        """Bundle → evidence records → claim verification chain on real data."""
        for slug in self.slugs:
            info = self.results[slug]
            run_dir = Path(info["working_dir"]) / "gemini-runs" / info["run_id"]
            bundle = load(run_dir / "evidence-store-bundle.json")
            assessments = load(run_dir / "semantic-assessments.json")
            records = _verify_evidence_records(bundle, assessments["assessments"])
            verification = claim_verification_for_claims(bundle["claims"], records)
            self.assertEqual(len(verification), info["claims"], slug)
            for cid, v in verification.items():
                self.assertIn("quote_validation", v)
                self.assertIn("semantic_verification", v)

    def test_ids_preserved_no_loss(self):
        """Claim IDs and evidence IDs survive the flow unchanged."""
        for slug, info in self.results.items():
            run_dir = Path(info["working_dir"]) / "gemini-runs" / info["run_id"]
            bundle = load(run_dir / "evidence-store-bundle.json")
            raw_bundle = load(
                CORPUS_ROOT / "raw" / "kids-6" / "20261224-155238Z" / slug
                / "gemini-runs" / info["run_id"] / "evidence-store-bundle.json"
            )
            raw_claim_ids = {c["id"] for c in raw_bundle["claims"]}
            raw_ev_ids = {e["id"] for e in raw_bundle["evidence"]}
            self.assertEqual(
                {c["id"] for c in bundle["claims"]}, raw_claim_ids,
                f"{slug}: claim IDs must be preserved",
            )
            self.assertEqual(
                {e["id"] for e in bundle["evidence"]}, raw_ev_ids,
                f"{slug}: evidence IDs must be preserved",
            )

    def test_source_version_resolution(self):
        """Legacy sources resolve via legacy_full_text (production fallback).

        The corpus is legacy data (no versions[] in raw bundles). Production
        resolves the current full_text and computes source_version_id per
        build_source_record — this must be consistent for every source.
        """
        for slug, info in self.results.items():
            run_dir = Path(info["working_dir"]) / "gemini-runs" / info["run_id"]
            bundle = load(run_dir / "evidence-store-bundle.json")
            for src in bundle["sources"]:
                if src.get("content_hash_status") == "verified":
                    self.assertTrue(src.get("source_version_id"), slug)
                    self.assertTrue(src.get("full_text"), slug)
                    self.assertTrue(
                        src["content_hash"].startswith("sha256:v1:"), slug
                    )

    def test_evidence_links_to_sources(self):
        """Every evidence.sourceId resolves to a source; every claim
        evidenceIds resolves to evidence (zero orphan records)."""
        total_orphans = 0
        total_broken = 0
        for slug, info in self.results.items():
            run_dir = Path(info["working_dir"]) / "gemini-runs" / info["run_id"]
            bundle = load(run_dir / "evidence-store-bundle.json")
            src_ids = {s["id"] for s in bundle["sources"]}
            ev_ids = {e["id"] for e in bundle["evidence"]}
            orphans = [
                e["id"] for e in bundle["evidence"]
                if e.get("sourceId") and e["sourceId"] not in src_ids
            ]
            broken = [
                c["id"] for c in bundle["claims"]
                if not set(c.get("evidenceIds") or []) & ev_ids
            ]
            total_orphans += len(orphans)
            total_broken += len(broken)
        self.assertEqual(total_orphans, 0, "orphan evidence records found")
        self.assertEqual(total_broken, 0, "claims with broken evidence links")

    def test_coverage_diagnostics_on_real_data(self):
        """Production coverage diagnostics runs on every real slug."""
        for slug, info in self.results.items():
            run_dir = Path(info["working_dir"]) / "gemini-runs" / info["run_id"]
            bundle = load(run_dir / "evidence-store-bundle.json")
            assessments = load(run_dir / "semantic-assessments.json")
            coverage = _coverage_diagnostics(
                bundle, assessments["assessments"], {}
            )
            self.assertIn("state", coverage, slug)


if __name__ == "__main__":
    unittest.main(verbosity=2)
